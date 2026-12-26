import pytest
from django.test import Client
from django.urls import reverse
from pytest_django import DjangoAssertNumQueries
from pytest_django.fixtures import Settings


@pytest.mark.django_db
def test_health_does_not_need_the_database(
    client: Client,
    django_assert_num_queries: DjangoAssertNumQueries,
    settings: Settings,
):
    settings.PROJECT_VERSION = "1.2.3"

    # The first request of a process caches the current site
    client.get(reverse("health"))

    # Otherwise the health check would restart the web server when the database is down
    with django_assert_num_queries(0):
        response = client.get(reverse("health"))

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "1.2.3"}
