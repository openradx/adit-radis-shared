from allauth.account.adapter import DefaultAccountAdapter
from django.contrib.auth.models import AbstractBaseUser
from django.http import HttpRequest

from .invitations import get_invitation
from .models import User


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
