import io
import os
from pathlib import Path
from typing import Any

import pytest

from adit_radis_shared.cli import commands
from adit_radis_shared.cli.helper import CommandHelper


def create_helper_with_env_file(tmp_path: Path, content: str) -> CommandHelper:
    (tmp_path / ".env").write_text(content)
    helper = CommandHelper()
    helper.root_path = tmp_path
    return helper


def test_find_quoted_env_file_keys_reports_quoted_values(tmp_path: Path):
    helper = create_helper_with_env_file(
        tmp_path,
        (
            "FOO=unquoted value\n"
            'DOUBLE_QUOTED="some value"\n'
            "SINGLE_QUOTED='some value'\n"
            'TRAILING_COMMENT="some value" # a comment\n'
            "EMPTY=\n"
            '# COMMENTED="some value"\n'
        ),
    )

    assert helper.find_quoted_env_file_keys() == [
        "DOUBLE_QUOTED",
        "SINGLE_QUOTED",
        "TRAILING_COMMENT",
    ]


def test_find_quoted_env_file_keys_passes_unquoted_values(tmp_path: Path):
    helper = create_helper_with_env_file(
        tmp_path,
        (
            "BACKUP_CRON=0 3 * * *\n"
            "SITE_NAME=Example Project\n"
            "DJANGO_EMAIL_URL=smtp://localhost:25\n"
        ),
    )

    assert helper.find_quoted_env_file_keys() == []


@pytest.fixture
def executed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any]]]:
    """The commands compose_up executes in tmp_path, with their environment."""
    executed: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(CommandHelper, "_find_project_root", lambda self: tmp_path)
    monkeypatch.setattr(CommandHelper, "_get_project_id", lambda self: "project")
    monkeypatch.setattr(CommandHelper, "get_local_project_version", lambda self: "0.0.0")
    monkeypatch.setattr(CommandHelper, "is_swarm_stack_running", lambda self: False)
    monkeypatch.setattr(
        CommandHelper, "execute_cmd", lambda self, cmd, env: executed.append((cmd, env))
    )
    return executed


def test_compose_up_in_production_detaches_and_passes_env_file_values(
    tmp_path: Path, executed: list[tuple[str, dict[str, Any]]]
):
    (tmp_path / ".env").write_text("ENVIRONMENT=production\nPOSTGRES_PASSWORD=a$b\nNO_VALUE\n")

    commands.compose_up(extra_args=["--remove-orphans"])

    [(cmd, env)] = executed
    assert cmd.endswith("-p project_prod up --detach --wait --no-build --remove-orphans")
    assert env["POSTGRES_PASSWORD"] == "a$b"
    assert env["STACK_NAME"] == "project_prod"
    assert "NO_VALUE" not in env


@pytest.mark.parametrize("password", ["$secret", "a${b", "a${MISSING}b"])
@pytest.mark.parametrize(
    "command", [commands.compose_build, commands.compose_pull, commands.compose_down]
)
def test_compose_commands_in_production_keep_compose_from_reading_the_env_file(
    tmp_path: Path, executed: list[tuple[str, dict[str, Any]]], command: Any, password: str
):
    (tmp_path / ".env").write_text(f"ENVIRONMENT=production\nPOSTGRES_PASSWORD={password}\n")

    command()

    [(_, env)] = executed
    assert env["POSTGRES_PASSWORD"] == password
    assert env["COMPOSE_ENV_FILES"] == os.devnull


@pytest.mark.parametrize("environment", ["development", "production"])
@pytest.mark.parametrize("key", ["BACKUP_DIR", "MOUNT_DIR", "SSL_SERVER_CERT_FILE"])
@pytest.mark.parametrize("variable", ["${FOO}", "$FOO"])
def test_compose_up_rejects_variables_in_paths(
    tmp_path: Path,
    executed: list[tuple[str, dict[str, Any]]],
    environment: str,
    key: str,
    variable: str,
):
    (tmp_path / ".env").write_text(f"ENVIRONMENT={environment}\n{key}={tmp_path}/{variable}/bar\n")

    with pytest.raises(SystemExit, match=key):
        commands.compose_up()

    assert executed == []
    assert [path.name for path in tmp_path.iterdir()] == [".env"]


class FakeStdin(io.StringIO):
    def __init__(self, text: str, is_terminal: bool):
        super().__init__(text)
        self._is_terminal = is_terminal

    def isatty(self) -> bool:
        return self._is_terminal


VOLUME_ARGS = [
    ["-v"],
    ["--volume"],
    ["--volumes"],
    ["--volumes=true"],
    ["-t", "10", "-v"],
    ["-vt10"],
]


