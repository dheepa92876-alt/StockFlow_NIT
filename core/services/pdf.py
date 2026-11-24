from __future__ import annotations

import os
from pathlib import Path
from django.conf import settings
from django.contrib.staticfiles import finders


def link_callback(uri: str, rel: str = "") -> str:
    """
    Convert HTML URIs to absolute system paths so xhtml2pdf can access
    media and static files.
    """
    if not uri:
        return ""

    if os.path.exists(uri):
        return uri

    static_url = settings.STATIC_URL or "/static/"
    media_url = settings.MEDIA_URL or "/media/"

    if uri.startswith(static_url):
        relative_path = uri[len(static_url):]
        found = finders.find(relative_path)
        if found:
            if isinstance(found, (list, tuple)):
                return str(found[0])
            return str(found)
        if getattr(settings, "STATIC_ROOT", None):
            candidate = os.path.join(settings.STATIC_ROOT, relative_path)
            if os.path.exists(candidate):
                return candidate
    elif uri.startswith(media_url):
        relative_path = uri[len(media_url):]
        if getattr(settings, "MEDIA_ROOT", None):
            candidate = os.path.join(settings.MEDIA_ROOT, relative_path)
            if os.path.exists(candidate):
                return candidate

    return uri
