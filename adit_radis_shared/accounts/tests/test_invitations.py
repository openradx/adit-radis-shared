"""Integration tests for the invitation flow: invite, open the link, sign up."""

import smtplib
from datetime import timedelta

import pytest
from allauth.account.models import EmailAddress
from django.conf import settings
from django.core import mail
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from pytest_mock import MockerFixture

from adit_radis_shared.accounts.factories import GroupFactory, UserFactory
from adit_radis_shared.accounts.forms import InvitationSignupForm
from adit_radis_shared.accounts.invitations import sign_mailed_link
from adit_radis_shared.accounts.models import Invitation, User
from adit_radis_shared.common.utils.testing_helpers import add_permission, add_user_to_group

SIGNUP_DATA = {
    "username": "invited",
    "first_name": "In",
    "last_name": "Vited",
    "phone_number": "12345",
    "department": "Radiology",
    "password1": "a-rather-long-password",
    "password2": "a-rather-long-password",
}


def create_inviter() -> User:
    user = UserFactory.create()
    group = GroupFactory.create(name="Admins")
    add_permission(group, "accounts", "add_invitation")
    add_user_to_group(user, group)
    return user


def accept_url(invitation: Invitation) -> str:
    """The link as it can be copied from the invitations page."""
    return reverse("invitation_accept", kwargs={"token": invitation.token})


def mailed_url(invitation: Invitation) -> str:
    return f"{accept_url(invitation)}?mail={sign_mailed_link(invitation)}"


# --- Inviting ---------------------------------------------------------------


@pytest.mark.django_db
def test_invitations_page_requires_permission(client: Client):
    client.force_login(UserFactory.create())
    assert client.get(reverse("invitations")).status_code == 403

    client.force_login(create_inviter())
    assert client.get(reverse("invitations")).status_code == 200


@pytest.mark.django_db
def test_invite_sends_mail_with_link(client: Client):
    inviter = create_inviter()
    client.force_login(inviter)

    response = client.post(reverse("invitations"), {"email": "new.user@example.org"})

    assert response.status_code == 302
    invitation = Invitation.objects.get(email="new.user@example.org")
    assert invitation.invited_by == inviter
    assert invitation.is_valid
    assert invitation.expires - timezone.now() > timedelta(days=settings.INVITATION_VALID_DAYS - 1)
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == ["new.user@example.org"]
    assert mailed_url(invitation) in mail.outbox[0].body


@pytest.mark.django_db
def test_invitation_mail_is_not_html_escaped(client: Client):
    inviter = create_inviter()
    inviter.first_name, inviter.last_name = "Mary", "O'Brien"
    inviter.save()
    client.force_login(inviter)

    client.post(reverse("invitations"), {"email": "new.user@example.org"})

    assert "Mary O'Brien has invited you" in mail.outbox[0].body


@pytest.mark.django_db
def test_invitation_survives_a_failing_mail_server(client: Client, mocker: MockerFixture):
    mocker.patch(
        "django.core.mail.backends.locmem.EmailBackend.send_messages",
        side_effect=smtplib.SMTPServerDisconnected("Connection unexpectedly closed"),
    )
    client.force_login(create_inviter())

    response = client.post(reverse("invitations"), {"email": "new.user@example.org"}, follow=True)

    assert response.status_code == 200
    assert "could not be sent" in response.text
    assert "Invitation sent" not in response.text
    assert accept_url(Invitation.objects.get()) in response.text


@pytest.mark.django_db
def test_existing_user_cannot_be_invited(client: Client):
    client.force_login(create_inviter())
    existing = UserFactory.create(email="already@example.org")
    EmailAddress.objects.create(user=existing, email="other@example.org")

    for email in ("Already@example.org", "Other@example.org"):
        response = client.post(reverse("invitations"), {"email": email})

        assert response.status_code == 200
        assert "already exists" in response.text
    assert not Invitation.objects.exists()
    assert not mail.outbox


@pytest.mark.django_db
def test_invitations_page_shows_link_of_pending_invitations(client: Client):
    client.force_login(create_inviter())
    pending = Invitation.objects.create(email="pending@example.org")
    expired = Invitation.objects.create(
        email="late@example.org", expires=timezone.now() - timedelta(minutes=1)
    )

    response = client.get(reverse("invitations"))

    assert accept_url(pending) in response.text
    assert sign_mailed_link(pending) not in response.text
    assert accept_url(expired) not in response.text


@pytest.mark.django_db
def test_pending_invitation_cannot_be_sent_twice(client: Client):
    client.force_login(create_inviter())
    Invitation.objects.create(email="new.user@example.org")

    response = client.post(reverse("invitations"), {"email": "new.user@example.org"})

    assert response.status_code == 200
    assert "already pending" in response.text
    assert Invitation.objects.count() == 1


