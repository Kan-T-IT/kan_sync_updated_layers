"""Views for the kan_sync_updated_layers app."""

from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.core.cache import cache
from django.http import HttpResponseRedirect

from .tasks import LOCK_KEY, check_updated_layers


@staff_member_required
def run_update_layers_task(request):
    """Trigger the Celery task to check for updated layers."""

    # Clear the lock key just in case
    cache.delete(LOCK_KEY)
    check_updated_layers.apply_async(kwargs={'update_all': False})

    messages.info(
        request,
        'Layer update has been triggered. This process may take a while; refresh this table again in a few minutes.',
    )

    return HttpResponseRedirect(request.META.get('HTTP_REFERER'))
