"""URL configuration for the sync_updated_layers app."""

from django.urls import path

from .views import run_update_layers_task

urlpatterns = [
    path(
        'admin/kan_sync_updated_layers/customddlchangeslog/run_update_layers/',
        run_update_layers_task,
        name='run_update_layers',
    ),
]
