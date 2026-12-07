from django import forms
from django.core.exceptions import ValidationError
from unittest.mock import patch

import pytest
from testutils.factories import FlexFieldFactory

pytestmark = pytest.mark.django_db


def test_validate_attrs_with_exception(db):
    from hope_flex_fields.models import FieldDefinition, FlexField  # noqa

    fd = FieldDefinition(name="ExceptionField", field_type=forms.IntegerField, attrs={"invalid_attr": "invalid_value"})
    flexfield = FlexField(definition=fd, name="exception_field", fieldset_id=1)

    with patch.object(flexfield, "get_field", side_effect=Exception("Field creation error")):
        with pytest.raises(ValidationError) as exc_info:
            flexfield.validate_attrs()
        assert "Field creation error" in str(exc_info.value)


def test_get_field_with_exception(db):
    from hope_flex_fields.models import FieldDefinition, FlexField  # noqa
    from hope_flex_fields.exceptions import FlexFieldCreationError  # noqa

    fd = FieldDefinition(name="ExceptionField", field_type=forms.IntegerField, attrs={"invalid_attr": "invalid_value"})
    flexfield = FlexField(definition=fd, name="exception_field", fieldset_id=1)

    with patch("hope_flex_fields.models.flexfield.type", side_effect=Exception("Type creation error")):
        with pytest.raises(FlexFieldCreationError) as exc_info:
            flexfield.get_field()
        assert "Error creating field for FlexField exception_field" in str(exc_info.value)


@pytest.mark.parametrize("attrs", ["{}", [], None, 0, 1.5, False])
def test_full_clean_rejects_non_mapping(attrs: object):
    flexfield = FlexFieldFactory(definition__field_type=forms.CharField)
    flexfield.attrs = attrs

    with pytest.raises(ValidationError, match="Attributes must be a JSON object"):
        flexfield.full_clean()


@pytest.mark.parametrize("label", [123, False])
def test_full_clean_rejects_invalid_label(label: object):
    flexfield = FlexFieldFactory(definition__field_type=forms.CharField, attrs={"label": label})

    with pytest.raises(ValidationError, match="Label must be a string or null"):
        flexfield.full_clean()


@pytest.mark.parametrize("label", [None, "Document number"])
def test_full_clean_accepts_label(label: str | None):
    flexfield = FlexFieldFactory(definition__field_type=forms.CharField, attrs={"label": label})
    flexfield.full_clean()
