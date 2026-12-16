# SYNC UPDATED LAYERS
# =======================

## Overview
This module detects changes in database layers and queues tasks to update those layers in GeoNode.

Which changes does it detect?
- Addition of new tables.
- Removal of tables.
- Table modifications (addition or removal of columns).

### Description

A trigger monitors changes in database tables and records them in an audit table named *custom_ddl_changes_log*. A periodic Celery task then checks whether there are recorded changes and queues a task to update the corresponding layers in GeoNode using the GeoNode API.
* When new layers are detected, it calls the GeoServer API to publish those layers.
* When modifications or removals of layers are detected, it calls the GeoNode API to update the affected layers.

Records in the *custom_ddl_changes_log* table are deleted once the layer update task has completed successfully.


## Requirements
- GeoNode >= 4.4.0

## Installation

1. Add the repository as a submodule in the `geonode/modules` directory:

    ```bash
    git submodule add -b main https://github.com/Kan-T-IT/kan_sync_updated_layers.git geonode/modules/kan_sync_updated_layers
    ```

2. Update the submodules:

    ```bash
    git submodule update --init --recursive
    ```

3. Add `'geonode.modules.kan_sync_updated_layers'` to `INSTALLED_APPS` in `settings.py`:

   ```python
   INSTALLED_APPS += ("geonode.modules.kan_sync_updated_layers",)
   ```

4. Add the custom router in `settings.py`:

    ```python
    # Prepend our router to avoid conflicts with the importer router
    DATABASE_ROUTERS = [
       "geonode.modules.kan_sync_updated_layers.routers.CustomDDLChangesLogRouter"
    ] + DATABASE_ROUTERS
    ```

5. Add the settings variables in `settings.py`:

    ```python
    if "django_celery_results" not in INSTALLED_APPS:
        INSTALLED_APPS += ("django_celery_results",)

    SYNC_GEOSERVER_URL = GEOSERVER_LOCATION
    SYNC_GEOSERVER_USER = GEOSERVER_ADMIN_USER
    SYNC_GEOSERVER_PASSWORD = GEOSERVER_ADMIN_PASSWORD

    SYNC_GEONODE_URL_BASE = "http://django:8000"  # use service name
    SYNC_GEONODE_USER = os.getenv("ADMIN_USERNAME")
    SYNC_GEONODE_PASSWORD = os.getenv("ADMIN_PASSWORD")

    SYNC_GEODATABASE_NAME = os.getenv("GEONODE_DATABASE_NAME", "geonode_data")
    SYNC_GEODATABASE_SCHEMA = os.getenv("GEONODE_DATABASE_SCHEMA", "public")
    SYNC_GEODATABASE_USER = os.getenv("GEONODE_DATABASE_USER")
    SYNC_POSTGRES_USER = os.getenv("SYNC_POSTGRES_USER", os.getenv("GEONODE_DATABASE_USER"))
    SYNC_POSTGRES_PASSWORD = os.getenv("SYNC_POSTGRES_PASSWORD", os.getenv("GEONODE_DATABASE_PASSWORD"))
    SYNC_DATABASE_HOST = os.getenv("GEONODE_DATABASE_HOST", "db")
    SYNC_DATABASE_PORT = os.getenv("GEONODE_DATABASE_PORT", "5432")

    SYNC_CHECK_UPDATED_LAYERS_FREQUENCY_MINUTES = int(os.getenv("SYNC_CHECK_UPDATED_LAYERS_FREQUENCY_MINUTES", "5"))
    SYNC_DDL_LOGGER_ROLE = os.getenv("SYNC_DDL_LOGGER_ROLE", "kan_sync_ddl_logger").lower()
    KAN_SYNC_UPDATED_LAYERS_BLACKLIST = os.getenv(
        "KAN_SYNC_UPDATED_LAYERS_BLACKLIST",
        "admin,administrator,root,superuser,postgres,geonode,geonode_data,public,anonymous",
    ).split(",")
    CELERY_TASK_QUEUES += (
        Queue(
            "kan_sync_updated_layers",
            GEONODE_EXCHANGE,
            routing_key="geonode.modules.kan_sync_updated_layers",
        )
    )

    from datetime import timedelta
    CELERY_BEAT_SCHEDULE["check_updated_layers"] = {
        "task": "geonode.modules.kan_sync_updated_layers.tasks.check_updated_layers",
        "schedule": timedelta(minutes=SYNC_CHECK_UPDATED_LAYERS_FREQUENCY_MINUTES),
    }
    ```

6. Add the URLs to the `geonode/urls.py` file:

    ```python
    urlpatterns += [
        path("kan-sync-updated-layers/", include("geonode.modules.kan_sync_updated_layers.urls")),
    ]
    ```

7. Run the migrations:

    ```bash
    python manage.py makemigrations kan_sync_updated_layers
    python manage.py migrate kan_sync_updated_layers --database=datastore
    ```

## Upgrading from previous versions

This module was renamed from `sync_updated_layers` to `kan_sync_updated_layers`. When upgrading an existing installation, update:

- The module directory name to `geonode/modules/kan_sync_updated_layers`.
- `INSTALLED_APPS` to `geonode.modules.kan_sync_updated_layers` and the router path to `geonode.modules.kan_sync_updated_layers.routers.CustomDDLChangesLogRouter`.
- Celery queue/routing key/task names and the URL include path to the new `kan_sync_updated_layers` names.
- The setting `SYNC_UPDATED_LAYERS_BLACKLIST` to `KAN_SYNC_UPDATED_LAYERS_BLACKLIST`.
- Any script or migration that suppressed DDL logging with `SET sae.skip_event_trigger = 'on';`; the variable is now `kan_sync_updated_layers.skip_event_trigger`:
  `SET kan_sync_updated_layers.skip_event_trigger = 'on';`

The event trigger and function are recreated with the new setting name when the Django application starts. Verify that no external process still relies on `sae.skip_event_trigger`.
