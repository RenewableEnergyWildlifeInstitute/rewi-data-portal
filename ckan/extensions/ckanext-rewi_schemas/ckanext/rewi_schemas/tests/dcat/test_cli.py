# encoding: utf-8
"""``ckan rewi-dcat crosswalk-doc`` (plain click, no CKAN needed)."""
import pytest

click_testing = pytest.importorskip('click.testing')

from ckanext.rewi_schemas.dcat import cli, crosswalk  # noqa: E402


@pytest.fixture
def runner():
    return click_testing.CliRunner()


def test_writes_the_rendered_crosswalk(runner, tmp_path):
    out = tmp_path / 'docs' / 'developer' / 'dcat-crosswalk.md'
    result = runner.invoke(cli.rewi_dcat, ['crosswalk-doc', str(out)])
    assert result.exit_code == 0, result.output
    assert out.read_text(encoding='utf-8') == crosswalk.render_markdown()


def test_check_passes_when_current(runner, tmp_path):
    out = tmp_path / 'dcat-crosswalk.md'
    out.write_text(crosswalk.render_markdown(), encoding='utf-8')
    result = runner.invoke(cli.rewi_dcat, ['crosswalk-doc', '--check',
                                           str(out)])
    assert result.exit_code == 0
    assert 'up to date' in result.output


@pytest.mark.parametrize('content', [None, 'stale'])
def test_check_fails_when_stale_or_missing(runner, tmp_path, content):
    out = tmp_path / 'dcat-crosswalk.md'
    if content is not None:
        out.write_text(content, encoding='utf-8')
    result = runner.invoke(cli.rewi_dcat, ['crosswalk-doc', '--check',
                                           str(out)])
    assert result.exit_code == 1
    if content is not None:
        assert out.read_text(encoding='utf-8') == content


@pytest.mark.parametrize('title,name', [
    ('Example Survey', 'harvested-example-survey'),
    ('USGS ScienceBase (birds & bats)', 'harvested-usgs-sciencebase-birds-bats'),
])
def test_org_name_for(title, name):
    assert cli.org_name_for(title) == name
