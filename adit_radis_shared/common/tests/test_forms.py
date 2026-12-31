"""Tests for ``common.forms``."""

import pytest

from adit_radis_shared.accounts.factories import UserFactory
from adit_radis_shared.common.forms import BroadcastForm, RecipientsField


@pytest.mark.django_db
def test_broadcast_form_valid_with_existing_recipient():
    user = UserFactory.create()
    form = BroadcastForm(
        data={
            "recipients": [user.pk],
            "subject": "Hello",
            "message": "World",
        }
    )
    assert form.is_valid(), form.errors
    assert list(form.cleaned_data["recipients"]) == [user]


@pytest.mark.django_db
def test_broadcast_form_invalid_without_recipients():
    form = BroadcastForm(data={"subject": "Hi", "message": "There"})
    assert not form.is_valid()
    assert "recipients" in form.errors


@pytest.mark.django_db
def test_recipients_field_label_includes_username_and_email():
    user = UserFactory.create(username="alice", email="alice@example.test")
    field = RecipientsField(queryset=type(user).objects.all())
    assert field.label_from_instance(user) == "alice <alice@example.test>"
