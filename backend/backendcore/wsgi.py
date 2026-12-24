"""WSGI config for the IRCUB backend."""
import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "backendcore.settings")

application = get_wsgi_application()
