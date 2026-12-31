"""Render pages with the manifest static files storage of the production settings.

Unlike the storage used in development and tests, it raises an error for every
``{% static %}`` reference to a file that ``collectstatic`` did not find.
"""

import re
from pathlib import Path

import pytest
from django.core.management import call_command
from django.test import Client


@pytest.fixture
def production_statics(settings, tmp_path: Path):
    settings.STATIC_ROOT = tmp_path
    settings.STORAGES = {
        **settings.STORAGES,
        "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
    }
    call_command("collectstatic", interactive=False, verbosity=0)


@pytest.mark.django_db
@pytest.mark.usefixtures("production_statics")
@pytest.mark.parametrize("path", ["/", "/accounts/login/"])
def test_public_pages_and_their_statics_are_served(client: Client, path: str):
    page = client.get(path)
    assert page.status_code == 200

    static_urls = set(re.findall(r'(?:href|src)="(/static/[^"#]+)', page.content.decode()))
    assert static_urls
    for url in static_urls:
        response = client.get(url)
        response.close()
        assert response.status_code == 200, url
