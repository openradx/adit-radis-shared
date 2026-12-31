import pytest
from django.test import Client
from django.urls import reverse
from pytest_django import DjangoAssertNumQueries
from pytest_django.asserts import assertContains, assertNotContains
from pytest_django.fixtures import Settings

from adit_radis_shared.accounts.factories import AdminUserFactory, UserFactory

from ..factories import ExampleJobFactory
from ..models import ExampleJob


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


@pytest.mark.django_db
def test_components_page_shows_jobs_of_all_users_link_only_to_staff(client: Client):
    url = reverse("example_components")

    client.force_login(UserFactory())
    assertNotContains(client.get(url), "Show jobs of all users")

    client.force_login(AdminUserFactory())
    assertContains(client.get(url), 'href="?all=1"')
    assertContains(client.get(url, {"all": "1"}), "Show only my jobs")


@pytest.mark.django_db
def test_components_page_passes_table_and_filter_to_the_job_table(client: Client):
    ExampleJobFactory(name="a pending job", status=ExampleJob.Status.PENDING)
    ExampleJobFactory(name="a finished job", status=ExampleJob.Status.DONE)

    response = client.get(reverse("example_components"), {"status": ExampleJob.Status.DONE})

    assertContains(response, "a finished job")
    assertNotContains(response, "a pending job")
    assertContains(response, 'name="status"')


@pytest.mark.django_db
def test_job_table_shows_all_jobs_with_an_invalid_filter(client: Client):
    ExampleJobFactory(name="a pending job", status=ExampleJob.Status.PENDING)

    response = client.get(reverse("example_components"), {"status": "XX"})

    assertContains(response, "a pending job")
    assertContains(response, "Invalid filter, reset to default.")


@pytest.mark.django_db
def test_job_table_switches_to_the_first_page_and_keeps_the_filter(client: Client):
    ExampleJobFactory.create_batch(60, status=ExampleJob.Status.DONE)
    client.force_login(AdminUserFactory())
    url = reverse("example_components")
    status = ExampleJob.Status.DONE

    response = client.get(url, {"status": status, "page": "2"})
    assertContains(response, f'href="?status={status}&amp;all=1"')

    response = client.get(url, {"status": status, "all": "1", "page": "2"})
    assertContains(response, f'href="?status={status}">Show only my jobs')
