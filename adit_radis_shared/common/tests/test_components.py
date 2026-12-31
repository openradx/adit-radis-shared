"""Tests for the Cotton components in ``common/templates/cotton``."""

from collections.abc import Callable
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlencode

import pytest
from django import forms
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
        request = rf.get(context.pop("url", "/"))
        request.user = context.pop("user", AnonymousUser())
        # Templates from a string bypass the loader that compiles the Cotton syntax
        template = engines["django"].from_string(CottonCompiler().process(source))
        return template.render(context, request)

    return _render


@pytest.mark.parametrize("path", sorted(COMPONENTS_DIR.glob("*.html")), ids=lambda p: p.stem)
def test_component_declares_its_attributes(path: Path):
    # Undeclared attributes fall back to page variables of the same name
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


class CustomSelect(forms.Select):
    pass


class SampleForm(forms.Form):
    name = forms.CharField(
        help_text="Your <b>full</b> name",
        widget=forms.TextInput(attrs={"class": "own", "autocomplete": "name"}),
    )
    color = forms.ChoiceField(choices=[("r", "Red"), ("g", "Green")], widget=CustomSelect)
    active = forms.BooleanField(required=False)
    secret = forms.IntegerField(widget=forms.HiddenInput)

    def clean(self) -> None:
        raise forms.ValidationError("<i>Form</i> error")


def test_form_field_connects_label_and_help_text_to_the_control(render: Render):
    html = render("<c-form-field :field='form.name' />", form=SampleForm())

    [control] = find_all(html, "input")
    assert find_all(html, "label")[0]["for"] == control["id"] == "id_name"
    assert control["aria-describedby"] == "id_name_helptext"
    assert 'id="id_name_helptext"' in html
    assert "Your <b>full</b> name" in html
    assert "aria-invalid" not in control
    assert "is-invalid" not in html


def test_form_field_shows_the_errors(render: Render):
    html = render("<c-form-field :field='form.name' />", form=SampleForm({}))

    [control] = find_all(html, "input")
    assert control["aria-invalid"] == "true"
    assert control["aria-describedby"] == "id_name_helptext id_name_error"
    assert 'id="id_name_error"' in html
    assert "This field is required." in html
    assert (control["class"] or "").split() == ["own", "form-control", "is-invalid"]


def test_form_field_shows_details_only_behind_an_error(render: Render):
    source = (
        "<c-form-field :field='form.name'><c-slot name='details'><i>D</i></c-slot></c-form-field>"
    )

    assert "This field is required. <i>D</i></div>" in render(source, form=SampleForm({}))
    assert "<i>D</i>" not in render(source, form=SampleForm())


@pytest.mark.parametrize(
    "name,tag,css_class",
    [
        ("name", "input", "own form-control"),
        ("color", "select", "form-select"),
        ("active", "input", "form-check-input"),
    ],
)
def test_form_field_styles_each_kind_of_control(
    render: Render, name: str, tag: str, css_class: str
):
    html = render("<c-form-field :field='field' />", field=SampleForm()[name])

    [control] = find_all(html, tag)
    assert control["class"] == css_class
    assert len(find_all(html, "label")) == 1


def test_form_field_passes_other_attributes_to_the_control(render: Render):
    html = render(
        "<c-form-field :field='form.color' class='form-select-sm' x-init='init($el)'"
        " ::disabled='locked' :multiple='False' :title='None' :autofocus='True'"
        " @change=\"onChange('x')\" />",
        form=SampleForm({"color": "g"}),
    )

    [control] = find_all(html, "select")
    assert control["class"] == "form-select form-select-sm"
    assert control["x-init"] == "init($el)"
    assert control[":disabled"] == "locked"
    assert control["@change"] == "onChange('x')"
    assert control["autofocus"] is None
    assert not {"field", "multiple", "title"} & control.keys()
    assert [option["value"] for option in find_all(html, "option") if "selected" in option] == ["g"]


@pytest.mark.parametrize("source", [":placeholder='text'", "placeholder='{{ text }}'"])
@pytest.mark.parametrize("text", ['"><script>x</script>', "a & 'b'"])
def test_form_field_escapes_attributes(render: Render, source: str, text: str):
    html = render(f"<c-form-field :field='form.name' {source} />", form=SampleForm(), text=text)

    assert find_all(html, "input")[0]["placeholder"] == text
    assert not find_all(html, "script")


