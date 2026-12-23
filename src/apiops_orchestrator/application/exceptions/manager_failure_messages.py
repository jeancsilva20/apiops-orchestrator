"""Standard PT-BR texts of the Manager failure families.

Kept next to the exception hierarchies (not in a service) so that every
command's exceptions can reuse them without depending on the service layer.
The family → text mapping lives in `manager_failure_translator`.

The texts name no command: the entry point adds the hint from the family
the exception carries in `failure_kind` (D17).
"""

INTERNAL_ERROR_MESSAGE = (
    "Ocorreu um erro interno na consulta. Tente novamente em instantes; "
    "se persistir, acione o suporte."
)

UNAUTHORIZED_MESSAGE = "Sessão inválida ou expirada."

# The platform also answers 403 for an expired session (see RulerUnreachableError),
# so the entry point's hint for this family names the login first, the only
# cause the user fixes alone.
FORBIDDEN_MESSAGE = "Acesso negado."

UNAVAILABLE_MESSAGE = (
    "Manager indisponível no momento. Verifique sua rede e tente novamente "
    "em instantes."
)

# The platform may answer 404 for an API outside the session's reach, so the
# text covers both without telling them apart.
API_NOT_FOUND_TEMPLATE = "API {api_id} não encontrada ou sem permissão de acesso."
