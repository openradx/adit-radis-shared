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
from django.core import mail
from django.test import Client
from django.urls import reverse

from adit_radis_shared.accounts.models import User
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
                "settings": {"server_url": SERVER_URL},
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


def mock_identity_provider():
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
    responses.get(USERINFO_URL, json=USERINFO)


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
