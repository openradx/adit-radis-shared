"""Integration tests for the OIDC login with a mocked identity provider.

The provider endpoints (discovery, token, userinfo) are stubbed with the
responses library, so the whole authorization code flow runs against the
Django test client without a real identity provider. A real Keycloak is only
used for manual testing during development, see the README.
"""

import html
import re
from urllib.parse import parse_qs, urlparse

import pytest
import responses
from allauth.account.models import EmailAddress
from allauth.account.utils import user_pk_to_url_str
from allauth.socialaccount.models import SocialAccount
from django.core import mail
from django.db import DatabaseError
from django.test import Client
from django.urls import reverse
from pytest_mock import MockerFixture
from requests import ConnectionError

from adit_radis_shared.accounts.factories import UserFactory
from adit_radis_shared.accounts.invitations import sign_mailed_link
from adit_radis_shared.accounts.models import Invitation, User
from adit_radis_shared.common.models import ProjectSettings

SERVER_URL = "https://idp.example/realms/example-project"
AUTHORIZATION_URL = "https://idp.example/authorize"
TOKEN_URL = "https://idp.example/token"
USERINFO_URL = "https://idp.example/userinfo"

SOCIALACCOUNT_PROVIDERS = {
    "openid_connect": {
        "APPS": [
            {
                "provider_id": "oidc",
                "name": "Example IdP",
                "client_id": "example-client",
                "secret": "example-secret",
                "settings": {
                    "server_url": SERVER_URL,
                    "email_authentication": True,
                    "auth_params": {"prompt": "login"},
                },
            }
        ]
    }
}

USERINFO = {
    "sub": "6b3452f5-7868-4670-a751-e4bd847e5162",
    "preferred_username": "idp-user",
    "email": "idp-user@example.org",
    "email_verified": True,
    "given_name": "Idp",
    "family_name": "User",
}


def mock_identity_provider(**userinfo):
    responses.get(
        SERVER_URL + "/.well-known/openid-configuration",
        json={
            "issuer": SERVER_URL,
            "authorization_endpoint": AUTHORIZATION_URL,
            "token_endpoint": TOKEN_URL,
            "userinfo_endpoint": USERINFO_URL,
            "jwks_uri": "https://idp.example/jwks",
        },
    )
    # Without an id_token allauth relies solely on the userinfo endpoint,
    # which saves the mock from producing a signed JWT.
    responses.post(TOKEN_URL, json={"access_token": "mock-access-token"})
    responses.get(USERINFO_URL, json=USERINFO | userinfo)


def provider_form_action(login_page: str) -> str:
    """The address the identity provider's button on the login page posts to."""
    for attributes, body in re.findall(r"<form\b([^>]*)>(.*?)</form>", login_page, flags=re.S):
        if "Log in with Example IdP" in body:
            action = re.search(r'action="([^"]*)"', attributes)
            assert action and 'method="post"' in attributes
            assert "csrfmiddlewaretoken" in body
            return html.unescape(action.group(1))
    raise AssertionError("The login page has no form for the identity provider.")


def login_via_oidc(client: Client, login_url: str | None = None):
    """Run the full authorization code flow from the login page and return the final response."""
    login_page = client.get(login_url or reverse("account_login")).text
    response = client.post(provider_form_action(login_page))
    assert response.status_code == 302
    redirect = urlparse(response.headers["Location"])
    assert response.headers["Location"].startswith(AUTHORIZATION_URL)
    state = parse_qs(redirect.query)["state"][0]

    return client.get(
        reverse("openid_connect_callback", kwargs={"provider_id": "oidc"}),
        {"code": "mock-authorization-code", "state": state},
    )


