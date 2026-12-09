from django.contrib import admin

from .models import SubscriptionStatus


@admin.register(SubscriptionStatus)
class SubscriptionStatusAdmin(admin.ModelAdmin):
    list_display = ["workspace", "status", "provider", "current_period_end", "updated_at"]
    list_filter = ["status", "provider"]
    search_fields = ["workspace__name", "workspace__owner__email"]
    list_select_related = ["workspace"]
