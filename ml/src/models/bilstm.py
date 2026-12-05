"""Bidirectional LSTM classifier for retrospective completed-session landmark sequences."""

from __future__ import annotations

import torch
from torch import nn


class BiLSTMClassifier(nn.Module):
    """Offline BiLSTM classifier over completed `(B, T, 21, 3)` landmark sequences.

    Note: Because bidirectional recurrence reads future frames in the sequence, this model
    operates only retrospectively on completed sequences and is not causal frame-by-frame.
    """

    def __init__(
        self,
        num_classes: int,
        hidden_dim: int = 64,
        num_joints: int = 21,
        in_channels: int = 3,
        dropout: float = 0.2,
    ) -> None:
        super().__init__()
        flat_dim = num_joints * in_channels
        self.input_proj = nn.Sequential(
            nn.Linear(flat_dim, hidden_dim),
            nn.LayerNorm(hidden_dim),
            nn.ReLU(),
        )
        self.lstm = nn.LSTM(
            input_size=hidden_dim,
            hidden_size=hidden_dim // 2,
            num_layers=2,
            batch_first=True,
            bidirectional=True,
            dropout=dropout,
        )
        self.drop = nn.Dropout(dropout)
        self.head = nn.Linear(hidden_dim, num_classes)

    def forward(self, landmarks: torch.Tensor, valid_mask: torch.Tensor) -> torch.Tensor:
        b, t, v, c = landmarks.shape
        x = landmarks.view(b, t, v * c)
        mask_f = valid_mask.unsqueeze(-1).to(dtype=x.dtype)
        x = self.input_proj(x) * mask_f
        seq_out, _ = self.lstm(x)
        denom = mask_f.sum(dim=1).clamp(min=1.0)
        pooled = (seq_out * mask_f).sum(dim=1) / denom
        return self.head(self.drop(pooled))
