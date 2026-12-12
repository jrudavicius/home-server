import copy
import json
import re
from pathlib import Path
import sys
import unittest
from unittest.mock import call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import configure_github as github


class GitHubSettingsTests(unittest.TestCase):
    def setUp(self):
        self.policy = json.loads(github.RULESET.read_text())
        self.listing = [[{'name': self.policy['name'], 'id': 42}]]
        self.effective = [[{'type': rule['type'], 'ruleset_id': 42} for rule in self.policy['rules']]]

    @patch.object(github, 'api')
    def test_apply_then_retry_creates_one_ruleset_and_verifies_effective_rules(self, api):
        live = dict(self.policy, id=42, rules=self.policy['rules'][::-1])
        api.side_effect = [[[]], {'id': 42}, live, self.effective,
                           self.listing, live, self.effective]
        github.main_rules(True)
        github.main_rules(True)
        writes = [c for c in api.call_args_list if len(c.args) > 1]
        self.assertEqual(writes, [call('rulesets', 'POST', self.policy)])

    @patch.object(github, 'api')
    def test_preserves_live_rule_on_conflict(self, api):
        live = dict(self.policy, bypass_actors=[{'actor_type': 'RepositoryRole', 'actor_id': 5}])
        api.side_effect = [self.listing, live]
        with self.assertRaisesRegex(ValueError, 'differs'):
            github.main_rules(True)
        self.assertTrue(all(len(c.args) == 1 for c in api.call_args_list))

    def test_main_requires_every_validation_suite_from_github_actions(self):
        workflow = (github.RULESET.parents[1] / "workflows/validate.yml").read_text()
        suite_list = re.search(r"^\s*suite: \[([^\]]+)\]", workflow, re.MULTILINE)
        self.assertIsNotNone(suite_list)
        suites = {name.strip() for name in suite_list.group(1).split(",")}
        self.assertIn("myanonamouse", suites)
        self.assertIn("if: matrix.suite == 'myanonamouse'", workflow)
        status = next(r for r in self.policy["rules"] if r["type"] == "required_status_checks")
        checks = status["parameters"]["required_status_checks"]
        expected = {"Configuration validation"} | {f"Smoke: {suite}" for suite in suites}
        self.assertCountEqual([(c["context"], c["integration_id"]) for c in checks],
                              [(name, 15368) for name in expected])

    def test_required_check_integration_must_match(self):
        live = copy.deepcopy(self.policy)
        status = next(rule for rule in live['rules'] if rule['type'] == 'required_status_checks')
        status['parameters']['required_status_checks'][0]['integration_id'] = 1
        self.assertFalse(github.matches(live, self.policy))

    @patch.object(github, 'api')
    def test_sha_pinning_retains_which_actions_are_allowed(self, api):
        settings = {'enabled': True, 'sha_pinning_required': True}
        live = dict(settings, allowed_actions='selected')
        api.side_effect = [dict(live, sha_pinning_required=False), None, live]
        github.sync('Actions', 'actions/permissions', settings, 'PUT', True, preserve=('allowed_actions',))
        api.assert_any_call('actions/permissions', 'PUT', live)
