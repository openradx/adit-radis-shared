import logging

from django.conf import settings
from django.contrib.sites.shortcuts import get_current_site
from django.core.mail import send_mail
from django.core.signing import Signer
from django.http import HttpRequest
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.crypto import constant_time_compare

from adit_radis_shared.common.utils.mail import send_mail_to_admins

from .models import Invitation, User

logger = logging.getLogger(__name__)

SESSION_KEY = "invitation_id"
CONFIRMED_EMAIL_SESSION_KEY = "invitation_confirmed_email"


def sign_mailed_link(invitation: Invitation) -> str:
    """What only the link in the mail contains, not the one on the invitations page.

    So it proves that whoever opens the link can read the mails of the invited address. It
    covers the address, as the one of an invitation can be changed in the Django admin.
    """
    return Signer(salt="invitation-mail").signature(f"{invitation.token}:{invitation.email}")


def remember_invitation(request: HttpRequest, invitation: Invitation) -> None:
    request.session[SESSION_KEY] = invitation.pk
    from_mail = constant_time_compare(request.GET.get("mail", ""), sign_mailed_link(invitation))
    request.session[CONFIRMED_EMAIL_SESSION_KEY] = invitation.email.lower() if from_mail else None


def forget_invitation(request: HttpRequest) -> None:
    request.session.pop(SESSION_KEY, None)
    request.session.pop(CONFIRMED_EMAIL_SESSION_KEY, None)


def is_email_confirmed(request: HttpRequest, email: str) -> bool:
    """Whether the visitor opened the link that was mailed to this address."""
    return request.session.get(CONFIRMED_EMAIL_SESSION_KEY) == email.lower()


def get_invitation(request: HttpRequest) -> Invitation | None:
    """The valid invitation the visitor opened, if any."""
    invitation_id = request.session.get(SESSION_KEY)
    if not invitation_id:
        return None
    invitation = Invitation.objects.filter(pk=invitation_id).first()
    if invitation is None or not invitation.is_valid:
        return None
    return invitation


def send_invitation_mail(request: HttpRequest, invitation: Invitation) -> None:
    site_name = get_current_site(request).name
    url = request.build_absolute_uri(
        reverse(
            "invitation_accept",
            kwargs={"token": invitation.token},
            query={"mail": sign_mailed_link(invitation)},
        )
    )
    text = render_to_string(
        "accounts/mail/invitation.txt",
        {"invitation": invitation, "site_name": site_name, "url": url},
    )
    send_mail(
        settings.EMAIL_SUBJECT_PREFIX + f"Invitation to {site_name}",
        text,
        None,
        recipient_list=[invitation.email],
    )


def send_new_user_mail_to_admins(
    request: HttpRequest,
    user: User,
    *,
    from_copied_link: bool = False,
    unconfirmed_by_provider: bool = False,
) -> None:
    """Tell the admins that a user was created, as only they can put them in a group.

    The user is already saved when this runs, so a failing mail server is logged instead
    of ending the sign up with an error page.
    """
    text = render_to_string(
        "accounts/mail/new_user.txt",
        {
            "user": user,
            "from_copied_link": from_copied_link,
            "unconfirmed_by_provider": unconfirmed_by_provider,
            "site_name": get_current_site(request).name,
            "url": request.build_absolute_uri(
                reverse("admin:accounts_user_change", args=[user.pk])
            ),
        },
    )
    try:
        send_mail_to_admins("New user registered", text_content=text)
    except OSError:  # smtplib's errors are OSErrors too
        logger.exception("Could not notify the admins about the new user %s", user.username)
