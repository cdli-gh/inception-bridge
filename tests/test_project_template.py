import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from inception_bridge import project_template
from inception_bridge.__main__ import main

TEMPLATES = Path(__file__).parent.parent / "project-template"


class ProjectTemplateTests(unittest.TestCase):
    def test_versioned_templates_name_no_account(self):
        templates = sorted(TEMPLATES.glob("*.json"))
        self.assertEqual(len(templates), 2)
        for template_file in templates:
            project = json.loads(
                template_file.read_text(encoding="utf-8"))
            self.assertEqual(project["project_permissions"], [],
                             template_file.name)
            self.assertEqual(project["project_users"], [],
                             template_file.name)

    def test_managers_come_from_the_environment(self):
        with mock.patch.dict(os.environ, {
                "INCEPTION_PROJECT_MANAGERS": "first, second ,"}):
            self.assertEqual(
                project_template.project_managers_of_the_environment(),
                ["first", "second"])
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(
                project_template.project_managers_of_the_environment(),
                [])

    def test_archive_gives_each_manager_the_three_project_roles(self):
        archive_bytes = project_template.project_archive(
            TEMPLATES / "sumerian---default.json", ["first", "second"])
        with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
            self.assertEqual(archive.namelist(),
                             ["exportedproject.json"])
            project = json.loads(archive.read("exportedproject.json"))
        self.assertEqual(
            project["project_permissions"],
            [{"level": role, "user": manager}
             for manager in ("first", "second")
             for role in ("ADMIN", "CURATOR", "USER")])
        template = json.loads(
            (TEMPLATES / "sumerian---default.json").read_text(
                encoding="utf-8"))
        self.assertEqual(project["layers"], template["layers"])
        self.assertEqual(project["name"], template["name"])

    def test_command_writes_the_archive(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, {
                    "INCEPTION_PROJECT_MANAGERS": "first"}), \
                mock.patch("builtins.print"):
            archive_file = Path(tmp) / "project.zip"
            self.assertEqual(main([
                "project-archive",
                str(TEMPLATES / "akkadian---default.json"),
                "-o", str(archive_file)]), 0)
            with zipfile.ZipFile(archive_file) as archive:
                project = json.loads(
                    archive.read("exportedproject.json"))
            self.assertEqual(len(project["project_permissions"]), 3)


if __name__ == "__main__":
    unittest.main()