def test_form_field_keeps_quotes_inside_of_an_attribute(render: Render):
    html = render(
        """<c-form-field :field='form.name' x-data='{"a": "{{ value }}"}' />""",
        form=SampleForm(),
        value="b",
    )

    assert find_all(html, "input")[0]["x-data"] == '{"a": "b"}'


def test_form_field_changes_the_type_of_an_input(render: Render):
    html = render("<c-form-field :field='form.name' type='date' />", form=SampleForm())

    assert html.count("type=") == 1
    assert find_all(html, "input")[0]["type"] == "date"


def test_form_field_keeps_the_type_of_an_input_without_a_value(render: Render):
    html = render("<c-form-field :field='form.name' :type='None' />", form=SampleForm())

    assert find_all(html, "input")[0]["type"] == "text"


def test_form_field_label_follows_a_custom_id(render: Render):
    html = render("<c-form-field :field='form.name' id='other' />", form=SampleForm())

    assert find_all(html, "input")[0]["id"] == find_all(html, "label")[0]["for"] == "other"


def test_form_field_can_hide_the_errors(render: Render):
    html = render(
        "<c-form-field :field='form.name' :show-errors='False' />", form=SampleForm({"name": ""})
    )

    [control] = find_all(html, "input")
    assert "is-invalid" in (control["class"] or "")
    assert control["aria-describedby"] == "id_name_helptext id_name_error"
    # The class would show the element despite the hidden attribute
    [error] = [div for div in find_all(html, "div") if div.get("id") == "id_name_error"]
    assert error == {"id": "id_name_error", "hidden": None}
    assert "show-errors" not in html


def test_form_field_can_leave_out_the_label(render: Render):
    html = render("<c-form-field :field='form.name' :show-label='False' />", form=SampleForm())

    assert not find_all(html, "label")
    assert find_all(html, "input")[0]["id"] == "id_name"


def test_form_field_attaches_a_button_to_the_control(render: Render):
    html = render(
        "<c-form-field :field='form.name'><c-slot name='append'><button>Go</button></c-slot>"
        "</c-form-field>",
        form=SampleForm({"name": ""}),
    )

    group = html[html.index('<div class="input-group has-validation">') :]
    assert group.index("<input") < group.index("<button>Go</button>") < group.index("required.")
    assert "input-group" not in render("<c-form-field :field='form.name' />", form=SampleForm())


def test_form_field_marks_required_fields(render: Render):
    html = render("<c-form-fields :form='form' />", form=SampleForm())

    assert 'Name<span aria-hidden="true">*</span>' in html
    assert html.count("*</span>") == 2


@pytest.mark.parametrize(
    "name,css_class",
    [
        ("name", "own form-control form-control-sm x"),
        ("color", "form-select form-select-sm x"),
        ("active", "form-check-input x"),
    ],
)
def test_form_control_renders_only_the_control(render: Render, name: str, css_class: str):
    html = render("<c-form-control :field='field' small class='x' />", field=SampleForm()[name])

    [control] = find_all(html, "select" if name == "color" else "input")
    assert control["class"] == css_class
    assert "small" not in control
    assert not find_all(html, "label")
    assert not find_all(html, "div")


def test_form_control_unstyled_has_no_framework_classes(render: Render):
    html = render(
        "<c-form-control :field='form.name' unstyled class='knob' />", form=SampleForm({"name": ""})
    )

    assert [control["class"] for control in find_all(html, "input")] == ["own knob"]


def test_form_field_has_no_ids_without_auto_id(render: Render):
    html = render("<c-form-field :field='form.name' />", form=SampleForm({}, auto_id=False))

    assert "This field is required." in html
    assert " id=" not in html


def test_form_field_leaves_the_form_unchanged(render: Render):
    form = SampleForm()
    source = "<c-form-field :field='form.name' class='x' placeholder='y' />"

    assert render(source, form=form) == render(source, form=form)
    assert form.fields["name"].widget.attrs == {"class": "own", "autocomplete": "name"}


def test_form_field_keeps_choices_that_were_set_on_the_widget(render: Render):
    form = SampleForm()
    form.fields["color"].widget.choices = [("b", "Blue")]

    html = render("<c-form-field :field='form.color' />", form=form)

    assert [option["value"] for option in find_all(html, "option")] == ["b"]


