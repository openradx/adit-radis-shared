"""Tests for the Cotton components in ``common/templates/cotton``."""

from collections.abc import Callable
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from django.contrib.auth.models import AnonymousUser
from django.template import engines
from django.test import RequestFactory
from django.urls import NoReverseMatch, reverse
from django_cotton.compiler_regex import CottonCompiler

from adit_radis_shared.accounts.factories import AdminUserFactory, UserFactory

COMPONENTS_DIR = Path(__file__).parent.parent / "templates" / "cotton"

JOB_ACTIONS = ("verify", "delete", "cancel", "resume", "retry", "restart")
TASK_ACTIONS = ("delete", "reset", "kill")

Render = Callable[..., str]


class ElementCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.elements: list[tuple[str, dict[str, str | None]]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.elements.append((tag, dict(attrs)))


def find_all(html: str, tag: str) -> list[dict[str, str | None]]:
    collector = ElementCollector()
    collector.feed(html)
    return [attrs for name, attrs in collector.elements if name == tag]


@pytest.fixture
def render(rf: RequestFactory) -> Render:
    def _render(source: str, **context: Any) -> str:
        request = rf.get("/")
        request.user = context.pop("user", AnonymousUser())
        # Templates from a string bypass the loader that compiles the Cotton syntax
        template = engines["django"].from_string(CottonCompiler().process(source))
        return template.render(context, request)

    return _render


@pytest.mark.parametrize("path", sorted(COMPONENTS_DIR.glob("*.html")), ids=lambda p: p.stem)
def test_component_declares_its_attributes(path: Path):
    # Undeclared attributes fall back to page variables of the same name and are put
    # unescaped into {{ attrs }}
    assert "<c-vars " in path.read_text()


@pytest.mark.parametrize("name", ["page-heading", "table-heading"])
def test_heading_ignores_page_variables(render: Render, name: str):
    html = render(f"<c-{name} />", title="page title", left="page left", right="page right")

    assert "page " not in html


@pytest.mark.parametrize("name", ["page-heading", "table-heading"])
def test_heading_renders_slots(render: Render, name: str):
    html = render(
        f"<c-{name}><c-slot name='title'>A <small>title</small></c-slot>"
        f"<c-slot name='left'><i>L</i></c-slot><c-slot name='right'><b>R</b></c-slot></c-{name}>"
    )

    assert "A <small>title</small>" in html
    assert html.index("<i>L</i>") < html.index("<b>R</b>")


def test_detail_row_escapes_the_value(render: Render):
    html = render("<c-detail-row label='Name'>{{ name }}</c-detail-row>", name="<b>x</b>")

    assert "Name</dt>" in html
    assert "&lt;b&gt;x&lt;/b&gt;" in html


def test_action_button_posts_without_confirmation_by_default(render: Render):
    html = render("<c-action-button url='/delete/'>Delete</c-action-button>")

    [form] = find_all(html, "form")
    assert form["action"] == "/delete/"
    assert form["method"] == "post"
    assert "onsubmit" not in form
    assert find_all(html, "input")[0]["name"] == "csrfmiddlewaretoken"


@pytest.mark.parametrize("name", ["`x`", "${alert(1)}", "O'Neil", '"><script>x</script>'])
def test_action_button_keeps_the_question_out_of_the_script(render: Render, name: str):
    html = render(
        "<c-action-button url='/' confirm=\"Delete '{{ name }}'?\">Delete</c-action-button>",
        name=name,
    )

    [form] = find_all(html, "form")
    assert form["data-confirm"] == f"Delete '{name}'?"
    assert form["onsubmit"] == "return confirm(this.dataset.confirm)"
    assert not find_all(html, "script")


def test_action_button_passes_other_attributes_to_the_button(render: Render):
    html = render(
        "<c-action-button url='/' variant='danger' class='btn-sm' icon='trash'"
        " aria-label='Delete {{ name }}' />",
        name='"x"',
    )

    [button] = find_all(html, "button")
    assert button["class"] == "btn btn-danger btn-sm"
    assert button["aria-label"] == 'Delete "x"'
    assert len(find_all(html, "svg")) == 1


def test_dialog_is_closable_and_not_static_by_default(render: Render):
    html = render("<c-dialog title='Help'><p>Body</p></c-dialog>")

    # common.js looks for this element and attribute
    [content] = [div for div in find_all(html, "div") if div.get("class") == "modal-content"]
    assert "data-dialog-static" not in content
    assert find_all(html, "button")[0]["data-bs-dismiss"] == "modal"
    assert "<p>Body</p>" in html


def test_dialog_can_be_static_and_not_closable(render: Render):
    html = render("<c-dialog title='Edit' static :closable='False'>Body</c-dialog>")

    [content] = [div for div in find_all(html, "div") if div.get("class") == "modal-content"]
    assert "data-dialog-static" in content
    assert not find_all(html, "button")


def test_help_button_targets_the_dialog(render: Render):
    [button] = find_all(render("<c-help-button url='/help/' />"), "button")

    assert button["hx-get"] == "/help/"
    assert button["hx-target"] == "#htmx-dialog"


def make_job(**kwargs: bool) -> SimpleNamespace:
    flags = {f"is_{name}": True for name in ("deletable", "cancelable", "resumable", "retriable")}
    return SimpleNamespace(
        pk=7, **{**flags, "is_verified": False, "is_restartable": True, **kwargs}
    )


def get_actions(html: str) -> list[str | None]:
    return [form["action"] for form in find_all(html, "form")]


@pytest.mark.django_db
def test_job_actions_shows_all_actions_to_staff(render: Render):
    html = render(
        "<c-job-actions prefix='example' :job='job' />", job=make_job(), user=AdminUserFactory()
    )

    assert get_actions(html) == [reverse(f"example_job_{name}", args=[7]) for name in JOB_ACTIONS]


@pytest.mark.django_db
def test_job_actions_hides_verify_and_restart_from_other_users(render: Render):
    html = render(
        "<c-job-actions prefix='example' :job='job' />", job=make_job(), user=UserFactory()
    )

    assert get_actions(html) == [
        reverse(f"example_job_{name}", args=[7]) for name in ("delete", "cancel", "resume", "retry")
    ]


@pytest.mark.django_db
def test_job_actions_depend_on_the_job(render: Render):
    job = make_job(
        is_verified=True,
        is_deletable=False,
        is_cancelable=True,
        is_resumable=False,
        is_retriable=False,
        is_restartable=False,
    )
    html = render("<c-job-actions prefix='example' :job='job' />", job=job, user=AdminUserFactory())

    assert get_actions(html) == [reverse("example_job_cancel", args=[7])]


def test_job_actions_fail_with_an_unknown_prefix(render: Render):
    # Otherwise the buttons would post to the current page
    with pytest.raises(NoReverseMatch):
        render("<c-job-actions prefix='unknown' :job='job' />", job=make_job())


@pytest.mark.django_db
def test_task_actions_show_kill_only_to_staff(render: Render):
    task = SimpleNamespace(pk=7, is_deletable=True, is_resettable=True, is_killable=True)
    source = "<c-task-actions prefix='example' :task='task' />"
    urls = [reverse(f"example_task_{name}", args=[7]) for name in TASK_ACTIONS]

    assert get_actions(render(source, task=task, user=AdminUserFactory())) == urls
    assert get_actions(render(source, task=task, user=UserFactory())) == urls[:2]


@pytest.mark.django_db
def test_task_actions_work_without_a_kill_action(render: Render):
    # RADIS tasks cannot be killed
    task = SimpleNamespace(pk=7, is_deletable=False, is_resettable=True)
    html = render(
        "<c-task-actions prefix='example' :task='task' />", task=task, user=AdminUserFactory()
    )

    assert get_actions(html) == [reverse("example_task_reset", args=[7])]
