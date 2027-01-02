# ADIT-RADIS-Shared

## About

Shared Django apps between ADIT and RADIS.

## Example project

adit-radis-shared has an example app. To start it (for development):

## Invitations

New users with a username and password can only sign up with an invitation. Users with the
`accounts.add_invitation` permission open the invitations page from the admin section, where they
enter an email address. The invitee gets a mail with a link to the sign-up page that is valid
for `INVITATION_VALID_DAYS`. To correct an address, cancel the invitation and send a new one. After the
sign up the admins get a mail, as only they can put the new user into a group.

The link in the mail confirms the email address. Whoever may invite can also copy a link from the
invitations page and hand it over. It confirms nothing, as they could use it themselves: the mail to
the admins says so, and the address of the new user stays unverified.

Only an admin can change the email address of a user, in the Django admin. A password reset goes to
this address. For this and for the invitations a project needs `ACCOUNT_FORMS` as in the settings of
the example project.

The database allows each username and each email address only once, whatever the capitals. Several
users may have no email address, but they get no mails then, not even to reset the password. So a
second account of the same person, such as one for administration, needs another address or none.

## Upgrading from django-registration-redux

What a project has to change when it takes the first version with django-allauth:

- **Dependency and `INSTALLED_APPS`**: replace `django-registration-redux` and `"registration"` with
  `django-allauth`, `"allauth"` and `"allauth.account"`, in the same release as the migrations, which drop
  the old tables and permissions. Add `allauth.account.middleware.AccountMiddleware` to `MIDDLEWARE`
- **Settings**: remove `REGISTRATION_FORM`, `REGISTRATION_OPEN`, `REGISTRATION_ADMINS` and
  `ACCOUNT_ACTIVATION_DAYS`, and `DJANGO_ADMIN_FULL_NAME` from the `.env` files. Copy all
  `ACCOUNT_*` settings and `INVITATION_VALID_DAYS` from
  `example_project/example_project/settings/base.py`. Without `ACCOUNT_ADAPTER` everyone can sign up.
  `AUTHENTICATION_BACKENDS` stays as it is, with `ActiveGroupModelBackend` as the only one: a second
  backend would give users the permissions of all their groups instead of the active one
- **Production**: copy `ALLAUTH_TRUSTED_PROXY_COUNT` from `production.py`. Otherwise all users share one
  limit for logins, and ten wrong passwords within a minute lock out everyone. With another proxy in
  front of Caddy, Caddy must trust it (`trusted_proxies`) and the count is 2. The logins are counted in
  the cache, so without a shared one in `CACHES`, such as the database, each web replica has its own limit
- **Templates**: replace the URL names `auth_login` with `account_login`, `auth_logout` with
  `account_logout`, and remove the link to `registration_register`, as nobody can sign up without an
  invitation. Add a link to `invitations` to an own admin section, for users with
  `accounts.add_invitation`
- **Waiting registrations**: approve or delete them before the update, as their approval links stop
  working. Afterwards an admin can only activate these users in the Django admin. The email address of
  an inactive user counts as not verified
- **Users with the same username or email address**: each may exist only once now, whatever the capitals.
  Find the duplicates in the Django shell, and change all but one in the Django admin before the update
  (the email address may also be empty). Otherwise the migration stops with a list of these users
  before it changes anything in the accounts, and the new version does not start:

  ```python
  from django.db.models import Count
  from django.db.models.functions import Upper

  for field in ("username", "email"):
      users = User.objects.exclude(**{field: ""}).values(value=Upper(field))
      print(field, list(users.annotate(count=Count("pk")).filter(count__gt=1)))
  ```

## Available apps

### adit_radis_shared.common

Contains common stuff as well as the vendor statics and overwritten templates of django-allauth.
Therefore it must be added before `allauth` in `INSTALLED_APPS`.

### adit_radis_shared.accounts

Contains the custom user model and user profile stuff.

### adit_radis_shared.token_authentication

Token authentication support to access the API of ADIT and RADIS by using a REST API.

## License

- AGPL 3.0 or later
