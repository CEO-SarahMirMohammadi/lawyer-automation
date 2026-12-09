import os

from django.core.exceptions import ImproperlyConfigured

if os.environ.get("DEPLOYMENT_ENV") != "staging":
    raise ImproperlyConfigured(
        "Set DEPLOYMENT_ENV=staging to use staging settings."
    )

from .production import *  # noqa: F403
