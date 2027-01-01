# ADIT-RADIS-Shared

## About

Shared Django apps between ADIT and RADIS.

## Example project

adit-radis-shared has an example app. To start it (for development):

## OIDC login during development

The dev compose file contains a Keycloak service that serves as identity provider. It imports
the realm in the `keycloak` folder on startup, including a client and a user (`kc-user` /
`kc-user`). The Keycloak admin interface is served under <http://keycloak.local:8090>.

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
with the `keycloak` profile.

After the first login through the identity provider the user lands on a page saying that the
admins were informed, and the admins get a mail asking them to put the new user into a group.

A project that uses these apps needs the settings of the example project
(`example_project/settings/base.py`): `allauth.socialaccount` and
`allauth.socialaccount.providers.openid_connect` in `INSTALLED_APPS`, the
`SOCIALACCOUNT_PROVIDERS` block, `SOCIALACCOUNT_ADAPTER`,
`SOCIALACCOUNT_EMAIL_AUTHENTICATION_AUTO_CONNECT` and `ACCOUNT_SIGNUP_REDIRECT_URL`.
`allauth.socialaccount` is needed even when no identity provider is offered, because the shared
login page loads its template tags.

### Rules of the OIDC login

- **Existing accounts** are joined by their email address (`email_authentication`) and keep their
  password. This needs an `email_verified` of `true` from the provider; for the users of an LDAP
  directory turn on "Trust Email" in Keycloak. It also needs exactly one account with the address, whose address is confirmed or was entered by an admin, and that
  is not yet linked to another user of the provider. Otherwise the login page tells the user that
  the account could not be linked. An admin then corrects the users, the email addresses or the
  social accounts in the Django admin. Turn `email_authentication` off for a provider that lets
  its users enter any address.
- **Accounts without a password**, as the first OIDC login creates them, can't get one by
  themselves, neither on a page nor with a password reset mail. So whoever is locked at the
  provider can't log in any more. This does not hold for a joined account that still has its
  password, and API tokens stay valid, too: deactivate the user in the Django admin for that.
- **Every login asks for the password** (`"auth_params": {"prompt": "login"}`), as the logout does
  not end the session at the provider. At a shared computer Keycloak suggests the previous user;
  the next one clicks the restart icon beside the name. This prevents mix-ups, but is no barrier
  for someone who manipulates the address of the login.

## Invitations

New users with a username and password can only sign up with an invitation. Users with the
`accounts.add_invitation` permission open the invitations page from the admin section, where they
enter an email address. The invitee gets a mail with a link to the sign-up page that is valid
for `INVITATION_VALID_DAYS`. After the sign up (and also after the first OIDC login) the admins
get a mail, as only they can put the new user into a group.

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
