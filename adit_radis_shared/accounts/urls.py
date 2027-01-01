from django.urls import include, path

from . import views

urlpatterns = [
    # Before allauth, whose page at this address would let the user set a password.
    path("password/set/", views.NoPasswordView.as_view(), name="account_set_password"),
    path("", include("allauth.urls")),
    path("profile/", views.UserProfileView.as_view(), name="profile"),
    path(
        "active-group/",
        views.ActiveGroupView.as_view(),
        name="active_group",
    ),
    path("first-login/", views.FirstLoginView.as_view(), name="first_login"),
    path("invitations/", views.InvitationsView.as_view(), name="invitations"),
    path(
        "invitations/<int:pk>/cancel/",
        views.InvitationCancelView.as_view(),
        name="invitation_cancel",
    ),
    path(
        "invitations/accept/<str:token>/",
        views.InvitationAcceptView.as_view(),
        name="invitation_accept",
    ),
]
