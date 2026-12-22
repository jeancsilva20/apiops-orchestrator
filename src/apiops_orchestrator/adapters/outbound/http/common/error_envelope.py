"""The `{error, description}` envelope the Auth API and the broker answer with."""

from typing import Any, Optional, Tuple


def error_envelope(body: Any) -> Tuple[Optional[str], Optional[str]]:
    """`error` and `description` of an error body, when it carries them.

    `description` is read from `description`, `error_description` (RFC 6749)
    or `message`, in that order.
    """
    if not isinstance(body, dict):
        return None, None
    error = body.get("error")
    description = body.get("description") or body.get("error_description") or body.get("message")
    return (str(error) if error else None, str(description) if description else None)
