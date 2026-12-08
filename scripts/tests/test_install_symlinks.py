"""Tests for bin/install-symlinks.sh.

Each test builds a throwaway pair of repos (batcave + batcave-private, side by
side) and a throwaway ~/.local/bin, then runs the real script against them.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "bin" / "install-symlinks.sh"
MANIFEST = REPO / "bin" / "symlinks.manifest"


def _exe(path: Path, body: str = "#!/usr/bin/env bash\necho hi\n") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    path.chmod(0o755)


@pytest.fixture
def world(tmp_path):
    """A fake checkout layout: <tmp>/batcave, <tmp>/batcave-private, <tmp>/home."""
    pub = tmp_path / "batcave"
    (pub / "bin").mkdir(parents=True)
    shutil.copy2(SCRIPT, pub / "bin" / "install-symlinks.sh")
    _exe(pub / "bin" / "todoist")
    _exe(pub / "bin" / "sleep-update")
    _exe(pub / "scripts" / "tts.sh")
    _exe(pub / "bin" / "pagerduty-alert")
    (pub / "bin" / "symlinks.manifest").write_text(
        "# comment line\n"
        "\n"
        "todoist        bin/todoist\n"
        "sleep-update   bin/sleep-update   # trailing comment\n"
        "tts            scripts/tts.sh\n"
        "pagerduty-alert bin/pagerduty-alert vps\n"
    )
    home = tmp_path / "home"
    home.mkdir()
    return {"pub": pub, "priv": tmp_path / "batcave-private", "home": home,
            "dest": home / ".local" / "bin"}


def run(world, *args):
    env = dict(os.environ, HOME=str(world["home"]))
    return subprocess.run(
        ["bash", str(world["pub"] / "bin" / "install-symlinks.sh"), *args],
        capture_output=True, text=True, env=env,
    )


def links(dest: Path) -> dict:
    return {p.name: os.readlink(p) for p in sorted(dest.iterdir()) if p.is_symlink()}


def test_links_public_entries_and_skips_vps_by_default(world):
    r = run(world)
    assert r.returncode == 0, r.stdout + r.stderr
    pub = world["pub"]
    assert links(world["dest"]) == {
        "sleep-update": str(pub / "bin" / "sleep-update"),
        "todoist": str(pub / "bin" / "todoist"),
        "tts": str(pub / "scripts" / "tts.sh"),
    }


def test_vps_flag_adds_faramir_only_entries(world):
    r = run(world, "--vps")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "pagerduty-alert" in links(world["dest"])


def test_rerun_is_idempotent(world):
    assert run(world).returncode == 0
    before = links(world["dest"])
    r = run(world)
    assert r.returncode == 0, r.stdout + r.stderr
    assert links(world["dest"]) == before
    assert "0 linked, 3 already in place, 0 need a look" in r.stdout


def test_private_manifest_overrides_public_name(world):
    priv = world["priv"]
    _exe(priv / "bin" / "todoist")
    _exe(priv / "bin" / "bat-preview")
    (priv / "bin" / "symlinks.manifest").write_text(
        "todoist      bin/todoist\nbat-preview  bin/bat-preview\n"
    )
    r = run(world)
    assert r.returncode == 0, r.stdout + r.stderr
    got = links(world["dest"])
    assert got["todoist"] == str(priv / "bin" / "todoist")
    assert got["bat-preview"] == str(priv / "bin" / "bat-preview")
    assert "overrides batcave" in r.stdout


def test_no_private_flag_ignores_private_repo(world):
    priv = world["priv"]
    _exe(priv / "bin" / "todoist")
    (priv / "bin" / "symlinks.manifest").write_text("todoist bin/todoist\n")
    r = run(world, "--no-private")
    assert r.returncode == 0
    assert links(world["dest"])["todoist"] == str(world["pub"] / "bin" / "todoist")


def test_never_overwrites_a_real_file_without_force(world):
    dest = world["dest"]
    dest.mkdir(parents=True)
    (dest / "todoist").write_text("hand-written wrapper\n")
    r = run(world)
    assert r.returncode == 1
    assert "BLOCKED" in r.stdout
    assert (dest / "todoist").read_text() == "hand-written wrapper\n"
    assert not (dest / "todoist").is_symlink()
    # Everything else still got linked.
    assert set(links(dest)) == {"sleep-update", "tts"}


def test_symlink_pointing_elsewhere_needs_force(world, tmp_path):
    dest = world["dest"]
    dest.mkdir(parents=True)
    _exe(tmp_path / "somewhere" / "else" / "todoist")
    elsewhere = str(tmp_path / "somewhere" / "else" / "todoist")
    (dest / "todoist").symlink_to(elsewhere)
    r = run(world)
    assert r.returncode == 1
    assert "DIFFERS" in r.stdout
    assert os.readlink(dest / "todoist") == elsewhere

    r = run(world, "--force")
    assert r.returncode == 0, r.stdout + r.stderr
    assert os.readlink(dest / "todoist") == str(world["pub"] / "bin" / "todoist")


def test_dry_run_changes_nothing(world):
    r = run(world, "--dry-run", "--vps")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "linked   todoist" in r.stdout
    assert not world["dest"].exists()


def test_missing_target_is_reported(world):
    (world["pub"] / "bin" / "todoist").unlink()
    r = run(world)
    assert r.returncode == 1
    assert "MISSING  todoist" in r.stdout
    assert set(links(world["dest"])) == {"sleep-update", "tts"}


def test_bad_manifest_line_is_rejected(world):
    with open(world["pub"] / "bin" / "symlinks.manifest", "a") as f:
        f.write("broken-line-with-no-target\n")
    r = run(world)
    assert r.returncode == 2
    assert "expected '<name> <target> [vps]'" in r.stderr


def test_custom_dest(world, tmp_path):
    dest = tmp_path / "elsewhere"
    r = run(world, "--dest", str(dest))
    assert r.returncode == 0
    assert set(links(dest)) == {"sleep-update", "todoist", "tts"}


def test_force_moves_a_real_file_aside(world):
    dest = world["dest"]
    dest.mkdir(parents=True)
    (dest / "todoist").write_text("old heredoc wrapper\n")
    (dest / "todoist.bak").write_text("an earlier backup\n")
    r = run(world, "--force")
    assert r.returncode == 0, r.stdout + r.stderr
    assert os.readlink(dest / "todoist") == str(world["pub"] / "bin" / "todoist")
    assert (dest / "todoist.bak").read_text() == "an earlier backup\n"
    assert (dest / "todoist.bak.1").read_text() == "old heredoc wrapper\n"


def test_directory_in_the_way_is_never_touched(world):
    dest = world["dest"]
    (dest / "todoist").mkdir(parents=True)
    r = run(world, "--force")
    assert r.returncode == 1
    assert "is a directory" in r.stdout
    assert (dest / "todoist").is_dir() and not (dest / "todoist").is_symlink()


def test_equivalent_paths_count_as_in_place(world, tmp_path):
    """Relative links and links through a symlinked dir reach the same file."""
    dest = world["dest"]
    dest.mkdir(parents=True)
    alias = tmp_path / "projects-alias"
    alias.symlink_to(world["pub"].parent)
    (dest / "todoist").symlink_to(os.path.relpath(world["pub"] / "bin" / "todoist", dest))
    (dest / "tts").symlink_to(alias / "batcave" / "scripts" / "tts.sh")
    r = run(world)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "1 linked, 2 already in place, 0 need a look" in r.stdout
    assert not os.readlink(dest / "todoist").startswith("/")  # left as written


def test_dangling_link_is_repointed_without_force(world):
    dest = world["dest"]
    dest.mkdir(parents=True)
    (dest / "todoist").symlink_to("/old/clone/that/is/gone/todoist")
    r = run(world)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "was dangling" in r.stdout
    assert os.readlink(dest / "todoist") == str(world["pub"] / "bin" / "todoist")


def test_existing_link_into_private_repo_is_kept_even_with_force(world):
    """With no private manifest yet, never undo faramir's telemetry shim."""
    shim = world["priv"] / "bin" / "todoist"
    _exe(shim)
    dest = world["dest"]
    dest.mkdir(parents=True)
    (dest / "todoist").symlink_to(shim)
    for args in ((), ("--force",)):
        r = run(world, *args)
        assert r.returncode == 0, r.stdout + r.stderr
        assert "kept     todoist" in r.stdout
        assert os.readlink(dest / "todoist") == str(shim)


