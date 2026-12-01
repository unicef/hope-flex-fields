from django import forms
from django.contrib import messages
from django.contrib.admin import ModelAdmin, register
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db.transaction import atomic
from django.forms import inlineformset_factory
from django.http import HttpResponseRedirect
from django.shortcuts import render

from admin_extra_buttons.decorators import button
from admin_extra_buttons.mixins import ExtraButtonsMixin

from ..forms import FieldsetForm
from ..models import Fieldset


class FieldSetForm(forms.Form):
    name = forms.CharField()
    content_type = forms.ModelChoiceField(queryset=ContentType.objects.all(), required=True)

    def clean_name(self):
        if Fieldset.objects.filter(name__iexact=self.cleaned_data["name"]).exists():
            raise ValidationError("Fieldset with this name already exists")
        return self.cleaned_data["name"]

    def save(self):
        ct: ContentType = self.cleaned_data["content_type"]
        return Fieldset.objects.inspect_content_type(ct)


class FieldSetForm2(forms.Form):
    name = forms.CharField(widget=forms.HiddenInput)
    config = forms.JSONField(widget=forms.HiddenInput)
    content_type = forms.ModelChoiceField(queryset=ContentType.objects.all(), widget=forms.HiddenInput)

    def save(self):
        with atomic():
            return Fieldset.objects.create_from_content_type(**self.cleaned_data)


class InspectField:
    pass


@register(Fieldset)
class FieldsetAdmin(ExtraButtonsMixin, ModelAdmin):
    list_select_related = True
    search_fields = ("name",)
    ordering = ("name",)
    list_display = ("name", "extends", "content_type", "group")
    list_filter = ("content_type",)
    form = FieldsetForm

    fieldsets = (
        ("", {"fields": ("name", "description", "extends", "content_type", "group")}),
        (
            "Validation",
            {
                "classes": ("collapse", "open"),
                "fields": ("validation",),
                "description": (
                    "Validation rules (JavaScript). "
                    "Write the function body with access to `data` variable; "
                    "`return true` or an errors object like `{field: 'message'}`."
                ),
            },
        ),
    )

    @button(label="Fields")
    def all_fields(self, request, pk):
        from hope_flex_fields.models import FlexField  # noqa

        ctx = self.get_common_context(request, pk, title="Fields")
        fs: Fieldset = self.object

        def cb(field, **kwargs):
            formfield = field.formfield(**kwargs)
            if field.name == "master":
                formfield.queryset = formfield.queryset.filter(fieldset=fs)
            return formfield

        FieldFormset = inlineformset_factory(  # noqa
            Fieldset, FlexField, fields=("name", "definition", "master"), formfield_callback=cb
        )
        if request.method == "POST":
            formset = FieldFormset(request.POST, instance=fs)
            self._check_duplicate_names_in_formset_forms(formset, fs)
            if formset.is_valid():
                formset.save()
                self.message_user(request, "Fields saved")
                return HttpResponseRedirect("..")
        else:
            formset = FieldFormset(instance=fs)
        ctx["formset"] = formset
        ctx["media"] = self.media
        return render(request, "flex_fields/fieldset/fields.html", ctx)

    @button()
    def create_from_content_type(self, request):
        ctx = self.get_common_context(request, title="Create from ContentType")
        if request.method == "POST":
            if "analyse" in request.POST:
                form = FieldSetForm(request.POST, request.FILES)
                if form.is_valid():
                    result = form.save()
                    ctx.update(**result)
                    form = FieldSetForm2(
                        initial={
                            "content_type": result["content_type"],
                            "name": form.cleaned_data["name"],
                            "config": result["config"],
                        },
                    )
            else:
                form = FieldSetForm2(request.POST, request.FILES)
                form.is_valid()
                form.save()
                return HttpResponseRedirect("..")
        else:
            form = FieldSetForm()
        ctx["form"] = form
        return render(request, "flex_fields/fieldset/analyse.html", ctx)

    @button()
    def inspect(self, request, pk):
        ctx = self.get_common_context(request, pk, title="Inspect")
        return render(request, "flex_fields/inspect.html", ctx)

    @button(enabled=lambda s: s.context["original"].content_type)
    def detect_changes(self, request, pk):
        ctx = self.get_common_context(request, pk, title="Differences")
        fs: Fieldset = ctx["original"]
        ctx["diff"] = fs.diff_content_type()
        return render(request, "flex_fields/fieldset/diff.html", ctx)

    @button()
    def test(self, request, pk):
        ctx = self.get_common_context(request, pk, title="Test")
        fs: Fieldset = ctx["original"]
        form_class = fs.get_form_class()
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

    @staticmethod
    def _check_duplicate_names_in_formset_forms(formset, fieldset: Fieldset):
        existing_field_names = fieldset.get_fieldnames()
        for form in formset.forms:
            if (
                form.instance.pk is None
                and not form["DELETE"].value()
                and (name := form["name"].value())
                and name in existing_field_names
            ):
                form.add_error("name", "Field with this name already exists in the fieldset.")
