from typing import cast

from allauth.account.forms import ResetPasswordForm, SignupForm
from allauth.account.models import EmailAddress
from allauth.core import context
from django import forms
from django.contrib.admin.widgets import FilteredSelectMultiple
from django.contrib.auth.models import AbstractBaseUser
from django.db import transaction
from django.http import HttpRequest
from django.shortcuts import redirect
from django.utils import timezone

from .adapters import add_verified_email, get_users_with_email
from .invitations import (
    forget_invitation,
    get_invitation,
    is_email_confirmed,
    send_new_user_mail_to_admins,
)
from .models import Invitation, User


class InvitationForm(forms.ModelForm):
    class Meta:
        model = Invitation
        fields = ("email",)

    def clean_email(self) -> str:
        email: str = self.cleaned_data["email"]
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account with this email address already exists.")
        pending = Invitation.objects.filter(
            email__iexact=email, accepted=None, expires__gt=timezone.now()
        )
        if pending.exists():
            raise forms.ValidationError(
                "An invitation for this email address is already pending. "
                "Cancel it first to send a new one."
            )
        return email


class InvitationSignupForm(SignupForm):
    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150)
    phone_number = forms.CharField(max_length=64)
    department = forms.CharField(max_length=128)

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        # The signup page is only reachable with an invitation (see AccountAdapter),
        # whose email address the user must keep.
        assert context.request
        invitation = get_invitation(context.request)
        assert invitation
        self.invitation: Invitation = invitation
        self.fields["email"].disabled = True
        # Not on the field: the initial data of the form comes first, and allauth fills it
        # with the email address in the query string.
        self.initial["email"] = self.invitation.email
        self.order_fields(
            [
                "email",
                "username",
                "first_name",
                "last_name",
                "phone_number",
                "department",
                "password1",
                "password2",
            ]
        )

    def custom_signup(self, request: HttpRequest, user: AbstractBaseUser) -> None:
        user = cast(User, user)
        user.phone_number = self.cleaned_data["phone_number"]
        user.department = self.cleaned_data["department"]
        # The sign up alone grants nothing: an admin activates the account and
        # assigns a group, both directly on the user in the Django admin.
        user.is_active = False
        user.save()

    def try_save(self, request: HttpRequest):
        confirmed = is_email_confirmed(request, self.cleaned_data["email"])
        with transaction.atomic():
            # Locked, as a sign up that is sent twice would otherwise create two users.
            invitation = (
                Invitation.objects.select_for_update().filter(pk=self.invitation.pk).first()
            )
            if invitation is None or not invitation.is_valid:
                used = invitation is not None and invitation.accepted
                return None, redirect("account_inactive" if used else "account_signup")
            self.invitation = invitation
            user, response = super().try_save(request)
        if user:
            send_new_user_mail_to_admins(request, cast(User, user), from_copied_link=not confirmed)
        return user, response

    def save(self, request: HttpRequest) -> User:
        user = cast(User, super().save(request))
        # Whoever may invite can copy the link, so only the one in the mail proves that
        # the user owns the address.
        if is_email_confirmed(request, self.cleaned_data["email"]):
            EmailAddress.objects.filter(user=user).update(verified=True)
        self.invitation.accept(user)
        forget_invitation(request)
        return user


class PasswordResetForm(ResetPasswordForm):
    def clean_email(self) -> str:
        email = super().clean_email()
        # allauth also finds users by a former address, which may belong to someone else by
        # now. The comparison in Python leaves out look-alikes such as a dotless i, which
        # the database may treat as equal.
        self.users = [
            user
            for user in User.objects.filter(email__iexact=email, is_active=True)
            if user.email.lower() == email.lower()
        ]
        return email

    def save(self, request: HttpRequest, **kwargs) -> str:
        # Anyone can ask for the reset of anyone. The unverified row that allauth adds for it
        # would keep an account from being joined with the login through the provider.
        for user in self.users:
            if len(get_users_with_email(user.email)) == 1:
                add_verified_email(user, user.email)
        return super().save(request, **kwargs)


class GroupAdminForm(forms.ModelForm):
    """
    ModelForm that adds an additional multiple select field for managing
    the users in the group.
    """

    users = forms.ModelMultipleChoiceField(
        User.objects.all(),
        widget=FilteredSelectMultiple("Users", False),
        required=False,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            initial_users = self.instance.user_set.values_list("pk", flat=True)
            self.initial["users"] = initial_users

    def save(self, *args, **kwargs):
        kwargs["commit"] = True
        return super().save(*args, **kwargs)

    def save_m2m(self):
        self.instance.user_set.set(self.cleaned_data["users"])
