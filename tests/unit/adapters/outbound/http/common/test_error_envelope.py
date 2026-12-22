import pytest

from apiops_orchestrator.adapters.outbound.http.common.error_envelope import error_envelope


def test_reads_error_and_description():
    assert error_envelope({"error": "invalid_grant", "description": "Código expirado."}) == (
        "invalid_grant",
        "Código expirado.",
    )


@pytest.mark.parametrize(
    "body, expected",
    [
        ({"error": "invalid_client", "error_description": "Unknown client"}, ("invalid_client", "Unknown client")),
        ({"error": "forbidden", "message": "Sem acesso"}, ("forbidden", "Sem acesso")),
        ({"description": "só descrição"}, (None, "só descrição")),
        ({"error": ""}, (None, None)),
    ],
)
def test_accepts_the_other_description_keys_and_partial_envelopes(body, expected):
    assert error_envelope(body) == expected


def test_description_keys_are_read_in_order():
    body = {"description": "primeira", "error_description": "segunda", "message": "terceira"}
    assert error_envelope(body) == (None, "primeira")


@pytest.mark.parametrize("body", [None, "text", [], 42, {}])
def test_bodies_without_envelope_yield_nothing(body):
    assert error_envelope(body) == (None, None)
