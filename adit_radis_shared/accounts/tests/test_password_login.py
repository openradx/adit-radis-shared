"""Integration tests for the username/password login provided by django-allauth."""

import pytest
from allauth.account.models import EmailAddress
from django.contrib.auth.hashers import make_password
from django.core import mail
from django.test import Client
from django.urls import reverse
from pytest_mock import MockerFixture

from adit_radis_shared.accounts.factories import AdminUserFactory, GroupFactory, UserFactory
from adit_radis_shared.accounts.models import User
from adit_radis_shared.common.utils.testing_helpers import add_permission


@pytest.mark.django_db
def test_login_with_username_and_password(client: Client):
    user = UserFactory.create(password="my_secret_secret")

    response = client.post(
        reverse("account_login"), {"login": user.username, "password": "my_secret_secret"}
    )

    assert response.status_code == 302
    assert response.headers["Location"] == reverse("home")
    assert client.session["_auth_user_id"] == str(user.pk)


@pytest.mark.django_db
def test_login_with_wrong_password(client: Client):
    user = UserFactory.create(password="my_secret_secret")

    response = client.post(reverse("account_login"), {"login": user.username, "password": "wrong"})

    assert response.status_code == 200
    assert "_auth_user_id" not in client.session


@pytest.mark.django_db
def test_failed_logins_lock_out_no_other_client_behind_the_proxy(settings):
    settings.ALLAUTH_TRUSTED_PROXY_COUNT = 1
    user = UserFactory.create(password="my_secret_secret")
    credentials = {"login": user.username, "password": "my_secret_secret"}
    proxy = "172.18.0.5"
    attacker = Client(REMOTE_ADDR=proxy, headers={"X-Forwarded-For": "10.0.0.1"})
    other = Client(REMOTE_ADDR=proxy, headers={"X-Forwarded-For": "10.0.0.2"})
    for number in range(10):
        attacker.post(reverse("account_login"), {"login": f"nobody{number}", "password": "x"})

    assert attacker.post(reverse("account_login"), credentials).status_code == 200
    assert other.post(reverse("account_login"), credentials).status_code == 302


@pytest.mark.django_db
def test_deactivated_user_lands_on_the_inactive_page(client: Client):
    user = UserFactory.create(password="my_secret_secret", is_active=False)

    response = client.post(
        reverse("account_login"), {"login": user.username, "password": "my_secret_secret"}
    )

    assert response.headers["Location"] == reverse("account_inactive")
    assert "_auth_user_id" not in client.session


@pytest.mark.django_db
def test_password_change_does_not_undo_a_deactivation(client: Client, mocker: MockerFixture):
    user = UserFactory.create(password="my_secret_secret")
    client.force_login(user)

    def deactivate_meanwhile(password):
        User.objects.filter(pk=user.pk).update(is_active=False)
        return make_password(password)

    mocker.patch("django.contrib.auth.base_user.make_password", deactivate_meanwhile)
    client.post(
        reverse("account_change_password"),
        {
            "oldpassword": "my_secret_secret",
            "password1": "another_secret_secret",
            "password2": "another_secret_secret",
        },
    )

    user.refresh_from_db()
    assert user.check_password("another_secret_secret")
    assert not user.is_active


@pytest.mark.django_db
def test_user_has_only_the_permissions_of_the_active_group():
    active, other = GroupFactory.create(), GroupFactory.create()
    add_permission(active, "accounts", "view_user")
    add_permission(other, "accounts", "add_invitation")
    user = UserFactory.create()
    user.groups.add(active, other)
    user.change_active_group(active)
    user = User.objects.get(pk=user.pk)

    assert user.has_perm("accounts.view_user")
    assert not user.has_perm("accounts.add_invitation")
    assert user.get_group_permissions() == {"accounts.view_user"}


