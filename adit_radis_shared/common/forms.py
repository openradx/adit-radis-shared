from django import forms

from adit_radis_shared.accounts.models import User


class RecipientsField(forms.ModelMultipleChoiceField):
    def label_from_instance(self, obj: User):
        return f"{obj.username} <{obj.email}>"


class BroadcastForm(forms.Form):
    recipients = RecipientsField(
        label="Recipients",
        queryset=User.objects.order_by("username"),
    )
    subject = forms.CharField(label="Subject", max_length=200)
    message = forms.CharField(label="Message", max_length=10000, widget=forms.Textarea)
