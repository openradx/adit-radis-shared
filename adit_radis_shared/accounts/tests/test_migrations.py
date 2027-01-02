import pytest
from django.contrib.admin.models import CHANGE, LogEntry
from django.core.management.base import CommandError
from django.db import connection
from django_test_migrations.migrator import Migrator


@pytest.mark.django_db
def test_0007_convert_institutes_to_groups(migrator_ext: Migrator):
    old_state = migrator_ext.apply_initial_migration(("accounts", "0006_user_active_group"))

    User = old_state.apps.get_model("accounts", "User")
    Institute = old_state.apps.get_model("accounts", "Institute")

    user1 = User.objects.create(
        username="user1",
    )
    user2 = User.objects.create(
        username="user2",
    )
    institute = Institute.objects.create(
        name="Institute 1",
        description="Will unfortunately get lost",
    )
    institute.users.add(user1)
    institute.users.add(user2)

    new_state = migrator_ext.apply_tested_migration(
        ("accounts", "0007_convert_institutes_to_groups")
    )

    Group = new_state.apps.get_model("auth", "Group")
    group = Group.objects.first()

    assert Group.objects.count() == 1
    assert group.name == institute.name
    assert group.user_set.count() == 2
    assert group.user_set.filter(pk=user1.pk).exists()
    assert group.user_set.filter(pk=user2.pk).exists()
    for user in group.user_set.all():
        assert user.active_group == group


@pytest.mark.django_db
def test_0012_stops_if_users_share_a_username_or_an_email_address(migrator_ext: Migrator):
    before = ("accounts", "0011_alter_user_department_alter_user_phone_number")
    User = migrator_ext.apply_initial_migration(before).apps.get_model("accounts", "User")
    miller = User.objects.create(username="miller", email="miller@example.org")
    capitals = User.objects.create(username="Miller", email="")
    admin = User.objects.create(username="miller-admin", email="Miller@Example.org")
    User.objects.create(username="alone", email="")

    with pytest.raises(CommandError) as error:
        migrator_ext.apply_tested_migration(("accounts", "0015_unique_username_and_email"))

    assert str(error.value).splitlines()[1:] == [
        f"- same username: miller (ID {miller.pk}), Miller (ID {capitals.pk})",
        f"- same email address: miller (ID {miller.pk}), miller-admin (ID {admin.pk})",
    ]
    assert "accounts_invitation" not in connection.introspection.table_names()

    User.objects.filter(pk=capitals.pk).update(username="other")
    User.objects.filter(pk=admin.pk).update(email="")
    migrator_ext.apply_tested_migration(("accounts", "0015_unique_username_and_email"))


@pytest.mark.django_db
def test_0013_backfill_email_addresses(migrator_ext: Migrator):
    old_state = migrator_ext.apply_initial_migration(
        [("accounts", "0012_invitation"), ("account", "0009_emailaddress_unique_primary_email")]
    )
    User = old_state.apps.get_model("accounts", "User")
    EmailAddress = old_state.apps.get_model("account", "EmailAddress")
    alone = User.objects.create(username="alone", email="Alone@Example.org")
    without = User.objects.create(username="without", email="")
    inactive = User.objects.create(
        username="inactive", email="inactive@example.org", is_active=False
    )
    done = User.objects.create(username="done", email="done@example.org")
    EmailAddress.objects.create(user=done, email="done@example.org", verified=False, primary=True)
    owner = User.objects.create(username="owner", email="Taken@Example.org")
    former = User.objects.create(username="former", email="new@example.org")
    EmailAddress.objects.create(user=former, email="taken@example.org", verified=True, primary=True)
    kai = User.objects.create(username="kai", email="kai@example.org")
    look_alike = User.objects.create(username="look_alike", email="\N{KELVIN SIGN}ai@example.org")

    new_state = migrator_ext.apply_tested_migration(("accounts", "0013_backfill_email_addresses"))

    EmailAddress = new_state.apps.get_model("account", "EmailAddress")
    assert EmailAddress.objects.count() == 7
    address = EmailAddress.objects.get(user_id=alone.pk)
    assert (address.email, address.verified, address.primary) == ("alone@example.org", True, True)
    # Only one user can have a verified row for an address.
    assert EmailAddress.objects.get(user_id=owner.pk).verified is False
    # Python considers these two the same, unlike the database.
    assert not EmailAddress.objects.filter(user_id__in=[kai.pk, look_alike.pk], verified=True)
    assert not EmailAddress.objects.filter(user_id=without.pk).exists()
    # Nobody knows whether an inactive user ever confirmed the address.
    assert EmailAddress.objects.get(user_id=inactive.pk).verified is False
    # A row that already exists is left alone, whatever it looks like.
    assert EmailAddress.objects.get(user_id=done.pk).verified is False


