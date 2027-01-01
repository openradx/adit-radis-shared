# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

ADIT-RADIS-Shared is a Django library providing reusable applications and utilities shared between the ADIT and RADIS medical imaging projects. It includes user authentication, token management, common utilities, and a CLI framework.

**License**: AGPL 3.0 or later

## Essential Commands

All commands use the `uv run cli` pattern:

```bash
# Development setup
uv sync                              # Install dependencies
cp ./example.env ./.env              # Create environment file
uv run cli compose-up -- --watch     # Start dev containers with hot reload
uv run cli compose-down              # Stop containers

# Code quality
uv run cli lint                      # Run ruff, pyright, djlint
uv run cli format-code               # Format with ruff and djlint

# Testing (requires containers running)
uv run cli test                      # Run all tests
uv run cli test -- -k test_name      # Run specific test
uv run cli test -- --cov             # Run with coverage

# Utilities
uv run cli shell                     # Python shell in web container
uv run cli copy-statics              # Copy npm packages to Django static folder
uv run cli show-outdated             # Check for outdated dependencies
uv run cli generate-auth-token       # Generate API authentication token
```

## Architecture

### Tech Stack

- **Backend**: Python 3.12+, Django 6.1+, PostgreSQL 17
- **Async**: Django Channels 4.2.0+, Daphne 4.1.2+ (ASGI server)
- **Task Queue**: Procrastinate 3.0.2+ (PostgreSQL-backed)
- **Frontend**: Bootstrap 5, HTMX 2.0.0, Alpine.js 3.14.0, Cotton components
- **API**: Django REST Framework 3.15.2+

### Django Apps (`adit_radis_shared/`)

