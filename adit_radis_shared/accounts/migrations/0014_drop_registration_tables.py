from django.db import migrations


class Migration(migrations.Migration):
    """Drop what django-registration-redux leaves behind.

    Its tables only hold old activation keys, but they reference the users, so that
    the database would refuse to delete a user who has an entry there.
    """

    dependencies = [
        ("accounts", "0013_backfill_email_addresses"),
    ]

    operations = [
        migrations.RunSQL(
            [
                "DROP TABLE IF EXISTS registration_supervisedregistrationprofile",
                "DROP TABLE IF EXISTS registration_registrationprofile",
                # So that an older version of the project can create the tables again.
                "DELETE FROM django_migrations WHERE app = 'registration'",
            ],
            migrations.RunSQL.noop,
        ),
    ]
