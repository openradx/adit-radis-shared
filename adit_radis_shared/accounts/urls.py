from django.urls import include, path

from . import views

urlpatterns = [
    # Before allauth, whose page at this address would let the user set a password.
    path("password/set/", views.NoPasswordView.as_view(), name="account_set_password"),
    # Before allauth, whose pages at these addresses would let users put the address of
    # someone else on their account.
    path("email/", views.not_available, name="account_email"),
    path("confirm-email/<str:key>/", views.not_available, name="account_confirm_email"),
    # Before allauth, whose page at this address would let users connect another login with
    # their account.
    path("3rdparty/", views.not_available, name="socialaccount_connections"),
    # Before allauth, whose views end in a server error when the provider can't be reached.
    path("oidc/<str:provider_id>/login/", views.provider_login, name="openid_connect_login"),
    path(
        "oidc/<str:provider_id>/login/callback/",
        views.provider_callback,
        name="openid_connect_callback",
    ),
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
