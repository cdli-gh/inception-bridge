import unittest

from inception_bridge.aero import AeroClient
from inception_bridge.config import BridgeConfig
from inception_bridge.project_roles import (
    bring_the_roles_in_line, bring_the_roles_in_line_once_the_account_exists,
    projects_of_the_routing)
from tests.fakes import FakeInception


def config_with_passes() -> BridgeConfig:
    return BridgeConfig(
        inception_url="http://inception.test", inception_username="bridge",
        inception_password="x", deep_link_template="{url}",
        cdli_url="http://cdli.test",
        routing={"sux": "linguistic annotation Sumerian"},
        language_priority=["sux"], users={}, ledger_file=":memory:",
        routing_of_the_passes={
            "words": {"sux": "linguistic annotation Sumerian",
                      "akk": "linguistic annotation Akkadian"}})


class ProjectRolesTest(unittest.TestCase):
    def setUp(self):
        self.inception = FakeInception()
        self.aero = AeroClient("http://inception.test", "bridge", "x",
                               transport=self.inception)
        self.config = config_with_passes()

    def held(self, project_id, user):
        return self.aero.roles_of(project_id, user)

    def test_every_project_of_the_routing_once(self):
        self.assertEqual(projects_of_the_routing(self.config), [
            "linguistic annotation Sumerian",
            "linguistic annotation Akkadian"])

    def test_curator_and_manager_are_granted_on_every_project(self):
        result = bring_the_roles_in_line(
            self.aero, self.config, "rita", ["curator", "manager"])
        self.assertEqual(result.http_status, 200)
        for project_id in (1, 2):
            self.assertEqual(self.held(project_id, "rita"),
                             {"CURATOR", "MANAGER"})

    def test_annotator_is_not_granted_here(self):
        bring_the_roles_in_line(self.aero, self.config, "anna",
                                ["annotator"])
        self.assertEqual(self.held(1, "anna"), set())

    def test_a_role_no_longer_given_is_removed(self):
        self.aero.ensure_annotator(1, "anna")
        self.aero.grant(2, "anna", "CURATOR")
        result = bring_the_roles_in_line(self.aero, self.config, "anna", [])
        self.assertEqual(self.held(1, "anna"), set())
        self.assertEqual(self.held(2, "anna"), set())
        self.assertEqual(result.payload["changes"], [
            {"project": "linguistic annotation Sumerian", "granted": [],
             "removed": ["ANNOTATOR"]},
            {"project": "linguistic annotation Akkadian", "granted": [],
             "removed": ["CURATOR"]}])

    def test_an_annotator_still_given_keeps_the_role(self):
        self.aero.ensure_annotator(1, "anna")
        bring_the_roles_in_line(self.aero, self.config, "anna",
                                ["annotator"])
        self.assertEqual(self.held(1, "anna"), {"ANNOTATOR"})

    def test_unknown_role_refused(self):
        result = bring_the_roles_in_line(self.aero, self.config, "anna",
                                         ["owner"])
        self.assertEqual(result.http_status, 400)
        self.assertEqual(result.payload["code"], "unknown_role")

    def test_the_bridge_leaves_its_own_account_alone(self):
        result = bring_the_roles_in_line(self.aero, self.config, "bridge",
                                         [])
        self.assertEqual(result.http_status, 409)

    def test_unknown_account_in_inception(self):
        self.inception.unknown_users.add("ghost")
        result = bring_the_roles_in_line(self.aero, self.config, "ghost",
                                         ["curator"])
        self.assertEqual(result.http_status, 404)
        self.assertEqual(result.payload["code"], "unknown_user")

    def test_a_new_account_gets_its_roles_once_inception_has_made_it(self):
        self.inception.unknown_users.add("rita")
        work_left_for_later = []
        result = bring_the_roles_in_line_once_the_account_exists(
            self.aero, self.config, "rita", ["curator"],
            wait=lambda seconds: None,
            run_in_the_background=work_left_for_later.append)
        self.assertEqual(result.http_status, 202)
        self.assertEqual(result.payload["status"], "waiting_for_the_account")
        self.assertEqual(self.held(1, "rita"), set())
        self.inception.unknown_users.discard("rita")
        work_left_for_later[0]()
        for project_id in (1, 2):
            self.assertEqual(self.held(project_id, "rita"), {"CURATOR"})

    def test_an_existing_account_gets_its_roles_at_once(self):
        work_left_for_later = []
        result = bring_the_roles_in_line_once_the_account_exists(
            self.aero, self.config, "rita", ["curator"],
            run_in_the_background=work_left_for_later.append)
        self.assertEqual(result.http_status, 200)
        self.assertEqual(work_left_for_later, [])
        self.assertEqual(self.held(1, "rita"), {"CURATOR"})

    def test_waiting_for_an_account_that_never_comes_stops(self):
        self.inception.unknown_users.add("ghost")
        work_left_for_later = []
        seconds_waited = []
        bring_the_roles_in_line_once_the_account_exists(
            self.aero, self.config, "ghost", ["manager"],
            seconds_to_wait=3, wait=seconds_waited.append,
            run_in_the_background=work_left_for_later.append)
        work_left_for_later[0]()
        self.assertEqual(seconds_waited, [1, 1, 1])
        self.assertEqual(self.held(1, "ghost"), set())


if __name__ == "__main__":
    unittest.main()
