from apiops_orchestrator.application.services.api_access_guard import ApiAccessGuard
from apiops_orchestrator.domain.models.api_visibility_model import (
    ApiVisibility,
    OwnershipContext,
)
from apiops_orchestrator.domain.models.auth_provider_model import AuthProvider
from apiops_orchestrator.domain.models.issued_token_model import IssuedToken
from apiops_orchestrator.domain.models.login_session_model import LoginSession
from apiops_orchestrator.domain.models.user_identity_model import UserIdentity

GRUPO_ALHEIO = ApiVisibility(context=OwnershipContext.GROUP, groupName="Lab-tech")
GRUPO_DA_SESSAO = ApiVisibility(context=OwnershipContext.GROUP, groupName="APIOps")
MINHA = ApiVisibility(context=OwnershipContext.ME, owner="isaac.machado")

BROKER = "https://auth.example.com/cli-2/broker/v1"


def _browser_session(groups=None, name="isaac.machado") -> LoginSession:
    """A browser session of `name` in `groups` (APIOps by default)."""
    return LoginSession(
        provider=AuthProvider(
            name="entra", type="browser", isDefault=True, brokerUrl=BROKER,
            issuer="https://login.example.test/v2.0", clientId="idp-app", scope="openid",
        ),
        token=IssuedToken(accessToken="x", tokenType="Bearer", expiresIn=3600),
        identity=UserIdentity(
            name=name, email=f"{name}@example.com", groups=["APIOps"] if groups is None else list(groups)
        ),
        brokerUrl=BROKER,
    )


def test_session_sees_only_what_the_rule_allows():
    guard = ApiAccessGuard(_browser_session())

    assert guard.sees_everything() is False
    assert guard.can_see(GRUPO_DA_SESSAO) is True
    assert guard.can_see(GRUPO_ALHEIO) is False
    assert guard.can_see(MINHA) is True


def test_identity_name_and_groups_come_from_the_session():
    guard = ApiAccessGuard(_browser_session(groups=["Lab-tech"], name="ana"))

    assert guard.can_see(GRUPO_ALHEIO) is True
    assert guard.can_see(GRUPO_DA_SESSAO) is False
    assert guard.can_see(MINHA) is False


def test_without_session_nothing_is_hidden():
    guard = ApiAccessGuard(None)

    assert guard.sees_everything() is True
    assert guard.can_see(GRUPO_ALHEIO) is True
