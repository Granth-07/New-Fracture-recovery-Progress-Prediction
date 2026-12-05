"""Reproducible transfer-learning X-ray classification baseline, calibration, eval & ONNX export.

Trains ONLY the exploratory 4-class image-level fracture category classification task
supported by OrthoFrac-XR (distal_fracture, non_fracture, post_fracture, proximal_fracture),
with validation-only checkpoint/temperature/threshold selection, held-out test evaluation,
and ONNX parity verification.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import matplotlib
import numpy as np
import onnxruntime as ort
import torch
import torch.nn.functional as F
from PIL import Image
from sklearn.metrics import classification_report, confusion_matrix, f1_score
from torch import nn
from torch.utils.data import DataLoader, Dataset
from torchvision import models, transforms

from ml.src.xray_preprocess import (
    IMAGENET_MEAN,
    IMAGENET_STD,
    INPUT_IMAGE_SIZE,
    PREPROCESSING_VERSION,
    pad_to_square_rgb,
    preprocess_pil_to_chw,
)

matplotlib.use("Agg")
import matplotlib.pyplot as plt


def set_reproducible_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)
    torch.backends.cudnn.deterministic = True
    torch.backends.cudnn.benchmark = False


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class OrthoFracClassificationDataset(Dataset):
    """Loads decoded pixels only (never filenames/folders/hashes as features)."""

    def __init__(
        self,
        rows: list[dict[str, Any]],
        dataset_root: Path,
        class_to_idx: dict[str, int],
        is_train: bool,
        input_size: int = INPUT_IMAGE_SIZE,
    ) -> None:
        self.rows = rows
        self.dataset_root = dataset_root
        self.class_to_idx = class_to_idx
        self.is_train = is_train
        self.input_size = input_size
        self.train_aug = transforms.Compose(
            [
                transforms.RandomHorizontalFlip(p=0.5),
                transforms.RandomRotation(degrees=10),
                transforms.ColorJitter(brightness=0.12, contrast=0.12),
                transforms.ToTensor(),
                transforms.Normalize(mean=IMAGENET_MEAN, std=IMAGENET_STD),
            ]
        )

    def __len__(self) -> int:
        return len(self.rows)

    def __getitem__(self, index: int) -> tuple[torch.Tensor, int]:
        row = self.rows[index]
        img_path = self.dataset_root / row["rel_path"]
        label = self.class_to_idx[row["folder_class"]]
        with Image.open(img_path) as raw_img:
            if self.is_train:
                squared = pad_to_square_rgb(raw_img, target_size=self.input_size)
                tensor = self.train_aug(squared)
            else:
                chw = preprocess_pil_to_chw(raw_img, target_size=self.input_size)
                tensor = torch.from_numpy(chw)
        return tensor, label


def build_resnet18_classifier(num_classes: int, pretrained: bool = True) -> nn.Module:
    weights = models.ResNet18_Weights.DEFAULT if pretrained else None
    model = models.resnet18(weights=weights)
    in_features = model.fc.in_features
    model.fc = nn.Sequential(
        nn.Dropout(p=0.2),
        nn.Linear(in_features, num_classes),
    )
    return model


def collect_logits(
    model: nn.Module, loader: DataLoader, device: torch.device
) -> tuple[np.ndarray, np.ndarray]:
    model.eval()
    all_logits: list[np.ndarray] = []
    all_labels: list[np.ndarray] = []
    with torch.no_grad():
        for x, y in loader:
            logits = model(x.to(device)).cpu().numpy()
            all_logits.append(logits)
            all_labels.append(y.numpy())
    return np.concatenate(all_logits, axis=0), np.concatenate(all_labels, axis=0)


def softmax_with_temperature(logits: np.ndarray, temperature: float) -> np.ndarray:
    scaled = logits / max(temperature, 1e-4)
    shifted = scaled - np.max(scaled, axis=1, keepdims=True)
    exp = np.exp(shifted)
    return exp / np.sum(exp, axis=1, keepdims=True)


def fit_temperature_on_validation(val_logits: np.ndarray, val_labels: np.ndarray) -> float:
    """Optimize scalar temperature T > 0 on validation NLL only."""
    logits_t = torch.tensor(val_logits, dtype=torch.float32)
    labels_t = torch.tensor(val_labels, dtype=torch.long)
    log_temp = torch.nn.Parameter(torch.zeros(1, dtype=torch.float32))
    optimizer = torch.optim.LBFGS([log_temp], lr=0.05, max_iter=100)

    def closure():
        optimizer.zero_grad()
        temp = torch.exp(log_temp).clamp(min=0.1, max=10.0)
        loss = F.cross_entropy(logits_t / temp, labels_t)
        loss.backward()
        return loss

    optimizer.step(closure)
    fitted = float(torch.exp(log_temp).clamp(min=0.1, max=10.0).item())
    return round(fitted, 6)


def compute_ece(probs: np.ndarray, labels: np.ndarray, n_bins: int = 10) -> float:
    confidences = np.max(probs, axis=1)
    predictions = np.argmax(probs, axis=1)
    correct = (predictions == labels).astype(np.float64)
    bin_edges = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    total = len(labels)
    for i in range(n_bins):
        low, high = bin_edges[i], bin_edges[i + 1]
        if i == 0:
            mask = (confidences >= low) & (confidences <= high)
        else:
            mask = (confidences > low) & (confidences <= high)
        count = int(np.sum(mask))
        if count > 0:
            acc_bin = float(np.mean(correct[mask]))
            conf_bin = float(np.mean(confidences[mask]))
            ece += (count / total) * abs(acc_bin - conf_bin)
    return round(float(ece), 6)


def compute_brier_score(probs: np.ndarray, labels: np.ndarray, num_classes: int) -> float:
    one_hot = np.eye(num_classes, dtype=np.float64)[labels]
    return round(float(np.mean(np.sum((probs - one_hot) ** 2, axis=1))), 6)


def compute_normalized_entropy(probs: np.ndarray) -> np.ndarray:
    eps = 1e-12
    num_classes = probs.shape[1]
    entropy = -np.sum(probs * np.log(np.clip(probs, eps, 1.0)), axis=1)
    return entropy / np.log(num_classes)


@dataclass(frozen=True)
class ThresholdSelection:
    abstain_min_max_score: float
    abstain_max_normalized_entropy: float
    val_selective_accuracy: float
    val_coverage: float


def select_abstention_threshold_on_validation(
    val_probs: np.ndarray,
    val_labels: np.ndarray,
    candidates: list[float],
) -> ThresholdSelection:
    """Select abstention threshold strictly on validation predictions."""
    max_scores = np.max(val_probs, axis=1)
    preds = np.argmax(val_probs, axis=1)
    entropies = compute_normalized_entropy(val_probs)

    best_score = -1.0
    chosen = ThresholdSelection(
        abstain_min_max_score=0.50,
        abstain_max_normalized_entropy=0.85,
        val_selective_accuracy=float(np.mean(preds == val_labels)),
        val_coverage=1.0,
    )
    for thresh in candidates:
        accepted = max_scores >= thresh
        coverage = float(np.mean(accepted))
        if coverage < 0.50:
            continue
        sel_acc = float(np.mean(preds[accepted] == val_labels[accepted]))
        # Balance selective accuracy and coverage cleanly on validation only
        utility = 0.7 * sel_acc + 0.3 * coverage
        if utility > best_score:
            best_score = utility
            max_ent = float(np.quantile(entropies[accepted], 0.98)) if np.any(accepted) else 0.85
            chosen = ThresholdSelection(
                abstain_min_max_score=float(thresh),
                abstain_max_normalized_entropy=round(min(0.95, max(0.5, max_ent)), 4),
                val_selective_accuracy=round(sel_acc, 4),
                val_coverage=round(coverage, 4),
            )
    return chosen


def save_confusion_matrix_figure(
    cm: np.ndarray, class_names: list[str], output_path: Path
) -> None:
    fig, ax = plt.subplots(figsize=(6.5, 5.5))
    im = ax.imshow(cm, interpolation="nearest", cmap=plt.cm.Blues)
    ax.figure.colorbar(im, ax=ax)
    ax.set(
        xticks=np.arange(len(class_names)),
        yticks=np.arange(len(class_names)),
        xticklabels=class_names,
        yticklabels=class_names,
        ylabel="True Label",
        xlabel="Predicted Label",
        title="OrthoFrac-XR Test Confusion Matrix (Exploratory Baseline)",
    )
    plt.setp(ax.get_xticklabels(), rotation=30, ha="right", rotation_mode="anchor")
    thresh = cm.max() / 2.0 if cm.size else 0.0
    for i in range(cm.shape[0]):
        for j in range(cm.shape[1]):
            ax.text(
                j,
                i,
                format(int(cm[i, j]), "d"),
                ha="center",
                va="center",
                color="white" if cm[i, j] > thresh else "black",
            )
    fig.tight_layout()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=150)
    plt.close(fig)


def export_and_verify_onnx(
    model: nn.Module,
    onnx_path: Path,
    sample_inputs: np.ndarray,
) -> float:
    """Export PyTorch model to a single-file ONNX graph and verify numerical parity."""
    model_cpu = model.to("cpu").eval()
    dummy = torch.from_numpy(sample_inputs[:1].copy())
    onnx_path.parent.mkdir(parents=True, exist_ok=True)

    torch.onnx.export(
        model_cpu,
        dummy,
        str(onnx_path),
        export_params=True,
        opset_version=18,
        do_constant_folding=True,
        input_names=["input"],
        output_names=["logits"],
        dynamic_axes={"input": {0: "batch_size"}, "logits": {0: "batch_size"}},
        dynamo=False,
    )

    with torch.no_grad():
        torch_logits = model_cpu(torch.from_numpy(sample_inputs)).numpy()

    session = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    ort_logits = session.run(["logits"], {"input": sample_inputs.astype(np.float32)})[0]
    max_abs_diff = float(np.max(np.abs(torch_logits - ort_logits)))
    if max_abs_diff > 1e-3:
        raise RuntimeError(
            f"ONNX parity check failed: max_abs_diff={max_abs_diff} exceeds 1e-3."
        )
    return round(max_abs_diff, 8)


def train_and_evaluate(config: dict[str, Any], artifacts_dir: Path, reports_dir: Path) -> dict[str, Any]:
    set_reproducible_seed(int(config["seed"]))
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    split_path = Path(config["split_manifest_path"])
    split_payload = json.loads(split_path.read_text(encoding="utf-8"))
    split_meta = split_payload["metadata"]
    all_rows = split_payload["rows"]

    class_names: list[str] = list(config["class_names"])
    class_to_idx = {name: i for i, name in enumerate(class_names)}
    dataset_root = Path(config["dataset_root"])

    train_rows = [r for r in all_rows if r["split"] == "train"]
    val_rows = [r for r in all_rows if r["split"] == "val"]
    test_rows = [r for r in all_rows if r["split"] == "test"]

    train_ds = OrthoFracClassificationDataset(
        train_rows, dataset_root, class_to_idx, is_train=True, input_size=int(config["input_size"])
    )
    val_ds = OrthoFracClassificationDataset(
        val_rows, dataset_root, class_to_idx, is_train=False, input_size=int(config["input_size"])
    )
    test_ds = OrthoFracClassificationDataset(
        test_rows, dataset_root, class_to_idx, is_train=False, input_size=int(config["input_size"])
    )

    batch_size = int(config["batch_size"])
    train_loader = DataLoader(train_ds, batch_size=batch_size, shuffle=True, num_workers=0)
    val_loader = DataLoader(val_ds, batch_size=batch_size, shuffle=False, num_workers=0)
    test_loader = DataLoader(test_ds, batch_size=batch_size, shuffle=False, num_workers=0)

    # Inverse-frequency class weights computed strictly on train split
    train_counts = np.bincount([class_to_idx[r["folder_class"]] for r in train_rows], minlength=len(class_names))
    class_weights = len(train_rows) / (len(class_names) * np.maximum(train_counts, 1))
    weight_tensor = torch.tensor(class_weights, dtype=torch.float32, device=device)

    model = build_resnet18_classifier(num_classes=len(class_names), pretrained=True).to(device)
    criterion = nn.CrossEntropyLoss(weight=weight_tensor)
    optimizer = torch.optim.AdamW(
        model.parameters(),
        lr=float(config["learning_rate"]),
        weight_decay=float(config["weight_decay"]),
    )
    epochs = int(config["epochs"])
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs)

    artifacts_dir.mkdir(parents=True, exist_ok=True)
    checkpoint_path = artifacts_dir / "xray_classifier.pt"
    best_val_f1 = -1.0
    best_epoch = 0
    history: list[dict[str, Any]] = []

    for epoch in range(1, epochs + 1):
        model.train()
        running_loss = 0.0
        for x, y in train_loader:
            x, y = x.to(device), y.to(device)
            optimizer.zero_grad()
            logits = model(x)
            loss = criterion(logits, y)
            loss.backward()
            optimizer.step()
            running_loss += float(loss.item()) * x.size(0)
        scheduler.step()

        train_loss = running_loss / max(len(train_ds), 1)
        val_logits, val_labels = collect_logits(model, val_loader, device)
        val_preds = np.argmax(val_logits, axis=1)
        val_acc = float(np.mean(val_preds == val_labels))
        val_macro_f1 = float(f1_score(val_labels, val_preds, average="macro", zero_division=0))

        history.append(
            {
                "epoch": epoch,
                "train_loss": round(train_loss, 5),
                "val_accuracy": round(val_acc, 4),
                "val_macro_f1": round(val_macro_f1, 4),
            }
        )
        print(
            f"Epoch {epoch:02d}/{epochs} | train_loss={train_loss:.4f} | "
            f"val_acc={val_acc:.4f} | val_macro_f1={val_macro_f1:.4f}"
        )

        if val_macro_f1 > best_val_f1:
            best_val_f1 = val_macro_f1
            best_epoch = epoch
            torch.save(
                {
                    "model_state_dict": model.state_dict(),
                    "config": config,
                    "epoch": epoch,
                    "val_macro_f1": val_macro_f1,
                },
                checkpoint_path,
            )

    # Load best validation checkpoint
    ckpt = torch.load(checkpoint_path, map_location=device, weights_only=False)
    model.load_state_dict(ckpt["model_state_dict"])

    # Validation-only temperature scaling & abstention threshold selection
    val_logits, val_labels = collect_logits(model, val_loader, device)
    temperature = fit_temperature_on_validation(val_logits, val_labels)
    val_probs = softmax_with_temperature(val_logits, temperature)
    thresh_sel = select_abstention_threshold_on_validation(
        val_probs, val_labels, list(config["candidate_abstention_thresholds"])
    )

    # Held-out test evaluation (performed once after val tuning)
    test_logits, test_labels = collect_logits(model, test_loader, device)
    test_probs = softmax_with_temperature(test_logits, temperature)
    test_preds = np.argmax(test_probs, axis=1)
    test_max_scores = np.max(test_probs, axis=1)
    test_entropies = compute_normalized_entropy(test_probs)

    accepted_mask = (test_max_scores >= thresh_sel.abstain_min_max_score) & (
        test_entropies <= thresh_sel.abstain_max_normalized_entropy
    )
    test_coverage = float(np.mean(accepted_mask))
    test_selective_acc = (
        float(np.mean(test_preds[accepted_mask] == test_labels[accepted_mask]))
        if np.any(accepted_mask)
        else 0.0
    )

    cm = confusion_matrix(test_labels, test_preds, labels=list(range(len(class_names))))
    cm_fig_path = reports_dir / "xray_confusion_matrix.png"
    save_confusion_matrix_figure(cm, class_names, cm_fig_path)

    per_class = classification_report(
        test_labels,
        test_preds,
        labels=list(range(len(class_names))),
        target_names=class_names,
        output_dict=True,
        zero_division=0,
    )

    # Export ONNX & verify parity on representative test images
    sample_tensors = np.stack([test_ds[i][0].numpy() for i in range(min(8, len(test_ds)))], axis=0)
    onnx_path = artifacts_dir / "xray_classifier.onnx"
    parity_diff = export_and_verify_onnx(model, onnx_path, sample_tensors)

    limitations = [
        "OrthoFrac-XR omits patient identifiers (~1,300 patients across 1,493 images); subject-independent evaluation cannot be established.",
        "Dataset mixes 17 skeletal bone types; wrist-only isolation is not reliable on non_fracture/post_fracture images.",
        "Bounding boxes/segmentation masks do not exist; fracture localization is unavailable.",
        "post_fracture labels cross-sectional callus/malunion/poor-alignment findings, not biological healing stages.",
        "Experimental research scores only; never use to diagnose, clear patients, or activate exercises.",
    ]

    manifest = {
        "model_id": config["model_id"],
        "model_version": config["model_version"],
        "architecture": config["architecture"],
        "task_name": config["task_name"],
        "dataset_version": config["dataset_version"],
        "split_manifest_path": str(split_path.as_posix()),
        "split_seed": int(split_meta["seed"]),
        "subject_independent": bool(split_meta["subject_independent"]),
        "wrist_isolated": False,
        "localization_status": "unavailable",
        "preprocessing_version": PREPROCESSING_VERSION,
        "input_size": int(config["input_size"]),
        "imagenet_mean": list(IMAGENET_MEAN),
        "imagenet_std": list(IMAGENET_STD),
        "class_names": class_names,
        "temperature": temperature,
        "abstain_min_max_score": thresh_sel.abstain_min_max_score,
        "abstain_max_normalized_entropy": thresh_sel.abstain_max_normalized_entropy,
        "onnx_filename": onnx_path.name,
        "onnx_sha256": sha256_file(onnx_path),
        "checkpoint_sha256": sha256_file(checkpoint_path),
        "pytorch_onnx_max_abs_diff": parity_diff,
        "trained_at_utc": datetime.now(UTC).isoformat(),
        "limitations": limitations,
    }
    manifest_path = artifacts_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    eval_report = {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "model_id": config["model_id"],
        "model_version": config["model_version"],
        "architecture": config["architecture"],
        "task_name": config["task_name"],
        "dataset_version": config["dataset_version"],
        "split_manifest_path": str(split_path.as_posix()),
        "split_seed": int(config["seed"]),
        "subject_independent": bool(split_meta["subject_independent"]),
        "wrist_isolated": False,
        "localization_status": "unavailable",
        "device_used": str(device),
        "best_epoch": best_epoch,
        "sample_counts": {
            "train": len(train_rows),
            "val": len(val_rows),
            "test": len(test_rows),
        },
        "validation_calibration": {
            "temperature": temperature,
            "val_macro_f1_best_epoch": round(best_val_f1, 4),
            "abstain_min_max_score": thresh_sel.abstain_min_max_score,
            "abstain_max_normalized_entropy": thresh_sel.abstain_max_normalized_entropy,
            "val_selective_accuracy": thresh_sel.val_selective_accuracy,
            "val_coverage": thresh_sel.val_coverage,
        },
        "test_metrics": {
            "accuracy": round(float(np.mean(test_preds == test_labels)), 4),
            "macro_f1": round(float(f1_score(test_labels, test_preds, average="macro", zero_division=0)), 4),
            "weighted_f1": round(float(f1_score(test_labels, test_preds, average="weighted", zero_division=0)), 4),
            "ece_10_bins": compute_ece(test_probs, test_labels, n_bins=10),
            "brier_score": compute_brier_score(test_probs, test_labels, len(class_names)),
            "mean_normalized_entropy": round(float(np.mean(test_entropies)), 4),
            "selective_coverage_at_val_threshold": round(test_coverage, 4),
            "selective_accuracy_at_val_threshold": round(test_selective_acc, 4),
            "per_class": {
                name: {
                    "precision": round(float(per_class[name]["precision"]), 4),
                    "recall": round(float(per_class[name]["recall"]), 4),
                    "f1_score": round(float(per_class[name]["f1-score"]), 4),
                    "support": int(per_class[name]["support"]),
                }
                for name in class_names
            },
            "confusion_matrix": {
                "labels": class_names,
                "matrix": cm.tolist(),
            },
        },
        "onnx_verification": {
            "onnx_path": str(onnx_path.as_posix()),
            "onnx_sha256": manifest["onnx_sha256"],
            "pytorch_onnx_max_abs_diff": parity_diff,
        },
        "training_history": history,
        "limitations": limitations,
    }

    reports_dir.mkdir(parents=True, exist_ok=True)
    eval_path = reports_dir / "xray_eval.json"
    eval_path.write_text(json.dumps(eval_report, indent=2), encoding="utf-8")
    print(
        f"Saved ONNX to {onnx_path} (parity max_abs_diff={parity_diff}), "
        f"manifest to {manifest_path}, eval to {eval_path}"
    )
    print(
        f"Test accuracy={eval_report['test_metrics']['accuracy']}, "
        f"macro_f1={eval_report['test_metrics']['macro_f1']}, "
        f"ECE={eval_report['test_metrics']['ece_10_bins']}"
    )
    return eval_report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Train and export OrthoFrac-XR baseline.")
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("ml/configs/xray_baseline.json"),
    )
    parser.add_argument(
        "--artifacts-dir",
        type=Path,
        default=Path("ml/artifacts/xray_classifier"),
    )
    parser.add_argument(
        "--reports-dir",
        type=Path,
        default=Path("ml/reports"),
    )
    args = parser.parse_args(argv)
    config = json.loads(args.config.read_text(encoding="utf-8"))
    train_and_evaluate(config, args.artifacts_dir, args.reports_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
