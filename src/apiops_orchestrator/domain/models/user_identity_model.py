from typing import Any, List

from pydantic import BaseModel, Field, field_validator

from apiops_orchestrator.domain.models.field_types import NonBlankStr


class UserIdentity(BaseModel):
    """Who the broker says the session belongs to (`GET /me`)."""

    model_config = {"frozen": True}

    name: NonBlankStr
    email: NonBlankStr
    groups: List[str] = Field(default_factory=list)

    @field_validator("groups", mode="before")
    @classmethod
    def _drop_blank_groups(cls, value: Any) -> Any:
        if value is None:
            return []
        if not isinstance(value, (list, tuple)):
            return value
        return [str(item).strip() for item in value if str(item or "").strip()]
