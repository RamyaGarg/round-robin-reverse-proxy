"""Pydantic models for the round-robin reverse proxy."""
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator


class BackendIn(BaseModel):
    host: str = Field(..., min_length=1, max_length=253, description="IP or hostname")
    port: int = Field(..., ge=1, le=65535)
    path: str = Field("", description="Optional per-backend path prefix override")
    enabled: bool = True

    @field_validator("path")
    @classmethod
    def _validate_path(cls, v: str) -> str:
        if v and not v.startswith("/"):
            raise ValueError("backend path override must start with '/'")
        return v.rstrip("/")


class BackendOut(BackendIn):
    index: int
    url: str
    hits: int = 0
    errors: int = 0
    last_status: Optional[int] = None
    last_latency_ms: Optional[float] = None
    last_error_at: Optional[float] = None


class PoolCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=64)
    path_prefix: str = Field(..., description='URL prefix this pool serves, e.g. "/proxy/api"')
    backend_prefix: str = Field("", description="Path rewrite applied to outgoing requests")
    failover: bool = Field(True, description="On network error, try up to 2 more backends in the ring")
    backends: List[BackendIn] = Field(default_factory=list)

    @field_validator("path_prefix")
    @classmethod
    def _validate_path_prefix(cls, v: str) -> str:
        if not v.startswith("/"):
            raise ValueError("path_prefix must start with '/'")
        if len(v) > 1:
            v = v.rstrip("/")
        return v

    @field_validator("backend_prefix")
    @classmethod
    def _validate_backend_prefix(cls, v: str) -> str:
        if v and not v.startswith("/"):
            raise ValueError("backend_prefix must start with '/'")
        return v.rstrip("/")


class PoolOut(BaseModel):
    id: str
    name: str
    path_prefix: str
    backend_prefix: str
    failover: bool
    cursor: int
    created_at: float
    total: int
    backends: List[BackendOut]


class BackendPatch(BaseModel):
    host: Optional[str] = Field(None, min_length=1, max_length=253)
    port: Optional[int] = Field(None, ge=1, le=65535)
    path: Optional[str] = None
    enabled: Optional[bool] = None

    @field_validator("path")
    @classmethod
    def _validate_path(cls, v: Optional[str]) -> Optional[str]:
        if v and not v.startswith("/"):
            raise ValueError("backend path override must start with '/'")
        return v.rstrip("/") if v else v


class RotateResponse(BaseModel):
    pool_id: str
    cursor_after: int


class RequestLogEntry(BaseModel):
    id: int
    ts: float
    pool_id: Optional[str]
    pool_name: Optional[str]
    backend: Optional[str]
    method: str
    path: str
    status: int
    latency_ms: float
    ok: bool
    failed_backends: List[str] = Field(default_factory=list)


class StatsResponse(BaseModel):
    total_requests: int
    backends_total: int
    by_pool: dict
    by_backend: dict


class HealthResponse(BaseModel):
    status: str
    pools: int
    backends: int
    total_requests: int
