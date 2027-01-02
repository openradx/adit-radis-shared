# ADIT-RADIS-Shared

## About

Shared Django apps between ADIT and RADIS.

## Example project

adit-radis-shared has an example app. To start it (for development):

## OIDC login during development

The dev compose file contains a Keycloak service that serves as identity provider. It imports
the realm in the `keycloak` folder on startup, including a client and a user (`kc-user` /
`kc-user`). The Keycloak admin interface is served under <http://keycloak.local:8090>, in a git
worktree with the port from `KEYCLOAK_DEV_PORT` in its `.env`. The client accepts the example
project on any port of `localhost`.

In production the identity provider is a separate service that is not part of this stack, so
Keycloak is only started when its compose profile is enabled:

```
COMPOSE_PROFILES=keycloak uv run cli compose-up
```

The browser and the containers must reach Keycloak under the same URL, otherwise the issuer in
the discovery document does not match. Therefore add the following line to the `/etc/hosts` file
of the host:

```
127.0.0.1 keycloak.local
```

The OIDC login is only offered when `OIDC_SERVER_URL` is set in the `.env` file; it is
empty in `example.env`, so set it to the realm URL given there when you start the stack
with the `keycloak` profile. The port in it must be the one of `KEYCLOAK_DEV_PORT`.

After the first login through the identity provider the user lands on a page saying that the
admins were informed, and the admins get a mail asking them to put the new user into a group. The
mail also warns them if the provider did not confirm the email address.

A project that uses these apps needs the settings of the example project
(`example_project/example_project/settings/base.py`): `allauth.socialaccount` and
`allauth.socialaccount.providers.openid_connect` in `INSTALLED_APPS`, all `SOCIALACCOUNT_*` and
`OIDC_*` settings and `ACCOUNT_SIGNUP_REDIRECT_URL`.
`allauth.socialaccount` is needed even when no identity provider is offered, because the shared
login page loads its template tags.

### Rules of the OIDC login

- **Existing accounts** are joined by their email address (`email_authentication`) and keep their
  password. The provider must send `email_verified` as `true`; for the users of an LDAP directory
  turn on "Trust Email" in Keycloak. No other account may still have the address as a former one,
  the account must not be linked to another user of the provider yet, and its address must be
  verified. One that an admin entered counts as verified, one from an invitation only if the user
  signed up with the link in the mail. Otherwise the login page tells the user that the account
  could not be linked. An admin can then correct the users, the
  email addresses (also mark them as verified) or the social accounts in the Django admin. Turn
  `email_authentication` off for a provider that lets its users enter any address.
- **Nobody can connect a login with an account by themselves**, as someone else at an open browser
  could otherwise keep the access to it. An admin can remove a wrong one in the Django admin
  (social accounts).
- **The Django admin** has no login page of its own any more, as an admin may have no password.
- **Accounts without a password**, as the first OIDC login creates them, can't get one by
  themselves, neither on a page nor with a password reset mail. So whoever is locked at the
  provider can't log in any more. This does not hold for a joined account that still has its
  password, and API tokens stay valid, too: deactivate the user in the Django admin for that.
- **Every login asks for the password** (`"auth_params": {"prompt": "login"}`), as the logout does
  not end the session at the provider. At a shared computer Keycloak suggests the previous user;
  the next one clicks the restart icon beside the name. This prevents mix-ups, but is no barrier
  for someone who manipulates the address of the login.

## Session timeout

Users are logged out after `SESSION_TIMEOUT_MINUTES` (default 60) without a request, and when they
close the browser, however they logged in. API tokens are not affected. What is still open in the
browser stays visible until the next click, and a browser that restores its last session may also
restore the login, as long as the time is not up.

A project needs the following settings of the example project: `SESSION_COOKIE_AGE`,
`SESSION_EXPIRE_AT_BROWSER_CLOSE`, `ACCOUNT_SESSION_REMEMBER` and, after `HtmxMiddleware`, the
`SessionTimeoutMiddleware`. Sessions must be stored in the database, as they are by default. Don't
use `SESSION_SAVE_EVERY_REQUEST` instead: parallel requests would overwrite each other's session data.

An open WebSocket outlives the session, and its messages don't count as activity. So for each message
a consumer must check the user with `channels.auth.get_user({"session": SessionStore(session_key)})`,
as `scope["session"]` is cached, and refuse the message if the user is anonymous. Otherwise it moves
the expiry date with an `update()` as the middleware does, not by saving the session.

Logins from before the update keep their old expiry date until the next request. So delete all sessions
once all containers run the new version: `Session.objects.all().delete()` in the Django shell. This logs
everyone out and discards wizards in progress.

## Invitations

New users with a username and password can only sign up with an invitation. Users with the
`accounts.add_invitation` permission open the invitations page from the admin section, where they
enter an email address. The invitee gets a mail with a link to the sign-up page that is valid
for `INVITATION_VALID_DAYS`. To correct an address, cancel the invitation and send a new one. After the
sign up (and also after the first OIDC login) the admins get a mail, as only they can put the new user
into a group.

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

What a project has to change when it takes the first version with django-allauth, besides the settings
named under "OIDC login during development" and "Session timeout":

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
