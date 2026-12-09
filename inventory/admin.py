from django.contrib import admin

from .models import Category, Item, MovementLog


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ["name", "workspace", "color_hex", "created_at"]
    list_filter = ["workspace"]
    search_fields = ["name"]


@admin.register(Item)
class ItemAdmin(admin.ModelAdmin):
    list_display = ["name", "workspace", "category", "quantity", "status", "updated_at"]
    list_filter = ["status", "category", "workspace"]
    search_fields = ["name", "sku_or_serial", "assigned_to"]
    list_select_related = ["workspace", "category"]
    readonly_fields = ["created_at", "updated_at"]


@admin.register(MovementLog)
class MovementLogAdmin(admin.ModelAdmin):
    list_display = ["item", "action", "previous_qty", "new_qty", "user", "timestamp"]
    list_filter = ["action"]
    search_fields = ["item__name"]
    list_select_related = ["item", "user"]
    readonly_fields = ["timestamp"]
