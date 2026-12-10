"""Inventory CRUD, live search (HTMX) and CSV export."""

import csv

from django.contrib import messages
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from .forms import CategoryForm, ItemForm
from .models import Category, Item, MovementLog


def _workspace(request):
    return request.user.get_active_workspace()


def _add_form_errors(request, form):
    """Surface validation errors to the user instead of dropping them."""
    for field, errors in form.errors.items():
        label = "Formulario" if field == "__all__" else field
        for error in errors:
            messages.error(request, f"{label}: {error}")


def _filtered_items(request, workspace):
    """Apply search + filters from the request query params."""
    items = Item.objects.filter(workspace=workspace).select_related("category")

    query = (request.GET.get("q") or "").strip()
    if query:
        items = items.filter(
            Q(name__icontains=query)
            | Q(sku_or_serial__icontains=query)
            | Q(assigned_to__icontains=query)
            | Q(notes__icontains=query)
            | Q(category__name__icontains=query)
        )

    category_id = request.GET.get("category")
    if category_id:
        items = items.filter(category_id=category_id)

    status = request.GET.get("status")
    if status:
        items = items.filter(status=status)

    return items.order_by("name")


def _list_context(request, workspace):
    """Shared context for the item list partial."""
    return {
        "items": _filtered_items(request, workspace),
        "query": (request.GET.get("q") or "").strip(),
        "selected_category": request.GET.get("category") or "",
        "selected_status": request.GET.get("status") or "",
    }


def _dashboard_context(request, workspace):
    """Full context needed by dashboard.html."""
    context = _list_context(request, workspace)
    context.update(
        {
            "categories": Category.objects.filter(workspace=workspace),
            "statuses": Item.Status.choices,
            "item_count": workspace.items_count,
            "item_limit": workspace.item_limit,
            "limit_reached": workspace.limit_reached,
        }
    )
    return context


def dashboard(request):
    """Main inventory dashboard."""
    workspace = _workspace(request)
    return render(request, "inventory/dashboard.html", _dashboard_context(request, workspace))


def item_list_partial(request):
    """HTMX endpoint: returns only the table body for live search."""
    workspace = _workspace(request)
    return render(
        request,
        "inventory/partials/item_list.html",
        _list_context(request, workspace),
    )


def item_form_modal(request, pk=None):
    """HTMX endpoint: returns the create/edit modal form."""
    workspace = _workspace(request)
    categories = Category.objects.filter(workspace=workspace)

    if pk is not None:
        item = get_object_or_404(Item, pk=pk, workspace=workspace)
        form = ItemForm(instance=item, workspace=workspace)
        return render(
            request,
            "inventory/partials/item_form_modal.html",
            {"form": form, "item": item, "categories": categories},
        )

    form = ItemForm(workspace=workspace)
    return render(
        request,
        "inventory/partials/item_form_modal.html",
        {"form": form, "item": None, "categories": categories},
    )


@require_POST
def item_create(request):
    """Create an item, enforcing the free-plan limit."""
    workspace = _workspace(request)

    if workspace.limit_reached:
        messages.error(
            request,
            f"Llegaste al limite de {workspace.item_limit} items del plan gratuito. "
            "Actualiza a Pro para agregar mas.",
        )
        if request.headers.get("HX-Request"):
            response = HttpResponse(status=204)
            response["HX-Redirect"] = reverse("billing:upgrade")
            return response
        return redirect("billing:upgrade")

    form = ItemForm(request.POST, workspace=workspace)
    if form.is_valid():
        item = form.save(commit=False)
        item.workspace = workspace
        item.save()
        MovementLog.objects.create(
            item=item,
            action=MovementLog.Action.CREATED,
            new_qty=item.quantity,
            user=request.user,
        )
        messages.success(request, f"'{item.name}' se agrego al inventario.")
        if request.headers.get("HX-Request"):
            return render(
                request,
                "inventory/partials/item_list.html",
                _list_context(request, workspace),
            )
        return redirect("inventory:dashboard")

    if request.headers.get("HX-Request"):
        return render(
            request,
            "inventory/partials/item_form_modal.html",
            {
                "form": form,
                "item": None,
                "categories": Category.objects.filter(workspace=workspace),
            },
            status=400,
        )
    _add_form_errors(request, form)
    return redirect("inventory:dashboard")


