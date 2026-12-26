import binascii
import ipaddress
import os
import re
import secrets
import shlex
import string
import subprocess
import sys
import tomllib
from datetime import UTC, datetime, timedelta
from os import urandom
from pathlib import Path
from typing import Any

import environs
import requests
from cryptography import x509
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from django.core.management.utils import get_random_secret_key
from dotenv import dotenv_values
from dunamai import Pattern, Version


class CommandHelper:
    _is_production_cached: bool | None = None

    def __init__(self):
        self.root_path = self._find_project_root()

        project_id = self._get_project_id()
        if project_id == "adit-radis-shared":
            project_id = "example_project"
        self.project_id = project_id

    def _find_project_root(self) -> Path:
        current_directory = Path(__file__).resolve().parent

        while True:
            potential_root = current_directory / "pyproject.toml"
            if potential_root.exists() and potential_root.is_file():
                return current_directory

            current_directory = current_directory.parent
            if current_directory == current_directory.parent:
                raise FileNotFoundError("Could not find pyproject.toml in any parent directory.")

    def _get_project_id(self) -> str:
        config_path = self.root_path / "pyproject.toml"
        if not config_path.exists():
            raise FileNotFoundError(f"Missing {config_path} file!")

        with open(config_path, "rb") as f:
            config = tomllib.load(f)
        project_id = config.get("project", {}).get("name")

        if not project_id:
            raise ValueError(f"Missing project name in {config_path} file!")

        return project_id

    def _get_env_file(self) -> Path:
        env_file = self.root_path / ".env"
        if not env_file.exists():
            sys.exit("Missing .env file!")

        return env_file

    def load_config_from_env_file(self) -> dict[str, str | None]:
        # The containers get the values verbatim, so a ${...} must not be replaced here either
        return dotenv_values(self._get_env_file(), interpolate=False)

    def find_quoted_env_file_keys(self) -> list[str]:
        """Find keys in the .env file whose values are wrapped in quotes.

        The .env file is passed to the containers with the env_file option in the
        compose files. Its raw format passes those values on verbatim (quotes
        included), so quoted values are almost certainly a mistake.
        """
        quoted_keys: list[str] = []
        for line in self._get_env_file().read_text(encoding="utf-8").splitlines():
            match = re.match(
                r"""^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(['"]).*\2(?:\s*#.*)?\s*$""", line
            )
            if match:
                quoted_keys.append(match.group(1))
        return quoted_keys

    def capture_cmd(self, cmd: str, env: dict[str, str] | None = None) -> str:
        """Capture the output of a shell command.

        Args:
            cmd: The command to execute
            env: Additional environment variables to set for the command.
        Returns:
            The output of the command.
        """
        result = subprocess.run(
            cmd,
            shell=True,
            capture_output=True,
            text=True,
            check=True,
            env={**os.environ, **(env or {})},
        )
        return result.stdout

    def execute_cmd(
        self,
        cmd: str,
        env: dict[str, Any] | None = None,
        hidden: bool = False,
    ):
        """Execute a shell command.

        If the SIMULATE environment variable is set to True, the command will not be executed,
        but only printed to stdout.

        Args:
            cmd: The command to execute.
            env: Additional environment variables to set for the command.
            hidden: If True, the command will not be printed to stdout.
        Returns:
            The subprocess.CompletedProcess object.
        """
        simulate = environs.env.bool("SIMULATE", False)
        if simulate and not hidden:
            print(f"Simulating: {cmd}")
        else:
            if not hidden:
                print(f"Executing: {cmd}")

            if not env:
                custom_env = None
            else:
                custom_env = os.environ.copy()
                custom_env.update(env or {})

            try:
                return subprocess.run(cmd, shell=True, check=True, env=custom_env)
            except subprocess.CalledProcessError as e:
                sys.exit(e.returncode)

    def is_production(self) -> bool:
        if self._is_production_cached is None:
            config = self.load_config_from_env_file()

            if "ENVIRONMENT" not in config:
                sys.exit("Missing ENVIRONMENT setting in .env file.")

            environment = config["ENVIRONMENT"]
            if environment not in ["development", "production"]:
                sys.exit(f"Invalid ENVIRONMENT setting {environment} in .env file.")

            _is_production_cached = environment == "production"

        return _is_production_cached

    def get_compose_base_file(self):
        return self.root_path / "docker-compose.base.yml"

    def get_compose_env_file(self):
        if self.is_production():
            return self.root_path / "docker-compose.prod.yml"
        return self.root_path / "docker-compose.dev.yml"

    def get_stack_name(self) -> str:
        config = self.load_config_from_env_file()
        if stack_name := config.get("STACK_NAME", ""):
            return stack_name

        if self.is_production():
            return f"{self.project_id}_prod"
        return f"{self.project_id}_dev"

    def get_compose_override_file(self) -> Path | None:
        override_file = self.root_path / "docker-compose.override.yml"
        if override_file.is_file():
            return override_file
        return None

    def build_compose_cmd(self, profiles: list[str] | None = None) -> str:
        cmd = "docker compose"
        cmd += f" -f {self.get_compose_base_file()}"
        cmd += f" -f {self.get_compose_env_file()}"

        override_file = self.get_compose_override_file()
        if override_file:
            cmd += f" -f {override_file}"

        cmd += f" -p {self.get_stack_name()}"

        if profiles:
            for profile in profiles:
                cmd += f" --profile {profile}"

        return cmd

    def get_compose_env(self) -> dict[str, str]:
        """The variables Compose needs in production to interpolate the compose files.

        Compose would interpolate a $ in the values (e.g. of secrets) it reads from the
        .env file itself, so we pass the values as environment variables and keep it from
        reading the file.
        """
        if not self.is_production():
            return {}

        config = self.load_config_from_env_file()
        env = {key: value for key, value in config.items() if value is not None}
        return {**env, "COMPOSE_ENV_FILES": os.devnull}

    def append_extra_args(self, cmd: str, extra_args: list[str]) -> str:
        """Append caller-supplied arguments as one shell word each.

        execute_cmd runs the command through a shell, so an argument holding a space
        would otherwise arrive as two.
        """
        if not extra_args:
            return cmd

        return cmd + " " + " ".join(shlex.quote(arg) for arg in extra_args)

    def check_compose_up(self):
        result = self.capture_cmd("docker compose ls")
        for line in result.splitlines():
            if line.startswith(self.get_stack_name()) and line.find("running") != -1:
                return True
        return False

    def prepare_environment(self):
        config = self.load_config_from_env_file()

        # Otherwise a folder with that literal name would be created and used
        for key, value in config.items():
            if key.endswith(("_DIR", "_FILE")) and value and "$" in value:
                sys.exit(
                    f"Found a variable in the path {key} in the .env file. Variables are not "
                    "replaced there. Please write out the path."
                )

        backup_dir = config.get("BACKUP_DIR")
        if not backup_dir:
            return

        backup_path = Path(backup_dir)
        if not backup_path.exists():
            print(f"Creating non-existent BACKUP_DIR {backup_path.absolute()}")
            backup_path.mkdir(parents=True, exist_ok=True)
        if not backup_path.is_dir():
            sys.exit(f"Invalid BACKUP_DIR {backup_path.absolute()}.")

    def is_swarm_stack_running(self) -> bool:
        """Check if a Docker Swarm stack with the name of this stack is deployed.

        Its services count even without a running container, as Swarm may start them again
        at any time. Its containers count too, as they outlive the services for a moment
        when the stack is removed.
        """
        # A DOCKER_HOST in the .env file also applies to Compose, so ask the same server
        env = self.get_compose_env()

        label_filter = f"--filter label=com.docker.stack.namespace={self.get_stack_name()}"
        if self.capture_cmd(f"docker ps -q {label_filter}", env).strip():
            return True

        # Only a Swarm manager can list services, on other hosts the command fails
        is_manager = self.capture_cmd("docker info --format '{{.Swarm.ControlAvailable}}'", env)
        if is_manager.strip() != "true":
            return False
        return bool(self.capture_cmd(f"docker service ls -q {label_filter}", env).strip())

    def find_running_container_id(self, name: str):
        cmd = "docker ps -q --filter status=running"
        cmd += f" --filter label=com.docker.compose.project={self.get_stack_name()}"
        cmd += f" --filter label=com.docker.compose.service={name}"
        container_ids = self.capture_cmd(cmd).split()
        return container_ids[0] if container_ids else None

    def confirm(self, question: str) -> bool:
        valid = {"yes": True, "y": True, "ye": True, "no": False, "n": False}
        while True:
            sys.stdout.write(f"{question} [y/N] ")
            choice = input().lower()
            if choice == "":
                return False
            elif choice in valid:
                return valid[choice]
            else:
                sys.stdout.write("Please respond with 'yes' or 'no' (or 'y' or 'n').\n")

    def confirm_volume_deletion(self):
        """Exit unless the user types the name of the stack."""
        stack_name = self.get_stack_name()
        print(
            f"WARNING: This permanently deletes all volumes of the production stack {stack_name}, "
            "including the database. This cannot be undone."
        )
        if not sys.stdin.isatty():
            sys.exit("Aborted. This must be confirmed in a terminal.")
        try:
            answer = input(f"Type the stack name ({stack_name}) to continue: ")
        except EOFError:  # Ctrl+D
            answer = ""
        if answer.strip() != stack_name:
            sys.exit("Aborted. Nothing was stopped or deleted.")

    def get_latest_remote_version_tag(self, owner, repo) -> str | None:
        url = f"https://api.github.com/repos/{owner}/{repo}/tags"
        response = requests.get(url)
        response.raise_for_status()
        tags = response.json()

        semantic_version_pattern = re.compile(r"^(\d+\.\d+\.\d+)$")
        semantic_tags = [tag["name"] for tag in tags if semantic_version_pattern.match(tag["name"])]

        if semantic_tags:
            latest_tag = semantic_tags[0]
            return latest_tag

        return None

    def get_project_version(self) -> str:
        return Version.from_git(pattern=Pattern.DefaultUnprefixed).serialize()

    def get_local_project_version(self) -> str:
        return f"{self.get_project_version()}-local"

    def generate_django_secret_key(self):
        return get_random_secret_key()

    def generate_secure_password(self, length=12):
        # Without the characters that have a special meaning in an .env file
        punctuation = "".join(c for c in string.punctuation if c not in "\"'`$#\\")
        characters = string.ascii_letters + string.digits + punctuation
        return "".join(secrets.choice(characters) for _ in range(length))

    def generate_auth_token(self, length=20):
        return binascii.hexlify(urandom(length)).decode()

    def generate_self_signed_certificates(
        self,
        hostname: str,
        ip_addresses: list[str] | None = None,
        private_key: rsa.RSAPrivateKey | None = None,
    ):
        """Generates self signed certificates for a hostname, and optional IP addresses."""

        # Generate our key
        if private_key is None:
            private_key = rsa.generate_private_key(
                public_exponent=65537,
                key_size=2048,
                backend=default_backend(),
            )

        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, hostname)])

        # best practice seem to be to include the hostname in the SAN,
        # which *SHOULD* mean COMMON_NAME is ignored.
        alt_names: list[x509.GeneralName] = [x509.DNSName(hostname)]

        # allow addressing by IP, for when you don't have real DNS (common in testing scenarios)
        if ip_addresses:
            for addr in ip_addresses:
                # openssl wants DNSnames for ips...
                alt_names.append(x509.DNSName(addr))
                # ... whereas golang's crypto/tls is stricter, and needs IPAddresses
                # note: older versions of cryptography do not understand ip_address objects
                alt_names.append(x509.IPAddress(ipaddress.ip_address(addr)))

        san = x509.SubjectAlternativeName(alt_names)

        # path_len=0 means this cert can only sign itself, not other certs.
        now = datetime.now(UTC)
        basic_constraints = x509.BasicConstraints(ca=True, path_length=0)
        cert = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(private_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now)
            .not_valid_after(now + timedelta(days=10 * 365))
            .add_extension(basic_constraints, False)
            .add_extension(san, False)
            .sign(private_key, hashes.SHA256(), default_backend())
        )
        cert_pem = cert.public_bytes(encoding=serialization.Encoding.PEM)
        key_pem = private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )

        return cert_pem, key_pem

    def generate_chain_file_for_host(self, hostname: str):
        """Generates the chain file for a signed certificate"""
        url = (
            f"https://whatsmychaincert.com/generate?include_leaf=1&host={hostname}"
            "&submit_btn=Generate+Chain&include_root=1"
        )
        response = requests.get(url)
        response.raise_for_status()
        chain_pem = response.content
        return chain_pem

    def print_uv_outdated(self):
        # Run the uv tree command and capture its text output.
        result = subprocess.run(
            ["uv", "tree", "--outdated", "--depth", "1"],
            capture_output=True,
            text=True,
            check=True,
        )
        result = self.capture_cmd("uv tree --depth 1 --outdated")

        # Sample line: "├── django v5.1.2 (latest: v5.1.3)"
        pattern = re.compile(r"^[│├└─]+\s+([\w\-\._]+)\s+v([\d\.]+).*?\(latest:\s*v([\d\.]+)\)")

        for line in result.splitlines():
            match = pattern.search(line)
            if match:
                pkg_name = match.group(1)
                installed = match.group(2)
                latest = match.group(3)
                if installed != latest:
                    print(f"{pkg_name}: {installed} (latest: {latest})")
