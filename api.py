"""Module to manage the API requests."""

import base64

import requests
from django.conf import settings
from requests.auth import HTTPBasicAuth

from .constants import GEOSERVER_STORE, GEOSERVER_WORKSPACE
from .messages import log_debug, log_error


def get_base64_token(user: str, password: str) -> str:
    """Get the base64 token for the user and password."""
    return base64.b64encode(f'{user}:{password}'.encode()).decode()


# TODO: Implement paged results
def get_running_update_layers_jobs(job_id: int = 0, status_filter=None) -> requests.Response:
    """Get running updatelayers jobs from GeoNode API.
    If job_id is 0, return all jobs.
    If job_id is different to 0, return the job with that id."""

    # status = "RUNNING"

    url = f'{settings.SYNC_GEONODE_URL_BASE}/api/v2/management/commands/updatelayers/jobs/'

    payload = {}

    if GEOSERVER_STORE:
        payload['store'] = GEOSERVER_STORE

    if GEOSERVER_WORKSPACE:
        payload['workspace'] = GEOSERVER_WORKSPACE

    if job_id:
        url += f'{job_id}/'

    token = get_base64_token(settings.SYNC_GEONODE_USER, settings.SYNC_GEONODE_PASSWORD)
    headers_list = {'Accept': '*/*', 'Authorization': f'Basic {token}'}

    response = requests.request('GET', url, data=payload, headers=headers_list)

    return response


def get_update_layers_jobs() -> list:
    """Get running updatelayers jobs from GeoNode API."""

    result = []
    response = get_running_update_layers_jobs()

    if response.status_code == 200:
        result = response.json()['data']

    return result


def get_update_layers_job_by_id(job_id: int) -> dict:
    """Get a running job by id from GeoNode API."""

    response = get_running_update_layers_jobs(job_id=job_id)

    if response.status_code == 200:
        return response.json()

    return {}


def set_update_layers_job(filter=''):
    """Set a new updatelayers job in GeoNode API."""

    token = get_base64_token(settings.SYNC_GEONODE_USER, settings.SYNC_GEONODE_PASSWORD)
    result = None
    url = f'{settings.SYNC_GEONODE_URL_BASE}/api/v2/management/commands/updatelayers/'
    headers = {'Authorization': f'Basic {token}', 'content-type': 'application/json'}
    payload = {}

    if GEOSERVER_STORE:
        payload['store'] = GEOSERVER_STORE

    if GEOSERVER_WORKSPACE:
        payload['workspace'] = GEOSERVER_WORKSPACE

    if filter:
        payload['kwargs'] = {'filter': filter}

    response = requests.request('POST', url, json=payload, headers=headers)

    if response.status_code in [200, 201]:
        result = response.json()

    return result


def publish_layer_to_geoserver(layer_name, workspace='geonode', store='geonode_data'):
    """Publish an existing layer in the database to geoserver."""

    geoserver_url = settings.SYNC_GEOSERVER_URL
    geoserver_user = settings.SYNC_GEOSERVER_USER
    geoserver_pass = settings.SYNC_GEOSERVER_PASSWORD

    url = f'{geoserver_url}/rest/workspaces/{workspace}/datastores/{store}/featuretypes/'

    result = {}
    try:
        xml = f'<featureType><name>{layer_name}</name><enabled>false</enabled></featureType>'
        headers = {'Content-Type': 'application/xml'}
        r = requests.post(
            url=url,
            auth=HTTPBasicAuth(geoserver_user, geoserver_pass),
            data=xml,
            headers=headers,
            verify=False,
        )

        layer_already_exists_message = f"Resource named '{layer_name}' already exists in store"

        if r.status_code == 201:
            print(f'Layer {layer_name} published successfully.')
            result['success'] = True
        elif r.status_code == 500 and layer_already_exists_message in r.text:
            log_error(layer_already_exists_message)
            result['errors'] = [layer_already_exists_message]
        else:
            error_message = f'Error publishing layer {layer_name}. Status code: {r.status_code}. Response {r.text}'
            log_error(error_message)
            result['errors'] = [error_message]
    except Exception as e:
        error_message = str(e)
        log_error(error_message)
        result['errors'] = [error_message]

    return result


def get_geoserver_layer_by_name(layer_name, workspace='geonode', store='geonode_data'):
    """Get a geoserver layer by name."""

    geoserver_url = settings.SYNC_GEOSERVER_URL
    geoserver_user = settings.SYNC_GEOSERVER_USER
    geoserver_pass = settings.SYNC_GEOSERVER_PASSWORD

    url = f'{geoserver_url}/rest/workspaces/{workspace}/datastores/{store}/featuretypes/{layer_name}'

    layer_info = None
    try:
        headers = {'Accept': 'application/json'}
        r = requests.get(
            url=url,
            auth=HTTPBasicAuth(geoserver_user, geoserver_pass),
            headers=headers,
            verify=False,
        )

        if r.status_code == 200:
            layer_info = r.json()
        elif r.status_code == 404:
            log_debug(f'Layer {layer_name} not found in GeoServer.')
        else:
            log_error(f'Error getting layer {layer_name}. Status code: {r.status_code}. Response {r.text}')
    except Exception as e:
        log_error(str(e))

    return layer_info