- **accounts/**: Custom User model extending AbstractUser with `phone_number`, `department`, `preferences` (JSON), and `active_group` fields. Provides `ActiveGroupMiddleware` for group context switching in multi-organization setups.
- **token_authentication/**: REST API token auth with hashed storage (Django's default password hasher with a fixed salt, never plaintext). Tokens have `token_hashed`, `fraction` (4-char preview), `description`, `expires`, `last_used` fields. Uses `RestTokenAuthentication` class for DRF views.
- **common/**: Shared utilities including:
  - Models: `ProjectSettings`, `AppSettings` (abstract) for system configuration
  - Mixins: `LockedMixin`, `HtmxOnlyMixin`, `RelatedFilterMixin`, `PageSizeSelectMixin`, `RelatedPaginationMixin`
  - Types: `AuthenticatedHttpRequest`, `HtmxHttpRequest`, `AuthenticatedApiRequest`
  - Cotton components (`templates/cotton/`): headings, pagination, `detail-row`, `action-button`,
    `dialog`, `help-button`, `job-actions`, `task-actions`, `job-table`, `form-field`, `form-fields`,
    `form-control`, `form-errors`, `filter-form`
  - `MaintenanceMiddleware` for site-wide maintenance mode with staff bypass
  - `SessionTimeoutMiddleware` that logs out inactive users
  - Template tags, mail utilities, async helpers, HTMX triggers
- **cli/**: Typer-based CLI commands for development, testing, and deployment

### Key Models

**User** (`accounts/models.py`):

- Extends `AbstractUser` with group-based access control
- `active_group`: Currently active group for users with multiple memberships
- `preferences`: JSON field for user-specific settings

**Token** (`token_authentication/models.py`):

- `token_hashed`: Hash of the token (unique)
- `fraction`: First 4 characters for identification without exposing full token
- `expires`: Optional expiration datetime
- `last_used`: Tracks token usage for auditing

**ProjectSettings/AppSettings** (`common/models.py`):

- Singleton pattern for application configuration
- `announcement`: Site-wide announcement text
- `locked`: Maintenance mode flag

### Docker Services

- **init**: One-shot bootstrap (`migrate`, superuser, in dev also example data) after `postgres` is healthy; the other app services wait until it succeeded (`depends_on`)
- **web**: Django dev server with Daphne (port 8000)
- **proxy**: Only in production: Caddy on 80/443, terminates TLS and balances the web replicas (`caddy/Caddyfile`)
- **worker**: Procrastinate background task processor
- **postgres**: PostgreSQL 17 database (port 5432)

### Key Patterns

- **INSTALLED_APPS order**: `daphne` first, then `adit_radis_shared.common` before `allauth`
- **URL routing**: Include app URLs under `accounts/`, `token-authentication/`, `api/token-authentication/`
- **Frontend stack**: Bootstrap 5 + HTMX + Alpine.js (minimal JavaScript, no heavy frameworks)
- **Async support**: Django Channels with Daphne for WebSocket/async views

## Management Commands

```bash
# User management
./manage.py create_superuser          # Create admin user from env vars
./manage.py create_example_users      # Generate test users
./manage.py create_example_groups     # Generate test groups

# Background tasks
./manage.py bg_worker                 # Start Procrastinate worker
```

## Environment Variables

Key variables in `.env` (see `example.env`):

- `ENVIRONMENT`: `development` or `production`
- `DJANGO_SECRET_KEY`: Cryptographic signing key
- `POSTGRES_PASSWORD`: Database password (production only)
- `POSTGRES_DEV_PORT`: Host port of the development database
- `TOKEN_AUTHENTICATION_SALT`: Salt for hashing API tokens (changing it invalidates all existing tokens)
- `DJANGO_ALLOWED_HOSTS`: Comma-separated allowed hosts
- `DJANGO_CSRF_TRUSTED_ORIGINS`: Trusted origins for CSRF
- `SESSION_TIMEOUT_MINUTES`: Minutes without a request after which users are logged out (default `60`)
- `SUPERUSER_USERNAME`, `SUPERUSER_EMAIL`, `SUPERUSER_PASSWORD`, `SUPERUSER_AUTH_TOKEN`: Superuser created by `create_superuser`
- `DJANGO_SERVER_EMAIL`, `DJANGO_EMAIL_URL`, `DJANGO_ADMIN_EMAIL`, `SUPPORT_EMAIL`: Sender, SMTP URL (production only; dev logs mails to the console), error recipient, support contact

## Git Worktrees

In a linked worktree (e.g. `.claude/worktrees/<name>`, into which Claude Code copies the files listed in `.worktreeinclude`), every `uv run cli` command except `init-workspace` first gives the worktree a slot N in its `.env`: the host ports from `docker-compose.dev.yml` shifted by N × 100 (slot 1: web 8100, Postgres 5532, debugger 5778) and `STACK_NAME=example_project_wt<N>_<name>`, so it runs its own containers, volumes and database. The first command picks the slot, skipping any whose ports are in use, and later commands keep it. In a worktree git can't read (its `.git` file points at a path that doesn't exist here, or git refuses it as another user's), these commands stop with an error instead, since its `.env` is still the main checkout's. Values changed by hand in the worktree's `.env` stay; `uv run cli worktree-env --slot N` picks another slot, and with it a new stack name, so an empty database. VS Code's `.vscode/launch.json` attaches to 5678, the main checkout's debugger; in a worktree, attach to its `REMOTE_DEBUGGING_PORT` instead. Before deleting a worktree, run `uv run cli compose-down -- -v`. A worktree deleted without that leaves its stack behind, or only its volumes if it was stopped without `-v`: `docker compose ls -a` lists the projects that still have containers, and `docker volume ls --filter label=com.docker.compose.project --format '{{.Label "com.docker.compose.project"}}' | sort -u` those that still have volumes. For a project named after a worktree that `git worktree list` no longer shows, `docker compose -p <project> down -v` removes its containers, volumes and network, and `docker images --filter label=com.docker.compose.project=<project>` lists the images it leaves for `docker image rm`. Details: `adit_radis_shared/cli/worktree_env.py`.

If a stack fails because a host port is taken ("port is already allocated", "address already in use"), another program holds it: leave that program alone. Set a free port for that variable in this checkout's `.env`; in a worktree, later `uv run cli` commands keep it.

## Code Standards

- **Style Guide**: Google Python Style Guide
- **Line Length**: 100 characters (Ruff), 120 for templates (djlint)
- **Type Checking**: pyright in basic mode
- **Linting**: Ruff with E, F, I, DJ, UP rules
- **Import Order**: isort with first-party: `["adit_radis_shared", "example_project"]`
- **Comments**: only where the code cannot speak for itself; explain *why*, not *what*
- **No history in comments**: describe the code as it is, not how it changed — that
  belongs in the commit message (docstrings too)

### Templates and Cotton Components

For each piece of markup, the first line that fits decides:

1. **Page skeleton**: `{% extends %}` and `{% block %}`
2. **Rendered from Python** (HTMX or WebSocket response, mail): a template named
   `_name.html`, which pages show with `{% include %}`. It may use components
3. **Takes parameters or is used more than once**: a [Cotton](https://django-cotton.com) component,
   never `{% include ... with ... %}`
4. **Splits up one page or layout**: `{% include %}`

Template tags return values, not markup. The exception is `bootstrap_icon`.

Lay out a form in its template, with `<c-form-fields :form="form" />` for all fields below each other or
`<c-form-errors>` and one `<c-form-field>` per field for anything else. `<c-form-control>` is the control
of a field alone, for example inside an input group. CSS classes, placeholders, and Alpine and HTMX
attributes belong there, too, not into the Python form. To filter a table by one field, use
`<c-table-heading title="Tasks" :filter-field="filter.form.status" />` and set `strict = False` in the
view, as an invalid filter then falls back to the default with a notice above the table.

Components live in the `templates/cotton/` folder of an app; what both ADIT and RADIS need belongs in
`adit_radis_shared/common/templates/cotton/`. See them on the example project's Examples page. When
writing one:

- Declare every attribute and named slot that the component reads, with a default:
  `<c-vars title="" :job="None" :class="None" />` (djlint rejects `class=""`). An undeclared one falls
  back to a page variable of the same name
- Undeclared attributes end up in `{{ attrs }}`. Before django-cotton 2.10, a false `:disabled="flag"`
  there renders `disabled="False"`, which disables the button
- Read only `request`, `user` and `csrf_token` from the page, pass everything else as an attribute
- Use slots, not `{% block %}`: a page can't override a block of a component
- Pass text whose line breaks are shown (`pre-line`) as an attribute (`:text="report.body"`), as a slot
  also contains the line breaks of the template
- Never put a value into inline JavaScript, but into a data attribute (see `action_button.html`)
- Test it with the `render` fixture in `common/tests/test_components.py`: `from_string()` alone does not
  compile the Cotton syntax

## Key Dependencies

- **Django Channels**: WebSocket and async view support
- **Daphne**: ASGI server for Channels
- **Procrastinate**: PostgreSQL-backed async task queue
- **django-cotton**: Component-based templating
- **django-htmx**: HTMX integration helpers

## Testing

- **Framework**: pytest with pytest-django, pytest-asyncio, pytest-playwright
- **Settings**: `example_project.settings.test`
- **Test paths**: `adit_radis_shared/**/tests`, `example_project/**/tests`
- **Acceptance tests**: Require dev containers running, marked with `@pytest.mark.acceptance`
- **Timeout**: 60 seconds per test

### Test Fixtures (`pytest_fixtures.py`)

- `channels_live_server`: Live server fixture for async/WebSocket tests
- `in_memory_app`: In-memory Procrastinate connector for task queue testing
- `migrator_ext`: Extended migrator with Procrastinate table cleanup

## Pull Requests

- Before opening a pull request with a larger change, run a structured code review of the whole
  diff (in Claude Code: `/code-review`). Larger means anything that changes behaviour beyond a
  few obvious lines. In doubt, review.
- Add a security review (`/security-review`), whatever the size, if the change touches
  accounts, groups, token authentication, middleware, the generation of secrets and certificates or
  other secrets, or adds a third-party component. ADIT and RADIS both inherit what is wrong here.
- Fix what the reviews find, or say why not. Minor findings count too if the fix is cheap.
- Every commit after the review is reviewed too, also before the pull request is open, but only
  for what it changed. Run `/code-review <first>^..<last>` if it changes behaviour beyond a few
  obvious lines, or a prompt or an instruction for agents beyond a typo. Otherwise read the diff;
  in doubt, run the review. For a merge with conflicts, review the output of
  `git show --remerge-diff <merge>`. If a commit touches what the security review is for, also run
  `/security-review`, which always reads the whole branch as committed. Do this unasked, before
  you report the work as done, and say which you did.
- The description says what each review found, what was done about it, and what was not tested.

## API Examples

### Token Authentication in DRF Views

```python
from rest_framework.response import Response
from rest_framework.views import APIView

