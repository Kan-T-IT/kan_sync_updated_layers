"""This module contains the tasks that are used to check pending DDL changes and run update layers job."""

import logging
from time import sleep

from celery import shared_task
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.cache import cache
from geonode.layers.models import Dataset

from .api import (
    get_geoserver_layer_by_name,
    get_update_layers_job_by_id,
    publish_layer_to_geoserver,
    set_update_layers_job,
)
from .constants import GEOSERVER_STORE, GEOSERVER_WORKSPACE
from .database import (
    delete_processed_ddl_changes,
    get_new_tables_in_log,
    get_pending_ddl_changes,
    grant_table_owner,
    grant_table_permissions,
    set_status_in_progress,
)
from .messages import log_debug, log_error

logger = logging.getLogger(__name__)
User = get_user_model()


LOCK_KEY = 'check_updated_layers_lock'
LOCK_TIMEOUT = 60 * 30  # 30 minutes


def get_new_layers_to_publish() -> list:
    """Get new tables in the database that are not yet published in GeoServer or registered as datasets in GeoNode."""

    results = get_new_tables_in_log()

    datasets = Dataset.objects.filter(workspace=GEOSERVER_WORKSPACE, store=GEOSERVER_STORE).values_list(
        'typename', flat=True
    )
    new_tables = []
    for result in results:
        table_name = result['table_name'].split('.')[-1].replace('"', '')

        # Skip table names containing dots for publishing because GeoServer does not support them
        # if '.' in table_name:
        #     continue

        layer = get_geoserver_layer_by_name(workspace=GEOSERVER_WORKSPACE, store=GEOSERVER_STORE, layer_name=table_name)
        if table_name not in datasets and layer is None:
            new_tables.append(table_name)

    return new_tables


def set_dataset_permissions(dataset, username, permissions):
    """Set permissions for a dataset in GeoNode for a specific user.
    Args:
        dataset (str): The name of the dataset.
        username (str): The username of the user to assign permissions to.
        permissions (list): A list of permission codenames to assign to the user.
    Returns:
        dict: A dictionary containing the result of the operation, including any errors encountered."""

    user = User.objects.filter(username=username).first()
    layer = Dataset.objects.filter(name=dataset).first()

    result = {'errors': [], 'success': False}

    if not user:
        result['errors'].append(f"User '{user}' not found in GeoNode.")

    if layer is None:
        result['errors'].append(f"Dataset '{dataset}' not found in GeoNode.")

    if not permissions:
        result['errors'].append('No permissions specified to assign.')

    for permission in permissions:
        perm = Permission.objects.filter(content_type__app_label='base', codename=permission).first()
        if perm is None:
            result['errors'].append(f"Permission '{permission}' does not exist in GeoNode.")

    if not result['errors']:
        try:
            perm_spec = {'users': {user: permissions}, 'groups': {}}
            layer.set_permissions(perm_spec)
            result['success'] = True
        except Exception as e:
            result['errors'].append(f"Error assigning permissions to dataset '{dataset}': {str(e)}")

    if result['success']:
        result.pop('errors')

    return result


@shared_task(
    bind=True,
    name='geonode.modules.kan_sync_updated_layers.tasks.check_updated_layers',
    queue='kan_sync_updated_layers',
)
def check_updated_layers(self, update_all=False):
    """This task is used to check if there are pending DDL changes to be processed and run the update layers job."""

    lock_acquired = cache.add(LOCK_KEY, 'locked', LOCK_TIMEOUT)

    result = {}

    if not lock_acquired:
        # log_to_file('An instance is already running.')
        return

    new_tables_to_set_owners = []

    try:
        new_tables = get_new_layers_to_publish()
        for table in new_tables:
            # log_to_file(f'New table found: {table} \n trying to publish it...')
            table = table.replace('"', '')  # remove double quotes if any
            grant_table_permissions(table)
            result = publish_layer_to_geoserver(layer_name=table)
            if result.get('success'):
                sleep(2)  # wait to avoid overloading the server
            else:
                error_message = f'Failed to publish new table: {table}'
                # log_error(error_message)
                if 'errors' not in result:
                    result['errors'] = [error_message]

        log_ids = cache.get('log_ids', [])
        last_running_job = cache.get('last_running_job', None)
        pending_ddl_changes = get_pending_ddl_changes()

        pending_changes = {}
        # if new_tables:
        #     # if there are new tables, we add a empty dict key->value to force a full update layers job
        #     update_all = True
        # else:

        # if not update_all:
        #     update_all = len(new_tables) > 0

        for change in pending_ddl_changes:
            table_name = change['table_name']

            # Normalize to store only the table name
            _table_name = change['table_name'].split('.')[-1].replace('"', '')
            if _table_name in new_tables:
                new_tables_to_set_owners.append(_table_name)

            if table_name not in pending_changes:
                pending_changes[table_name] = []

            pending_changes[table_name] += change['ids']

        iteration = 0
        new_tables_to_set_owners = list(set(new_tables_to_set_owners))
        new_tables_to_update = new_tables_to_set_owners[:]
        while (last_running_job or pending_changes or new_tables_to_update or update_all) and iteration < 200:
            iteration += 1
            if last_running_job:
                job = get_update_layers_job_by_id(last_running_job['data']['id'])
                if job['status'] == 'FINISHED':
                    if log_ids:
                        delete_processed_ddl_changes(log_ids)
                    last_running_job = None
                    log_ids = []
            else:
                log_table_name, log_ids = '', None

                if pending_changes.items():
                    log_table_name, log_ids = pending_changes.popitem()
                elif new_tables_to_update:
                    log_ids = []
                    log_table_name = new_tables_to_update.pop()

                table_name_filter = '' if update_all else log_table_name.split('.')[-1].replace('"', '')
                last_running_job = set_update_layers_job(table_name_filter)
                # Set update_all to False to break the loop if no more pending changes
                update_all = False
                if last_running_job and log_ids:
                    set_status_in_progress(log_ids)

                cache.set('log_ids', log_ids)
                cache.set('last_running_job', last_running_job)
            sleep(3)

    except Exception as ex:
        log_error(f'ERROR: [check_updated_layers] {ex}')
    finally:
        cache.delete(LOCK_KEY)

    # Assign permissions to datasets for newly published layers in GeoNode for the owner
    for new_table in new_tables_to_set_owners:
        owner = grant_table_owner(new_table)
        if owner:
            log_debug(f'set_dataset_permissions -> new_table: {new_table} -- owner: {owner}')
            results_permissions = set_dataset_permissions(
                dataset=new_table,
                username=owner,
                permissions=[
                    'view_resourcebase',
                    'change_resourcebase',
                    'delete_resourcebase',
                    'download_resourcebase',
                ],
            )
            if 'errors' in results_permissions:
                if 'errors' not in result:
                    result['errors'] = []
                result['errors'].extend(results_permissions['errors'])

    if 'errors' in result:
        errors = result.get('errors')
        if not errors:
            return 'Task completed with errors: [Unknown error]'

        if not isinstance(errors, list):
            errors = [errors]

        error_message = ', '.join(errors)

        return f'Task completed with errors: {error_message}'

    return 'Task completed'