@pytest.mark.django_db
def test_invitation_can_be_canceled(client: Client):
    client.force_login(create_inviter())
    invitation = Invitation.objects.create(email="new.user@example.org")

    response = client.post(reverse("invitation_cancel", kwargs={"pk": invitation.pk}))

    assert response.status_code == 302
    assert not Invitation.objects.exists()
    assert client.get(accept_url(invitation)).status_code == 410
    # The email address is free for a new invitation again.
    response = client.post(reverse("invitations"), {"email": "new.user@example.org"})
    assert response.status_code == 302


@pytest.mark.django_db
def test_accepted_invitation_cannot_be_canceled(client: Client):
    invitation = Invitation.objects.create(email="new.user@example.org")
    client.get(accept_url(invitation))
    client.post(reverse("account_signup"), SIGNUP_DATA)
    client.logout()
    client.force_login(create_inviter())

    response = client.post(reverse("invitation_cancel", kwargs={"pk": invitation.pk}))

    assert response.status_code == 404
    assert Invitation.objects.count() == 1


@pytest.mark.django_db
def test_invitations_page_follows_the_whole_onboarding(client: Client):
    admin = create_inviter()
    add_permission(admin.groups.get(), "accounts", "change_user")
    User.objects.filter(pk=admin.pk).update(is_staff=True)
    client.force_login(admin)
    invitation = Invitation.objects.create(email="new.user@example.org")
    assert "Pending" in client.get(reverse("invitations")).text

    invitee = Client()
    invitee.get(accept_url(invitation))
    invitee.post(reverse("account_signup"), SIGNUP_DATA)
    user = User.objects.get(username="invited")

    # The sign up alone is not the end: the row waits for the admin and links
    # directly to the user in the Django admin.
    response = client.get(reverse("invitations"))
    assert "Signed up" in response.text
    assert reverse("admin:accounts_user_change", args=[user.pk]) in response.text

    user.is_active = True
    user.save()
    add_user_to_group(user, GroupFactory.create())

    # The onboarding is finished, so the invitation disappears from the list.
    assert "new.user@example.org" not in client.get(reverse("invitations")).text

    invitee.post(
        reverse("account_login"), {"login": "invited", "password": SIGNUP_DATA["password1"]}
    )
    User.objects.filter(pk=user.pk).update(is_active=False)

    # Someone who left must not be offered for activation again.
    assert "new.user@example.org" not in client.get(reverse("invitations")).text


@pytest.mark.django_db
def test_activated_user_without_a_group_stays_on_the_invitations_page(client: Client):
    client.force_login(create_inviter())
    user = UserFactory.create(email="new.user@example.org", last_login=timezone.now())
    Invitation.objects.create(email=user.email, accepted=timezone.now(), user=user)

    assert "new.user@example.org" in client.get(reverse("invitations")).text


@pytest.mark.django_db
def test_only_who_can_activate_a_user_is_offered_to(client: Client):
    client.force_login(create_inviter())
    user = UserFactory.create(email="new.user@example.org", is_active=False)
    Invitation.objects.create(email=user.email, accepted=timezone.now(), user=user)

    response = client.get(reverse("invitations"))

    assert "Signed up" in response.text
    assert "Activate user" not in response.text


@pytest.mark.django_db
def test_invitation_of_a_deleted_user_disappears(client: Client):
    client.force_login(create_inviter())
    invitation = Invitation.objects.create(email="new.user@example.org")
    invitee = Client()
    invitee.get(accept_url(invitation))
    invitee.post(reverse("account_signup"), SIGNUP_DATA)

    User.objects.get(username="invited").delete()

    assert "new.user@example.org" not in client.get(reverse("invitations")).text
    # The same address can be invited again.
    client.post(reverse("invitations"), {"email": "new.user@example.org"})
    assert "Pending" in client.get(reverse("invitations")).text


# --- Opening the link -------------------------------------------------------


@pytest.mark.django_db
def test_invitation_link_opens_signup_with_locked_email(client: Client):
    invitation = Invitation.objects.create(email="new.user@example.org")

    response = client.get(accept_url(invitation))
    assert response.status_code == 302
    assert response.headers["Location"] == reverse("account_signup")

    response = client.get(reverse("account_signup"))
    assert response.status_code == 200
    assert 'value="new.user@example.org"' in response.text
    assert "disabled" in response.text


@pytest.mark.django_db
def test_invitation_link_logs_out_a_logged_in_user(client: Client):
    client.force_login(UserFactory.create())
    invitation = Invitation.objects.create(email="new.user@example.org")

    client.get(accept_url(invitation))

    assert "_auth_user_id" not in client.session
    assert client.get(reverse("account_signup")).status_code == 200


