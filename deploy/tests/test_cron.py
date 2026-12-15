"""deploy/cron/crontab against architecture.md 12.3, and run-job.sh behaviour.

run-job.sh is exercised for real against a local HTTP server standing in for
healthchecks.io, so the ping protocol (/start, then /<exit status>) and the
exit-status passthrough are checked, not just read.
"""
import http.server
import os
import re
import subprocess
import threading
from typing import ClassVar

import pytest
from conftest import DEPLOY

RUN_JOB = DEPLOY / 'cron' / 'run-job.sh'


def _architecture_schedule(text):
    section = text.split('### 12.3 Cron', 1)[1].split('\n### ', 1)[0]
    # A row may add a note after the command, e.g. "(no-op while ...)".
    rows = re.findall(r'^\|\s*`([^`]+)`\s*\|\s*`([^`]+)`[^|]*\|\s*$', section, re.MULTILINE)
    return [(schedule.split(), command) for schedule, command in rows]


def _crontab():
    entries = []
    for line in (DEPLOY / 'cron' / 'crontab').read_text().splitlines():
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        fields = line.split()
        schedule, rest = fields[:5], fields[5:]
        assert rest[0] == '/srv/app/cron/run-job.sh', line
        entries.append((schedule, rest[1], ' '.join(rest[2:])))
    return entries


def test_crontab_is_exactly_the_architecture_schedule(architecture):
    expected = _architecture_schedule(architecture)
    assert len(expected) == 10, 'could not parse the 12.3 table'
    actual = [(schedule, command) for schedule, _job, command in _crontab()]
    assert actual == expected


def test_every_cron_job_has_a_healthcheck_variable(services):
    env = services['ckan-cron']['environment']
    example = (DEPLOY / '.env.example').read_text()
    for _schedule, job, _command in _crontab():
        var = 'HC_URL_' + job.upper().replace('-', '_')
        assert var in env, f'ckan-cron needs {var}'
        assert re.search(rf'^{var}=', example, re.MULTILINE), f'.env.example needs {var}'


class _PingRecorder(http.server.BaseHTTPRequestHandler):
    paths: ClassVar[list] = []

    def do_GET(self):
        type(self).paths.append(self.path)
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture
def ping_server():
    _PingRecorder.paths = []
    server = http.server.HTTPServer(('127.0.0.1', 0), _PingRecorder)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f'http://127.0.0.1:{server.server_port}/check', _PingRecorder.paths
    server.shutdown()


def _run_job(*args, env_extra=None):
    env = {'PATH': os.environ['PATH']}
    env.update(env_extra or {})
    return subprocess.run(['sh', str(RUN_JOB), *args], check=False, env=env, capture_output=True,
                          text=True, timeout=60)


def test_run_job_pings_start_and_success(ping_server):
    url, paths = ping_server
    result = _run_job('demo-job', 'true', env_extra={'HC_URL_DEMO_JOB': url})
    assert result.returncode == 0
    assert paths == ['/check/start', '/check/0']


def test_run_job_passes_failure_status_through(ping_server):
    url, paths = ping_server
    result = _run_job('demo_job', 'sh', '-c', 'exit 3', env_extra={'HC_URL_DEMO_JOB': url})
    assert result.returncode == 3
    assert paths == ['/check/start', '/check/3']


def test_run_job_without_url_still_runs():
    result = _run_job('unmonitored', 'sh', '-c', 'echo ran; exit 0')
    assert result.returncode == 0
    assert 'ran' in result.stdout


def test_run_job_unreachable_ping_does_not_fail_the_job():
    result = _run_job('demo', 'true', env_extra={'HC_URL_DEMO': 'http://127.0.0.1:9/x'})
    assert result.returncode == 0


@pytest.mark.parametrize('args', [['only-name'], ['bad name!', 'true'], ['$(id)', 'true']])
def test_run_job_rejects_bad_usage(args):
    assert _run_job(*args).returncode == 64
