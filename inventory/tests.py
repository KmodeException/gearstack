"""Tests for the inventory CRUD, search, limits and export."""

import csv
import io

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import Workspace
from inventory.models import Category, Item, MovementLog

User = get_user_model()


class InventoryTestBase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="inv@example.com", password="ClaveSegura123"
        )
        self.workspace = Workspace.objects.create(owner=self.user, name="Taller")
        self.other_user = User.objects.create_user(
            email="otro@example.com", password="ClaveSegura123"
        )
        self.other_workspace = Workspace.objects.create(owner=self.other_user, name="Otro")
        self.client.login(username="inv@example.com", password="ClaveSegura123")

    def make_item(self, **kwargs):
        defaults = {
            "workspace": self.workspace,
            "name": "Taladro",
            "quantity": 1,
            "status": Item.Status.AVAILABLE,
        }
        defaults.update(kwargs)
        return Item.objects.create(**defaults)


class ItemCrudTests(InventoryTestBase):
    def test_dashboard_lists_workspace_items(self):
        self.make_item(name="Taladro Percutor")
        response = self.client.get(reverse("inventory:dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Taladro Percutor")

    def test_dashboard_hides_other_workspace_items(self):
        Item.objects.create(
            workspace=self.other_workspace, name="Item Ajeno", quantity=1
        )
        response = self.client.get(reverse("inventory:dashboard"))
        self.assertNotContains(response, "Item Ajeno")

    def test_create_item(self):
        response = self.client.post(
            reverse("inventory:item_create"),
            {
                "name": "Amoladora",
                "quantity": 3,
                "status": Item.Status.AVAILABLE,
                "sku_or_serial": "SN-9",
                "assigned_to": "Ana",
                "notes": "Nueva",
            },
        )
        self.assertRedirects(response, reverse("inventory:dashboard"))
        item = Item.objects.get(name="Amoladora")
        self.assertEqual(item.workspace, self.workspace)
        self.assertEqual(item.quantity, 3)
        self.assertTrue(
            MovementLog.objects.filter(item=item, action=MovementLog.Action.CREATED).exists()
        )

    def test_create_item_requires_authentication(self):
        self.client.logout()
        response = self.client.post(
            reverse("inventory:item_create"), {"name": "X", "quantity": 1}
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Item.objects.count(), 0)

    def test_update_item_logs_quantity_and_status_changes(self):
        item = self.make_item(name="Amoladora", quantity=1, status=Item.Status.AVAILABLE)
        response = self.client.post(
            reverse("inventory:item_update", args=[item.pk]),
            {
                "name": "Amoladora",
                "quantity": 7,
                "status": Item.Status.IN_USE,
                "sku_or_serial": "",
                "assigned_to": "",
                "notes": "",
            },
        )
        self.assertRedirects(response, reverse("inventory:dashboard"))
        item.refresh_from_db()
        self.assertEqual(item.quantity, 7)
        self.assertEqual(item.status, Item.Status.IN_USE)
        actions = set(
            MovementLog.objects.filter(item=item).values_list("action", flat=True)
        )
        self.assertIn(MovementLog.Action.QUANTITY_CHANGED, actions)
        self.assertIn(MovementLog.Action.STATUS_CHANGED, actions)

    def test_delete_item(self):
        item = self.make_item(name="Temporal")
        response = self.client.post(reverse("inventory:item_delete", args=[item.pk]))
        self.assertRedirects(response, reverse("inventory:dashboard"))
        self.assertFalse(Item.objects.filter(pk=item.pk).exists())

    def test_cannot_access_item_from_another_workspace(self):
        foreign = Item.objects.create(
            workspace=self.other_workspace, name="Privado", quantity=1
        )
        self.assertEqual(
            self.client.get(reverse("inventory:item_detail", args=[foreign.pk])).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(reverse("inventory:item_edit_modal", args=[foreign.pk])).status_code,
            404,
        )

    def test_cannot_delete_item_from_another_workspace(self):
        foreign = Item.objects.create(
            workspace=self.other_workspace, name="Privado", quantity=1
        )
        response = self.client.post(reverse("inventory:item_delete", args=[foreign.pk]))
        self.assertEqual(response.status_code, 404)
        self.assertTrue(Item.objects.filter(pk=foreign.pk).exists())

    def test_cannot_update_item_from_another_workspace(self):
        foreign = Item.objects.create(
            workspace=self.other_workspace, name="Privado", quantity=1
        )
        response = self.client.post(
            reverse("inventory:item_update", args=[foreign.pk]),
            {"name": "Hackeado", "quantity": 99},
        )
        self.assertEqual(response.status_code, 404)
        foreign.refresh_from_db()
        self.assertEqual(foreign.name, "Privado")


class SearchAndFilterTests(InventoryTestBase):
    def setUp(self):
        super().setUp()
        self.category = Category.objects.create(
            workspace=self.workspace, name="Eléctricas", color_hex="#f97316"
        )
        self.make_item(name="Taladro Percutor", sku_or_serial="SN-1")
        self.make_item(
            name="Nivel Láser", category=self.category, status=Item.Status.IN_USE
        )

    def test_search_by_name(self):
        response = self.client.get(
            reverse("inventory:item_list_partial"), {"q": "Taladro"}
        )
        self.assertContains(response, "Taladro Percutor")
        self.assertNotContains(response, "Nivel Láser")

    def test_search_by_sku(self):
        response = self.client.get(reverse("inventory:item_list_partial"), {"q": "SN-1"})
        self.assertContains(response, "Taladro Percutor")
        self.assertNotContains(response, "Nivel Láser")

    def test_search_by_assigned_to(self):
        item = self.make_item(name="Taladro X", assigned_to="Camila")
        response = self.client.get(
            reverse("inventory:item_list_partial"), {"q": "Camila"}
        )
        self.assertContains(response, "Taladro X")

    def test_filter_by_category(self):
        response = self.client.get(
            reverse("inventory:item_list_partial"), {"category": self.category.pk}
        )
        self.assertContains(response, "Nivel Láser")
        self.assertNotContains(response, "Taladro Percutor")

    def test_filter_by_status(self):
        response = self.client.get(
            reverse("inventory:item_list_partial"), {"status": Item.Status.IN_USE}
        )
        self.assertContains(response, "Nivel Láser")
        self.assertNotContains(response, "Taladro Percutor")

    def test_search_does_not_leak_other_workspaces(self):
        Item.objects.create(
            workspace=self.other_workspace, name="Secreto Ajeno", quantity=1
        )
        response = self.client.get(
            reverse("inventory:item_list_partial"), {"q": "Secreto"}
        )
        self.assertNotContains(response, "Secreto Ajeno")


class FreePlanLimitTests(InventoryTestBase):
    @override_settings(FREE_PLAN_ITEM_LIMIT=2)
    def test_creation_is_blocked_at_the_limit(self):
        self.make_item(name="Uno")
        self.make_item(name="Dos")
        response = self.client.post(
            reverse("inventory:item_create"),
            {"name": "Tres", "quantity": 1, "status": Item.Status.AVAILABLE},
        )
        self.assertRedirects(response, reverse("billing:upgrade"))
        self.assertFalse(Item.objects.filter(name="Tres").exists())

    @override_settings(FREE_PLAN_ITEM_LIMIT=2)
    def test_htmx_creation_returns_redirect_header(self):
        self.make_item(name="Uno")
        self.make_item(name="Dos")
        response = self.client.post(
            reverse("inventory:item_create"),
            {"name": "Tres", "quantity": 1, "status": Item.Status.AVAILABLE},
            headers={"HX-Request": "true"},
        )
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response["HX-Redirect"], reverse("billing:upgrade"))

    def test_pro_plan_has_no_limit(self):
        self.workspace.plan = Workspace.Plan.PRO
        self.workspace.save()
        response = self.client.post(
            reverse("inventory:item_create"),
            {"name": "Ilimitado", "quantity": 1, "status": Item.Status.AVAILABLE},
        )
        self.assertRedirects(response, reverse("inventory:dashboard"))
        self.assertTrue(Item.objects.filter(name="Ilimitado").exists())


