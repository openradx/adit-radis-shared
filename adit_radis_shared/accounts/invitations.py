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
MAILED_SESSION_KEY = "invitation_from_mail"


def sign_mailed_link(invitation: Invitation) -> str:
    """What only the link in the mail contains, not the one on the invitations page.

    So it proves that whoever opens the link can read the mails of the invited address.
    """
    return Signer(salt="invitation-mail").signature(invitation.token)


def remember_invitation(request: HttpRequest, invitation: Invitation) -> None:
    request.session[SESSION_KEY] = invitation.pk
    request.session[MAILED_SESSION_KEY] = constant_time_compare(
        request.GET.get("mail", ""), sign_mailed_link(invitation)
    )


def forget_invitation(request: HttpRequest) -> None:
    request.session.pop(SESSION_KEY, None)
    request.session.pop(MAILED_SESSION_KEY, None)


def is_from_mail(request: HttpRequest) -> bool:
    return request.session.get(MAILED_SESSION_KEY, False)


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
    request: HttpRequest, user: User, *, from_copied_link: bool = False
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
