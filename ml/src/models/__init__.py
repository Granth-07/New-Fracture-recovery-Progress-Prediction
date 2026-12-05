"""Comparable movement sequence model registry (Phase 8)."""

from __future__ import annotations

from torch import nn

from ml.src.models.baseline import FeatureBaselineModule, SklearnFeatureBaseline
from ml.src.models.bilstm import BiLSTMClassifier
from ml.src.models.stgcn import STGCNClassifier
from ml.src.models.transformer import TemporalTransformerClassifier

DEEP_MODEL_NAMES: tuple[str, ...] = ("stgcn", "bilstm", "temporal_transformer")
ALL_MODEL_NAMES: tuple[str, ...] = ("feature_baseline", *DEEP_MODEL_NAMES)


def build_deep_sequence_model(
    model_name: str,
    *,
    num_classes: int,
    hidden_dim: int = 64,
    num_joints: int = 21,
    in_channels: int = 3,
    dropout: float = 0.2,
) -> nn.Module:
    if model_name == "stgcn":
        return STGCNClassifier(
            num_classes=num_classes,
            hidden_dim=hidden_dim,
            num_joints=num_joints,
            in_channels=in_channels,
            dropout=dropout,
        )
    if model_name == "bilstm":
        return BiLSTMClassifier(
            num_classes=num_classes,
            hidden_dim=hidden_dim,
            num_joints=num_joints,
            in_channels=in_channels,
            dropout=dropout,
        )
    if model_name == "temporal_transformer":
        return TemporalTransformerClassifier(
            num_classes=num_classes,
            hidden_dim=hidden_dim,
            num_joints=num_joints,
            in_channels=in_channels,
            dropout=dropout,
        )
    raise ValueError(f"Unknown sequence model name: '{model_name}'")


__all__ = [
    "ALL_MODEL_NAMES",
    "DEEP_MODEL_NAMES",
    "BiLSTMClassifier",
    "FeatureBaselineModule",
    "STGCNClassifier",
    "SklearnFeatureBaseline",
    "TemporalTransformerClassifier",
    "build_deep_sequence_model",
]
