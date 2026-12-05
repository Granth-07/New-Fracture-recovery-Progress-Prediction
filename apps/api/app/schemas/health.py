from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class DatabaseHealth(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["connected", "unavailable"]
    dialect: str


class CapabilityStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    xray_analysis: Literal["available", "unavailable"]
    movement_analysis: Literal["available", "unavailable"]
    outcome_forecasting: Literal["available", "unavailable"]


class HealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["ok", "degraded"]
    service: str
    version: str
    environment: Literal["development", "production"]
    timestamp_utc: datetime
    database: DatabaseHealth
    capabilities: CapabilityStatus
    notice: str


class DependencyChecks(BaseModel):
    model_config = ConfigDict(extra="forbid")

    database: Literal["connected", "unavailable"]
    storage: Literal["writable", "unavailable"]
    broker: Literal["connected", "unavailable", "not_configured"]


class ReadyResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["ready", "not_ready"]
    service: str
    version: str
    environment: Literal["development", "production"]
    job_backend: Literal["local", "celery"]
    timestamp_utc: datetime
    checks: DependencyChecks
    capabilities: CapabilityStatus
    notice: str
