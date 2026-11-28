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

    def project_of(self, annotation_pass, lookup="http://site.test/lookup"):
        template = json.loads(
            (TEMPLATES / "sumerian---default.json").read_text(
                encoding="utf-8"))
        return project_template.project_of_a_pass(
            template, annotation_pass, lookup)

    @staticmethod
    def layer(project, name):
        return next(layer for layer in project["layers"]
                    if layer["name"].endswith(name))

    def test_words_pass_opens_its_own_fields_only(self):
        project = self.project_of("words")
        self.assertEqual(project["name"], "Sumerian - words")
        word = self.layer(project, "CDLIWord")
        self.assertEqual(
            [feature["name"] for feature in word["features"]
             if feature["enabled"]],
            ["lemma", "bearer", "pos", "lang", "person"])
        self.assertEqual(
            [feature["name"] for feature in word["features"]
             if feature["visible"]], ["lemma", "pos"])
        lemma = word["features"][0]
        self.assertEqual(lemma["type"], "lookup:string")
        self.assertEqual(json.loads(lemma["traits"])["remoteUrl"],
                         "http://site.test/lookup/lemma")
        self.assertTrue(self.layer(project, "Dependency")["readonly"])
        self.assertTrue(self.layer(project, "CDLIComputed")["readonly"])
        self.assertFalse(self.layer(project, "NamedEntity")["enabled"])
        self.assertTrue(all(
            layer["project_name"] == "Sumerian - words"
            and all(feature["project_name"] == "Sumerian - words"
                    for feature in layer.get("features", []))
            for layer in project["layers"]))

    def test_passes_that_draw_arcs_leave_them_open(self):
        for annotation_pass in ("syntax", "quantities"):
            project = self.project_of(annotation_pass)
            self.assertFalse(
                self.layer(project, "Dependency")["readonly"],
                annotation_pass)

    def test_roles_pass_offers_the_role_names_of_the_plan(self):
        project = self.project_of("roles")
        roles = next(tag_set for tag_set in project["tag_sets"]
                     if tag_set["name"] == "CDLI roles")
        names = [tag["tag_name"] for tag in roles["tags"]]
        self.assertEqual(names[:3], ["giver", "receiver", "conveyor"])
        self.assertIn("theme", names)
        self.assertEqual(names[-1], "none")

    def test_lookup_lists_get_the_key_in_the_header_the_site_asks_for(self):
        template = json.loads(
            (TEMPLATES / "sumerian---default.json").read_text(
                encoding="utf-8"))
        project = project_template.project_of_a_pass(
            template, "words", "http://site.test/lookup", "sesame")
        traits = json.loads(
            self.layer(project, "CDLIWord")["features"][0]["traits"])
        self.assertEqual(traits["authenticationType"], "HEADER")
        self.assertEqual(traits["authentication"], {
            "type": "Header", "header": "X-Api-Key", "value": "sesame"})

    def test_without_lookup_lists_the_lemma_is_typed(self):
        project = self.project_of("words", lookup=None)
        lemma = self.layer(project, "CDLIWord")["features"][0]
        self.assertEqual(lemma["type"], "uima.cas.String")
        self.assertIsNone(lemma["traits"])

    def test_every_field_is_open_without_a_pass(self):
        project = self.project_of(None)
        self.assertEqual(project["name"], "Sumerian - parts")
        self.assertTrue(all(
            feature["enabled"]
            for feature in self.layer(project, "CDLIWord")["features"]))

    def test_unknown_pass_is_refused(self):
        with self.assertRaises(ValueError):
            self.project_of("spelling")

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
