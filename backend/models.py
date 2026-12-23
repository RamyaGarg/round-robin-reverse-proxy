"""Pydantic models for Browser Control API."""
from typing import Optional, Literal
from pydantic import BaseModel, HttpUrl, Field
from datetime import datetime


class BrowserStartRequest(BaseModel):
    url: HttpUrl
    browser: Literal["chrome", "firefox"] = "chrome"
    headless: bool = True


class BrowserStartResponse(BaseModel):
    session_id: str
    status: Literal["starting", "running"]
    pid: Optional[int] = None
    cdp_port: Optional[int] = None
    message: Optional[str] = None


class BrowserGetUrlResponse(BaseModel):
    session_id: str
    url: str
    status: str


class BrowserActionRequest(BaseModel):
    session_id: str


class BrowserActionResponse(BaseModel):
    session_id: str
    status: Literal["stopped", "cleaned", "error"]
    message: Optional[str] = None


class SessionInfo(BaseModel):
    session_id: str
    url: str
    browser: str
    headless: bool
    pid: Optional[int] = None
    cdp_port: Optional[int] = None
    status: Literal["starting", "running", "stopped", "crashed", "cleaned"]
    created_at: datetime
    user_data_dir: Optional[str] = None


class SessionsListResponse(BaseModel):
    sessions: list[SessionInfo]


class HealthResponse(BaseModel):
    status: str
    active_sessions: int
    timestamp: datetime