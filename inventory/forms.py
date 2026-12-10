"""Forms for the inventory CRUD."""

import re

from django import forms

from .models import Category, Item

# Clases de los campos de formulario. Django no aplica Tailwind solo, asi que
# hay que vestirlos a mano en el widget.
#
# "text-base" (16px) y no "text-sm" (14px) a proposito: en iOS Safari un
# input con fuente menor de 16px hace zoom al enfocarlo, y el usuario tiene
# que hacer zoom out para volver.
INPUT_CLASS = (
    "w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 "
    "text-base text-slate-900 placeholder:text-slate-400 "
    "focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-200 "
    "disabled:bg-slate-100 disabled:text-slate-500"
)
SELECT_CLASS = (
    "w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 "
    "text-base text-slate-900 focus:border-brand-500 focus:outline-none "
    "focus:ring-2 focus:ring-brand-200"
)


def _style_widgets(form, base_class=INPUT_CLASS):
    """Viste los widgets del form y conecta los errores con aria-describedby."""
    for name, field in form.fields.items():
        widget = field.widget
        if isinstance(widget, (forms.CheckboxInput, forms.RadioSelect)):
            continue
        if isinstance(widget, (forms.Select, forms.SelectMultiple)):
            classes = widget.attrs.get("class", "")
            widget.attrs["class"] = f"{classes} {SELECT_CLASS}".strip()
            continue
        classes = widget.attrs.get("class", "")
        widget.attrs["class"] = f"{classes} {base_class}".strip()

    if not form.is_bound:
        return

    for name in form.fields:
        if form.errors.get(name):
            field = form.fields[name]
            field.widget.attrs["aria-describedby"] = f"{field.widget.attrs.get('id') or name}-error"


class ItemForm(forms.ModelForm):
    """Create/edit form for an item."""

    class Meta:
        model = Item
        fields = ["name", "category", "sku_or_serial", "quantity", "status", "assigned_to", "notes"]
        labels = {
            "name": "Nombre",
            "category": "Categoría",
            "sku_or_serial": "SKU / Nº de serie",
            "quantity": "Cantidad",
            "status": "Estado",
            "assigned_to": "Asignado a",
            "notes": "Notas",
        }
        widgets = {
            "name": forms.TextInput(attrs={"placeholder": "Ej: Multímetro Fluke 87V"}),
            "sku_or_serial": forms.TextInput(attrs={"placeholder": "Ej: SN-123456"}),
            "quantity": forms.NumberInput(attrs={"min": 0, "inputmode": "numeric"}),
            "assigned_to": forms.TextInput(attrs={"placeholder": "Ej: Bastián"}),
            "notes": forms.Textarea(attrs={"rows": 3, "placeholder": "Estado, accesorios, observaciones..."}),
        }

    def __init__(self, *args, **kwargs):
        self.workspace = kwargs.pop("workspace", None)
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = Category.objects.none()
        self.fields["category"].required = False
        if self.workspace is not None:
            self.fields["category"].queryset = Category.objects.filter(
                workspace=self.workspace
            )
        _style_widgets(self)

    def clean_quantity(self):
        quantity = self.cleaned_data.get("quantity")
        if quantity is not None and quantity < 0:
            raise forms.ValidationError("La cantidad no puede ser negativa.")
        return quantity


class CategoryForm(forms.ModelForm):
    """Create a category inside the current workspace."""

    class Meta:
        model = Category
        fields = ["name", "color_hex"]
        labels = {"name": "Nombre", "color_hex": "Color"}
        widgets = {
            "name": forms.TextInput(attrs={"placeholder": "Ej: Herramientas eléctricas"}),
            "color_hex": forms.TextInput(attrs={"type": "color"}),
        }

    def __init__(self, *args, **kwargs):
        self.workspace = kwargs.pop("workspace", None)
        super().__init__(*args, **kwargs)
        _style_widgets(self)

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if self.workspace is not None:
            exists = Category.objects.filter(
                workspace=self.workspace, name__iexact=name
            ).exists()
            if exists:
                raise forms.ValidationError("Ya existe una categoría con ese nombre.")
        return name

    def clean_color_hex(self):
        """El color se inyecta en un atributo style: solo se acepta un
        hexadecimal de 6 digitos, nada de CSS arbitrario."""
        value = (self.cleaned_data.get("color_hex") or "").strip()
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            raise forms.ValidationError("Usa un color hexadecimal, por ejemplo #6366f1.")
        return value
