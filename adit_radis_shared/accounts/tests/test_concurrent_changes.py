"""What a request saves on the user must not undo what an admin changes at the same time."""

import pytest
from django.http import HttpResponse
from django.test import RequestFactory

from adit_radis_shared.accounts.factories import GroupFactory, UserFactory
from adit_radis_shared.accounts.middlewares import ActiveGroupMiddleware
from adit_radis_shared.accounts.models import User
from adit_radis_shared.accounts.views import ActiveGroupView
from adit_radis_shared.common.views import BaseUpdatePreferencesView


class PreferencesView(BaseUpdatePreferencesView):
    allowed_keys = ["key"]


def switch_group(request):
    return ActiveGroupView.as_view()(request)


def update_preferences(request):
    return PreferencesView.as_view()(request)


def pass_middleware(request):
    return ActiveGroupMiddleware(lambda request: HttpResponse())(request)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "handle, data_key",
    [(switch_group, "group"), (update_preferences, "key"), (pass_middleware, None)],
)
def test_request_does_not_undo_a_deactivation(rf: RequestFactory, handle, data_key):
    user = UserFactory.create()
    group = GroupFactory.create()
    user.groups.add(group)
    request = rf.post("/", {data_key: group.pk} if data_key else {})
    request.htmx = True  # type: ignore[attr-defined]
    request.user = User.objects.get(pk=user.pk)
    User.objects.filter(pk=user.pk).update(is_active=False)

    assert handle(request).status_code == 200

    user.refresh_from_db()
    assert not user.is_active
    if data_key == "key":
        assert user.preferences == {"key": str(group.pk)}
    else:
        assert user.active_group == group