@pytest.mark.django_db
def test_login_page_offers_oidc_login(client: Client, settings):
    settings.SOCIALACCOUNT_PROVIDERS = SOCIALACCOUNT_PROVIDERS
    response = client.get(reverse("account_login"))
    assert "Log in with Example IdP" in response.text
    # The button posts straight to the provider's login view. A link would be answered
    # with allauth's own page that asks to continue, as SOCIALACCOUNT_LOGIN_ON_GET is off.
    login_view = reverse("openid_connect_login", kwargs={"provider_id": "oidc"})
    assert provider_form_action(response.text) == login_view + "?process=login"


@responses.activate
@pytest.mark.django_db
def test_provider_button_passes_the_csrf_check(settings):
    settings.SOCIALACCOUNT_PROVIDERS = SOCIALACCOUNT_PROVIDERS
    mock_identity_provider()
    # Django's test client skips the CSRF check unless told otherwise; a browser does not.
    client = Client(enforce_csrf_checks=True)
    login_page = client.get(reverse("account_login")).text
    action = provider_form_action(login_page)
    token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', login_page)
    assert token

    assert client.post(action).status_code == 403
    response = client.post(action, {"csrfmiddlewaretoken": token.group(1)})

    assert response.status_code == 302
    assert response.headers["Location"].startswith(AUTHORIZATION_URL)


@pytest.mark.django_db
def test_login_page_without_identity_provider(client: Client, settings):
    settings.SOCIALACCOUNT_PROVIDERS = {}
    response = client.get(reverse("account_login"))
    assert "Log in with" not in response.text


@responses.activate
@pytest.mark.django_db
def test_first_oidc_login_creates_user_without_group(client: Client, settings):
    settings.SOCIALACCOUNT_PROVIDERS = SOCIALACCOUNT_PROVIDERS
    mock_identity_provider()

    response = login_via_oidc(client)

    # The first login lands on a dedicated page, see ACCOUNT_SIGNUP_REDIRECT_URL.
    assert response.status_code == 302
    assert response.headers["Location"] == reverse("first_login")
    assert "have been informed" in client.get(reverse("first_login")).text

    user = User.objects.get(username="idp-user")
    assert user.email == "idp-user@example.org"
    assert user.first_name == "Idp"
    assert user.last_name == "User"
    assert client.session["_auth_user_id"] == str(user.pk)

    # The identity provider only authenticates. Authorization happens through
    # the app groups, which only an admin can assign, so the admin is informed
    # and the user is told to wait.
    assert user.groups.count() == 0
    assert user.active_group is None
    assert user.get_group_permissions() == set()
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == list(settings.ADMINS)
    assert user.username in mail.outbox[0].body
    # Unlike an invited sign up the account is active at once, so there is only a group to ask for.
    assert user.is_active
    assert "Please add the user to a group" in mail.outbox[0].body
    assert "activate" not in mail.outbox[0].body
    assert "did not confirm" not in mail.outbox[0].body
    response = client.get(reverse("home"))
    assert "not assigned to any group yet" in response.text


@responses.activate
@pytest.mark.django_db
def test_first_oidc_login_ignores_the_page_the_user_was_heading_for(client: Client, settings):
    settings.SOCIALACCOUNT_PROVIDERS = SOCIALACCOUNT_PROVIDERS
    mock_identity_provider()
    login_url = reverse("account_login") + "?next=" + reverse("profile")

    # A new user has no group and could not use that page yet, so the first login
    # still ends on the page that tells them what happens next.
    response = login_via_oidc(client, login_url)
    assert response.status_code == 302
    assert response.headers["Location"] == reverse("first_login")

    client.logout()
    response = login_via_oidc(client, login_url)
    assert response.status_code == 302
    assert response.headers["Location"] == reverse("profile")


@responses.activate
@pytest.mark.django_db
def test_second_oidc_login_reuses_user(client: Client, settings):
    settings.SOCIALACCOUNT_PROVIDERS = SOCIALACCOUNT_PROVIDERS
    mock_identity_provider()

    login_via_oidc(client)
    client.logout()
    response = login_via_oidc(client)

    assert response.status_code == 302
    assert response.headers["Location"] == reverse("home")
    user = User.objects.get(username="idp-user")
    assert client.session["_auth_user_id"] == str(user.pk)
    assert User.objects.count() == 1
    # The admin was only informed on the first login.
    assert len(mail.outbox) == 1


