from allauth.account.adapter import DefaultAccountAdapter
from django.contrib.auth.models import AbstractBaseUser
from django.http import HttpRequest

from .invitations import get_invitation


class AccountAdapter(DefaultAccountAdapter):
    def is_open_for_signup(self, request: HttpRequest) -> bool:
        return get_invitation(request) is not None

    def set_password(self, user: AbstractBaseUser, password: str) -> None:
        # Saving all fields, as allauth does, could undo what an admin changes at the same
        # time, such as a deactivation.
        user.set_password(password)
        user.save(update_fields=["password"])
