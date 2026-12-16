"""This file is used to configure the app."""

from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _

_initialized = False


class SyncUpdatedLayers(AppConfig):
    """This class is used to configure the app."""

    name = 'geonode.modules.kan_sync_updated_layers'
    verbose_name = _('Sync. Updated Layers')

    def ready(self):
        """This method is called when the app is ready."""

        global _initialized
        if _initialized:
            return

        _initialized = True

        from . import database, tasks  # noqa

        database.setup_database_requirements()
