"""Spatio-Temporal Graph Convolutional Network (ST-GCN) on the 21-joint MediaPipe hand graph."""

from __future__ import annotations

import torch
from torch import nn

# Canonical MediaPipe 21-joint hand skeleton + transverse palm metacarpal bridges
HAND_21_EDGES: tuple[tuple[int, int], ...] = (
    # Thumb
    (0, 1), (1, 2), (2, 3), (3, 4),
    # Index finger
    (0, 5), (5, 6), (6, 7), (7, 8),
    # Middle finger
    (0, 9), (9, 10), (10, 11), (11, 12),
    # Ring finger
    (0, 13), (13, 14), (14, 15), (15, 16),
    # Pinky finger
    (0, 17), (17, 18), (18, 19), (19, 20),
    # Metacarpal palm arch bridges
    (5, 9), (9, 13), (13, 17),
)


def build_normalized_hand_adjacency(num_joints: int = 21) -> torch.Tensor:
    adj = torch.eye(num_joints, dtype=torch.float32)
    for u, v in HAND_21_EDGES:
        adj[u, v] = 1.0
        adj[v, u] = 1.0
    deg = adj.sum(dim=1)
    deg_inv_sqrt = torch.pow(deg.clamp(min=1.0), -0.5)
    norm_adj = deg_inv_sqrt.unsqueeze(1) * adj * deg_inv_sqrt.unsqueeze(0)
    return norm_adj


class STGCNBlock(nn.Module):
    def __init__(self, in_channels: int, out_channels: int, kernel_size: int = 5) -> None:
        super().__init__()
        self.spatial_proj = nn.Linear(in_channels, out_channels)
        self.spatial_norm = nn.LayerNorm(out_channels)
        padding = kernel_size // 2
        self.temporal_conv = nn.Conv1d(
            out_channels,
            out_channels,
            kernel_size=kernel_size,
            padding=padding,
        )
        self.residual = (
            nn.Linear(in_channels, out_channels) if in_channels != out_channels else nn.Identity()
        )
        self.act = nn.ReLU()

    def forward(self, x: torch.Tensor, adj: torch.Tensor) -> torch.Tensor:
        # x: (B, T, V, C)
        b, t, v, _ = x.shape
        res = self.residual(x)

        # Graph aggregation: A @ X across joints V
        agg = torch.einsum("vw,btwc->btvc", adj, x)
        spatial = self.act(self.spatial_norm(self.spatial_proj(agg)))

        # Temporal 1D conv per joint: reshape to (B * V, C_out, T)
        t_in = spatial.permute(0, 2, 3, 1).contiguous().view(b * v, -1, t)
        t_out = self.temporal_conv(t_in)
        t_out = t_out.view(b, v, -1, t).permute(0, 3, 1, 2).contiguous()
        return self.act(t_out + res)


class STGCNClassifier(nn.Module):
    """ST-GCN sequence classifier consuming `(B, T, 21, 3)` + `(B, T)` valid_mask."""

    def __init__(
        self,
        num_classes: int,
        hidden_dim: int = 64,
        num_joints: int = 21,
        in_channels: int = 3,
        dropout: float = 0.2,
    ) -> None:
        super().__init__()
        self.register_buffer("adj", build_normalized_hand_adjacency(num_joints))
        self.block1 = STGCNBlock(in_channels, hidden_dim, kernel_size=5)
        self.block2 = STGCNBlock(hidden_dim, hidden_dim, kernel_size=5)
        self.drop = nn.Dropout(dropout)
        self.head = nn.Linear(hidden_dim, num_classes)

    def forward(self, landmarks: torch.Tensor, valid_mask: torch.Tensor) -> torch.Tensor:
        h = self.block1(landmarks, self.adj)
        h = self.block2(h, self.adj)  # (B, T, V, D)
        joint_pooled = h.mean(dim=2)  # (B, T, D)
        mask_f = valid_mask.unsqueeze(-1).to(dtype=joint_pooled.dtype)  # (B, T, 1)
        denom = mask_f.sum(dim=1).clamp(min=1.0)
        seq_pooled = (joint_pooled * mask_f).sum(dim=1) / denom  # (B, D)
        return self.head(self.drop(seq_pooled))
