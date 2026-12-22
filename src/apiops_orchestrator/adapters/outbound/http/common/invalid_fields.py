"""Field names of a model validation failure, for logs."""

from typing import List

from pydantic import ValidationError


def invalid_fields(exc: ValidationError) -> str:
    """Comma-separated field names of a validation failure; never values."""
    names: List[str] = []
    for error in exc.errors():
        loc = error.get("loc") or ()
        names.append(str(loc[0]) if loc else "model")
    return ",".join(names)
