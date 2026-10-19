"""docs/tools/screenshots.py and the pages that embed its output agree.

The strict build only notices a screenshot that is missing on disk. These
tests also catch a shot nobody embeds, a page embedding a shot the tool would
never regenerate, and a shot whose ``docs`` page does not use it.
"""
import glob
import os
import re

import hooks
import pytest
import screenshots

DOCS = os.path.join(hooks.REPO_ROOT, 'docs')
IMAGE = re.compile(r'assets/screenshots/([a-z0-9-]+)\.png')


def embedded():
    found = {}
    for path in glob.glob(os.path.join(DOCS, '**', '*.md'), recursive=True):
        with open(path, encoding='utf-8') as fh:
            for name in IMAGE.findall(fh.read()):
                found.setdefault(name, set()).add(
                    os.path.relpath(path, DOCS).replace(os.sep, '/'))
    return found


def test_every_embedded_screenshot_is_captured():
    names = {shot.name for shot in screenshots.SHOTS}
    assert sorted(set(embedded()) - names) == []


def test_every_shot_is_embedded_where_it_says():
    pages = embedded()
    for shot in screenshots.SHOTS:
        assert shot.docs in pages.get(shot.name, set()), shot.name


def test_shot_names_are_unique_and_users_are_seeded():
    names = [shot.name for shot in screenshots.SHOTS]
    assert len(names) == len(set(names))
    for shot in screenshots.SHOTS:
        assert shot.user is None or shot.user in screenshots.SEED_USERS


def test_password_for_follows_the_seed_rule():
    env = {'REWI_SEED_PASSWORD': 'all', 'REWI_SEED_PASSWORD_OUTSIDER': 'own'}
    assert screenshots.password_for('outsider', env) == 'own'
    assert screenshots.password_for('admin_alpha', env) == 'all'
    assert screenshots.password_for('admin_alpha', {}) is None


def test_direct_app_option():
    args = screenshots.parse_args(
        ['--url', 'https://x', '--direct-app', 'sim=http://app:3838'])
    assert args.direct_apps == {'sim': 'http://app:3838'}
    with pytest.raises(SystemExit):
        screenshots.parse_args(['--url', 'https://x', '--direct-app', 'bad'])
