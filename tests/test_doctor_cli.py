"""doctor's contract. State branches are checked with fake install locations; test_real_tools.py checks a real install."""
import json
import os
import stat
import sys

import pytest


def test_empty_environment_reports_everything_missing(cli):
    result = cli("doctor")
    assert result.code == 0
    data = result.json
    assert data["rhwp"]["ok"] is False and data["kordoc"]["ok"] is False and data["fixed"] == []
    assert set(data) >= {"rhwp", "node", "kordoc", "ocr_models", "fixed"}


def test_found_tools_report_path_and_version(cli, fake_rhwp, node_path, fake_kordoc):
    data = cli("doctor", path_prefix=f"{node_path}:{fake_rhwp}").json
    assert data["rhwp"]["ok"] is True and data["rhwp"]["version"] == "0.8.7" and data["rhwp"]["path"].endswith("rhwp")
    assert data["node"]["ok"] is True and data["node"]["version"]
    assert data["kordoc"]["ok"] is True and data["kordoc"]["version"] == "4.24.43"


def test_other_rhwp_version_is_reported_as_not_ok(cli, fake_rhwp):
    data = cli("doctor", path_prefix=fake_rhwp, env={"FAKE_RHWP_VERSION": "0.7.0"}).json
    assert data["rhwp"]["ok"] is False


def test_installed_rhwp_takes_precedence(cli, home, fake_rhwp):
    target = home / ".cache/clerk/bin"
    target.mkdir(parents=True)
    (target / "rhwp").write_text("#!/bin/sh\necho rhwp v0.8.7\n")
    (target / "rhwp").chmod(0o755)
    assert cli("doctor", path_prefix=fake_rhwp).json["rhwp"]["path"] == str(target / "rhwp")


def test_fix_failure_is_exit_4(cli, tmp_path, fake_rhwp):
    # Without npm, kordoc cannot be installed. rhwp is already the right version so no network is used.
    result = cli("doctor", "--fix", path_prefix=fake_rhwp)
    assert result.code == 4 and result.err.strip()


def test_fix_leaves_what_is_already_right(cli, fake_rhwp, node_path, fake_kordoc):
    result = cli("doctor", "--fix", path_prefix=f"{node_path}:{fake_rhwp}")
    assert result.code == 0 and result.json["fixed"] == []


def test_doctor_help_states_the_contract(cli):
    text = cli("doctor", "--help").out
    for word in ["--fix", "rhwp", "kordoc", "OCR", "Exit codes", "~/.cache/clerk", "README.txt"]:
        assert word in text, word


FAKE_NPM = """#!/bin/sh
# Records the npm cache it was given and lays out a kordoc package where --prefix says.
prefix=""
while [ $# -gt 0 ]; do
  if [ "$1" = "--prefix" ]; then prefix="$2"; fi
  shift
done
printf '%s' "$npm_config_cache" > "$FAKE_NPM_LOG"
mkdir -p "$prefix/node_modules/kordoc/dist"
printf '{"version": "4.24.43"}' > "$prefix/node_modules/kordoc/package.json"
printf '' > "$prefix/node_modules/kordoc/dist/cli.js"
"""


@pytest.fixture
def fake_npm(tmp_path):
    folder = tmp_path / "fake-npm"
    folder.mkdir()
    (folder / "npm").write_text(FAKE_NPM)
    (folder / "npm").chmod(0o755)
    return folder


def test_doctor_reports_the_cache_dir(cli, home):
    assert cli("doctor").json["cache_dir"] == str(home / ".cache/clerk")


def test_fix_installs_into_the_cache_dir_with_its_own_npm_cache_and_a_readme(cli, home, tmp_path, fake_rhwp, fake_npm, node_path):
    log = tmp_path / "npm-cache.txt"
    result = cli("doctor", "--fix", path_prefix=f"{fake_npm}:{node_path}:{fake_rhwp}", env={"FAKE_NPM_LOG": str(log)})
    assert result.code == 0, result.err
    data = result.json
    cache = home / ".cache/clerk"
    assert data["fixed"] == ["kordoc"] and data["kordoc"]["ok"] is True
    assert data["kordoc"]["path"] == str(cache / "kordoc/node_modules/kordoc/dist/cli.js")
    assert log.read_text() == str(cache / "npm-cache")
    readme = (cache / "README.txt").read_text(encoding="utf-8")
    assert "ultra-read" in readme and "doctor --fix" in readme


def test_the_old_install_location_is_neither_used_nor_removed(cli, home, node_path):
    package = home / ".cache/documents/kordoc/node_modules/kordoc"
    (package / "dist").mkdir(parents=True)
    (package / "package.json").write_text(json.dumps({"version": "4.24.43"}))
    (package / "dist/cli.js").write_text("")
    data = cli("doctor", path_prefix=node_path).json
    assert data["kordoc"]["ok"] is False and data["kordoc"]["path"] is None
    assert (package / "package.json").exists()


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores permissions")
@pytest.mark.parametrize("rhwp_on_path", [True, False])
def test_an_unwritable_cache_is_exit_4_with_a_message(cli, home, fake_rhwp, fake_npm, node_path, rhwp_on_path):
    (home / ".cache").write_text("not a folder")
    prefix = f"{fake_npm}:{node_path}" + (f":{fake_rhwp}" if rhwp_on_path else "")
    result = cli("doctor", "--fix", path_prefix=prefix, env={"FAKE_NPM_LOG": os.devnull})
    assert result.code == 4
    assert "Traceback" not in result.err and ".cache/clerk" in result.err
    if not rhwp_on_path:
        assert "rhwp" in result.err


def test_an_unwritable_npm_cache_names_that_path(cli, home, fake_rhwp, fake_npm, node_path):
    (home / ".cache/clerk").mkdir(parents=True)
    (home / ".cache/clerk/npm-cache").write_text("not a folder")
    result = cli("doctor", "--fix", path_prefix=f"{fake_npm}:{node_path}:{fake_rhwp}", env={"FAKE_NPM_LOG": os.devnull})
    assert result.code == 4 and "Traceback" not in result.err and ".cache/clerk/npm-cache" in result.err
