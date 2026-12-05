"""Reproducible training & grouped subject evaluation for wrist movement models (Phase 8).

Compares simple kinematic baseline, ST-GCN (21-joint hand graph), BiLSTM, and Temporal
Transformer on identical subject splits, labels, and masked `(T, 21, 3)` input tensors.

If no movement dataset manifest is present, writes an honest blocked status report and exits
without fabricating checkpoints or metrics.
"""

from __future__ import annotations

import argparse
import copy
import json
import random
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import torch
import torch.nn.functional as F
from sklearn.metrics import f1_score
from torch import nn
from torch.utils.data import DataLoader, TensorDataset

from ml.src.datasets import (
    SequencePreprocessor,
    WindowRecord,
    create_subject_splits,
    load_manifest_and_windows,
    save_split_manifest,
    verify_forecasting_task_eligibility,
)
from ml.src.eval import evaluate_predictions, write_comparison_outputs
from ml.src.export_onnx import (
    export_feature_baseline_to_onnx,
    export_sequence_model_to_onnx,
)
from ml.src.features import extract_batch_summary_features
from ml.src.models import (
    DEEP_MODEL_NAMES,
    SklearnFeatureBaseline,
    build_deep_sequence_model,
)

DEFAULT_CONFIG_PATH = Path("ml/configs/movement_pipeline.json")


def set_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)
    torch.backends.cudnn.deterministic = True
    torch.backends.cudnn.benchmark = False


def _softmax_np(logits: np.ndarray) -> np.ndarray:
    shifted = logits - np.max(logits, axis=1, keepdims=True)
    exp = np.exp(shifted)
    return (exp / np.sum(exp, axis=1, keepdims=True)).astype(np.float32)


def _train_one_deep_fold(
    model_name: str,
    *,
    x_train: np.ndarray,
    m_train: np.ndarray,
    y_train: np.ndarray,
    x_val: np.ndarray,
    m_val: np.ndarray,
    y_val: np.ndarray,
    num_classes: int,
    hidden_dim: int,
    epochs: int,
    batch_size: int,
    lr: float,
    weight_decay: float,
    patience: int,
    seed: int,
    device_name: str = "cpu",
) -> tuple[nn.Module, np.ndarray]:
    set_seed(seed)
    device = torch.device(
        "cuda" if device_name == "cuda" and torch.cuda.is_available() else "cpu"
    )
    model = build_deep_sequence_model(
        model_name,
        num_classes=num_classes,
        hidden_dim=hidden_dim,
    ).to(device)

    train_ds = TensorDataset(
        torch.tensor(x_train, dtype=torch.float32),
        torch.tensor(m_train.astype(np.float32), dtype=torch.float32),
        torch.tensor(y_train, dtype=torch.long),
    )
    train_loader = DataLoader(train_ds, batch_size=batch_size, shuffle=True)

    counts = np.bincount(y_train, minlength=num_classes).astype(np.float32)
    weights = np.where(counts > 0, counts.sum() / np.maximum(counts, 1.0), 1.0)
    class_weights = torch.tensor(weights / weights.mean(), dtype=torch.float32, device=device)
    criterion = nn.CrossEntropyLoss(weight=class_weights)
    optimizer = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=weight_decay)

    x_val_t = torch.tensor(x_val, dtype=torch.float32, device=device)
    m_val_t = torch.tensor(m_val.astype(np.float32), dtype=torch.float32, device=device)

    best_score = -1.0
    best_loss = float("inf")
    best_state = copy.deepcopy(model.state_dict())
    stale_epochs = 0

    for _epoch in range(epochs):
        model.train()
        for xb, mb, yb in train_loader:
            xb = xb.to(device)
            mb = mb.to(device)
            yb = yb.to(device)
            optimizer.zero_grad()
            logits = model(xb, mb)
            loss = criterion(logits, yb)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 2.0)
            optimizer.step()

        model.eval()
        with torch.no_grad():
            val_logits = model(x_val_t, m_val_t)
            val_loss = float(F.cross_entropy(val_logits, torch.tensor(y_val, device=device)).item())
            val_preds = torch.argmax(val_logits, dim=1).cpu().numpy()
            val_f1 = float(f1_score(y_val, val_preds, average="macro", zero_division=0))

        improved = (val_f1 > best_score) or (val_f1 == best_score and val_loss < best_loss)
        if improved:
            best_score = val_f1
            best_loss = val_loss
            best_state = copy.deepcopy(model.state_dict())
            stale_epochs = 0
        else:
            stale_epochs += 1
            if stale_epochs >= patience:
                break

    model.load_state_dict(best_state)
    model.eval()
    return model.cpu(), val_preds


