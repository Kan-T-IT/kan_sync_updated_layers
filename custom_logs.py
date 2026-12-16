"""Custom logging utility for the sync_updated_layers app.
This module provides a simple logging mechanism to log messages to a specified log file.
The log file is located in the 'modules/kan_sync_updated_layers' directory of the project root.
"""

import os
from datetime import datetime

from django.conf import settings

LOG_FILE = os.path.join(settings.PROJECT_ROOT, 'modules', 'kan_sync_updated_layers', 'kan_sync_updated_layers.log')


def log_to_file(message):
    """Log a message to the log file with a timestamp."""

    with open(LOG_FILE, 'a', encoding='utf-8') as f:
        f.write(f'{datetime.now()}: {message}\n')


log_to_file('--- Starting new log entry ---')
