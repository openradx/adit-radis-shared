from typing import Any, cast

from allauth.account.adapter import DefaultAccountAdapter
from allauth.account.models import EmailAddress
from allauth.core.exceptions import ImmediateHttpResponse
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from allauth.socialaccount.models import SocialAccount, SocialLogin
from allauth.socialaccount.providers.base import AuthProcess
from django.contrib import messages
from django.contrib.auth.models import AbstractBaseUser
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpRequest
from django.shortcuts import redirect
from django.urls import reverse

from .invitations import get_invitation, send_new_user_mail_to_admins
from .models import User


def get_users_with_email(email: str) -> list[User]:
    """Everyone who has the address, no matter where it is stored or who entered it."""
    return list(
        User.objects.filter(
            Q(email__iexact=email) | Q(emailaddress__email__iexact=email)
        ).distinct()
    )


class AccountAdapter(DefaultAccountAdapter):
    def is_open_for_signup(self, request: HttpRequest) -> bool:
        return get_invitation(request) is not None

    def validate_unique_email(self, email: str) -> str:
        # allauth overlooks an address that an admin entered with capitals, which the
        # database would then refuse with an error.
        if User.objects.filter(email__iexact=email).exists():
            raise self.validation_error("email_taken")
        return email

    def set_password(self, user: AbstractBaseUser, password: str) -> None:
        # Saving all fields, as allauth does, could undo what an admin changes at the same
        # time, such as a deactivation.
        user.set_password(password)
        user.save(update_fields=["password"])

    def send_password_reset_mail(
        self, user: AbstractBaseUser, email: str, context: dict[str, Any]
    ) -> None:
        # With a password of its own the account would stay open to someone whom the
        # identity provider no longer lets in.
        if not user.has_usable_password():
            login_url = context["request"].build_absolute_uri(reverse("account_login"))
            self.send_mail("accounts/mail/no_password", email, {"login_url": login_url})
            return
        super().send_password_reset_mail(user, email, context)


class SocialAccountAdapter(DefaultSocialAccountAdapter):
    error_messages = DefaultSocialAccountAdapter.error_messages | {
        # allauth's text asks the user to connect the accounts, which only an admin can do.
        "email_taken": (
            "An account with this email address already exists. Please log in with your username "
            "and password or ask an administrator to link it to your %s login."
        ),
    }

    # The identity provider decides who may log in, so every user it sends gets
    # an account. What they may do is still up to the app groups.
    def is_open_for_signup(self, request: HttpRequest, sociallogin) -> bool:
        return True

    def populate_user(self, request: HttpRequest, sociallogin: SocialLogin, data: dict[str, Any]):
        # Some providers send the text "false", which is not falsy and can't be saved.
        for address in sociallogin.email_addresses:
            address.verified = address.verified is True
        return super().populate_user(request, sociallogin, data)

    def authenticate_by_email(self, sociallogin: SocialLogin) -> tuple[User, str] | None:
        """Find the existing account that the login through the provider belongs to.

        allauth would take any account with the address, and the first one if there are
        several. Whoever is joined to the wrong account gets its groups, so here it must be
        beyond doubt.
        """
        for address in sociallogin.email_addresses:
            email = address.email.lower()
            if not address.verified:
                continue
            if not self.can_authenticate_by_email(sociallogin, email):
                continue
            users = get_users_with_email(email)
            if len(users) == 1 and self._is_owner(users[0], email, sociallogin):
                user = users[0]
                # allauth takes the password away from an account without a verified row.
                EmailAddress.objects.get_or_create(
                    user=user,
                    email=email,
                    defaults={
                        "verified": True,
                        "primary": EmailAddress.objects.get_primary(user) is None,
                    },
                )
                return user, email
        return None

    def _is_owner(self, user: User, email: str, sociallogin: SocialLogin) -> bool:
        # A former address may belong to someone else by now.
        if user.email.lower() != email:
            return False
        # An address without a row comes from an admin. An unverified row is there if someone
        # signed up with a copied invitation link, if the user was inactive when the rows were
        # introduced, or if the provider sent the address unverified or not at all, so that the
        # user could enter any.
        if EmailAddress.objects.filter(user=user, email__iexact=email, verified=False).exists():
            return False
        # Already linked to another person at this provider, who had the address before.
        provider = sociallogin.account.provider
        return not SocialAccount.objects.filter(user=user, provider=provider).exists()

    def pre_social_login(self, request: HttpRequest, sociallogin: SocialLogin) -> None:
        # Whoever sits down at the open browser of someone else could connect their own login
        # with that account, and keep the access. The rules of _is_owner don't apply there.
        if sociallogin.state.get("process") == AuthProcess.CONNECT:
            raise Http404
        if sociallogin.is_existing:
            return
        # allauth would show a sign-up form here that can only refuse the address.
        if any(get_users_with_email(address.email) for address in sociallogin.email_addresses):
            messages.error(
                request,
                "An account with your email address already exists, but it could not be "
                "linked to this login. Please log in with your username and password or "
                "contact an administrator.",
            )
            raise ImmediateHttpResponse(redirect("account_login"))

    def save_user(self, request: HttpRequest, sociallogin, form=None):
        # The user only exists in the app from the first login on, so this is the
        # earliest moment an admin can put them into a group.
        with transaction.atomic():
            user = cast(User, super().save_user(request, sociallogin, form))
        # Without a group the new user cannot use the page they were heading for, so
        # they are sent to ACCOUNT_SIGNUP_REDIRECT_URL, which allauth only falls back
        # to when the login carries no next address.
        sociallogin.state.pop("next", None)
        confirmed = EmailAddress.objects.filter(
            user=user, email__iexact=user.email, verified=True
        ).exists()
        send_new_user_mail_to_admins(request, user, unconfirmed_by_provider=not confirmed)
        return user
