from pathlib import Path

from django import forms
from django.contrib import messages
from django.contrib.admin import ModelAdmin, TabularInline, register
from django.core.exceptions import ValidationError
from django.http import FileResponse
from django.shortcuts import render
from django.utils.deconstruct import deconstructible
from django.utils.text import slugify
from django.utils.translation import gettext_lazy as _

from admin_extra_buttons.decorators import button
from admin_extra_buttons.mixins import ExtraButtonsMixin

from ..fields import IdentityField
from ..file_handlers import HANDLERS
from ..forms import DataCheckerFieldsetForm
from ..models import DataChecker, DataCheckerFieldset, Fieldset
from ..models.datachecker import create_xls_importer


@deconstructible
class ValidatableFileValidator:
    error_messages = {
        "invalid_file": _("Unsupported file format '%s'"),
    }

    def __call__(self, f):
        if Path(f.name).suffix not in HANDLERS:
            raise ValidationError(self.error_messages["invalid_file"] % Path(f.name).suffix)


class FileForm(forms.Form):
    include_success = forms.BooleanField(required=False)
    fail_if_alien = forms.BooleanField(required=False)
    file = forms.FileField(
        validators=[
            ValidatableFileValidator(),
        ]
    )


class DataCheckerFieldsetFormset(forms.models.BaseInlineFormSet):
    def clean(self):
        all_fields = set()
        identity_field_count = 0
        fs: Fieldset
        for form in self.forms:
            if form.cleaned_data.get("DELETE"):
                continue

            if fs := form.cleaned_data.get("fieldset"):
                prefix: str = form.cleaned_data["prefix"]
                if "%s" in prefix:
                    fs_fields = {prefix % f for f in fs.get_fieldnames()}
                else:
                    fs_fields = {f"{prefix}{f}" for f in fs.get_fieldnames()}
                if all_fields.intersection(fs_fields):
                    raise forms.ValidationError("Field names are not unique")
                all_fields.update(fs_fields)

                for field in fs.get_fields():
                    if issubclass(field.definition.field_type, IdentityField):
                        identity_field_count += 1

        if identity_field_count > 1:
            raise forms.ValidationError("Only one IdentityField is allowed per DataChecker.")


class DataCheckerFieldsetTabularInline(TabularInline):
    model = DataCheckerFieldset
    formset = DataCheckerFieldsetFormset
    form = DataCheckerFieldsetForm
    fields = ("fieldset", "prefix", "order", "override_group_default_value", "group")
    autocomplete_fields = ("fieldset",)

    def get_ordering(self, request):
        return ["order"]


@register(DataChecker)
class DataCheckerAdmin(ExtraButtonsMixin, ModelAdmin):
    list_display = ("name",)
    inlines = [DataCheckerFieldsetTabularInline]
    search_fields = ("name",)

    @button()
    def inspect(self, request, pk):
        ctx = self.get_common_context(request, pk, title="Inspect")
        return render(request, "flex_fields/inspect.html", ctx)

    @button()
    def validate(self, request, pk):
        ctx = self.get_common_context(request, pk, title="Validate file")
        if request.method == "POST":
            form = FileForm(request.POST, request.FILES)
            if form.is_valid():
                dc: DataChecker = ctx["original"]
                f = form.cleaned_data["file"]
                parser = HANDLERS[Path(f.name).suffix]
                ret = dc.validate(parser(f), include_success=True)
                ctx["results"] = ret
                self.message_user(request, "Data looks valid", messages.SUCCESS)
            else:
                self.message_user(request, "Some data did not validate", messages.ERROR)

        else:
            form = FileForm()
        ctx["form"] = form
        return render(request, "flex_fields/datachecker/validate.html", ctx)

    @button()
    def create_xls_importer(self, request, pk):
        dc: DataChecker = self.get_object(request, pk)
        filename = f"{slugify(dc.name)}.xlsx"
        buffer = create_xls_importer(dc)
        return FileResponse(
            buffer,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            filename=filename,
            as_attachment=True,
        )

    @button()
    def test(self, request, pk):
        ctx = self.get_common_context(request, pk, title="Test")
        dc: DataChecker = ctx["original"]
        form_class = dc.get_form_class()
        if request.method == "POST":
            form = form_class(request.POST)
            if form.is_valid():
                self.message_user(request, "Valid", messages.SUCCESS)
            else:
                self.message_user(request, "Please correct the errors below", messages.ERROR)
        else:
            form = form_class()

        ctx["form"] = form
        return render(request, "flex_fields/test.html", ctx)