@pytest.mark.django_db
def test_expired_invitation_is_rejected(client: Client):
    invitation = Invitation.objects.create(
        email="late@example.org", expires=timezone.now() - timedelta(minutes=1)
    )

    response = client.get(accept_url(invitation))
    assert response.status_code == 410

    response = client.get(reverse("account_signup"))
    assert "only possible with an invitation" in response.text


@pytest.mark.django_db
def test_unknown_token_is_rejected(client: Client):
    response = client.get(reverse("invitation_accept", kwargs={"token": "no-such-token"}))
    assert response.status_code == 410


# --- Signing up -------------------------------------------------------------


@pytest.mark.django_db
def test_signup_with_invitation_creates_user(client: Client):
    invitation = Invitation.objects.create(email="new.user@example.org")
    client.get(mailed_url(invitation))

    response = client.post(reverse("account_signup"), SIGNUP_DATA)

    assert response.status_code == 302
    assert response.headers["Location"] == reverse("account_inactive")

    user = User.objects.get(username="invited")
    assert user.email == "new.user@example.org"
    assert user.first_name == "In"
    assert user.last_name == "Vited"
    assert user.phone_number == "12345"
    assert user.department == "Radiology"
    assert user.check_password("a-rather-long-password")
    assert EmailAddress.objects.get(user=user).verified

    invitation.refresh_from_db()
    assert invitation.accepted is not None
    assert invitation.user == user

    # Activating the account and assigning a group is the admin's job, so the
    # admin is informed and the user has to wait, deactivated and logged out.
    assert not user.is_active
    assert "_auth_user_id" not in client.session
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == list(settings.ADMINS)
    assert user.username in mail.outbox[0].body
    assert "Please activate the user and add them to a group" in mail.outbox[0].body
    assert "copied invitation link" not in mail.outbox[0].body
    response = client.get(reverse("account_inactive"))
    assert "have been informed" in response.text


@pytest.mark.django_db
@pytest.mark.parametrize("query", ["", "?mail=", "?mail=wrong", "?mail=\u00e4"])
def test_signup_with_a_copied_link_does_not_verify_the_address(client: Client, query):
    invitation = Invitation.objects.create(email="new.user@example.org")
    client.get(accept_url(invitation) + query)

    client.post(reverse("account_signup"), SIGNUP_DATA)

    assert not EmailAddress.objects.get(user__username="invited").verified
    assert "copied invitation link" in mail.outbox[0].body


@pytest.mark.django_db
def test_mail_of_one_invitation_does_not_verify_the_address_of_another(client: Client):
    own = Invitation.objects.create(email="own@example.org")
    other = Invitation.objects.create(email="new.user@example.org")
    client.get(mailed_url(own))
    client.get(f"{accept_url(other)}?mail={sign_mailed_link(own)}")

    client.post(reverse("account_signup"), SIGNUP_DATA)

    address = EmailAddress.objects.get(user__username="invited")
    assert (address.email, address.verified) == ("new.user@example.org", False)


@pytest.mark.django_db
def test_mailed_link_verifies_an_address_with_capitals(client: Client):
    client.get(mailed_url(Invitation.objects.create(email="New.User@Example.org")))

    client.post(reverse("account_signup"), SIGNUP_DATA)

    assert EmailAddress.objects.get(email="new.user@example.org").verified
    assert "copied invitation link" not in mail.outbox[0].body


@pytest.mark.django_db
@pytest.mark.parametrize("opened_before", [True, False])
def test_mailed_link_does_not_verify_an_address_that_was_changed_later(
    client: Client, opened_before: bool
):
    invitation = Invitation.objects.create(email="own@example.org")
    link = mailed_url(invitation)
    if opened_before:
        client.get(link)
    Invitation.objects.update(email="new.user@example.org")
    if not opened_before:
        client.get(link)

    client.post(reverse("account_signup"), SIGNUP_DATA)

    address = EmailAddress.objects.get(user__username="invited")
    assert (address.email, address.verified) == ("new.user@example.org", False)
    assert "copied invitation link" in mail.outbox[0].body


@pytest.mark.django_db
def test_admin_mail_is_not_html_escaped(client: Client):
    invitation = Invitation.objects.create(email="new.user@example.org")
    client.get(accept_url(invitation))

    client.post(reverse("account_signup"), SIGNUP_DATA | {"last_name": "O'Brien"})

    assert "In O'Brien (invited, new.user@example.org)" in mail.outbox[0].body