def _predict_deep_probs(
    model: nn.Module, x_data: np.ndarray, m_data: np.ndarray
) -> np.ndarray:
    model.eval()
    with torch.no_grad():
        logits = model(
            torch.tensor(x_data, dtype=torch.float32),
            torch.tensor(m_data.astype(np.float32), dtype=torch.float32),
        )
        return _softmax_np(logits.numpy())


def run_movement_pipeline(
    config: dict[str, Any],
    *,
    manifest_override: Path | None = None,
    artifacts_override: Path | None = None,
    reports_override: Path | None = None,
    splits_override: Path | None = None,
) -> dict[str, Any]:
    manifest_path = manifest_override or Path(config["manifest_path"])
    artifacts_dir = artifacts_override or Path(config["artifacts_dir"])
    reports_dir = reports_override or Path(config["reports_dir"])
    splits_dir = splits_override or Path(config["splits_dir"])

    reports_dir.mkdir(parents=True, exist_ok=True)
    forecast_check = verify_forecasting_task_eligibility(None)

    if not manifest_path.exists():
        blocked_payload = {
            "status": "blocked",
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "manifest_path": str(manifest_path),
            "reason": (
                f"Movement dataset manifest not found at '{manifest_path}'. "
                "Static X-ray images (OrthoFrac-XR) cannot train movement sequence models. "
                "Training was skipped honestly with zero fabricated checkpoints or metrics."
            ),
            "checkpoints_created": [],
            "outcome_forecasting": config.get("outcome_forecasting", forecast_check),
        }
        status_path = reports_dir / "movement_training_status.json"
        status_path.write_text(json.dumps(blocked_payload, indent=2), encoding="utf-8")
        return blocked_payload

    windows, dataset_summary = load_manifest_and_windows(
        manifest_path,
        window_size=int(config["window_size"]),
        window_stride=int(config["window_stride"]),
        min_valid_frame_ratio=float(config["min_valid_frame_ratio"]),
    )

    all_landmarks = np.stack([w.landmarks for w in windows], axis=0).astype(np.float32)
    all_masks = np.stack([w.valid_mask for w in windows], axis=0).astype(bool)
    all_subjects = np.array([w.subject_id for w in windows])

    seed = int(config["seed"])
    train_cfg = config["training"]
    atol = float(train_cfg.get("onnx_atol", 1e-3))

    results: dict[str, Any] = {
        "status": "completed",
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "pipeline_version": config["pipeline_version"],
        "preprocessing_version": config["preprocessing_version"],
        "seed": seed,
        "evaluation_protocol": config["evaluation_protocol"],
        "dataset_summary": dataset_summary,
        "outcome_forecasting": config.get("outcome_forecasting", forecast_check),
        "tasks": {},
    }

    for task_name, task_cfg in config["tasks"].items():
        label_attr = task_cfg["label_column"]
        raw_labels = [getattr(w, label_attr) for w in windows]
        present_classes = [c for c in task_cfg["classes"] if c in set(raw_labels)]
        if len(present_classes) < 2:
            results["tasks"][task_name] = {
                "status": "unavailable",
                "reason": f"Need >= 2 classes present in '{label_attr}'; found {present_classes}.",
                "models": {},
            }
            continue

        class_to_idx = {c: i for i, c in enumerate(present_classes)}
        keep_idx = np.array([i for i, lbl in enumerate(raw_labels) if lbl in class_to_idx])
        task_windows: list[WindowRecord] = [windows[i] for i in keep_idx]
        task_labels = [raw_labels[i] for i in keep_idx]
        y_all = np.array([class_to_idx[lbl] for lbl in task_labels], dtype=np.int64)
        x_all = all_landmarks[keep_idx]
        m_all = all_masks[keep_idx]
        s_all = all_subjects[keep_idx]

        folds = create_subject_splits(
            task_windows,
            task_labels,
            protocol=str(config["evaluation_protocol"]),
            n_splits=int(config.get("n_splits", 5)),
            seed=seed,
        )
        save_split_manifest(
            folds,
            splits_dir / f"movement_{task_name}_splits.json",
            {
                "task_name": task_name,
                "protocol": config["evaluation_protocol"],
                "seed": seed,
                "classes": present_classes,
            },
        )

        # Out-of-fold predictions collected strictly across held-out subject folds
        oof_probs: dict[str, list[np.ndarray]] = {"feature_baseline": []}
        for mname in DEEP_MODEL_NAMES:
            oof_probs[mname] = []
        oof_true: list[np.ndarray] = []
        oof_subjs: list[np.ndarray] = []

        # Track fold 0 model for ONNX export verification
        export_models: dict[str, tuple[Any, np.ndarray, Any]] = {}
        fold0_preprocessor: dict[str, Any] = {}

        for fold in folds:
            prep = SequencePreprocessor().fit(x_all[fold.train_idx], m_all[fold.train_idx])
            x_tr = prep.transform(x_all[fold.train_idx], m_all[fold.train_idx])
            x_va = prep.transform(x_all[fold.val_idx], m_all[fold.val_idx])
            x_te = prep.transform(x_all[fold.test_idx], m_all[fold.test_idx])

            m_tr = m_all[fold.train_idx]
            m_va = m_all[fold.val_idx]
            m_te = m_all[fold.test_idx]

            y_tr = y_all[fold.train_idx]
            y_va = y_all[fold.val_idx]
            y_te = y_all[fold.test_idx]

            oof_true.append(y_te)
            oof_subjs.append(s_all[fold.test_idx])

            # 1. Simple feature baseline on identical standardized masked sequence input
            baseline = SklearnFeatureBaseline(seed=seed).fit(x_tr, m_tr, y_tr)
            base_probs = np.zeros((len(y_te), len(present_classes)), dtype=np.float32)
            raw_p = baseline.predict_proba(x_te, m_te)
            classes_arr = baseline.classes_ if baseline.classes_ is not None else []
            for col_i, cls_idx in enumerate(classes_arr):
                base_probs[:, int(cls_idx)] = raw_p[:, col_i]
            oof_probs["feature_baseline"].append(base_probs)
            if fold.fold_index == 0:
                fold0_preprocessor = prep.to_dict()
                export_models["feature_baseline"] = (
                    baseline.to_torch_module(len(present_classes)),
                    extract_batch_summary_features(x_te, m_te),
                    fold0_preprocessor,
                )

            # 2-4. Deep sequence models (ST-GCN, BiLSTM, Temporal Transformer)
            for model_name in DEEP_MODEL_NAMES:
                trained_mod, _ = _train_one_deep_fold(
                    model_name,
                    x_train=x_tr,
                    m_train=m_tr,
                    y_train=y_tr,
                    x_val=x_va,
                    m_val=m_va,
                    y_val=y_va,
                    num_classes=len(present_classes),
                    hidden_dim=int(train_cfg["hidden_dim"]),
                    epochs=int(train_cfg["epochs"]),
                    batch_size=int(train_cfg["batch_size"]),
                    lr=float(train_cfg["learning_rate"]),
                    weight_decay=float(train_cfg["weight_decay"]),
                    patience=int(train_cfg["patience"]),
                    seed=seed,
                )
                oof_probs[model_name].append(_predict_deep_probs(trained_mod, x_te, m_te))
                if fold.fold_index == 0:
                    export_models[model_name] = (
                        trained_mod,
                        x_te,
                        m_te,
                    )

        y_cat = np.concatenate(oof_true, axis=0)
        s_cat = np.concatenate(oof_subjs, axis=0)
        task_models_eval: dict[str, Any] = {}
        task_art_dir = artifacts_dir / task_name
        task_art_dir.mkdir(parents=True, exist_ok=True)

        for model_name, prob_chunks in oof_probs.items():
            probs_cat = np.concatenate(prob_chunks, axis=0)
            eval_dict = evaluate_predictions(
                y_true=y_cat,
                probs=probs_cat,
                subject_ids=s_cat,
                class_names=present_classes,
                task_name=task_name,
                model_name=model_name,
                reports_dir=reports_dir,
                seed=seed,
            )

            # Save PyTorch checkpoint + verified ONNX export
            ckpt_path = task_art_dir / f"{model_name}.pt"
            onnx_path = task_art_dir / f"{model_name}.onnx"
            if model_name == "feature_baseline":
                mod, feat_sample, prep_meta = export_models[model_name]
                torch.save(
                    {
                        "state_dict": mod.state_dict(),
                        "classes": present_classes,
                        "preprocessor": prep_meta,
                        "task_name": task_name,
                        "preprocessing_version": config["preprocessing_version"],
                    },
                    ckpt_path,
                )
                onnx_info = export_feature_baseline_to_onnx(
                    mod, sample_features=feat_sample, onnx_path=onnx_path, atol=atol
                )
            else:
                mod, lm_sample, mask_sample = export_models[model_name]
                torch.save(
                    {
                        "state_dict": mod.state_dict(),
                        "classes": present_classes,
                        "task_name": task_name,
                        "preprocessing_version": config["preprocessing_version"],
                    },
                    ckpt_path,
                )
                onnx_info = export_sequence_model_to_onnx(
                    mod,
                    sample_landmarks=lm_sample,
                    sample_valid_mask=mask_sample.astype(np.float32),
                    onnx_path=onnx_path,
                    atol=atol,
                )

            eval_dict["checkpoint_path"] = str(ckpt_path)
            eval_dict["onnx"] = onnx_info
            eval_dict["limitations"] = _model_limitations(model_name, dataset_summary)
            task_models_eval[model_name] = eval_dict

        results["tasks"][task_name] = {
            "status": "evaluated",
            "classes": present_classes,
            "num_folds": len(folds),
            "preprocessor": fold0_preprocessor,
            "models": task_models_eval,
        }

    metrics_path, csv_path = write_comparison_outputs(results, reports_dir)
    results["metrics_path"] = str(metrics_path)
    results["comparison_csv_path"] = str(csv_path)

    registry_path = write_model_registry(results, artifacts_dir=artifacts_dir, config=config)
    results["registry_path"] = str(registry_path)
    return results


