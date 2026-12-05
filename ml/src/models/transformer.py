"""Temporal Transformer classifier for wrist hand-landmark sequences."""

from __future__ import annotations

import math

import torch
from torch import nn


class TransformerEncoderBlock(nn.Module):
    def __init__(self, d_model: int, nhead: int = 4, dropout: float = 0.2) -> None:
        super().__init__()
        self.norm1 = nn.LayerNorm(d_model)
        self.attn = nn.MultiheadAttention(d_model, nhead, dropout=dropout, batch_first=True)
        self.norm2 = nn.LayerNorm(d_model)
        self.ffn = nn.Sequential(
            nn.Linear(d_model, d_model * 2),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(d_model * 2, d_model),
            nn.Dropout(dropout),
        )

    def forward(self, x: torch.Tensor, key_padding_mask: torch.Tensor) -> torch.Tensor:
        h = self.norm1(x)
        attn_out, _ = self.attn(
            h,
            h,
            h,
            key_padding_mask=key_padding_mask,
            need_weights=False,
        )
        x = x + attn_out
        x = x + self.ffn(self.norm2(x))
        return x


class TemporalTransformerClassifier(nn.Module):
    """Temporal Transformer classifier consuming `(B, T, 21, 3)` + `(B, T)` valid_mask."""

    def __init__(
        self,
        num_classes: int,
        hidden_dim: int = 64,
        num_joints: int = 21,
        in_channels: int = 3,
        max_len: int = 256,
        dropout: float = 0.2,
    ) -> None:
        super().__init__()
        flat_dim = num_joints * in_channels
        self.input_proj = nn.Linear(flat_dim, hidden_dim)
        self.register_buffer("pos_encoding", self._build_sinusoidal(max_len, hidden_dim))
        self.blocks = nn.ModuleList(
            [
                TransformerEncoderBlock(hidden_dim, nhead=4, dropout=dropout),
                TransformerEncoderBlock(hidden_dim, nhead=4, dropout=dropout),
            ]
        )
        self.norm_out = nn.LayerNorm(hidden_dim)
        self.drop = nn.Dropout(dropout)
        self.head = nn.Linear(hidden_dim, num_classes)

    @staticmethod
    def _build_sinusoidal(max_len: int, d_model: int) -> torch.Tensor:
        pe = torch.zeros(1, max_len, d_model, dtype=torch.float32)
        position = torch.arange(0, max_len, dtype=torch.float32).unsqueeze(1)
        div_term = torch.exp(
            torch.arange(0, d_model, 2, dtype=torch.float32) * (-math.log(10000.0) / d_model)
        )
        pe[0, :, 0::2] = torch.sin(position * div_term)
        pe[0, :, 1::2] = torch.cos(position * div_term)
        return pe

    def forward(self, landmarks: torch.Tensor, valid_mask: torch.Tensor) -> torch.Tensor:
        b, t, v, c = landmarks.shape
        x = self.input_proj(landmarks.view(b, t, v * c)) + self.pos_encoding[:, :t, :]
        # key_padding_mask=True ignores invalid/padded frames; safeguard against all-masked samples
        pad_mask = valid_mask < 0.5
        for block in self.blocks:
            x = block(x, pad_mask)
        x = self.norm_out(x)
        mask_f = valid_mask.unsqueeze(-1).to(dtype=x.dtype)
        denom = mask_f.sum(dim=1).clamp(min=1.0)
        pooled = (x * mask_f).sum(dim=1) / denom
        return self.head(self.drop(pooled))
