from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator


class PushSubscriptionKeys(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    p256dh: str = Field(min_length=1, max_length=255)
    auth: str = Field(min_length=1, max_length=255)


class PushSubscriptionIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    endpoint: str = Field(min_length=8, max_length=500)
    keys: PushSubscriptionKeys | None = None
    p256dh: str | None = Field(default=None, max_length=255)
    auth: str | None = Field(default=None, max_length=255)

    @model_validator(mode="after")
    def require_keys(self):
        if self.keys is None and (not self.p256dh or not self.auth):
            raise ValueError("Incluye keys.p256dh y keys.auth.")
        return self

    @property
    def resolved_p256dh(self) -> str:
        return self.keys.p256dh if self.keys else self.p256dh or ""

    @property
    def resolved_auth(self) -> str:
        return self.keys.auth if self.keys else self.auth or ""


class PushUnsubscribeIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    endpoint: str = Field(min_length=8, max_length=500)


class PushSubscriptionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    role: str
    endpoint: str
    created_at: datetime


class VapidPublicKeyOut(BaseModel):
    public_key: str
    enabled: bool
