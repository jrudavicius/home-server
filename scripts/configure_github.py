#!/usr/bin/env python3
"""Apply or check the owner-managed settings for jrudavicius/home-server."""

import argparse
import json
from pathlib import Path
import subprocess
import sys


REPO = 'repos/jrudavicius/home-server'
RULESET = Path(__file__).resolve().parents[1] / '.github/rulesets/main.json'


def api(path, method='GET', body=None, paginate=False):
    endpoint = f'{REPO}/{path}' if path else REPO
    command = ['gh', 'api', '--hostname', 'github.com', '--method', method, endpoint]
    if paginate:
        command.extend(['--paginate', '--slurp'])
    if body is not None:
        command.extend(['--input', '-'])
    result = subprocess.run(command, input=json.dumps(body) if body is not None else None,
                            stdout=subprocess.PIPE, text=True, check=True)
    return json.loads(result.stdout) if result.stdout.strip() else None


def matches(actual, desired):
    """Compare managed fields, ignoring response metadata and array ordering."""
    if isinstance(desired, dict):
        return isinstance(actual, dict) and all(
            key in actual and matches(actual[key], value) for key, value in desired.items())
    if isinstance(desired, list):
        return isinstance(actual, list) and len(actual) == len(desired) and all(
            any(matches(item, value) for item in actual) for value in desired)
    return actual == desired


def main_rules(apply):
    desired = json.loads(RULESET.read_text())
    pages = api('rulesets?includes_parents=false&per_page=100', paginate=True)
    existing = [row for page in pages for row in page if row['name'] == desired['name']]
    if len(existing) > 1:
        raise ValueError(f'Multiple rulesets named {desired["name"]!r}. Compare them in repository settings.')
    if existing:
        rule_id = existing[0]['id']
    elif apply:
        rule_id = api('rulesets', 'POST', desired)['id']
    else:
        raise ValueError(f'Missing ruleset {desired["name"]!r}.')

    live = api(f'rulesets/{rule_id}')
    if not matches(live, desired):
        raise ValueError(f'Ruleset {rule_id} differs from {RULESET.name}. Review it in GitHub before editing.')
    effective = {r['type'] for page in api('rules/branches/main?per_page=100', paginate=True)
                 for r in page if r['ruleset_id'] == rule_id}
    if effective != {r['type'] for r in desired['rules']}:
        raise ValueError(f'Ruleset {rule_id} is not fully effective on main.')
    print(f'Verified active main ruleset {rule_id}.')


def sync(label, path, desired, method, apply, preserve=()):
    current = api(path)
    if apply and not matches(current, desired):
        settings = {key: current[key] for key in preserve}
        api(path, method, {**settings, **desired})
        current = api(path)
    if not matches(current, desired):
        raise ValueError(f'{label} differs from the requested settings.')
    print(f'Verified {label}.')


def security_feature(path, apply):
    if apply:
        api(path, 'PUT')
    status = api(path)
    # The alerts endpoint returns HTTP 204 when enabled and 404 when disabled.
    if path != 'vulnerability-alerts' and not matches(status, {'enabled': True}):
        raise ValueError(f'{path} is disabled.')
    if path == 'automated-security-fixes' and status.get('paused'):
        raise ValueError('Dependabot security updates are paused. Resume them in GitHub.')
    print(f'Verified {path}.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true', help='apply settings before checking them')
    apply = parser.parse_args().apply
    api('')  # Check connectivity before attempting independent settings.
    errors = []

    def run(operation, *args, **kwargs):
        try:
            operation(*args, **kwargs)
        except (ValueError, KeyError, subprocess.CalledProcessError) as error:
            errors.append(str(error))
            print(f'Incomplete: {error}', file=sys.stderr)

    run(main_rules, apply)
    run(sync, 'PR merge settings', '', {
        'allow_squash_merge': True, 'allow_merge_commit': False, 'allow_rebase_merge': False,
        'allow_auto_merge': False, 'allow_update_branch': True, 'delete_branch_on_merge': True,
    }, 'PATCH', apply)
    run(sync, 'Actions SHA pinning', 'actions/permissions', {
        'enabled': True, 'sha_pinning_required': True,
    }, 'PUT', apply, preserve=('allowed_actions',))
    run(sync, 'workflow token permissions', 'actions/permissions/workflow', {
        'default_workflow_permissions': 'read', 'can_approve_pull_request_reviews': False,
    }, 'PUT', apply)
    run(sync, 'workflow approval for outside contributors', 'actions/permissions/fork-pr-contributor-approval',
         {'approval_policy': 'all_external_contributors'}, 'PUT', apply)
    run(sync, 'secret scanning and push protection', '', {'security_and_analysis': {
        'secret_scanning': {'status': 'enabled'},
        'secret_scanning_push_protection': {'status': 'enabled'},
    }}, 'PATCH', apply)
    for path in ('vulnerability-alerts', 'automated-security-fixes', 'private-vulnerability-reporting'):
        run(security_feature, path, apply)
    if errors:
        raise ValueError(f'{len(errors)} setting checks need attention.')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        sys.exit(f'GitHub configuration incomplete: {error}')
