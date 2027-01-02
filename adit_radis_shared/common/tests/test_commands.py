import pytest
from django.core.management import call_command

from adit_radis_shared.accounts.factories import UserFactory
from adit_radis_shared.accounts.models import User


@pytest.mark.django_db
@pytest.mark.parametrize(
    "existing, created",
    [
        ({"username": "Root", "email": "other@example.org"}, False),
        ({"email": "Root@Example.org"}, False),
        ({"username": "other", "email": ""}, True),
    ],
)
def test_create_superuser_skips_a_taken_username_or_email_address(
    monkeypatch: pytest.MonkeyPatch, existing, created
):
    monkeypatch.setenv("SUPERUSER_USERNAME", "root")
    monkeypatch.setenv("SUPERUSER_EMAIL", "root@example.org")
    monkeypatch.setenv("SUPERUSER_PASSWORD", "secret-for-test")
    monkeypatch.delenv("SUPERUSER_AUTH_TOKEN", raising=False)
    UserFactory.create(**existing)

    call_command("create_superuser")

    assert User.objects.filter(is_superuser=True).exists() is created
