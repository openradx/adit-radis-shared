import logging
from copy import copy, deepcopy
from datetime import date, datetime, time
from typing import Any, Literal

from django import forms
from django.conf import settings
from django.contrib.sites.models import Site
from django.forms import BoundField
from django.http import HttpRequest, QueryDict
from django.template import Library
from django.template.defaultfilters import join
from django.utils.html import conditional_escape
from django.utils.safestring import mark_safe
from django_cotton.templatetags import Attrs

logger = logging.getLogger(__name__)

register = Library()


@register.filter
def access_item(d: dict, key: str) -> Any:
    return d.get(key, "")


@register.simple_tag(takes_context=True)
def base_url(context: dict[str, Any]) -> str:
    """Get the base URL of the current site."""
    site = Site.objects.get_current()

    # Requires django.template.context_processors.request
    protocol: Literal["http", "https"]
    request: HttpRequest | None = context.get("request")
    if request:
        protocol = "https" if request.is_secure() else "http"
    else:
        protocol = "https" if settings.ENVIRONMENT == "production" else "http"

    return f"{protocol}://{site.domain}"


@register.inclusion_tag("common/_bootstrap_icon.html")
def bootstrap_icon(icon_name: str, size: int = 16):
    return {"icon_name": icon_name, "size": size}


@register.simple_tag(takes_context=True)
def url_replace(context: dict[str, Any], field: str, value: Any) -> str:
    dict_ = context["request"].GET.copy()
    dict_[field] = value
    return dict_.urlencode()


@register.filter(is_safe=True, needs_autoescape=True)
def join_if_list(value: Any, arg: str, autoescape=True) -> Any:
    if isinstance(value, list):
        return join(value, arg, autoescape)

    return value


@register.simple_tag
def combine_datetime(date: date, time: time) -> datetime:
    return datetime.combine(date, time)


@register.filter
def alert_class(tag: str) -> str:
    tag_map = {
        "info": "alert-info",
        "success": "alert-success",
        "warning": "alert-warning",
        "error": "alert-danger",
    }
    return tag_map.get(tag, "alert-secondary")


@register.filter
def message_symbol(tag: str) -> str:
    tag_map = {
        "info": "info",
        "success": "success",
        "warning": "warning",
        "error": "error",
    }
    return tag_map.get(tag, "bug")


@register.simple_tag
def other_params(params: QueryDict, *names: str) -> list[tuple[str, str]]:
    """The names and values of all request parameters except for those with the given names.

    A template can't read them itself, as ``request.GET.lists`` is the parameter called "lists" if
    there is one.
    """
    return [
        (name, value) for name, values in params.lists() if name not in names for value in values
    ]


@register.filter
def control_type(field: BoundField) -> Literal["checkbox", "select", "input"]:
    """The kind of control that a form field is rendered as.

    Unlike the ``widget_type`` of Django, it also recognizes subclasses of a widget.
    """
    widget = field.field.widget
    if isinstance(widget, forms.CheckboxInput):
        return "checkbox"
    if isinstance(widget, forms.Select):
        return "select"
    return "input"


@register.filter
def without_invalid_data(field: BoundField) -> BoundField:
    """The field as in an empty form if its data is invalid, so without the data and the errors."""
    if not field.errors:
        return field
    form = copy(field.form)
    form.is_bound = False
    form.full_clean()  # Resets the errors
    return type(field)(form, field.field, field.name)


@register.simple_tag
def with_attrs(field: BoundField, attrs: Attrs, *css_classes: str | None) -> BoundField:
    """A copy of a form field whose widget has additional attributes.

    Args:
        field: The form field, which stays unchanged.
        attrs: The ``attrs`` of a Cotton component.
        css_classes: Added to the classes that the widget already has. Empty ones are ignored.
    """
    widget = deepcopy(field.field.widget)

    # The attributes that the component declares are not meant for the widget
    for name, value in attrs.attrs_dict().items():
        if value is None:
            value = False
        elif not isinstance(value, bool):
            # Text that is already safe may still contain the quote that ends an attribute
            value = mark_safe(conditional_escape(value).replace('"', "&quot;"))
        if name == "type" and isinstance(widget, forms.widgets.Input):
            # Django does not render the type of an input from its attributes
            if isinstance(value, str):
                widget.input_type = value
        else:
            widget.attrs[name] = value

    classes = [widget.attrs.get("class"), *css_classes]
    if css_class := " ".join(name for name in classes if name):
        widget.attrs["class"] = css_class

    # A deep copy of the field would reset choices that were set on the widget
    form_field = copy(field.field)
    form_field.widget = widget
    return type(field)(field.form, form_field, field.name)