def test_once_private_manifest_exists_it_decides(world):
    """Without --vps, a link to the vps-only shim is flagged, never swapped, even with --force."""
    priv = world["priv"]
    shim = priv / "bin" / "todoist"
    _exe(shim)
    (priv / "bin" / "symlinks.manifest").write_text("todoist bin/todoist vps\n")
    dest = world["dest"]
    dest.mkdir(parents=True)
    (dest / "todoist").symlink_to(shim)
    for args in ((), ("--force",)):
        r = run(world, *args)
        assert r.returncode == 1 and "VPS-ONLY todoist" in r.stdout, r.stdout
        assert os.readlink(dest / "todoist") == str(shim)
    # Off faramir, the way back to the public wrapper is to delete the link.
    (dest / "todoist").unlink()
    r = run(world)
    assert r.returncode == 0, r.stdout + r.stderr
    assert os.readlink(dest / "todoist") == str(world["pub"] / "bin" / "todoist")
    r = run(world, "--vps", "--force")
    assert r.returncode == 0, r.stdout + r.stderr
    assert os.readlink(dest / "todoist") == str(shim)


def test_private_vps_entries_only_with_vps(world):
    priv = world["priv"]
    _exe(priv / "bin" / "todoist")
    (priv / "bin" / "symlinks.manifest").write_text("todoist bin/todoist vps\n")
    assert run(world).returncode == 0
    assert os.readlink(world["dest"] / "todoist") == str(world["pub"] / "bin" / "todoist")


