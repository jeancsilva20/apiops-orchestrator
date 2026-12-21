from datetime import datetime, timedelta, timezone
from typing import Any, ClassVar, FrozenSet, Optional

from pydantic import Field, PositiveInt, field_validator, model_validator

from apiops_orchestrator.domain.models.field_types import MaskedReprModel, NonBlankStr


class IssuedToken(MaskedReprModel):
    """Token issued by the Auth API (`POST /oauth2/token`), expiry stamped on receipt.

    `idToken` is checked at login and never serialized.
    """

    model_config = {"frozen": True}
    secret_fields: ClassVar[FrozenSet[str]] = frozenset({"accessToken", "refreshToken", "idToken"})

    accessToken: NonBlankStr
    tokenType: str
    expiresIn: PositiveInt
    expiresAt: datetime
    scope: Optional[str] = None
    refreshToken: Optional[str] = None
    brokerUrl: Optional[str] = None
    idToken: Optional[str] = Field(default=None, exclude=True)

    @model_validator(mode="before")
    @classmethod
    def _stamp_expiry(cls, data: Any) -> Any:
        if not isinstance(data, dict) or data.get("expiresAt") is not None:
            return data
        expires_in = data.get("expiresIn")
        if expires_in is None:
            return data
        try:
            seconds = int(expires_in)
        except (TypeError, ValueError):
            return data
        return {**data, "expiresAt": datetime.now(timezone.utc) + timedelta(seconds=seconds)}

    @field_validator("tokenType")
    @classmethod
    def _bearer_only(cls, value: str) -> str:
        if (value or "").strip().lower() != "bearer":
            raise ValueError("tokenType must be Bearer")
        return value

    @field_validator("expiresAt")
    @classmethod
    def _aware_utc(cls, value: datetime) -> datetime:
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)

    def is_expired(self, now: Optional[datetime] = None) -> bool:
        return self.expiresAt <= (now or datetime.now(timezone.utc))
