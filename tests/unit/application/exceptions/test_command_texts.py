"""The command failures state the fact and name no command: the hint is the CLI's (D17)."""

import pytest

from apiops_orchestrator.application.enums.manager_failure_kind_enum import ManagerFailureKind
from apiops_orchestrator.application.exceptions import manager_failure_messages as texts
from apiops_orchestrator.application.exceptions.completeness_exceptions import (
    CompletenessDenied,
    CompletenessNotFound,
    CompletenessUnauthorized,
)
from apiops_orchestrator.application.exceptions.listing_exceptions import ApiCollectionError
from apiops_orchestrator.application.exceptions.sync_exceptions import (
    InvalidRepositoryError,
    MissingApiIdError,
    RevisionNotFoundError,
    SessionRejectedError,
    UnsupportedSwaggerError,
)
from apiops_orchestrator.application.exceptions.validate_exceptions import (
    PublicationRejectedError,
    PublishOutsidePipelineError,
    RulerUnreachableError,
)

SAMPLES = [
    CompletenessNotFound(5501),
    CompletenessDenied(5501),
    CompletenessUnauthorized(),
    ApiCollectionError(texts.FORBIDDEN_MESSAGE, failure_kind=ManagerFailureKind.FORBIDDEN),
    MissingApiIdError(),
    InvalidRepositoryError(["all.yaml ausente"]),
    RevisionNotFoundError(425, 7, [1, 2, 3, 4]),
    UnsupportedSwaggerError(2, "Swagger 2.0"),
    SessionRejectedError(texts.UNAUTHORIZED_MESSAGE, ManagerFailureKind.UNAUTHORIZED),
    RulerUnreachableError(414, 403, texts.FORBIDDEN_MESSAGE),
    RulerUnreachableError(414, 401, texts.UNAUTHORIZED_MESSAGE),
    PublicationRejectedError(texts.UNAUTHORIZED_MESSAGE, failure_kind=ManagerFailureKind.UNAUTHORIZED),
    PublishOutsidePipelineError(),
]


@pytest.mark.parametrize("exc", SAMPLES, ids=lambda e: type(e).__name__)
def test_text_names_no_command(exc):
    assert "sen " not in exc.message and "`sen" not in exc.message


@pytest.mark.parametrize(
    "name", ["UNAUTHORIZED_MESSAGE", "FORBIDDEN_MESSAGE", "INTERNAL_ERROR_MESSAGE", "UNAVAILABLE_MESSAGE"]
)
def test_family_texts_name_no_command(name):
    assert "sen " not in getattr(texts, name)


def test_the_family_travels_with_the_exception():
    assert CompletenessUnauthorized().failure_kind is ManagerFailureKind.UNAUTHORIZED
    assert RulerUnreachableError(414, 403).failure_kind is ManagerFailureKind.FORBIDDEN
    assert RulerUnreachableError(414, 404).failure_kind is None
    assert SessionRejectedError("x", ManagerFailureKind.FORBIDDEN).failure_kind is ManagerFailureKind.FORBIDDEN
    assert CompletenessNotFound(1).failure_kind is None and MissingApiIdError().failure_kind is None
