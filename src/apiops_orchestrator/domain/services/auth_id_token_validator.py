"""Checks that an OpenID Connect `id_token` belongs to this login attempt; the signature is not verified."""

import base64
import binascii
import json
import math
from enum import Enum
from typing import Any, Dict, List, Optional


class IdTokenProblem(str, Enum):
    """A check the `id_token` failed."""

    FORMAT = "format"
    ISS = "iss"
    AUD = "aud"
    AZP = "azp"
    NONCE = "nonce"


def _reject_constant(name: str) -> Any:
    raise ValueError(f"non-standard JSON constant: {name}")


def _finite_float(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("JSON number out of range")
    return value


def decode_claims(id_token: str) -> Optional[Dict[str, Any]]:
    """The payload of a compact JWT as a dict, or None when it is not one.

    The payload must be standard JSON (RFC 8259): NaN, Infinity and numbers
    that overflow to infinity are refused.
    """
    parts = (id_token or "").split(".")
    if len(parts) != 3:
        return None
    payload = parts[1]
    try:
        raw = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
        claims = json.loads(raw, parse_constant=_reject_constant, parse_float=_finite_float)
    except (binascii.Error, ValueError, UnicodeDecodeError):
        return None
    return claims if isinstance(claims, dict) else None


def id_token_problems(id_token: str, *, issuer: str, client_id: str, nonce: str) -> List[IdTokenProblem]:
    """The checks the token failed (`iss`, `aud`, `azp`, `nonce`, or `format` alone); empty when it belongs to this login."""
    claims = decode_claims(id_token)
    if claims is None:
        return [IdTokenProblem.FORMAT]

    problems: List[IdTokenProblem] = []
    if claims.get("iss") != issuer:
        problems.append(IdTokenProblem.ISS)

    aud = claims.get("aud")
    audiences = aud if isinstance(aud, list) else [aud]
    if client_id not in audiences:
        problems.append(IdTokenProblem.AUD)
    elif len(audiences) > 1 or "azp" in claims:
        if claims.get("azp") != client_id:
            problems.append(IdTokenProblem.AZP)

    if claims.get("nonce") != nonce:
        problems.append(IdTokenProblem.NONCE)
    return problems