@pytest.mark.django_db
def test_0014_drop_registration_tables(migrator_ext: Migrator):
    old_state = migrator_ext.apply_initial_migration(("accounts", "0013_backfill_email_addresses"))
    user = old_state.apps.get_model("accounts", "User").objects.create(username="user")
    with connection.cursor() as cursor:
        cursor.execute(
            "CREATE TABLE registration_registrationprofile (id integer PRIMARY KEY, "
            "user_id bigint REFERENCES accounts_user (id) DEFERRABLE INITIALLY DEFERRED)"
        )
        cursor.execute(
            "CREATE TABLE registration_supervisedregistrationprofile (registrationprofile_ptr_id "
            "integer PRIMARY KEY REFERENCES registration_registrationprofile (id))"
        )
        cursor.execute("INSERT INTO registration_registrationprofile VALUES (1, %s)", [user.pk])

    new_state = migrator_ext.apply_tested_migration(("accounts", "0014_drop_registration_tables"))

    tables = connection.introspection.table_names()
    assert not [table for table in tables if table.startswith("registration_")]
    new_state.apps.get_model("accounts", "User").objects.get(pk=user.pk).delete()
    connection.check_constraints()


@pytest.mark.django_db
def test_0014_deletes_the_registration_permissions(migrator_ext: Migrator):
    migrator_ext.apply_initial_migration(("accounts", "0013_backfill_email_addresses"))
    # On its own, as the migrator would otherwise already apply 0014 before it.
    old_state = migrator_ext.apply_tested_migration(
        ("admin", "0003_logentry_add_action_flag_choices")
    )
    ContentType = old_state.apps.get_model("contenttypes", "ContentType")
    Permission = old_state.apps.get_model("auth", "Permission")
    permissions = [
        Permission.objects.create(
            codename="add_something",
            content_type=ContentType.objects.create(app_label=app_label, model="something"),
        )
        for app_label in ("registration", "other")
    ]
    user = old_state.apps.get_model("accounts", "User").objects.create(username="user")
    user.user_permissions.set(permissions)
    group = old_state.apps.get_model("auth", "Group").objects.create(name="group")
    group.permissions.set(permissions)
    log_entry = LogEntry.objects.create(
        user_id=user.pk, content_type_id=permissions[0].content_type_id, action_flag=CHANGE
    )

    new_state = migrator_ext.apply_tested_migration(("accounts", "0014_drop_registration_tables"))

    ContentType = new_state.apps.get_model("contenttypes", "ContentType")
    assert not ContentType.objects.filter(app_label="registration").exists()
    user = new_state.apps.get_model("accounts", "User").objects.get(pk=user.pk)
    group = new_state.apps.get_model("auth", "Group").objects.get(pk=group.pk)
    assert [permission.pk for permission in user.user_permissions.all()] == [permissions[1].pk]
    assert [permission.pk for permission in group.permissions.all()] == [permissions[1].pk]
    log_entry.refresh_from_db()
    assert log_entry.content_type is None
    connection.check_constraints()