@pytest.mark.django_db
def test_signup_survives_a_failing_mail_server(
    client: Client, mocker: MockerFixture, caplog: pytest.LogCaptureFixture
):
    mocker.patch(
        "django.core.mail.backends.locmem.EmailBackend.send_messages",
        side_effect=smtplib.SMTPServerDisconnected("Connection unexpectedly closed"),
    )
    invitation = Invitation.objects.create(email="new.user@example.org")
    client.get(accept_url(invitation))

    response = client.post(reverse("account_signup"), SIGNUP_DATA)

    # The account exists and the invitation is used up, so the sign up has to end as usual.
    assert response.status_code == 302
    assert response.headers["Location"] == reverse("account_inactive")
    invitation.refresh_from_db()
    assert invitation.user == User.objects.get(username="invited")
    assert "Could not notify the admins about the new user invited" in caplog.text


@pytest.mark.django_db
@pytest.mark.parametrize(
    "change, page",
    [
        ({"accepted": timezone.now()}, "account_inactive"),
        ({"expires": timezone.now()}, "account_signup"),
        ({"email": "other@example.org"}, "account_signup"),
    ],
)
def test_signup_checks_the_invitation_again_when_it_saves(
    client: Client, mocker: MockerFixture, change, page
):
    invitation = Invitation.objects.create(email="new.user@example.org")
    client.get(accept_url(invitation))
    clean = InvitationSignupForm.clean

    def clean_while_the_invitation_changes(form):
        Invitation.objects.update(**change)
        return clean(form)

    mocker.patch.object(InvitationSignupForm, "clean", clean_while_the_invitation_changes)

    response = client.post(reverse("account_signup"), SIGNUP_DATA)

    assert response.status_code == 302
    assert response.headers["Location"] == reverse(page)
    assert not User.objects.exists()
    assert not mail.outbox


@pytest.mark.django_db
def test_admin_cannot_give_an_invitation_another_address_or_reopen_it(admin_client: Client):
    accepted = timezone.now()
    user = UserFactory.create()
    invitation = Invitation.objects.create(email="wrong@example.org", accepted=accepted, user=user)
    url = reverse("admin:accounts_invitation_change", args=[invitation.pk])

    response = admin_client.post(
        url,
        {
            "email": "right@example.org",
            "invited_by": user.pk,
            "expires_0": "2030-01-02",
            "expires_1": "12:00:00",
            "accepted_0": "",
            "accepted_1": "",
            "user": "",
        },
    )

    assert response.status_code == 302
    invitation.refresh_from_db()
    assert invitation.expires.year == 2030
    assert invitation.email == "wrong@example.org"
    assert invitation.accepted == accepted
    assert invitation.user == user


@pytest.mark.django_db
def test_admin_can_add_an_invitation(admin_client: Client, admin_user: User):
    response = admin_client.post(
        reverse("admin:accounts_invitation_add"),
        {
            "email": "new.user@example.org",
            "invited_by": admin_user.pk,
            "expires_0": "2030-01-02",
            "expires_1": "12:00:00",
        },
    )

    assert response.status_code == 302
    assert Invitation.objects.get().email == "new.user@example.org"


@pytest.mark.django_db
def test_signup_ignores_a_submitted_email(client: Client):
    invitation = Invitation.objects.create(email="new.user@example.org")
    client.get(accept_url(invitation))

    client.post(reverse("account_signup"), SIGNUP_DATA | {"email": "someone.else@example.org"})

    assert User.objects.get(username="invited").email == "new.user@example.org"


@pytest.mark.django_db
def test_signup_ignores_an_email_in_the_address(client: Client):
    invitation = Invitation.objects.create(email="new.user@example.org")
    client.get(accept_url(invitation))

    # allauth takes the initial email address from the query string
    client.post(reverse("account_signup") + "?email=someone.else@example.org", SIGNUP_DATA)

    user = User.objects.get(username="invited")
    assert user.email == "new.user@example.org"
    assert EmailAddress.objects.get(user=user).email == "new.user@example.org"


@pytest.mark.django_db
def test_signup_refuses_an_address_an_admin_entered_with_capitals(client: Client):
    invitation = Invitation.objects.create(email="invited@example.org")
    client.get(mailed_url(invitation))
    UserFactory.create(email="Invited@Example.org")

    response = client.post(reverse("account_signup"), SIGNUP_DATA)

    assert "already registered with this email address" in response.text
    assert not User.objects.filter(username="invited").exists()


@pytest.mark.django_db
def test_invitation_cannot_be_used_twice(client: Client):
    invitation = Invitation.objects.create(email="new.user@example.org")
    client.get(accept_url(invitation))
    client.post(reverse("account_signup"), SIGNUP_DATA)
    client.logout()

    assert client.get(accept_url(invitation)).status_code == 410
    assert "only possible with an invitation" in client.get(reverse("account_signup")).text
