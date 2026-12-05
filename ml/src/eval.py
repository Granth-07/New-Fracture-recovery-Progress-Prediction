"""Evaluation metrics, bootstrap uncertainty, ROC curves, confusion matrices, and tables."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import matplotlib
import numpy as np
import pandas as pd
from sklearn.metrics import (
    auc,
    balanced_accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
    roc_curve,
)

matplotlib.use("Agg")
import matplotlib.pyplot as plt


def compute_ece(y_true: np.ndarray, probs: np.ndarray, n_bins: int = 10) -> float:
    conf = np.max(probs, axis=1)
    preds = np.argmax(probs, axis=1)
    acc = (preds == y_true).astype(np.float64)
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    for i in range(n_bins):
        lo, hi = edges[i], edges[i + 1]
        in_bin = (conf > lo) & (conf <= hi) if i > 0 else (conf >= lo) & (conf <= hi)
        if np.any(in_bin):
            ece += float(np.mean(in_bin)) * abs(float(np.mean(acc[in_bin])) - float(np.mean(conf[in_bin])))
    return float(round(ece, 6))


def subject_cluster_bootstrap_ci(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    subject_ids: np.ndarray,
    *,
    n_boot: int = 200,
    seed: int = 42,
) -> dict[str, Any]:
    """Bootstrap macro-F1 and accuracy by resampling subjects with replacement."""
    unique_subjs = np.array(sorted(set(subject_ids.tolist())))
    if len(unique_subjs) < 2:
        return {
            "status": "unavailable",
            "reason": "Need at least 2 evaluated subjects for cluster bootstrap CI.",
        }

    rng = np.random.default_rng(seed)
    f1_samples: list[float] = []
    acc_samples: list[float] = []
    subj_to_idx = {s: np.where(subject_ids == s)[0] for s in unique_subjs}

    for _ in range(n_boot):
        sampled_subjs = rng.choice(unique_subjs, size=len(unique_subjs), replace=True)
        idx = np.concatenate([subj_to_idx[s] for s in sampled_subjs])
        yt = y_true[idx]
        yp = y_pred[idx]
        f1_samples.append(float(f1_score(yt, yp, average="macro", zero_division=0)))
        acc_samples.append(float(np.mean(yt == yp)))

    return {
        "status": "available",
        "method": "subject_cluster_bootstrap",
        "n_bootstrap": n_boot,
        "n_subjects": len(unique_subjs),
        "macro_f1_ci95": [
            round(float(np.percentile(f1_samples, 2.5)), 4),
            round(float(np.percentile(f1_samples, 97.5)), 4),
        ],
        "accuracy_ci95": [
            round(float(np.percentile(acc_samples, 2.5)), 4),
            round(float(np.percentile(acc_samples, 97.5)), 4),
        ],
    }


def compute_roc_summary(
    y_true: np.ndarray,
    probs: np.ndarray,
    class_names: list[str],
) -> tuple[dict[str, Any], dict[str, tuple[np.ndarray, np.ndarray, float]]]:
    """Compute valid ROC curves per class (OvR) or unavailable when class support is degenerate."""
    roc_data: dict[str, tuple[np.ndarray, np.ndarray, float]] = {}
    per_class_auc: dict[str, float | None] = {}

    for c_idx, cls_name in enumerate(class_names):
        y_bin = (y_true == c_idx).astype(int)
        pos = int(np.sum(y_bin == 1))
        neg = int(np.sum(y_bin == 0))
        if pos == 0 or neg == 0:
            per_class_auc[cls_name] = None
            continue
        fpr, tpr, _ = roc_curve(y_bin, probs[:, c_idx])
        cls_auc = float(round(auc(fpr, tpr), 4))
        per_class_auc[cls_name] = cls_auc
        roc_data[cls_name] = (fpr, tpr, cls_auc)

    valid_aucs = [v for v in per_class_auc.values() if v is not None]
    if not valid_aucs:
        return (
            {
                "status": "unavailable",
                "reason": "Evaluated labels lack both positive and negative instances per class.",
                "per_class_auc": per_class_auc,
            },
            {},
        )

    return (
        {
            "status": "available",
            "macro_ovr_auc": round(float(np.mean(valid_aucs)), 4),
            "per_class_auc": per_class_auc,
        },
        roc_data,
    )


def save_confusion_matrix_plot(
    cm: np.ndarray,
    class_names: list[str],
    title: str,
    out_path: Path,
) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(6, 5))
    im = ax.imshow(cm, cmap="Blues")
    ax.figure.colorbar(im, ax=ax)
    ax.set_xticks(range(len(class_names)))
    ax.set_yticks(range(len(class_names)))
    ax.set_xticklabels(class_names, rotation=30, ha="right", fontsize=8)
    ax.set_yticklabels(class_names, fontsize=8)
    ax.set_xlabel("Predicted")
    ax.set_ylabel("True")
    ax.set_title(title, fontsize=10)

    thresh = cm.max() / 2.0 if cm.size > 0 else 0.0
    for i in range(cm.shape[0]):
        for j in range(cm.shape[1]):
            ax.text(
                j,
                i,
                str(int(cm[i, j])),
                ha="center",
                va="center",
                color="white" if cm[i, j] > thresh else "black",
                fontsize=9,
            )

    fig.tight_layout()
    fig.savefig(out_path, dpi=140)
    plt.close(fig)
    return out_path


def save_roc_plot(
    roc_data: dict[str, tuple[np.ndarray, np.ndarray, float]],
    title: str,
    out_path: Path,
) -> Path | None:
    if not roc_data:
        return None
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(6, 5))
    for cls_name, (fpr, tpr, cls_auc) in roc_data.items():
        ax.plot(fpr, tpr, lw=1.8, label=f"{cls_name} (AUC = {cls_auc:.3f})")
    ax.plot([0, 1], [0, 1], linestyle="--", color="gray", lw=1.0)
    ax.set_xlabel("False Positive Rate")
    ax.set_ylabel("True Positive Rate")
    ax.set_title(title, fontsize=10)
    ax.legend(loc="lower right", fontsize=8)
    fig.tight_layout()
    fig.savefig(out_path, dpi=140)
    plt.close(fig)
    return out_path


def evaluate_predictions(
    *,
    y_true: np.ndarray,
    probs: np.ndarray,
    subject_ids: np.ndarray,
    class_names: list[str],
    task_name: str,
    model_name: str,
    reports_dir: Path,
    seed: int = 42,
) -> dict[str, Any]:
    """Compute full metrics dict and write confusion matrix + ROC figures for one task/model."""
    y_pred = np.argmax(probs, axis=1)
    labels_idx = list(range(len(class_names)))
    cm = confusion_matrix(y_true, y_pred, labels=labels_idx)
    rep = classification_report(
        y_true,
        y_pred,
        labels=labels_idx,
        target_names=class_names,
        output_dict=True,
        zero_division=0,
    )

    acc = round(float(np.mean(y_true == y_pred)), 4)
    macro_f1 = round(float(f1_score(y_true, y_pred, average="macro", zero_division=0)), 4)
    weighted_f1 = round(float(f1_score(y_true, y_pred, average="weighted", zero_division=0)), 4)
    bal_acc = round(float(balanced_accuracy_score(y_true, y_pred)), 4)
    ece = compute_ece(y_true, probs)
    ci = subject_cluster_bootstrap_ci(y_true, y_pred, subject_ids, seed=seed)
    roc_summary, roc_data = compute_roc_summary(y_true, probs, class_names)

    cm_path = save_confusion_matrix_plot(
        cm,
        class_names,
        f"{task_name} — {model_name}",
        reports_dir / "figures" / f"{task_name}_{model_name}_cm.png",
    )
    roc_path = save_roc_plot(
        roc_data,
        f"ROC (OvR): {task_name} — {model_name}",
        reports_dir / "figures" / f"{task_name}_{model_name}_roc.png",
    )

    per_class = {
        cls_name: {
            "precision": round(float(rep[cls_name]["precision"]), 4),
            "recall": round(float(rep[cls_name]["recall"]), 4),
            "f1_score": round(float(rep[cls_name]["f1-score"]), 4),
            "support": int(rep[cls_name]["support"]),
        }
        for cls_name in class_names
    }

    return {
        "model_name": model_name,
        "task_name": task_name,
        "sample_count": len(y_true),
        "subject_count": len(set(subject_ids.tolist())),
        "accuracy": acc,
        "balanced_accuracy": bal_acc,
        "macro_f1": macro_f1,
        "weighted_f1": weighted_f1,
        "ece": ece,
        "uncertainty": ci,
        "roc": roc_summary,
        "confusion_matrix": cm.tolist(),
        "per_class": per_class,
        "artifacts": {
            "confusion_matrix_png": str(cm_path),
            "roc_curve_png": str(roc_path) if roc_path else None,
        },
    }


def write_comparison_outputs(
    results_payload: dict[str, Any],
    reports_dir: Path,
) -> tuple[Path, Path]:
    reports_dir.mkdir(parents=True, exist_ok=True)
    metrics_path = reports_dir / "movement_metrics.json"
    metrics_path.write_text(json.dumps(results_payload, indent=2), encoding="utf-8")

    rows: list[dict[str, Any]] = []
    for task_name, task_info in results_payload.get("tasks", {}).items():
        for model_name, res in task_info.get("models", {}).items():
            ci = res.get("uncertainty", {})
            roc = res.get("roc", {})
            rows.append(
                {
                    "task_name": task_name,
                    "model_name": model_name,
                    "sample_count": res["sample_count"],
                    "subject_count": res["subject_count"],
                    "accuracy": res["accuracy"],
                    "balanced_accuracy": res["balanced_accuracy"],
                    "macro_f1": res["macro_f1"],
                    "weighted_f1": res["weighted_f1"],
                    "ece": res["ece"],
                    "macro_ovr_auc": roc.get("macro_ovr_auc"),
                    "macro_f1_ci95_low": (ci.get("macro_f1_ci95") or [None, None])[0],
                    "macro_f1_ci95_high": (ci.get("macro_f1_ci95") or [None, None])[1],
                }
            )

    csv_path = reports_dir / "movement_comparison_table.csv"
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    return metrics_path, csv_path
