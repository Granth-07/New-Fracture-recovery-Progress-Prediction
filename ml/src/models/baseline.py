"""Simple kinematic feature-based baseline classifier + exportable ONNX wrapper."""

from __future__ import annotations

import numpy as np
import torch
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from torch import nn

from ml.src.features import FEATURE_NAMES, extract_batch_summary_features


class FeatureBaselineModule(nn.Module):
    """ONNX-exportable linear head matching fitted StandardScaler + LogisticRegression."""

    def __init__(self, feature_dim: int, num_classes: int) -> None:
        super().__init__()
        self.register_buffer("mean", torch.zeros(feature_dim, dtype=torch.float32))
        self.register_buffer("scale", torch.ones(feature_dim, dtype=torch.float32))
        self.linear = nn.Linear(feature_dim, num_classes)

    def forward(self, features: torch.Tensor) -> torch.Tensor:
        standardized = (features - self.mean) / self.scale
        return self.linear(standardized)


class SklearnFeatureBaseline:
    """Fits StandardScaler + LogisticRegression strictly on training-fold kinematic summaries."""

    def __init__(self, seed: int = 42, max_iter: int = 1000) -> None:
        self.scaler = StandardScaler()
        self.clf = LogisticRegression(
            max_iter=max_iter,
            random_state=seed,
            class_weight="balanced",
        )
        self.classes_: np.ndarray | None = None

    def fit(
        self,
        sequences: np.ndarray,
        valid_masks: np.ndarray,
        y_train: np.ndarray,
    ) -> SklearnFeatureBaseline:
        feats = extract_batch_summary_features(sequences, valid_masks)
        x_scaled = self.scaler.fit_transform(feats)
        self.clf.fit(x_scaled, y_train)
        self.classes_ = self.clf.classes_.copy()
        return self

    def predict_proba(self, sequences: np.ndarray, valid_masks: np.ndarray) -> np.ndarray:
        feats = extract_batch_summary_features(sequences, valid_masks)
        x_scaled = self.scaler.transform(feats)
        return self.clf.predict_proba(x_scaled).astype(np.float32)

    def to_torch_module(self, num_classes: int) -> FeatureBaselineModule:
        if self.classes_ is None:
            raise RuntimeError("Baseline must be fitted before converting to PyTorch module.")
        module = FeatureBaselineModule(len(FEATURE_NAMES), num_classes)
        with torch.no_grad():
            module.mean.copy_(torch.tensor(self.scaler.mean_, dtype=torch.float32))
            safe_scale = np.where(self.scaler.scale_ < 1e-6, 1.0, self.scaler.scale_)
            module.scale.copy_(torch.tensor(safe_scale, dtype=torch.float32))
            weight = np.zeros((num_classes, len(FEATURE_NAMES)), dtype=np.float32)
            bias = np.full((num_classes,), -20.0, dtype=np.float32)

            if self.clf.coef_.shape[0] == 1 and len(self.classes_) == 2:
                # Binary sklearn coef_ is shape (1, D) for positive class classes_[1]
                neg_idx = int(self.classes_[0])
                pos_idx = int(self.classes_[1])
                weight[neg_idx] = -self.clf.coef_[0] * 0.5
                bias[neg_idx] = -self.clf.intercept_[0] * 0.5
                weight[pos_idx] = self.clf.coef_[0] * 0.5
                bias[pos_idx] = self.clf.intercept_[0] * 0.5
            else:
                for row_i, cls_idx in enumerate(self.classes_):
                    weight[int(cls_idx)] = self.clf.coef_[row_i]
                    bias[int(cls_idx)] = self.clf.intercept_[row_i]

            module.linear.weight.copy_(torch.tensor(weight, dtype=torch.float32))
            module.linear.bias.copy_(torch.tensor(bias, dtype=torch.float32))
        module.eval()
        return module