@require_POST
def item_update(request, pk):
    """Update an item and log the movement."""
    workspace = _workspace(request)
    item = get_object_or_404(Item, pk=pk, workspace=workspace)

    # Read the current values BEFORE validating: ModelForm.is_valid() writes
    # the cleaned data onto the instance, so the previous state would
    # otherwise be lost and the movement log would never register a change.
    previous_qty = item.quantity
    previous_status = item.status

    form = ItemForm(request.POST, instance=item, workspace=workspace)
    if form.is_valid():
        item = form.save(commit=False)
        item.workspace = workspace
        item.save()

        logged = False
        if previous_qty != item.quantity:
            MovementLog.objects.create(
                item=item,
                action=MovementLog.Action.QUANTITY_CHANGED,
                previous_qty=previous_qty,
                new_qty=item.quantity,
                user=request.user,
            )
            logged = True
        if previous_status != item.status:
            MovementLog.objects.create(
                item=item,
                action=MovementLog.Action.STATUS_CHANGED,
                previous_qty=previous_qty,
                new_qty=item.quantity,
                user=request.user,
            )
            logged = True
        if not logged:
            MovementLog.objects.create(
                item=item,
                action=MovementLog.Action.UPDATED,
                previous_qty=previous_qty,
                new_qty=item.quantity,
                user=request.user,
            )

        messages.success(request, f"'{item.name}' se actualizo.")
        if request.headers.get("HX-Request"):
            return render(
                request,
                "inventory/partials/item_list.html",
                _list_context(request, workspace),
            )
        return redirect("inventory:dashboard")

    if request.headers.get("HX-Request"):
        return render(
            request,
            "inventory/partials/item_form_modal.html",
            {
                "form": form,
                "item": item,
                "categories": Category.objects.filter(workspace=workspace),
            },
            status=400,
        )
    _add_form_errors(request, form)
    return redirect("inventory:dashboard")


@require_POST
def item_delete(request, pk):
    """Delete an item."""
    workspace = _workspace(request)
    item = get_object_or_404(Item, pk=pk, workspace=workspace)
    name = item.name
    item.delete()

    messages.success(request, f"'{name}' se elimino del inventario.")
    if request.headers.get("HX-Request"):
        return render(
            request,
            "inventory/partials/item_list.html",
            _list_context(request, workspace),
        )
    return redirect("inventory:dashboard")


def item_detail(request, pk):
    """Detail view with the movement history."""
    workspace = _workspace(request)
    item = get_object_or_404(Item, pk=pk, workspace=workspace)
    movements = item.movements.select_related("user").all()
    return render(
        request,
        "inventory/item_detail.html",
        {"item": item, "movements": movements},
    )


@require_POST
def category_create(request):
    """Create a category from the dashboard."""
    workspace = _workspace(request)
    form = CategoryForm(request.POST, workspace=workspace)
    if form.is_valid():
        category = form.save(commit=False)
        category.workspace = workspace
        category.save()
        messages.success(request, f"Categoria '{category.name}' creada.")
    else:
        _add_form_errors(request, form)
    return redirect("inventory:dashboard")


# Excel y Google Sheets interpretan como formula cualquier celda que
# empiece por = + - @. Sin neutralizarlo, un nombre de item podria ejecutar
# una formula en el equipo de quien abre el CSV exportado.
CSV_FORMULA_TRIGGERS = ("=", "+", "-", "@", "\t", "\r")


def _csv_safe(value) -> str:
    """Devuelve el valor listo para CSV, sin riesgo de formula."""
    text = "" if value is None else str(value)
    if text.startswith(CSV_FORMULA_TRIGGERS):
        return "'" + text
    return text


def export_csv(request):
    """Export the current filtered items as CSV."""
    workspace = _workspace(request)
    items = _filtered_items(request, workspace)

    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="gearstack-inventario.csv"'

    writer = csv.writer(response)
    writer.writerow(
        [
            "Nombre",
            "Categoria",
            "SKU / Nº serie",
            "Cantidad",
            "Estado",
            "Asignado a",
            "Notas",
        ]
    )
    for item in items:
        writer.writerow(
            [
                _csv_safe(item.name),
                _csv_safe(item.category.name if item.category else ""),
                _csv_safe(item.sku_or_serial),
                _csv_safe(item.quantity),
                _csv_safe(item.get_status_display()),
                _csv_safe(item.assigned_to),
                _csv_safe(item.notes),
            ]
        )
    return response
