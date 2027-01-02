import pytest
from django.db import IntegrityError, transaction
from django.test import Client
from django.urls import reverse

from adit_radis_shared.accounts.factories import AdminUserFactory, UserFactory
from adit_radis_shared.accounts.models import User


@pytest.mark.django_db
def test_database_refuses_a_second_user_with_the_same_username_or_email_address():
    user = UserFactory.create(username="miller", email="miller@example.org")
    other = UserFactory.create()

    for values in ({"username": "Miller"}, {"email": "Miller@Example.org"}):
        with pytest.raises(IntegrityError), transaction.atomic():
            User.objects.filter(pk=other.pk).update(**values)

    # Saving the user again is no conflict with itself.
    user.email = "MILLER@example.org"
    user.save()


@pytest.mark.django_db
def test_several_users_may_have_no_email_address():
    UserFactory.create_batch(2, email="")

    assert User.objects.filter(email="").count() == 2


@pytest.mark.django_db
@pytest.mark.parametrize(
    "changes, message",
    [
        ({"username": "Miller"}, "Another user already has this username"),
        ({"email": "Miller@Example.org"}, "Another user already has this email address."),
    ],
)
def test_admin_shows_a_message_for_a_taken_value(client: Client, changes, message):
    UserFactory.create(username="miller", email="miller@example.org")
    user = UserFactory.create()
    client.force_login(AdminUserFactory.create())
    url = reverse("admin:accounts_user_change", args=[user.pk])
    data = {
        "username": user.username,
        "email": user.email,
        "preferences": "{}",
        "date_joined_0": "2026-01-01",
        "date_joined_1": "10:00:00",
    }

    assert client.post(url, data).status_code == 302
    response = client.post(url, data | changes)

    assert response.status_code == 200
    assert message in response.text