@responses.activate
@pytest.mark.django_db
def test_staff_can_log_in_through_the_provider_in_maintenance_mode(client: Client, settings):
    settings.SOCIALACCOUNT_PROVIDERS = SOCIALACCOUNT_PROVIDERS
    mock_identity_provider()
    login_via_oidc(client)
    client.logout()
    User.objects.filter(username="idp-user").update(is_staff=True)
    project_settings = ProjectSettings.get()
    project_settings.maintenance = True
    project_settings.save()

    # The account has no password, so the provider is its only way back in.
    response = login_via_oidc(client)

    assert response.status_code == 302
    assert response.headers["Location"] == reverse("home")
    assert client.get(reverse("home")).status_code == 200


def assert_login_refused(client: Client, response):
    assert response.status_code == 302
    assert response.headers["Location"] == reverse("account_login")
    assert "_auth_user_id" not in client.session
    assert "could not be linked to this login" in client.get(reverse("account_login")).text
    assert not SocialAccount.objects.filter(uid=USERINFO["sub"]).exists()


@responses.activate
@pytest.mark.django_db
def test_provider_is_asked_for_a_fresh_login(client: Client, settings):
    settings.SOCIALACCOUNT_PROVIDERS = SOCIALACCOUNT_PROVIDERS
    mock_identity_provider()

    response = client.post(provider_form_action(client.get(reverse("account_login")).text))

    assert parse_qs(urlparse(response.headers["Location"]).query)["prompt"] == ["login"]


@responses.activate
@pytest.mark.django_db
@pytest.mark.parametrize("has_row", [True, False])
def test_existing_account_is_joined_by_its_email_address(client: Client, settings, has_row: bool):
    settings.SOCIALACCOUNT_PROVIDERS = SOCIALACCOUNT_PROVIDERS
    mock_identity_provider()
    # Without a row the address comes from an admin, who may have used capitals.
    user = UserFactory.create(email="Idp-User@example.org", password="my_secret_secret")
    if has_row:
        EmailAddress.objects.create(
            user=user, email="idp-user@example.org", verified=True, primary=True
        )

    response = login_via_oidc(client)

    assert response.headers["Location"] == reverse("home")
    assert client.session["_auth_user_id"] == str(user.pk)
    assert User.objects.count() == 1
    assert SocialAccount.objects.get(uid=USERINFO["sub"]).user == user
    address = EmailAddress.objects.get(user=user)
    assert address.verified and address.primary
    # The password stays, and no admin has to do anything.
    user.refresh_from_db()
    assert user.check_password("my_secret_secret")
    assert mail.outbox == []


@responses.activate
@pytest.mark.django_db
def test_joined_account_stays_joined_when_the_address_changes(client: Client, settings):
    settings.SOCIALACCOUNT_PROVIDERS = SOCIALACCOUNT_PROVIDERS
    mock_identity_provider()
    user = UserFactory.create(email=USERINFO["email"])
    login_via_oidc(client)
    client.logout()

    responses.reset()
    mock_identity_provider(email="married@example.org")
    login_via_oidc(client)

    assert client.session["_auth_user_id"] == str(user.pk)
    assert User.objects.count() == 1


@responses.activate
@pytest.mark.django_db
@pytest.mark.parametrize("email_verified", [False, "false", None])
def test_address_the_provider_did_not_verify_joins_no_account(
    client: Client, settings, email_verified
):
    settings.SOCIALACCOUNT_PROVIDERS = SOCIALACCOUNT_PROVIDERS
    mock_identity_provider(email_verified=email_verified)
    UserFactory.create(email=USERINFO["email"])

    assert_login_refused(client, login_via_oidc(client))
    assert User.objects.count() == 1


