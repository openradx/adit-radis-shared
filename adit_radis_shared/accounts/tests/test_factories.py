import factory.random
import pytest
from django.contrib.auth.models import Group

from adit_radis_shared.accounts.factories import GroupFactory


@pytest.mark.django_db
def test_group_factory_creates_distinct_groups():
    # Both calls draw the same random values, as they otherwise do only by rare chance
    random_state = factory.random.get_random_state()
    group1 = GroupFactory.create()
    factory.random.set_random_state(random_state)
    group2 = GroupFactory.create()

    assert group1.pk != group2.pk
    assert Group.objects.count() == 2


@pytest.mark.django_db
def test_group_factory_returns_existing_group_for_explicit_name():
    group = GroupFactory.create(name="Radiologists")

    assert GroupFactory.create(name="Radiologists").pk == group.pk
    assert Group.objects.count() == 1
