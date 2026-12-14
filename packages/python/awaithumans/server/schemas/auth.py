"""Auth API request/response schemas.

Split out from routes/auth.py so routes carry handlers only.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from awaithumans.server.schemas.project import ProjectAccess


class LoginRequest(BaseModel):
    email: str = Field(min_length=1, max_length=320, description="User's email address.")
    password: str = Field(min_length=1, max_length=200)


class MeResponse(BaseModel):
    authenticated: bool
    user_id: str | None = None
    email: str | None = None
    display_name: str | None = None
    # Platform admin: manages projects and users. Grants no case access.
    is_operator: bool = False
    is_platform_auditor: bool = False
    # Projects the user belongs to, with their permissions in each.
    projects: list[ProjectAccess] = Field(default_factory=list)
