"""Compose client for the running site's database and key directory."""

import json
from pathlib import Path
from uuid import UUID

from tools.setup_wizard.kit import SetupError, require
from tools.setup_wizard.usb import execute
from tools.setup_wizard.windows import docker_command

COMMAND = Path("backend/django/mining_api/management/commands/gateway_enrollment.py")


class Backend:
    def __init__(self, project):
        self.project = project.resolve()
        self.compose = [*docker_command(), "compose", "-f", "docker-compose.yml"]

    def request(self, action, credentials, fields=None, folder=None):
        module = self.project / COMMAND
        require(
            module.is_file() and (self.project / ".env").is_file(),
            "Choose the trusted ComPallete checkout with its configured .env file.",
        )
        if action == "session":
            running = execute(
                [*self.compose, "ps", "--status", "running", "--services"],
                "Check Docker Desktop and the selected Compose project.",
                directory=self.project,
            )
            require({"backend", "db"} <= set(running.split()), "Start the existing backend and database first.")
        # Mount only this management command so the live web container never needs a restart.
        compose = self.compose
        if action == "certificates":
            compose = [*compose, "-f", "deploy/gateway-certificates.compose.yml"]
        command = [
            *compose,
            "run",
            "--rm",
            "--no-deps",
            "-T",
            "--pull",
            "never",
            "--volume",
            f"{module}:/app/mining_api/management/commands/gateway_enrollment.py:ro",
        ]
        if folder is not None and folder.is_dir():
            mode = "rw" if action == "prepare" else "ro"
            command.extend(["--volume", f"{folder}:/run/gateway-export:{mode}"])
        command.extend(["backend", "python", "manage.py", "gateway_enrollment", action])
        raw = execute(
            command,
            (
                "Certificate service unavailable. Check Docker, MQTT_SECRETS_DIR and HTTPS_CERT_DIR."
                if action == "certificates"
                else "Local enrollment service failed. Check Docker, the backend image and folder permissions."
            ),
            input_data=json.dumps({**credentials, **(fields or {})}),
            directory=self.project,
            timeout=55,
        )
        try:
            response = json.loads(raw)
        except ValueError:
            raise SetupError("The local service returned an invalid response.") from None
        require(isinstance(response, dict), "Invalid enrollment service result.")
        if "error" in response:
            raise SetupError(response["error"])
        return response

    def session(self, credentials):
        result = self.request("session", credentials)
        require(
            result.get("sites") and str(UUID(result["installation"])) == result["installation"],
            "No eligible installation found.",
        )
        return result