def test_crlf_manifest_still_works(world):
    m = world["pub"] / "bin" / "symlinks.manifest"
    m.write_bytes(m.read_bytes().replace(b"\n", b"\r\n"))
    r = run(world, "--vps")
    assert r.returncode == 0, r.stdout + r.stderr
    assert set(links(world["dest"])) == {"pagerduty-alert", "sleep-update", "todoist", "tts"}


def test_missing_private_dir_given_explicitly_is_an_error(world, tmp_path):
    r = run(world, "--private", str(tmp_path / "nope"))
    assert r.returncode == 2
    assert "--private directory not found" in r.stderr


def test_only_vps_entries_and_no_vps_flag(world):
    (world["pub"] / "bin" / "symlinks.manifest").write_text("pagerduty-alert bin/pagerduty-alert vps\n")
    r = run(world)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "0 linked, 0 already in place, 0 need a look" in r.stdout


# --- The real manifest stays in step with bin/ ----------------------------

FARAMIR_ONLY = {"ccusage-log", "moshi-notify", "ob-sync-check", "pagerduty-alert", "qmd-receive"}


def test_real_manifest_runs_clean_through_the_script(tmp_path):
    """Run the shipped script on the shipped manifest, not a fixture."""
    env = dict(os.environ, HOME=str(tmp_path))
    dest = tmp_path / ".local" / "bin"
    base = subprocess.run(["bash", str(SCRIPT), "--no-private"],
                          capture_output=True, text=True, env=env)
    assert base.returncode == 0, base.stdout + base.stderr
    without_vps = set(links(dest))
    vps = subprocess.run(["bash", str(SCRIPT), "--no-private", "--vps"],
                         capture_output=True, text=True, env=env)
    assert vps.returncode == 0, vps.stdout + vps.stderr
    assert set(links(dest)) - without_vps == FARAMIR_ONLY
    for name, target in links(dest).items():
        assert Path(target).resolve() == (REPO / _real_manifest_entries()[name]).resolve()


def _real_manifest_entries():
    entries = {}
    for line in MANIFEST.read_text().splitlines():
        fields = line.split("#", 1)[0].split()
        if fields:
            entries[fields[0]] = fields[1]
    return entries


def test_real_manifest_targets_exist_and_are_executable():
    for name, target in _real_manifest_entries().items():
        path = REPO / target
        assert path.is_file(), f"{name}: {target} does not exist"
        assert os.access(path, os.X_OK), f"{name}: {target} is not executable"


def test_every_bin_wrapper_is_in_the_manifest():
    listed = set(_real_manifest_entries().values())
    not_wrappers = {"install-symlinks.sh", "symlinks.manifest"}
    missing = [
        f"bin/{p.name}" for p in sorted((REPO / "bin").iterdir())
        if p.name not in not_wrappers and f"bin/{p.name}" not in listed
    ]
    assert not missing, f"add these to bin/symlinks.manifest: {missing}"


def test_vps_only_guard_does_not_cover_other_links(world):
    """A link into the private repo that isn't the skipped vps entry still needs --force."""
    priv = world["priv"]
    _exe(priv / "bin" / "todoist")
    other = priv / "bin" / "something-else"
    _exe(other)
    (priv / "bin" / "symlinks.manifest").write_text("todoist bin/todoist vps\n")
    dest = world["dest"]
    dest.mkdir(parents=True)
    (dest / "todoist").symlink_to(other)
    r = run(world)
    assert r.returncode == 1 and "DIFFERS  todoist" in r.stdout, r.stdout
    r = run(world, "--force")
    assert r.returncode == 0, r.stdout + r.stderr
    assert os.readlink(dest / "todoist") == str(world["pub"] / "bin" / "todoist")
