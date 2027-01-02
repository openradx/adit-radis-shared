import pytest
from django.core.cache import cache


@pytest.fixture(autouse=True)
def reset_rate_limits():
    """allauth counts logins and sign ups per minute in the cache, which all tests share."""
    cache.clear()
