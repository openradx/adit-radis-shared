from django.urls import path
from django.views.generic import TemplateView

from adit_radis_shared.common.views import BroadcastView

from .views import (
    AsyncExampleClassView,
    ExampleComponentsView,
    ExampleCustomPaginationView,
    ExampleTableHeadingView,
    HomeView,
    UpdatePreferencesView,
    admin_section,
    example_action,
    example_background_task_view,
    example_date_input,
    example_messages,
    health,
)

urlpatterns = [
    path("health/", health, name="health"),
    path("", HomeView.as_view(), name="home"),
    path("update-preferences/", UpdatePreferencesView.as_view()),
    path("admin-section/", admin_section, name="admin_section"),
    path("admin-section/broadcast/", BroadcastView.as_view(), name="broadcast"),
    path(
        "examples/",
        TemplateView.as_view(template_name="example_app/example_list.html"),
        name="example_list",
    ),
    path(
        "examples/messages/",
        example_messages,
        name="example_messages",
    ),
    path(
        "examples/date-input/",
        example_date_input,
        name="example_date_input",
    ),
    path(
        "examples/toasts/",
        TemplateView.as_view(template_name="example_app/example_toasts.html"),
        name="example_toasts",
    ),
    path(
        "examples/async-class-view/",
        AsyncExampleClassView.as_view(),
        name="example_async_class_view",
    ),
    path(
        "examples/example-background-task/",
        example_background_task_view,
        name="example_background_task",
    ),
    path(
        "examples/page-heading/",
        TemplateView.as_view(template_name="example_app/example_page_heading.html"),
        name="example_page_heading",
    ),
    path(
        "examples/table-heading/",
        ExampleTableHeadingView.as_view(),
        name="example_table_heading",
    ),
    path(
        "examples/custom-pagination/",
        ExampleCustomPaginationView.as_view(),
        name="example_custom_pagination",
    ),
    path(
        "examples/components/",
        ExampleComponentsView.as_view(),
        name="example_components",
    ),
    path(
        "examples/components/help/",
        TemplateView.as_view(template_name="example_app/_example_components_help.html"),
        name="example_components_help",
    ),
    path(
        "examples/components/static-dialog/",
        TemplateView.as_view(template_name="example_app/_example_static_dialog.html"),
        name="example_static_dialog",
    ),
    path("examples/components/action/", example_action, name="example_action"),
    *[
        path(
            f"examples/components/{action.replace('_', '/<int:pk>/')}/",
            example_action,
            name=f"example_{action}",
        )
        for action in (
            "job_verify",
            "job_delete",
            "job_cancel",
            "job_resume",
            "job_retry",
            "job_restart",
            "task_delete",
            "task_reset",
            "task_kill",
        )
    ],
]