@responses.activate
@pytest.mark.django_db
@pytest.mark.parametrize("first_is_verified", [True, False])
def test_address_of_several_accounts_joins_none_of_them(
    client: Client, settings, first_is_verified: bool
):
    settings.SOCIALACCOUNT_PROVIDERS = SOCIALACCOUNT_PROVIDERS
    mock_identity_provider()
    first = UserFactory.create(email=USERINFO["email"])
    UserFactory.create(email=USERINFO["email"])
    if first_is_verified:
        EmailAddress.objects.create(
            user=first, email=USERINFO["email"], verified=True, primary=True
        )

    assert_login_refused(client, login_via_oidc(client))


@responses.activate
@pytest.mark.django_db
def test_address_a_user_entered_without_confirming_it_joins_no_account(client: Client, settings):
    settings.SOCIALACCOUNT_PROVIDERS = SOCIALACCOUNT_PROVIDERS
    mock_identity_provider()
    user = UserFactory.create(email=USERINFO["email"])
    EmailAddress.objects.create(user=user, email=USERINFO["email"], verified=False, primary=True)

    assert_login_refused(client, login_via_oidc(client))


@responses.activate
@pytest.mark.django_db
@pytest.mark.parametrize("mailed", [True, False])
def test_invited_account_is_only_joined_if_the_link_came_from_the_mail(
    client: Client, settings, mailed: bool
):
    settings.SOCIALACCOUNT_PROVIDERS = SOCIALACCOUNT_PROVIDERS
    mock_identity_provider()
    invitation = Invitation.objects.create(email=USERINFO["email"])
    query = {"mail": sign_mailed_link(invitation)} if mailed else None
    invitee = Client()
    invitee.get(reverse("invitation_accept", args=[invitation.token], query=query))
    invitee.post(
        reverse("account_signup"),
        {
            "username": "invited",
            "first_name": "In",
            "last_name": "Vited",
            "phone_number": "12345",
            "department": "Radiology",
            "password1": "a-rather-long-password",
            "password2": "a-rather-long-password",
        },
    )
    user = User.objects.get(username="invited")
    user.is_active = True
    user.save()

    response = login_via_oidc(client)

    if mailed:
        assert client.session["_auth_user_id"] == str(user.pk)
    else:
        assert_login_refused(client, response)


@responses.activate
@pytest.mark.django_db
def test_former_address_joins_no_account(client: Client, settings):
    settings.SOCIALACCOUNT_PROVIDERS = SOCIALACCOUNT_PROVIDERS
    mock_identity_provider()
    user = UserFactory.create(email="new@example.org")
    EmailAddress.objects.create(user=user, email=USERINFO["email"], verified=True, primary=True)

    assert_login_refused(client, login_via_oidc(client))


@responses.activate
@pytest.mark.django_db
def test_account_of_another_person_at_the_provider_is_not_joined(client: Client, settings):
    settings.SOCIALACCOUNT_PROVIDERS = SOCIALACCOUNT_PROVIDERS
    mock_identity_provider()
    user = UserFactory.create(email=USERINFO["email"])
    SocialAccount.objects.create(user=user, provider="oidc", uid="somebody-else")

    assert_login_refused(client, login_via_oidc(client))


@responses.activate
@pytest.mark.django_db
def test_accounts_are_not_joined_when_the_setting_is_off(client: Client, settings):
    app = SOCIALACCOUNT_PROVIDERS["openid_connect"]["APPS"][0]
    app = app | {"settings": {"server_url": SERVER_URL}}
    settings.SOCIALACCOUNT_PROVIDERS = {"openid_connect": {"APPS": [app]}}
    mock_identity_provider()
    UserFactory.create(email=USERINFO["email"])

    assert_login_refused(client, login_via_oidc(client))


