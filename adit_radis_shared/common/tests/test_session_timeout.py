from datetime import timedelta
from importlib import import_module
from typing import cast

import pytest
from django.conf import settings
from django.contrib.sessions.models import Session
from django.http import HttpResponse
from django.test import Client, RequestFactory
from django.urls import reverse
from django.utils import timezone

from adit_radis_shared.accounts.factories import UserFactory
from adit_radis_shared.common.middlewares import SessionTimeoutMiddleware
from adit_radis_shared.common.types import HtmxHttpRequest

PAGE = "/token-authentication/?page=2"


def set_time_left(client: Client, **delta: int) -> None:
    Session.objects.filter(session_key=client.session.session_key).update(
        expire_date=timezone.now() + timedelta(**delta)
    )


def get_time_left(client: Client) -> float:
    session = Session.objects.get(session_key=client.session.session_key)
    return (session.expire_date - timezone.now()).total_seconds()


@pytest.mark.django_db
def test_request_restarts_the_timeout(client: Client):
    client.force_login(UserFactory.create())
    set_time_left(client, minutes=1)

    client.get(PAGE)

    assert get_time_left(client) == pytest.approx(settings.SESSION_COOKIE_AGE, abs=10)


@pytest.mark.django_db
def test_inactive_user_is_logged_out(client: Client):
    client.force_login(UserFactory.create())
    set_time_left(client, seconds=-1)

    response = client.get(PAGE)

    assert response.status_code == 302
    assert response.headers["Location"].startswith(reverse("account_login"))


@pytest.mark.django_db
def test_login_ends_with_the_browser(client: Client):
    user = UserFactory.create(password="my_secret_secret")

    client.post(reverse("account_login"), {"login": user.username, "password": "my_secret_secret"})

    cookie = client.cookies[settings.SESSION_COOKIE_NAME]
    assert (cookie["max-age"], cookie["expires"]) == ("", "")
    assert get_time_left(client) == pytest.approx(settings.SESSION_COOKIE_AGE, abs=10)


@pytest.mark.django_db
def test_request_keeps_what_a_parallel_request_saved(client: Client, rf: RequestFactory):
    user = UserFactory.create()
    client.force_login(user)
    SessionStore = import_module(settings.SESSION_ENGINE).SessionStore
    request = rf.get(PAGE)
    request.user = user
    request.session = SessionStore(client.session.session_key)
    assert "wizard_step" not in request.session  # loads the data, as every view does
    parallel = SessionStore(client.session.session_key)
    parallel["wizard_step"] = 2
    parallel.save()

    SessionTimeoutMiddleware(lambda request: HttpResponse())(cast(HtmxHttpRequest, request))

    assert client.session["wizard_step"] == 2


@pytest.mark.django_db
def test_htmx_request_of_an_inactive_user_opens_the_login_page(client: Client):
    response = client.get(
        PAGE,
        headers={"HX-Request": "true", "HX-Current-URL": f"http://testserver{PAGE}"},
        follow=True,
    )

    assert response.content == b""
    assert response.headers["HX-Redirect"] == (
        f"{reverse('account_login')}?next=/token-authentication/%3Fpage%3D2"
    )
