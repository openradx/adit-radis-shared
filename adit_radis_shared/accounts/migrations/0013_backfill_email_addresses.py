from collections import Counter

from django.db import migrations


def backfill_email_addresses(apps, schema_editor):
    """Give every existing user with an email address the allauth row that a
    sign up through allauth would have created. It is marked verified if the
    user is active: an admin created or approved the account, and the former
    registration confirmed the address with its activation mail before that.

    Anyone could register with any address, so the one of an inactive user stays
    unverified. The user may never have opened the activation mail.

    So does one that is already verified for another user, as allauth allows only
    one verified row per address. Migration 0012 refuses users who share an address,
    but the database tells a few look-alikes apart (such as the Kelvin sign and a k)
    that are the same in lower case. They stay unverified for both users.
    """
    User = apps.get_model("accounts", "User")
    EmailAddress = apps.get_model("account", "EmailAddress")

    users = list(User.objects.exclude(email="").order_by("pk"))
    users_per_email = Counter(user.email.lower() for user in users)
    verified_emails = {
        email.lower()
        for email in EmailAddress.objects.filter(verified=True).values_list("email", flat=True)
    }
    for user in users:
        if EmailAddress.objects.filter(user=user).exists():
            continue
        email = user.email.lower()
        verified = user.is_active and users_per_email[email] == 1 and email not in verified_emails
        EmailAddress.objects.create(user=user, email=email, verified=verified, primary=True)


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0012_invitation"),
        ("account", "0009_emailaddress_unique_primary_email"),
    ]

    operations = [
        migrations.RunPython(backfill_email_addresses, migrations.RunPython.noop),
    ]
