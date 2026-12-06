from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class MemoryWrite(BaseModel):
    key: str = Field(min_length=1, max_length=64)
    value: dict[str, Any] = Field(min_length=1, max_length=4)
    source_type: Literal["claimant_confirmed"]
    consent_granted: bool
    expires_at: datetime


class MemoryCorrection(BaseModel):
    value: dict[str, Any] = Field(min_length=1, max_length=4)
    source_type: Literal["claimant_confirmed"]
    consent_granted: bool
    expires_at: datetime


class MemoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    scope_type: str
    scope_id: str
    key: str
    value: dict[str, Any]
    source_type: str
    source_id: str
    confidence: float
    consent_granted: bool
    sensitivity: str
    expires_at: datetime
    created_at: datetime
    updated_at: datetime
