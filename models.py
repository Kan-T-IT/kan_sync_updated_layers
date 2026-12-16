"""Model for logging custom DDL changes"""

from django.db import models
from django.utils.translation import gettext_lazy as _


class CustomDDLChangesLog(models.Model):
    """Model representing a log entry for custom DDL changes in the database.
    This model is used to track changes made to the database schema, including the type of event, the affected table name, the user who performed the action, and the timestamp of the change."""

    id = models.AutoField(primary_key=True)
    event_type = models.CharField(max_length=50)
    table_name = models.CharField(max_length=255)
    action_user = models.CharField(max_length=50)
    created_at = models.DateTimeField(auto_now_add=True)
    processing = models.BooleanField(default=False)

    class Meta:
        db_table = 'custom_ddl_changes_log'
        managed = False
        verbose_name = _('Layer with changes')
        verbose_name_plural = _('Layers with changes')