def test_form_fields_renders_every_field_and_the_other_errors(render: Render):
    html = render("<c-form-fields :form='form' />", form=SampleForm({"name": "x", "color": "r"}))

    controls = [*find_all(html, "input"), *find_all(html, "select")]
    assert {control["name"] for control in controls} == {"name", "color", "active", "secret"}
    assert len(find_all(html, "label")) == 3
    assert html.index('role="alert"') < html.index('id="id_name"')
    assert "&lt;i&gt;Form&lt;/i&gt; error" in html
    assert "(Hidden field secret) This field is required." in html


def test_form_errors_renders_nothing_without_errors(render: Render):
    assert not render("<c-form-errors :form='form' />", form=SampleForm()).strip()


class SampleFilterForm(forms.Form):
    status = forms.ChoiceField(choices=[("", "All"), ("PE", "Pending")], required=False)
    name = forms.CharField(required=False)
    number = forms.IntegerField(required=False)


def get_hidden_inputs(html: str) -> list[tuple[str | None, str | None]]:
    inputs = find_all(html, "input")
    return [(i["name"], i["value"]) for i in inputs if i["type"] == "hidden"]


def test_filter_form_submits_the_field_with_get(render: Render):
    html = render("<c-filter-form :field='form.status' />", form=SampleFilterForm({"status": "PE"}))

    [form] = find_all(html, "form")
    assert form == {"method": "get"}
    [control] = find_all(html, "select")
    assert control["name"] == "status"
    assert control["class"] == "form-select form-select-sm"
    assert find_all(html, "label")[0]["for"] == control["id"]
    assert [o["value"] for o in find_all(html, "option") if "selected" in o] == ["PE"]
    assert ">Filter</button>" in html


def test_filter_form_passes_other_attributes_to_the_control(render: Render):
    html = render(
        "<c-filter-form :field='form.name' button='Search' placeholder='Name' />",
        form=SampleFilterForm(),
    )

    [control] = find_all(html, "input")
    assert control["placeholder"] == "Name"
    assert control["class"] == "form-control form-control-sm"
    assert not {"button", "field"} & control.keys()
    assert ">Search</button>" in html


def test_filter_form_keeps_the_other_params(render: Render):
    html = render(
        "<c-filter-form :field='form.status' />",
        form=SampleFilterForm(),
        url="/?all=1&sort=-id&status=PE&page=3&tag=a&tag=b&lists=x&empty=",
    )

    assert get_hidden_inputs(html) == [
        ("all", "1"),
        ("sort", "-id"),
        ("tag", "a"),
        ("tag", "b"),
        ("lists", "x"),
        ("empty", ""),
    ]


@pytest.mark.parametrize("text", ['"><script>x</script>', "{{ secret }}", "{% now 'Y' %}", "&lt;"])
def test_filter_form_renders_params_as_plain_text(render: Render, text: str):
    html = render(
        "<c-filter-form :field='form.status' />",
        form=SampleFilterForm(),
        url="/?" + urlencode({text: text}),
        secret="from-context",
    )

    assert get_hidden_inputs(html) == [(text, text)]
    assert not find_all(html, "script")


@pytest.mark.parametrize("name", ["status", "number"])
def test_filter_form_shows_the_default_of_an_invalid_field(render: Render, name: str):
    form = SampleFilterForm({"status": "XX", "number": "x"})
    html = render(f"<c-filter-form :field='form.{name}' />", form=form)

    [control] = find_all(html, "select" if name == "status" else "input")
    assert control["name"] == name
    assert "is-invalid" not in (control["class"] or "")
    assert not {"aria-invalid", "aria-describedby", "value"} & control.keys()
    assert [o["value"] for o in find_all(html, "option") if "selected" in o] in ([], [""])
    assert form[name].errors


def test_table_heading_filters_by_a_field(render: Render):
    html = render(
        "<c-table-heading :filter-field='form.status' />", form=SampleFilterForm({"status": "PE"})
    )

    [control] = find_all(html, "select")
    assert control["name"] == "status"
    assert [o["value"] for o in find_all(html, "option") if "selected" in o] == ["PE"]
    assert "Invalid filter" not in html


def test_table_heading_tells_that_an_invalid_filter_was_reset(render: Render):
    html = render(
        "<c-table-heading :filter-field='form.status' />", form=SampleFilterForm({"status": "XX"})
    )

    assert html.index("</form>") < html.index("Invalid filter, reset to default.")


def test_table_heading_has_no_filter_by_default(render: Render):
    html = render("<c-table-heading />", filter_field=SampleFilterForm({"status": "XX"})["status"])

    assert not find_all(html, "form")
    assert "Invalid filter" not in html
