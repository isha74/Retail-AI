"""Django admin registration for multi-tenant retail_app models."""

from django.contrib import admin
from retail_app.models import Branch, BranchEntry, Tenant, UserProfile


@admin.register(Tenant)
class TenantAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "code", "created_at")
    search_fields = ("name", "code")


@admin.register(Branch)
class BranchAdmin(admin.ModelAdmin):
    list_display = ("id", "tenant", "city", "name", "branch_code")
    list_filter = ("tenant", "city")
    search_fields = ("city", "name", "branch_code")


@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "tenant", "role", "branch")
    list_filter = ("tenant", "role")
    search_fields = ("user__username", "tenant__name", "branch__name", "branch__city")


@admin.register(BranchEntry)
class BranchEntryAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "reported_at",
        "tenant",
        "branch",
        "cash_collection",
        "online_collection",
        "total_orders",
        "num_employees",
        "customer_rating",
        "submitted_by",
        "synced_to_sheet",
    )
    list_filter = ("tenant", "branch__city", "synced_to_sheet", "reported_at")
    search_fields = ("tenant__name", "branch__city", "branch__name", "branch__branch_code", "customer_feedback")
    ordering = ("-reported_at", "-id")
