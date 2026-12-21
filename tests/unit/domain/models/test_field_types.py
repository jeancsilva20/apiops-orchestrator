from typing import ClassVar, FrozenSet, Optional

import pytest
from pydantic import BaseModel, ValidationError

from apiops_orchestrator.domain.models.field_types import MaskedReprModel, NonBlankStr


class Named(BaseModel):
    name: NonBlankStr


class Credentials(MaskedReprModel):
    secret_fields: ClassVar[FrozenSet[str]] = frozenset({"password", "token"})

    user: str
    password: str
    token: Optional[str] = None


def test_non_blank_text_is_stripped():
    assert Named(name="  isaac ").name == "isaac"


@pytest.mark.parametrize("blank", ["", "   ", None])
def test_blank_text_is_refused(blank):
    with pytest.raises(ValidationError):
        Named(name=blank)


def test_refusal_names_the_field_without_the_value():
    with pytest.raises(ValidationError) as caught:
        Named(name="   ")
    assert caught.value.errors()[0]["loc"] == ("name",)


def test_repr_masks_secret_fields_and_keeps_the_rest():
    text = repr(Credentials(user="isaac", password="s3cr3t", token="t0k3n"))
    assert "s3cr3t" not in text and "t0k3n" not in text
    assert "user='isaac'" in text
    assert "password='***'" in text


def test_repr_shows_absent_secrets_as_none():
    assert "token=None" in repr(Credentials(user="isaac", password="s3cr3t"))


def test_masking_does_not_change_the_values():
    credentials = Credentials(user="isaac", password="s3cr3t")
    assert credentials.password == "s3cr3t"
    assert credentials.model_dump()["password"] == "s3cr3t"
