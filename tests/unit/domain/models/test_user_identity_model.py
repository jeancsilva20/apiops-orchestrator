import pytest
from pydantic import ValidationError

from apiops_orchestrator.domain.models.user_identity_model import UserIdentity


def test_identity_keeps_name_email_and_groups():
    identity = UserIdentity(name="isaac", email="isaac@company.test", groups=["APIOps", "Dev"])
    assert (identity.name, identity.email, identity.groups) == ("isaac", "isaac@company.test", ["APIOps", "Dev"])


def test_groups_default_to_empty_and_none_reads_as_empty():
    assert UserIdentity(name="isaac", email="i@c.test").groups == []
    assert UserIdentity(name="isaac", email="i@c.test", groups=None).groups == []


def test_blank_groups_are_dropped_and_values_stripped():
    identity = UserIdentity(name="isaac", email="i@c.test", groups=[" APIOps ", "", None, "Dev"])
    assert identity.groups == ["APIOps", "Dev"]


@pytest.mark.parametrize("field", ["name", "email"])
@pytest.mark.parametrize("blank", ["", "   ", None])
def test_name_and_email_are_required(field, blank):
    with pytest.raises(ValidationError):
        UserIdentity(**{"name": "isaac", "email": "i@c.test", field: blank})


def test_name_and_email_are_stripped():
    identity = UserIdentity(name="  isaac ", email=" i@c.test ")
    assert (identity.name, identity.email) == ("isaac", "i@c.test")


def test_groups_must_be_a_list():
    with pytest.raises(ValidationError):
        UserIdentity(name="isaac", email="i@c.test", groups="APIOps")
