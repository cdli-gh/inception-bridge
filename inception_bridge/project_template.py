"""INCEpTION project archives made from the versioned templates.

The templates in project-template/ carry the layer configuration and
no account names. Who manages a project is said where the project is
made: ``INCEPTION_PROJECT_MANAGERS`` names the INCEpTION accounts,
separated by commas, and each gets the three project roles in the
archive that is imported.
"""

from __future__ import annotations

import io
import json
import os
import zipfile
from pathlib import Path

NAME_OF_THE_PROJECT_FILE_IN_THE_ARCHIVE = "exportedproject.json"
ENVIRONMENT_VARIABLE_OF_THE_PROJECT_MANAGERS = "INCEPTION_PROJECT_MANAGERS"
PROJECT_ROLES_OF_A_MANAGER = ("ADMIN", "CURATOR", "USER")


def project_managers_of_the_environment() -> list[str]:
    names = os.environ.get(ENVIRONMENT_VARIABLE_OF_THE_PROJECT_MANAGERS, "")
    return [name.strip() for name in names.split(",") if name.strip()]


def project_with_its_managers(template: dict,
                              project_managers: list[str]) -> dict:
    project = dict(template)
    project["project_permissions"] = [
        {"level": role, "user": manager}
        for manager in project_managers
        for role in PROJECT_ROLES_OF_A_MANAGER]
    project["project_users"] = []
    return project


def project_archive(template_file: Path,
                    project_managers: list[str]) -> bytes:
    """The zip archive INCEpTION imports, as bytes."""
    template = json.loads(template_file.read_text(encoding="utf-8"))
    archive_in_memory = io.BytesIO()
    with zipfile.ZipFile(archive_in_memory, "w",
                         zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            NAME_OF_THE_PROJECT_FILE_IN_THE_ARCHIVE,
            json.dumps(project_with_its_managers(template,
                                                 project_managers),
                       ensure_ascii=False, indent=2))
    return archive_in_memory.getvalue()
