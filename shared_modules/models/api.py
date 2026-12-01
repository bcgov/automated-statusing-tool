from pydantic import BaseModel, Field, model_validator, ConfigDict
from typing import Any
from enum import StrEnum
from uuid import UUID, uuid4
from datetime import datetime, UTC
from shared_modules.models.models import JobStatus,AOIOptions
from pathlib import Path

class JobStatusResponse(BaseModel):
    job_id: UUID
    status: JobStatus

class JobResponse(BaseModel):
    job_id: str | UUID
    status: JobStatus
    payload: str
    error: str | None = None

    model_config = ConfigDict(from_attributes=True)

class JobRequest(BaseModel):
    job_id: UUID = Field(default_factory=uuid4)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    registries: list[str] | None = None
    aoi: dict[str, Any]
    aoi_name: str | None = None
    aoi_id: str | None = None
    aoi_options: AOIOptions = Field(default_factory=AOIOptions)

    @model_validator(mode="after")
    def set_defaults(self) -> "JobRequest":
        # Optionally autogenerate aoi_id
        if not self.aoi_id:
            self.aoi_id = f"aoi-{self.job_id}"
        # Optional autogenerate aoi_name
        if not self.aoi_name:
            self.aoi_name = f"AOI-{str(self.job_id)[:8]}"
        return self

class DataStatus(StrEnum):
    ACTIVE="Active"
    RETIRED="Retired"

class Registry(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    name: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    path: Path

class RegistrySummary(BaseModel):
    id: str
    name: str
    
    model_config = {"from_attributes": True}