class ExportTests(InventoryTestBase):
    def test_csv_export_contains_header_and_rows(self):
        self.make_item(name="Taladro Export", sku_or_serial="SN-EXP")
        response = self.client.get(reverse("inventory:export_csv"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        body = response.content.decode("utf-8")
        self.assertIn("Nombre", body)
        self.assertIn("Taladro Export", body)
        self.assertIn("SN-EXP", body)

    def test_csv_export_respects_filters(self):
        self.make_item(name="Visible")
        self.make_item(name="Oculto")
        response = self.client.get(reverse("inventory:export_csv"), {"q": "Visible"})

        body = response.content.decode("utf-8")
        self.assertIn("Visible", body)
        self.assertNotIn("Oculto", body)

    def test_csv_export_hides_other_workspaces(self):
        Item.objects.create(
            workspace=self.other_workspace, name="Ajeno Export", quantity=1
        )
        response = self.client.get(reverse("inventory:export_csv"))
        self.assertNotContains(response, "Ajeno Export")


class CsvFormulaSafetyTests(InventoryTestBase):
    """Excel y Google Sheets ejecutan como formula lo que empieza por = + - @.

    Sin neutralizarlo, un nombre de item podria ejecutar codigo en el equipo
    de quien abre el CSV exportado.
    """

    def _rows(self):
        response = self.client.get(reverse("inventory:export_csv"))
        texto = response.content.decode("utf-8")
        return list(csv.reader(io.StringIO(texto)))

    def test_formula_like_values_are_neutralised(self):
        self.make_item(
            name='=HYPERLINK("http://ejemplo.cl","clic")',
            notes="+SUM(A1:A9)",
            assigned_to="@cmd",
        )
        filas = self._rows()
        datos = filas[1]
        self.assertTrue(datos[0].startswith("'=HYPERLINK"))
        self.assertTrue(datos[5].startswith("'@cmd"))
        self.assertTrue(datos[6].startswith("'+SUM"))

    def test_normal_values_are_left_untouched(self):
        self.make_item(name="Taladro", notes="En buen estado", assigned_to="Camila")
        filas = self._rows()
        datos = filas[1]
        self.assertEqual(datos[0], "Taladro")
        self.assertEqual(datos[5], "Camila")
        self.assertEqual(datos[6], "En buen estado")


class CategoryColorTests(InventoryTestBase):
    """El color se inyecta en un atributo style: solo se acepta un hex."""

    def test_valid_hex_color_is_accepted(self):
        response = self.client.post(
            reverse("inventory:category_create"),
            {"name": "Herramientas", "color_hex": "#ff8800"},
        )
        self.assertEqual(response.status_code, 302)
        categoria = Category.objects.filter(
            workspace=self.workspace, name="Herramientas"
        ).first()
        self.assertIsNotNone(categoria)
        self.assertEqual(categoria.color_hex, "#ff8800")

    def test_non_hex_color_is_rejected(self):
        response = self.client.post(
            reverse("inventory:category_create"),
            {"name": "Mala", "color_hex": "red"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            Category.objects.filter(workspace=self.workspace, name="Mala").exists()
        )