@pytest.mark.django_db
@pytest.mark.parametrize("has_account", [False, True])
def test_password_reset_without_an_active_account_offers_no_sign_up(client: Client, has_account):
    if has_account:
        UserFactory.create(email="waiting@example.org", is_active=False)

    client.post(reverse("account_reset_password"), {"email": "waiting@example.org"})

    body = mail.outbox[0].body
    assert "no active account" in body and "invite you" in body
    assert reverse("account_signup") not in body


@pytest.mark.django_db
def test_signup_is_closed_without_invitation(client: Client):
    response = client.get(reverse("account_signup"))

    assert response.status_code == 200
    assert "only possible with an invitation" in response.text


@pytest.mark.django_db
def test_user_with_a_password_can_change_and_reset_it(client: Client):
    user = UserFactory.create(email="user@example.org", password="my_secret_secret")
    client.force_login(user)

    assert "Change Password" in client.get(reverse("profile")).text
    response = client.get(reverse("account_set_password"))
    assert response.status_code == 302
    assert response.headers["Location"] == reverse("account_change_password")

    client.logout()
    client.post(reverse("account_reset_password"), {"email": user.email})

    assert len(mail.outbox) == 1
    assert "/password/reset/key/" in mail.outbox[0].body


@pytest.mark.django_db
def test_password_reset_ignores_a_former_address(client: Client):
    former_owner = UserFactory.create(email="new@example.org")
    EmailAddress.objects.create(
        user=former_owner, email="old@example.org", verified=True, primary=True
    )
    owner = UserFactory.create(email="Old@example.org")

    client.post(reverse("account_reset_password"), {"email": "old@example.org"})

    assert len(mail.outbox) == 1
    assert owner.username in mail.outbox[0].body
    assert former_owner.username not in mail.outbox[0].body


@pytest.mark.django_db
def test_password_reset_reaches_every_user_who_shares_the_address(client: Client):
    users = [UserFactory.create(email="shared@example.org") for _ in range(2)]
    UserFactory.create(email="shared@example.org", is_active=False)

    client.post(reverse("account_reset_password"), {"email": "shared@example.org"})

    assert len(mail.outbox) == 2
    bodies = "".join(str(message.body) for message in mail.outbox)
    assert all(user.username in bodies for user in users)


@pytest.mark.django_db
def test_password_reset_does_not_mix_up_look_alike_addresses(client: Client):
    UserFactory.create(email="mike@example.org")

    client.post(reverse("account_reset_password"), {"email": "m\u0131ke@example.org"})

    assert not any("/password/reset/key/" in message.body for message in mail.outbox)


@pytest.mark.django_db
def test_users_cannot_change_their_email_address(client: Client):
    user = UserFactory.create(email="user@example.org")
    client.force_login(user)

    data = {"action_add": "", "email": "colleague@example.org"}
    assert client.post(reverse("account_email"), data).status_code == 404
    assert client.get(reverse("account_confirm_email", args=["some:key"])).status_code == 404
    assert not EmailAddress.objects.exists()


@pytest.mark.django_db
def test_new_email_address_in_the_admin_replaces_the_former_one(client: Client):
    user = UserFactory.create(email="old@example.org")
    EmailAddress.objects.create(user=user, email="old@example.org", verified=True, primary=True)
    client.force_login(AdminUserFactory.create())
    url = reverse("admin:accounts_user_change", args=[user.pk])
    form = client.get(url).context["adminform"].form
    data = {name: form.get_initial_for_field(field, name) for name, field in form.fields.items()}
    data = {name: value for name, value in data.items() if value not in (None, False)}
    data |= {"date_joined_0": "2026-01-01", "date_joined_1": "10:00:00"}

    assert client.post(url, data | {"first_name": "Other"}).status_code == 302
    assert EmailAddress.objects.filter(user=user).exists()

    assert client.post(url, data | {"email": "new@example.org"}).status_code == 302
    user.refresh_from_db()
    assert user.email == "new@example.org"
    assert not EmailAddress.objects.filter(user=user).exists()
