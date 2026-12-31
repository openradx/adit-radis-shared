import django_filters

from .models import ExampleJob


class ExampleJobFilter(django_filters.FilterSet):
    class Meta:
        model = ExampleJob
        fields = ("status",)
