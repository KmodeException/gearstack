"""Forms for the inventory CRUD."""

from django import forms

from .models import Category, Item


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
            "quantity": forms.NumberInput(attrs={"min": 0}),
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

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if self.workspace is not None:
            exists = Category.objects.filter(
                workspace=self.workspace, name__iexact=name
            ).exists()
            if exists:
                raise forms.ValidationError("Ya existe una categoría con ese nombre.")
        return name