@responses.activate
@pytest.mark.django_db
def test_provider_account_cannot_get_a_password(client: Client, settings):
    settings.SOCIALACCOUNT_PROVIDERS = SOCIALACCOUNT_PROVIDERS
    mock_identity_provider()
    login_via_oidc(client)
    mail.outbox.clear()

    assert "Change Password" not in client.get(reverse("profile")).text
    # allauth sends users without a password from the one page to the other.
    response = client.get(reverse("account_change_password"), follow=True)
    assert "has no password here" in response.text
    new_password = {"password1": "my_secret_secret", "password2": "my_secret_secret"}
    assert client.post(reverse("account_set_password"), new_password).status_code == 405

    client.logout()
    client.post(reverse("account_reset_password"), {"email": USERINFO["email"]})

    assert len(mail.outbox) == 1
    assert "has no password" in mail.outbox[0].body
    assert reverse("account_login") in mail.outbox[0].body
    assert "/password/reset/key/" not in mail.outbox[0].body
    assert not User.objects.get(username="idp-user").has_usable_password()


@responses.activate
@pytest.mark.django_db
@pytest.mark.parametrize("completed", [False, True])
def test_password_reset_does_not_keep_an_account_from_being_joined(
    client: Client, settings, completed: bool
):
    settings.SOCIALACCOUNT_PROVIDERS = SOCIALACCOUNT_PROVIDERS
    mock_identity_provider()
    user = UserFactory.create(email="Idp-User@example.org")
    # Anyone can ask for it, or make up a link.
    visitor = Client()
    visitor.get(reverse("account_reset_password_from_key", args=[user_pk_to_url_str(user), "1-x"]))
    visitor.post(reverse("account_reset_password"), {"email": USERINFO["email"]})
    if completed:
        link = re.search(r"http://testserver(\S+/password/reset/key/\S+)", str(mail.outbox[0].body))
        assert link
        form_url = visitor.get(link.group(1)).headers["Location"]
        new_password = {"password1": "my_secret_secret", "password2": "my_secret_secret"}
        visitor.post(form_url, new_password)
        user.refresh_from_db()
        assert user.check_password("my_secret_secret")

    login_via_oidc(client)

    assert client.session["_auth_user_id"] == str(user.pk)


@responses.activate
@pytest.mark.django_db
def test_password_reset_verifies_no_shared_address(client: Client, settings):
    settings.SOCIALACCOUNT_PROVIDERS = SOCIALACCOUNT_PROVIDERS
    mock_identity_provider()
    UserFactory.create(email=USERINFO["email"])
    UserFactory.create(email=USERINFO["email"])

    client.post(reverse("account_reset_password"), {"email": USERINFO["email"]})

    assert not EmailAddress.objects.filter(verified=True).exists()
    assert_login_refused(client, login_via_oidc(client))


@responses.activate
@pytest.mark.django_db
def test_nobody_can_connect_their_login_with_the_account_of_someone_else(client: Client, settings):
    settings.SOCIALACCOUNT_PROVIDERS = SOCIALACCOUNT_PROVIDERS
    mock_identity_provider()
    client.force_login(UserFactory.create(email="owner@example.org"))

    assert client.get(reverse("socialaccount_connections")).status_code == 404
    login_url = reverse("openid_connect_login", kwargs={"provider_id": "oidc"})
    response = client.post(login_url, query_params={"process": "connect"})
    state = parse_qs(urlparse(response.headers["Location"]).query)["state"][0]
    response = client.get(
        reverse("openid_connect_callback", kwargs={"provider_id": "oidc"}),
        {"code": "mock-authorization-code", "state": state},
    )

    assert response.status_code == 404
    assert not SocialAccount.objects.exists()


@responses.activate
@pytest.mark.django_db
def test_new_user_whose_address_is_sent_as_the_text_false(client: Client, settings):
    settings.SOCIALACCOUNT_PROVIDERS = SOCIALACCOUNT_PROVIDERS
    mock_identity_provider(email_verified="false")

    response = login_via_oidc(client)

    assert response.headers["Location"] == reverse("first_login")
    assert EmailAddress.objects.get(user__username="idp-user").verified is False
    assert len(mail.outbox) == 1
    assert "did not confirm the email address" in mail.outbox[0].body


