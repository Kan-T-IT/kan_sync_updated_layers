"""Admin configuration for the CustomDDLChangesLog model."""

from django.contrib import admin

from .models import CustomDDLChangesLog


@admin.register(CustomDDLChangesLog)
class CustomDDLChangesLogAdmin(admin.ModelAdmin):
    """Admin configuration for the CustomDDLChangesLog model."""

    list_display = (
        'event_type',
        'table_name',
        'action_user',
        'created_at',
        'processing',
    )

    def has_add_permission(self, request):
        """Check if the user has permission to add a new record."""

        return False

    def has_change_permission(self, request, obj=None):
        """Check if the user has permission to change an existing record."""

        return False

    def has_delete_permission(self, request, obj=None):
        """Check if the user has permission to delete an existing record."""

        return request.user.is_superuser
