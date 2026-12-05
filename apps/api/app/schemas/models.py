from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ComparisonModelEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_name: str
    task_name: str
    sample_count: int | None
    subject_count: int | None
    accuracy: float | None
    balanced_accuracy: float | None
    macro_f1: float | None
    weighted_f1: float | None
    ece: float | None
    macro_f1_ci95: list[float] | None
    macro_ovr_auc: float | None
    confusion_matrix: list[list[int]] | None
    per_class: dict[str, Any] | None
    onnx_parity_max_abs_diff: float | None
    onnx_parity_passed: bool | None
    observed_mean_latency_ms: float | None
    observed_prediction_count: int
    limitations: list[str] = Field(default_factory=list)


class ComparisonTaskSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_name: str
    status: Literal["evaluated", "unavailable"]
    reason: str | None = None
    classes: list[str] = Field(default_factory=list)
    num_folds: int | None = None
    models: list[ComparisonModelEntry] = Field(default_factory=list)


class XrayBaselineSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["evaluated", "unavailable"]
    model_id: str | None = None
    task_name: str | None = None
    localization_status: Literal["unavailable"] = "unavailable"
    preprocessing_version: str | None = None
    subject_independent: bool | None = None
    test_accuracy: float | None = None
    test_macro_f1: float | None = None
    test_ece: float | None = None
    sample_counts: dict[str, int] | None = None
    limitations: list[str] = Field(default_factory=list)


class OutcomeForecastingSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["unavailable"] = "unavailable"
    reason: str


class ModelsComparisonResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    movement_pipeline_status: Literal["evaluated", "blocked", "unavailable"]
    movement_serving_status: Literal["available", "unavailable"]
    movement_serving_reason: str | None = None
    blocked_reason: str | None = None
    pipeline_version: str | None = None
    preprocessing_version: str | None = None
    evaluation_protocol: str | None = None
    seed: int | None = None
    dataset_summary: dict[str, Any] | None = None
    tasks: dict[str, ComparisonTaskSummary] = Field(default_factory=dict)
    xray_baseline: XrayBaselineSummary
    outcome_forecasting: OutcomeForecastingSummary
    separation_notice: str