@responses.activate
@pytest.mark.django_db
def test_admins_are_warned_about_an_address_entered_by_the_user(client: Client, settings):
    settings.SOCIALACCOUNT_PROVIDERS = SOCIALACCOUNT_PROVIDERS
    mock_identity_provider(email=None, email_verified=None)
    login_via_oidc(client)

    client.post(reverse("socialaccount_signup"), {"email": "x@example.org", "username": "idp-user"})

    assert User.objects.get(username="idp-user").email == "x@example.org"
    assert "did not confirm the email address" in mail.outbox[0].body


@responses.activate
@pytest.mark.django_db
def test_failed_first_login_leaves_no_user_behind(client: Client, settings, mocker: MockerFixture):
    settings.SOCIALACCOUNT_PROVIDERS = SOCIALACCOUNT_PROVIDERS
    mock_identity_provider()
    mocker.patch("allauth.socialaccount.models.setup_user_email", side_effect=DatabaseError)

    with pytest.raises(DatabaseError):
        login_via_oidc(client)

    # Otherwise the next login would not tell the admins about the new user any more.
    assert not User.objects.exists()


@responses.activate
@pytest.mark.django_db
def test_unreachable_provider_leads_back_to_the_login_page(client: Client, settings):
    settings.SOCIALACCOUNT_PROVIDERS = SOCIALACCOUNT_PROVIDERS
    responses.get(SERVER_URL + "/.well-known/openid-configuration", body=ConnectionError("down"))

    action = provider_form_action(client.get(reverse("account_login")).text)
    response = client.post(action, follow=True)

    assert response.redirect_chain == [(reverse("account_login"), 302)]
    assert "be reached at the moment" in response.text


@responses.activate
@pytest.mark.django_db
def test_provider_that_fails_during_the_login_leads_back_to_the_login_page(
    client: Client, settings
):
    settings.SOCIALACCOUNT_PROVIDERS = SOCIALACCOUNT_PROVIDERS
    mock_identity_provider()
    response = client.post(provider_form_action(client.get(reverse("account_login")).text))
    state = parse_qs(urlparse(response.headers["Location"]).query)["state"][0]
    responses.reset()
    responses.get(SERVER_URL + "/.well-known/openid-configuration", body=ConnectionError("down"))

    response = client.get(
        reverse("openid_connect_callback", kwargs={"provider_id": "oidc"}),
        {"code": "mock-authorization-code", "state": state},
        follow=True,
    )

    assert response.redirect_chain == [(reverse("account_login"), 302)]
    assert "be reached at the moment" in response.text


@pytest.mark.django_db
def test_django_admin_uses_the_login_page_with_the_provider(client: Client, settings):
    settings.SOCIALACCOUNT_PROVIDERS = SOCIALACCOUNT_PROVIDERS
    user_page = reverse("admin:accounts_user_changelist")

    response = client.get(user_page, follow=True)

    assert response.redirect_chain[-1][0].startswith(reverse("account_login"))
    action = html.unescape(provider_form_action(response.text))
    assert parse_qs(urlparse(action).query)["next"] == [user_page]

    client.force_login(UserFactory.create())
    assert client.get(user_page, follow=True).status_code == 403


@responses.activate
@pytest.mark.django_db
def test_taken_address_entered_by_the_user_points_to_an_administrator(client: Client, settings):
    settings.SOCIALACCOUNT_PROVIDERS = SOCIALACCOUNT_PROVIDERS
    mock_identity_provider(email=None, email_verified=None)
    UserFactory.create(email="taken@example.org")
    login_via_oidc(client)

    response = client.post(
        reverse("socialaccount_signup"), {"email": "taken@example.org", "username": "idp-user"}
    )

    assert "ask an administrator to link it to your Example IdP login" in response.text
    assert not SocialAccount.objects.exists()
