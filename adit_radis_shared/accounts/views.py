import logging
from collections.abc import Callable

from allauth.socialaccount.providers.openid_connect.views import callback as openid_connect_callback
from allauth.socialaccount.providers.openid_connect.views import login as openid_connect_login
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.mixins import AccessMixin, LoginRequiredMixin, PermissionRequiredMixin
from django.core.exceptions import SuspiciousOperation, ValidationError
from django.http import Http404, HttpRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.views import View
from django.views.generic import FormView, TemplateView
from requests import RequestException

from adit_radis_shared.common.types import AuthenticatedHttpRequest
from adit_radis_shared.common.utils.htmx_triggers import trigger_toast

from .forms import InvitationForm
from .invitations import remember_invitation, send_invitation_mail
from .models import Invitation

logger = logging.getLogger(__name__)


def not_available(request: HttpRequest, **kwargs):
    """Takes the place of an allauth page that the project does not offer."""
    raise Http404


def call_provider_view(view: Callable, request: HttpRequest, provider_id: str):
    try:
        return view(request, provider_id)
    except RequestException:
        logger.exception("Could not reach the identity provider %s", provider_id)
        messages.error(
            request,
            "The login service can't be reached at the moment. Please try again later. If you "
            "have a password here, you can log in with it.",
        )
        return redirect("account_login")


def provider_login(request: HttpRequest, provider_id: str):
    return call_provider_view(openid_connect_login, request, provider_id)


def provider_callback(request: HttpRequest, provider_id: str):
    return call_provider_view(openid_connect_callback, request, provider_id)


class UserProfileView(LoginRequiredMixin, AccessMixin, TemplateView):
    template_name = "accounts/profile.html"
    request: AuthenticatedHttpRequest


class ActiveGroupView(LoginRequiredMixin, View):
    def post(self, request: AuthenticatedHttpRequest):
        if not request.htmx:
            raise SuspiciousOperation

        try:
            group_id = request.POST.get("group") or ""
            group_id = int(group_id)
        except ValueError:
            raise ValidationError("Invalid group ID")

        group = request.user.groups.get(id=group_id)
        request.user.active_group = group
        request.user.save(update_fields=["active_group"])

        return trigger_toast(
            title="Active group changed",
            text=f"Active group changed to {group.name}",
        )


class FirstLoginView(LoginRequiredMixin, TemplateView):
    template_name = "accounts/first_login.html"


class NoPasswordView(LoginRequiredMixin, TemplateView):
    """Where allauth sends users without a password who want to change it."""

    template_name = "accounts/no_password.html"
    request: AuthenticatedHttpRequest

    def get(self, request: AuthenticatedHttpRequest, *args, **kwargs):
        if request.user.has_usable_password():
            return redirect("account_change_password")
        return super().get(request, *args, **kwargs)


class InvitationsView(PermissionRequiredMixin, FormView):
    permission_required = "accounts.add_invitation"
    template_name = "accounts/invitations.html"
    form_class = InvitationForm
    success_url = reverse_lazy("invitations")
    request: AuthenticatedHttpRequest

    def form_valid(self, form: InvitationForm):
        invitation: Invitation = form.save(commit=False)
        invitation.invited_by = self.request.user
        invitation.save()
        try:
            send_invitation_mail(self.request, invitation)
        except OSError:  # smtplib's errors are OSErrors too
            logger.exception("Could not send the invitation %s", invitation.pk)
            messages.warning(
                self.request,
                f"The mail to {invitation.email} could not be sent. The invitation is valid: "
                "copy its link below and send it yourself, or cancel it.",
            )
        else:
            messages.success(self.request, f"Invitation sent to {invitation.email}.")
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["invitations"] = (
            Invitation.objects.unfinished()
            .select_related("invited_by", "user")
            .order_by("-created")
        )
        return context


class InvitationCancelView(PermissionRequiredMixin, View):
    permission_required = "accounts.add_invitation"

    def post(self, request: AuthenticatedHttpRequest, pk: int):
        invitation = get_object_or_404(Invitation, pk=pk, accepted=None)
        # Filtered again, as the invitee may sign up at the same moment.
        deleted, _ = Invitation.objects.filter(pk=pk, accepted=None).delete()
        if not deleted:
            raise Http404
        messages.success(request, f"Invitation to {invitation.email} canceled.")
        return redirect("invitations")


class InvitationAcceptView(View):
    def get(self, request: HttpRequest, token: str):
        invitation = Invitation.objects.filter(token=token).first()
        if invitation is None or not invitation.is_valid:
            return render(request, "accounts/invitation_invalid.html", status=410)

        # The sign up page redirects logged in users away, and the invitee wants
        # a new account anyway, e.g. when opening the link on a shared computer.
        if request.user.is_authenticated:
            logout(request)
        remember_invitation(request, invitation)
        return redirect("account_signup")
