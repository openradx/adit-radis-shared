import re
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.views import redirect_to_login
from django.contrib.sessions.models import Session
from django.http import HttpRequest, HttpResponse
from django.template.response import TemplateResponse
from django.urls import NoReverseMatch, Resolver404, resolve, reverse
from django.utils import timezone
from django_htmx.http import HttpResponseClientRedirect

from adit_radis_shared.common.models import ProjectSettings
from adit_radis_shared.common.types import HtmxHttpRequest

# The two addresses of allauth's OpenID Connect provider that a login passes before the
# user is logged in. They only exist in a project that installs that provider.
PROVIDER_LOGIN_URL_NAMES = {"openid_connect_login", "openid_connect_callback"}


def is_html_response(response):
    return response.has_header("Content-Type") and response["Content-Type"].startswith("text/html")


def is_provider_login_request(request: HttpRequest) -> bool:
    try:
        return resolve(request.path_info).view_name in PROVIDER_LOGIN_URL_NAMES
    except Resolver404:
        return False


class SessionTimeoutMiddleware:
    """Log users out who have sent no request for SESSION_COOKIE_AGE seconds.

    Each request of a logged in user moves the expiry date of the session, and nothing else.
    SESSION_SAVE_EVERY_REQUEST would also write back the data as loaded at the start of the
    request, and so undo what a parallel request has saved in the meantime.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request: HtmxHttpRequest):
        if request.user.is_authenticated:
            expire_date = timezone.now() + timedelta(seconds=settings.SESSION_COOKIE_AGE)
            Session.objects.filter(session_key=request.session.session_key).update(
                expire_date=expire_date
            )
        elif request.htmx and request.method == "GET" and request.path == reverse("account_login"):
            # HTMX was redirected here and would put the login page into a part of the page.
            login_page = redirect_to_login(request.htmx.current_url_abs_path or "", request.path)
            return HttpResponseClientRedirect(login_page.url)

        return self.get_response(request)


class MaintenanceMiddleware:
    """Render a maintenance template if in maintenance mode.

    Adapted from http://blog.ankitjaiswal.tech/put-your-django-site-on-maintenanceoffline-mode/
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request: HtmxHttpRequest):
        login_request = request.path == reverse("account_login")
        logout_request = request.path == reverse("account_logout")
        try:
            health_request = request.path == reverse("health")
        except NoReverseMatch:
            health_request = False
        if login_request or logout_request or health_request:
            return self.get_response(request)

        project_settings = ProjectSettings.get()
        if project_settings.maintenance:
            # Unfortunately, DRF does authenticate the user at a later stage and API requests
            # are always anonymous inside the middleware. But this is ok, as we never want
            # to allow API requests in maintenance mode (admin users may never know about
            # that the site is in maintenance when using an API client).
            if request.path.startswith("/api/"):
                return HttpResponse(status=503)

            # Staff are let in only once they are logged in, so both ways to log in stay
            # open: the password login above and the one through an identity provider.
            if not request.user.is_staff and not is_provider_login_request(request):
                response = TemplateResponse(request, "common/maintenance.html", status=503)
                return response.render()

        response = self.get_response(request)
        if (
            is_html_response(response)
            and project_settings
            and project_settings.maintenance
            and request.user.is_staff
        ):
            response.content = re.sub(
                r"<body.*>",
                r"\g<0><div class='maintenance-hint'>Site is in maintenance mode!</div>",
                response.content.decode("utf-8"),
            )
        return response
