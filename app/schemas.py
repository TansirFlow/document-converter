from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class APIModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class RegisterRequest(APIModel):
    email: str
    name: str = Field(min_length=1, max_length=80)
    password: str


class LoginRequest(APIModel):
    email: str
    password: str


class ProfileUpdateRequest(APIModel):
    name: str = Field(min_length=1, max_length=80)


class PasswordChangeRequest(APIModel):
    current_password: str
    new_password: str
    logout_other_sessions: bool = True


class AccountDeleteRequest(APIModel):
    password: str


class UserStatusRequest(APIModel):
    is_active: bool | None = None
    role: str | None = None


class AdminUserResetPasswordRequest(APIModel):
    new_password: str


class AdminUserCreateRequest(APIModel):
    email: str
    name: str = Field(min_length=1, max_length=80)
    password: str
    role: str = "user"
    is_active: bool = True


class ProviderUpdateRequest(APIModel):
    enabled: bool
    base_url: str = Field(min_length=4, max_length=500)
    api_key: str | None = Field(default=None, max_length=500)
    clear_api_key: bool = False
    disabled_models: list[str] = Field(default_factory=list)
    manual_daily_quota_pages: int | None = Field(default=None, ge=1, le=10_000_000)


class TestProviderRequest(APIModel):
    base_url: str | None = None
    api_key: str | None = None


class SystemSettingsRequest(APIModel):
    site_name: str = Field(min_length=1, max_length=80)
    site_tagline: str = Field(default="", max_length=160)
    allow_registration: bool
    max_upload_mb: int = Field(ge=10, le=500)
