from django.urls import include, path

from . import views

urlpatterns = [
    # Before allauth, whose pages at these addresses would let users put the address of
    # someone else on their account.
    path("email/", views.not_available, name="account_email"),
    path("confirm-email/<str:key>/", views.not_available, name="account_confirm_email"),
    path("", include("allauth.urls")),
    path("profile/", views.UserProfileView.as_view(), name="profile"),
    path(
        "active-group/",
        views.ActiveGroupView.as_view(),
        name="active_group",
    ),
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
