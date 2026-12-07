import json

from django import forms
from django.urls import reverse
from unittest.mock import patch

import pytest
from demo.apps import MyHandler
from strategy_field.utils import fqn
from testutils.factories import FieldDefinitionFactory

from hope_flex_fields.models import FieldDefinition

pytestmark = [pytest.mark.admin, pytest.mark.smoke, pytest.mark.django_db]


@pytest.fixture
def record(db):
    return FieldDefinitionFactory(
        name="IntField",
        field_type=forms.IntegerField,
        attrs={"min_value": 1, "required": True},
        regex=".*",
        validation="true",
    )


def test_field_test(app, record):
    url = reverse("admin:hope_flex_fields_fielddefinition_test", args=[record.pk])
    res = app.get(url)
    res.forms["test"]["IntField"] = ""
    res = res.forms["test"].submit()
    messages = [s.message for s in res.context["messages"]]
    assert messages == ["Please correct the errors below"]

    res.forms["test"]["IntField"] = "1"
    res = res.forms["test"].submit()
    messages = [s.message for s in res.context["messages"]]
    assert messages == ["Valid"]


def test_fields_create(app, record):
    url = reverse("admin:hope_flex_fields_fielddefinition_add")
    res = app.get(url)
    form = res.forms["fielddefinition_form"]
    form["name"] = "int"
    form["field_type"] = fqn(forms.ChoiceField)
    res = form.submit()
    assert res.status_code == 302
    obj: FieldDefinition = FieldDefinition.objects.get(name="int")
    assert obj.attributes == {"choices": [], "required": False, "help_text": ""}


def test_fields_create_and_update(app, record):
    url = reverse("admin:hope_flex_fields_fielddefinition_add")
    res = app.get(url)
    form = res.forms["fielddefinition_form"]
    form["name"] = "Int"
    form["field_type"] = fqn(forms.IntegerField)
    res = form.submit("_continue").follow()
    res = res.click("Configure")
    form = res.forms["config-form"]
    assert json.loads(form["fld-attrs"].value) == {
        "max_value": None,
        "min_value": None,
        "step_size": None,
        "required": False,
        "help_text": "",
    }

    form["fld-attrs"] = json.dumps({"max_value": 1, "min_value": 10, "required": False, "help_text": ""})
    res = form.submit().follow()

    obj: FieldDefinition = FieldDefinition.objects.get(name="Int")
    assert obj.attrs == {
        "max_value": 1,
        "min_value": 10,
        "required": False,
        "help_text": "",
        "step_size": None,
    }


def test_fields_change_type(app, record):
    url = reverse("admin:hope_flex_fields_fielddefinition_change", args=[record.pk])
    res = app.get(url)
    form = res.forms["fielddefinition_form"]
    form["name"] = "Char"
    form["field_type"] = fqn(forms.CharField)
    res = form.submit("_continue")
    assert res.status_code == 302
    record.refresh_from_db()
    assert record.attributes == {
        "empty_value": "",
        "strip": True,
        "max_length": None,
        "min_length": None,
        "required": False,
        "help_text": "",
    }


def test_fields_update_legacy_label(app):
    record = FieldDefinitionFactory(field_type=forms.IntegerField, attrs={"label": 123})
    original_attrs = record.attrs
    url = reverse("admin:hope_flex_fields_fielddefinition_change", args=[record.pk])
    form = app.get(url).forms["fielddefinition_form"]
    form["description"] = "Updated description"

    res = form.submit("_continue")

    assert res.status_code == 302
    record.refresh_from_db()
    assert record.description == "Updated description"
    assert record.attrs == original_attrs


@pytest.mark.parametrize(
    ("attrs", "error"),
    [
        ("{", "Enter a valid JSON."),
        ('"{}"', "Attributes must be a JSON object."),
    ],
)
def test_configure_rejects_invalid_json(app, record, attrs: str, error: str):
    original_attrs = record.attrs
    url = reverse("admin:hope_flex_fields_fielddefinition_configure", args=[record.pk])
    form = app.get(url).forms["config-form"]
    form["fld-attrs"] = attrs

    res = form.submit()

    assert res.context["form1"].errors["attrs"] == [error]
    record.refresh_from_db()
    assert record.attrs == original_attrs


def test_configure_rejects_invalid_label(app, record):
    original_attrs = record.attrs
    url = reverse("admin:hope_flex_fields_fielddefinition_configure", args=[record.pk])
    form = app.get(url).forms["config-form"]
    form["fld-attrs"] = json.dumps(original_attrs | {"label": 123})

    res = form.submit()

    assert res.context["form1"].non_field_errors() == ["Label must be a string or null."]
    record.refresh_from_db()
    assert record.attrs == original_attrs


@pytest.mark.parametrize(
    ("valid", "strategy_error"),
    [
        (True, False),
        (False, False),
        (True, True),
    ],
    ids=["commit", "rollback", "strategy-error"],
)
def test_configure_strategy(app, mocked_responses, valid: bool, strategy_error: bool):
    mocked_responses.add(
        mocked_responses.GET,
        "http://test.org/data/",
        json={} if strategy_error else {"choices": ["a", "b"]},
    )
    record = FieldDefinitionFactory(
        field_type=forms.ChoiceField,
        attrs={"required": False},
        attributes_strategy=fqn(MyHandler),
        strategy_config={"url": "http://test.org/old/"},
    )
    record.validated = not valid or strategy_error
    record.save(update_fields=["validated"])
    record.refresh_from_db()
    original_attrs = record.attrs
    original_config = record.strategy_config
    attrs = {"required": True}
    if not valid:
        attrs["invalid_attr"] = True

    url = reverse("admin:hope_flex_fields_fielddefinition_configure", args=[record.pk])
    form = app.get(url).forms["config-form"]
    form["fld-attrs"] = json.dumps(attrs)
    form["stg-url"] = "http://test.org/new/"

    res = form.submit()
    record.refresh_from_db()

    if valid:
        assert res.status_code == 302
        assert record.attrs == original_attrs | attrs
        assert record.strategy_config == {"url": "http://test.org/new/"}
        assert record.validated == (not strategy_error)
    else:
        assert "Field definition cannot be validated:" in res.context["form1"].non_field_errors()[0]
        assert record.attrs == original_attrs
        assert record.strategy_config == original_config
        assert record.validated is True


def test_test_method_exception_handling(app):
    fd = FieldDefinitionFactory(
        name="ExceptionField", field_type=forms.IntegerField, attrs={"invalid_attr": "invalid_value"}
    )

    url = reverse("admin:hope_flex_fields_fielddefinition_test", args=[fd.pk])

    with patch.object(fd, "get_field", side_effect=Exception("Test exception")):
        res = app.get(url)
        assert res.status_code == 200
        assert "test" in res.forms
