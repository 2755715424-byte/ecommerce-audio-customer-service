from typing import Any, Literal

from pydantic import BaseModel, Field


class CurrentUser(BaseModel):
    user_id: str
    role: Literal["user", "staff", "admin"]
    access_token: str


class AgentRunRequest(BaseModel):
    conversation_id: str
    turn_id: str | None = None
    audio_state: dict[str, Any] | None = None
    message: list[dict[str, Any]]
    history: list[dict[str, Any]]
