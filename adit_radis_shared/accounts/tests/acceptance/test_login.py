import pytest
from django.conf import settings
from django.contrib.sessions.models import Session
from django.utils import timezone
from playwright.sync_api import Page, expect
from pytest_django.live_server_helper import LiveServer

from adit_radis_shared.accounts.factories import GroupFactory, UserFactory
from adit_radis_shared.common.utils.testing_helpers import (
    create_and_login_example_user,
    login_user,
)


@pytest.mark.acceptance
@pytest.mark.order("last")
@pytest.mark.django_db(transaction=True)
def test_login(live_server: LiveServer, page: Page):
    user = create_and_login_example_user(page, live_server.url)
    expect(page.locator("#logged_in_username")).to_have_text(user.username)


@pytest.mark.acceptance
@pytest.mark.order("last")
@pytest.mark.django_db(transaction=True)
def test_inactive_user_returns_to_the_page_after_a_new_login(live_server: LiveServer, page: Page):
    user = UserFactory.create(password="my_secret_secret")
    user.groups.add(GroupFactory.create(name="Group A"), GroupFactory.create(name="Group B"))
    login_user(page, live_server.url, user.username, "my_secret_secret")
    expect(page.locator("#logged_in_username")).to_have_text(user.username)
    cookies = {cookie.get("name"): cookie.get("expires") for cookie in page.context.cookies()}
    assert cookies[settings.SESSION_COOKIE_NAME] == -1  # ends with the browser

    page.goto(live_server.url + "/accounts/profile/")
    Session.objects.update(expire_date=timezone.now())
    # Changing the group only reloads a part of the page
    page.locator("#active-group-selector").select_option(label="Group B")

    page.wait_for_url("**/accounts/login/?next=/accounts/profile/")
    page.get_by_label("Username").fill(user.username)
    page.get_by_label("Password").fill("my_secret_secret")
    page.get_by_role("button", name="Log In", exact=True).click()
    expect(page).to_have_url(live_server.url + "/accounts/profile/")
