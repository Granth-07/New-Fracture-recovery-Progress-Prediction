from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth_context, get_db
from app.core.config import Settings
from app.models.session import MovementModelPrediction
from app.schemas.models import (
    ComparisonModelEntry,
    ComparisonTaskSummary,
    ModelsComparisonResponse,
    OutcomeForecastingSummary,
    XrayBaselineSummary,
)
from app.services.movement_inference import (
    check_movement_model_availability,
    resolve_movement_reports_dir,
)

router = APIRouter(tags=["models"])


def _load_json_if_exists(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _read_xray_summary(reports_dir: Path) -> XrayBaselineSummary:
    xray_data = _load_json_if_exists(reports_dir / "xray_eval.json")
    if xray_data is None:
        return XrayBaselineSummary(
            status="unavailable",
            limitations=["Generated xray_eval.json report is not present."],
        )

    test_metrics = xray_data.get("test_metrics") or {}
    return XrayBaselineSummary(
        status="evaluated",
        model_id=xray_data.get("model_id"),
        task_name=xray_data.get("task_name"),
        localization_status="unavailable",
        preprocessing_version=xray_data.get("preprocessing_version"),
        subject_independent=xray_data.get("subject_independent"),
        test_accuracy=test_metrics.get("accuracy"),
        test_macro_f1=test_metrics.get("macro_f1"),
        test_ece=test_metrics.get("ece"),
        sample_counts=xray_data.get("split_counts"),
        limitations=[str(x) for x in (xray_data.get("limitations") or [])],
    )


@router.get(
    "/models/comparison",
    response_model=ModelsComparisonResponse,
    summary="Read generated benchmark metrics and observed backend serving latency across models",
)
def get_models_comparison(
    request: Request,
    _auth: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
) -> ModelsComparisonResponse:
    settings: Settings = request.app.state.settings
    reports_dir = resolve_movement_reports_dir(settings)

    serving_status, serving_reason = check_movement_model_availability(settings)
    xray_summary = _read_xray_summary(reports_dir)

    metrics_data = _load_json_if_exists(reports_dir / "movement_metrics.json")
    status_data = _load_json_if_exists(reports_dir / "movement_training_status.json")

    if metrics_data is None or metrics_data.get("status") != "completed":
        blocked_reason = (
            status_data.get("reason")
            if status_data
            else "Generated movement_metrics.json evaluation file is not present."
        )
        pipeline_state = (
            "blocked" if status_data and status_data.get("status") == "blocked" else "unavailable"
        )
        return ModelsComparisonResponse(
            movement_pipeline_status=pipeline_state,
            movement_serving_status="available" if serving_status == "available" else "unavailable",
            movement_serving_reason=serving_reason,
            blocked_reason=str(blocked_reason),
            xray_baseline=xray_summary,
            outcome_forecasting=OutcomeForecastingSummary(
                status="unavailable",
                reason=(
                    (status_data or {}).get("outcome_forecasting", {}).get("reason")
                    or "Longitudinal patient outcome follow-up labels are unavailable."
                ),
            ),
            separation_notice=(
                "Rule-based movement metrics, deep sequence predictions, clinician judgments, "
                "and longitudinal outcome forecasts are tracked separately. Missing metrics remain "
                "unavailable and are never substituted with zero or sample predictions."
            ),
        )

    # Query observed live ORT serving latencies grouped by (task_name, model_name)
    latency_rows = db.execute(
        select(
            MovementModelPrediction.task_name,
            MovementModelPrediction.model_name,
            func.avg(MovementModelPrediction.latency_ms),
            func.count(MovementModelPrediction.id),
        )
        .where(
            MovementModelPrediction.status == "completed",
            MovementModelPrediction.latency_ms.is_not(None),
        )
        .group_by(MovementModelPrediction.task_name, MovementModelPrediction.model_name)
    ).all()
    latency_lookup: dict[tuple[str, str], tuple[float, int]] = {
        (row[0], row[1]): (round(float(row[2]), 3), int(row[3])) for row in latency_rows
    }

    parsed_tasks: dict[str, ComparisonTaskSummary] = {}
    for task_name, task_info in (metrics_data.get("tasks") or {}).items():
        if task_info.get("status") != "evaluated":
            parsed_tasks[task_name] = ComparisonTaskSummary(
                task_name=task_name,
                status="unavailable",
                reason=task_info.get("reason"),
            )
            continue

        entries: list[ComparisonModelEntry] = []
        for model_name, model_eval in (task_info.get("models") or {}).items():
            ci_info = model_eval.get("uncertainty") or {}
            roc_info = model_eval.get("roc") or {}
            onnx_info = model_eval.get("onnx") or {}
            obs_lat, obs_cnt = latency_lookup.get((task_name, model_name), (None, 0))
            entries.append(
                ComparisonModelEntry(
                    model_name=model_name,
                    task_name=task_name,
                    sample_count=model_eval.get("sample_count"),
                    subject_count=model_eval.get("subject_count"),
                    accuracy=model_eval.get("accuracy"),
                    balanced_accuracy=model_eval.get("balanced_accuracy"),
                    macro_f1=model_eval.get("macro_f1"),
                    weighted_f1=model_eval.get("weighted_f1"),
                    ece=model_eval.get("ece"),
                    macro_f1_ci95=ci_info.get("macro_f1_ci95"),
                    macro_ovr_auc=roc_info.get("macro_ovr_auc"),
                    confusion_matrix=model_eval.get("confusion_matrix"),
                    per_class=model_eval.get("per_class"),
                    onnx_parity_max_abs_diff=onnx_info.get("max_abs_diff"),
                    onnx_parity_passed=onnx_info.get("parity_passed"),
                    observed_mean_latency_ms=obs_lat,
                    observed_prediction_count=obs_cnt,
                    limitations=[str(x) for x in (model_eval.get("limitations") or [])],
                )
            )

        parsed_tasks[task_name] = ComparisonTaskSummary(
            task_name=task_name,
            status="evaluated",
            classes=[str(c) for c in (task_info.get("classes") or [])],
            num_folds=task_info.get("num_folds"),
            models=entries,
        )

    forecast = metrics_data.get("outcome_forecasting") or {}
    return ModelsComparisonResponse(
        movement_pipeline_status="evaluated",
        movement_serving_status="available" if serving_status == "available" else "unavailable",
        movement_serving_reason=serving_reason,
        pipeline_version=metrics_data.get("pipeline_version"),
        preprocessing_version=metrics_data.get("preprocessing_version"),
        evaluation_protocol=metrics_data.get("evaluation_protocol"),
        seed=metrics_data.get("seed"),
        dataset_summary=metrics_data.get("dataset_summary"),
        tasks=parsed_tasks,
        xray_baseline=xray_summary,
        outcome_forecasting=OutcomeForecastingSummary(
            status="unavailable",
            reason=str(
                forecast.get("reason")
                or "Longitudinal clinical follow-up labels are unavailable."
            ),
        ),
        separation_notice=(
            "Rule-based movement metrics, deep sequence predictions, clinician judgments, "
            "and longitudinal outcome forecasts are tracked separately. Missing metrics remain "
            "unavailable and are never substituted with zero or sample predictions."
        ),
    )