from adit_radis_shared.token_authentication.auth import RestTokenAuthentication

class MyAPIView(APIView):
    authentication_classes = [RestTokenAuthentication]

    def get(self, request):
        # request.user is authenticated via token
        return Response({"user": request.user.username})
```

### Creating Tokens Programmatically

```python
from adit_radis_shared.token_authentication.models import Token

# Create a token for a user
token, raw_token = Token.objects.create_token(
    user=user,
    description="API access for script",
    expires=None  # or datetime for expiration
)
# raw_token is only available at creation time - store it securely!
```

## Troubleshooting

Plain `docker compose` does not find the project, and the compose files require `PROJECT_VERSION`
(any value will do). Where a command below says `docker compose`, run
`PROJECT_VERSION=dev docker compose -f docker-compose.base.yml -f docker-compose.dev.yml -p example_project_dev`
instead (in production with `docker-compose.prod.yml` and `-p example_project_prod`). If `.env`
sets `STACK_NAME`, as in every worktree, put that name after `-p`, or you reach the main
checkout's stack.

### ActiveGroupMiddleware Errors

- Ensure user has at least one group assigned
- Check `active_group` is set when user has multiple groups
- Superusers bypass group checks

### Token Authentication Failures

- Tokens are hashed - you cannot retrieve the original token
- Check `expires` field for expired tokens
- Verify `last_used` is being updated (helps diagnose stale tokens)

### Procrastinate Tasks Not Running

- Ensure worker is started: `docker compose logs worker`
- Check PostgreSQL connectivity
- Verify task is registered with `@app.task` decorator

### HTMX Requests Not Working

- Use `HtmxHttpRequest` type hint for proper type checking
- Check `HX-Request` header is present
- Verify CSRF token is included in HTMX requests