def _model_limitations(model_name: str, dataset_summary: dict[str, Any]) -> list[str]:
    notes = [
        "Trained only on extracted 21-joint hand landmark sequences; does not measure bone healing.",
    ]
    if model_name == "bilstm":
        notes.append(
            "Bidirectional LSTM reads full completed sequences (not causal frame-by-frame)."
        )
    if dataset_summary.get("contains_simulated_volunteer_data"):
        notes.append(
            "Training dataset includes healthy volunteers simulating limitations; not equivalent to clinical patient recovery."
        )
    return notes


def write_model_registry(
    results: dict[str, Any],
    *,
    artifacts_dir: Path,
    config: dict[str, Any],
) -> Path:
    """Write validated ONNX serving registry linking artifacts, preprocessing, and label schemas."""
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    registry_entries: list[dict[str, Any]] = []
    for task_name, task_info in results.get("tasks", {}).items():
        if task_info.get("status") != "evaluated":
            continue
        classes = task_info["classes"]
        preprocessor = task_info.get("preprocessor", {})
        for model_name, model_eval in task_info.get("models", {}).items():
            onnx_info = model_eval.get("onnx", {})
            rel_onnx = f"{task_name}/{model_name}.onnx"
            registry_entries.append(
                {
                    "task_name": task_name,
                    "model_name": model_name,
                    "model_version": config["pipeline_version"],
                    "preprocessing_version": config["preprocessing_version"],
                    "window_size": int(config["window_size"]),
                    "num_joints": int(config.get("num_joints", 21)),
                    "joint_channels": int(config.get("joint_channels", 3)),
                    "input_kind": (
                        "summary_features_30"
                        if model_name == "feature_baseline"
                        else "landmark_sequence"
                    ),
                    "classes": classes,
                    "preprocessor": preprocessor,
                    "onnx_filename": rel_onnx,
                    "onnx_sha256": onnx_info.get("onnx_sha256"),
                    "limitations": model_eval.get("limitations", []),
                }
            )

    registry = {
        "schema_version": "movement_registry_v1",
        "pipeline_version": config["pipeline_version"],
        "preprocessing_version": config["preprocessing_version"],
        "created_at_utc": results["timestamp_utc"],
        "models": registry_entries,
    }
    reg_path = artifacts_dir / "registry.json"
    reg_path.write_text(json.dumps(registry, indent=2), encoding="utf-8")
    return reg_path


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run reproducible movement model training, evaluation, and ONNX export."
    )
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--manifest", type=Path, default=None)
    parser.add_argument("--artifacts-dir", type=Path, default=None)
    parser.add_argument("--reports-dir", type=Path, default=None)
    parser.add_argument("--splits-dir", type=Path, default=None)
    args = parser.parse_args()

    config = json.loads(args.config.read_text(encoding="utf-8"))
    summary = run_movement_pipeline(
        config,
        manifest_override=args.manifest,
        artifacts_override=args.artifacts_dir,
        reports_override=args.reports_dir,
        splits_override=args.splits_dir,
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
