"""Documents of `sen login` and `sen whoami`: the contracts `apiops.sen-login/v1`
and `apiops.sen-whoami/v1`, built once for every entry. Neither carries a token."""

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from apiops_orchestrator.domain.models.login_session_model import LoginSession

SCHEMA_SEN_LOGIN_V1 = "apiops.sen-login/v1"
SCHEMA_SEN_WHOAMI_V1 = "apiops.sen-whoami/v1"


def iso_utc(moment: datetime) -> str:
    """ISO-8601 in UTC, to the second."""
    if moment.tzinfo is not None:
        moment = moment.astimezone(timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _who(session: LoginSession) -> Dict[str, Any]:
    return {
        "user": {"name": session.identity.name, "email": session.identity.email},
        "provider": {"name": session.provider.name, "type": session.provider.type},
        "broker": session.brokerUrl,
    }


def login_document(session: LoginSession) -> Dict[str, Any]:
    """`apiops.sen-login/v1`: who logged in, through which provider, until when."""
    return {
        "schema": SCHEMA_SEN_LOGIN_V1,
        "authenticated": True,
        **_who(session),
        "expiresAt": iso_utc(session.token.expiresAt),
    }


def whoami_document(session: Optional[LoginSession]) -> Dict[str, Any]:
    """`apiops.sen-whoami/v1`: the stored session, or only `authenticated: false`."""
    document: Dict[str, Any] = {
        "schema": SCHEMA_SEN_WHOAMI_V1,
        "authenticated": session is not None,
    }
    if session is None:
        return document
    who = _who(session)
    document["user"] = who["user"]
    document["groups"] = list(session.identity.groups)
    document["provider"] = who["provider"]
    document["broker"] = who["broker"]
    if session.scope:
        document["scope"] = session.scope
    document["expiresAt"] = iso_utc(session.token.expiresAt)
    return document
