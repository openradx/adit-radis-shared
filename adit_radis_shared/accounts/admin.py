from allauth.account.decorators import secure_admin_login
from allauth.account.models import EmailAddress
from django.contrib import admin
from django.contrib.auth.admin import GroupAdmin, UserAdmin
from django.contrib.auth.forms import UserChangeForm
from django.contrib.auth.models import Group

from .forms import GroupAdminForm
from .models import Invitation, User


class MyUserChangeForm(UserChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["active_group"].queryset = Group.objects.filter(user__pk=self.instance.pk)  # type: ignore


class MyUserAdmin(UserAdmin):
    form = MyUserChangeForm
    ordering = ("date_joined",)
    list_display = (
        "username",
        "email",
        "date_joined",
        "first_name",
        "last_name",
        "is_staff",
    )
    fieldsets = UserAdmin.fieldsets + (  # type: ignore
        (
            "Additional stuff",
            {"fields": ("phone_number", "department", "active_group")},
        ),
    )
    change_form_template = "loginas/change_form.html"

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        # allauth would otherwise still know the user by the former address, which may
        # belong to someone else by now.
        if change and "email" in form.changed_data:
            EmailAddress.objects.filter(user=obj).delete()


admin.site.register(User, MyUserAdmin)

# The login page of the Django admin only takes a password, which not every admin has.
admin.site.login = secure_admin_login(admin.site.login)  # type: ignore


class MyGroupAdmin(GroupAdmin):
    form = GroupAdminForm


admin.site.unregister(Group)
admin.site.register(Group, MyGroupAdmin)


@admin.register(Invitation)
class InvitationAdmin(admin.ModelAdmin):
    list_display = ("email", "invited_by", "created", "expires", "accepted", "user")
    exclude = ("token",)

    def get_readonly_fields(self, request, obj=None):
        # The link stays the same, so whoever got it at a wrong address could still sign up,
        # then with the corrected one. Cancel the invitation and send a new one instead.
        return ("email", "accepted", "user") if obj else ()
