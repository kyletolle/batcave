"""Tests for vps/disk-watch.sh.

Runs the real script under cron's minimal PATH with a throwaway HOME. `df`, the
todoist wrapper, the pager and the #watchtower poster are all stubs, so nothing
here can reach Todoist, Slack or PagerDuty.
"""

import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "vps" / "disk-watch.sh"


def _stub(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/bash\n" + body)
    path.chmod(0o755)


@pytest.fixture
def run(tmp_path):
    def _run(pct, add_exit=0, search="No tasks matching.", install_todoist=True):
        home = tmp_path / "home"
        calls = tmp_path / "calls"
        calls.write_text("")
        _stub(tmp_path / "bin" / "df",
              f'echo header\necho "/dev/sda1 38G 31G 5G {pct}% /"\n')
        if install_todoist:
            _stub(home / ".local/bin/todoist",
                  f'echo "todoist $1" >> "{calls}"\n'
                  f'[[ $1 == search ]] && {{ echo "{search}"; exit 0; }}\n'
                  f"exit {add_exit}\n")
        _stub(home / ".local/bin/pagerduty-alert", f'echo "page $*" >> "{calls}"\n')
        poster = home / "projects/batcave-private/scripts/watchtower.py"
        poster.parent.mkdir(parents=True, exist_ok=True)
        poster.write_text(
            f"import sys\nopen({str(calls)!r}, 'a').write('post ' + sys.argv[2] + '\\n')\n")
        # tmp bin first for the df stub; the rest is what cron provides.
        env = {"HOME": str(home), "PATH": f"{tmp_path / 'bin'}:/usr/bin:/bin"}
        proc = subprocess.run(["/bin/bash", str(SCRIPT)], env=env,
                              capture_output=True, text=True, timeout=30)
        return proc, calls.read_text()
    return _run


def test_files_the_task_under_crons_path(run):
    proc, calls = run(85)
    assert proc.returncode == 0, proc.stderr
    assert "todoist add" in calls
    assert "Filed a `bruce` task" in calls
    assert "page " not in calls.replace("no page sent", "")


@pytest.mark.parametrize("kwargs", [{"add_exit": 1}, {"install_todoist": False}])
def test_never_claims_a_task_it_did_not_file(run, kwargs):
    proc, calls = run(85, **kwargs)
    assert proc.returncode == 1
    assert "Could NOT file" in calls
    assert "Filed a" not in calls
    assert "could not file" in proc.stderr


def test_open_task_means_no_new_task_and_no_post(run):
    proc, calls = run(90, search="Found 1 tasks matching 'disk-watch:':")
    assert proc.returncode == 0
    assert "todoist add" not in calls
    assert "post " not in calls


def test_below_threshold_is_silent(run):
    proc, calls = run(84)
    assert proc.returncode == 0
    assert calls == ""


def test_critical_pages(run):
    _, calls = run(96)
    assert "page -k" in calls
    assert "PagerDuty alerted" in calls
    assert "no page sent" not in calls