@pytest.mark.parametrize("extra_args", VOLUME_ARGS)
def test_compose_down_in_production_deletes_volumes_after_typing_the_stack_name(
    tmp_path: Path,
    executed: list[tuple[str, dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
    extra_args: list[str],
):
    (tmp_path / ".env").write_text("ENVIRONMENT=production\nSTACK_NAME=my_stack\n")
    monkeypatch.setattr("sys.stdin", FakeStdin("my_stack\n", is_terminal=True))

    commands.compose_down(extra_args=extra_args)

    [(cmd, _)] = executed
    assert cmd.endswith(f"-p my_stack down {' '.join(extra_args)}")


@pytest.mark.parametrize("extra_args", VOLUME_ARGS)
@pytest.mark.parametrize(
    ("answer", "is_terminal"),
    [
        ("", True),
        ("\n", True),
        ("y\n", True),
        ("yes\n", True),
        ("other_stack\n", True),
        ("", False),
        ("my_stack\n", False),
    ],
)
def test_compose_down_in_production_keeps_volumes_without_confirmation(
    tmp_path: Path,
    executed: list[tuple[str, dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
    extra_args: list[str],
    answer: str,
    is_terminal: bool,
):
    (tmp_path / ".env").write_text("ENVIRONMENT=production\nSTACK_NAME=my_stack\n")
    monkeypatch.setattr("sys.stdin", FakeStdin(answer, is_terminal))

    with pytest.raises(SystemExit, match="Aborted"):
        commands.compose_down(extra_args=extra_args)

    assert executed == []


@pytest.mark.parametrize(
    ("environment", "extra_args"),
    [
        ("development", ["-v"]),
        ("production", []),
        ("production", ["--remove-orphans", "-t", "10", "--rmi", "local"]),
    ],
)
def test_compose_down_does_not_ask_otherwise(
    tmp_path: Path,
    executed: list[tuple[str, dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
    environment: str,
    extra_args: list[str],
):
    (tmp_path / ".env").write_text(f"ENVIRONMENT={environment}\n")
    monkeypatch.setattr("sys.stdin", io.StringIO())

    commands.compose_down(extra_args=extra_args)

    assert len(executed) == 1


def test_compose_env_is_empty_in_development(tmp_path: Path):
    assert (
        create_helper_with_env_file(
            tmp_path, "ENVIRONMENT=development\nFOO=bar\n"
        ).get_compose_env()
        == {}
    )


def test_randomize_env_secrets_replaces_all_placeholders(
    tmp_path: Path, executed: list[tuple[str, dict[str, Any]]]
):
    example_env = Path(__file__).parents[3] / "example.env"
    (tmp_path / ".env").write_text(example_env.read_text(encoding="utf-8"))

    commands.randomize_env_secrets()

    config = CommandHelper().load_config_from_env_file()
    for key in ["POSTGRES_PASSWORD", "SUPERUSER_PASSWORD", "SUPERUSER_AUTH_TOKEN"]:
        value = config[key]
        assert value and not value.startswith("your_")


@pytest.mark.parametrize(
    ("containers", "is_manager", "services", "expected"),
    [
        ("abc\n", "false", "", True),
        ("", "true", "abc\n", True),
        ("", "true", "", False),
        ("", "false", None, False),
    ],
)
def test_is_swarm_stack_running(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    containers: str,
    is_manager: str,
    services: str | None,
    expected: bool,
):
    def capture_cmd(self: CommandHelper, cmd: str, env: dict[str, str]) -> str:
        assert env["DOCKER_HOST"] == "tcp://foo", "Compose uses this server too"
        if cmd.startswith("docker info"):
            return f"{is_manager}\n"
        output = services if cmd.startswith("docker service") else containers
        assert output is not None, "Only a Swarm manager can list services"
        assert "label=com.docker.stack.namespace=my_stack" in cmd
        return output

    helper = create_helper_with_env_file(
        tmp_path, "ENVIRONMENT=production\nSTACK_NAME=my_stack\nDOCKER_HOST=tcp://foo\n"
    )
    monkeypatch.setattr(CommandHelper, "capture_cmd", capture_cmd)

    assert helper.is_swarm_stack_running() is expected


def test_compose_up_in_development_stays_attached(
    tmp_path: Path, executed: list[tuple[str, dict[str, Any]]]
):
    (tmp_path / ".env").write_text("ENVIRONMENT=development\n")

    commands.compose_up()

    [(cmd, _)] = executed
    assert cmd.endswith("-p project_dev up")


def test_compose_up_refuses_quoted_values(
    tmp_path: Path, executed: list[tuple[str, dict[str, Any]]]
):
    (tmp_path / ".env").write_text('ENVIRONMENT=development\nFOO="bar"\n')

    with pytest.raises(SystemExit, match="FOO"):
        commands.compose_up()

    assert executed == []


def test_compose_up_refuses_to_run_next_to_the_swarm_stack(
    tmp_path: Path,
    executed: list[tuple[str, dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
):
    (tmp_path / ".env").write_text("ENVIRONMENT=production\n")
    monkeypatch.setattr(CommandHelper, "is_swarm_stack_running", lambda self: True)

    with pytest.raises(SystemExit, match="docker stack rm project_prod"):
        commands.compose_up()

    assert executed == []
