"""doctor's contract. State branches are checked with fake install locations; test_real_tools.py checks a real install."""
import os
import stat
import sys
from pathlib import Path

import pytest

from tests.conftest import CLI, FAKE_KORDOC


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


def test_a_working_tool_has_no_problem_and_a_missing_one_says_what(cli, fake_rhwp, node_path, fake_kordoc):
    working = cli("doctor", path_prefix=f"{node_path}:{fake_rhwp}").json
    assert [working[tool]["problem"] for tool in ("rhwp", "node", "kordoc")] == [None, None, None]
    missing = cli("doctor").json
    assert "not installed" in missing["node"]["problem"] and "not installed" in missing["rhwp"]["problem"] and missing["kordoc"]["problem"]


def test_a_half_broken_kordoc_is_not_ok(cli, node_path, fake_kordoc):
    # The right version in package.json and a cli.js that does nothing: doctor once called this ok while every read failed.
    (fake_kordoc / "dist/cli.js").write_text("")
    report = cli("doctor", path_prefix=node_path).json["kordoc"]
    assert report["ok"] is False and report["version"] == "4.24.43" and report["problem"]


def test_a_kordoc_that_answers_without_the_text_is_not_ok(cli, node_path, fake_kordoc):
    report = cli("doctor", path_prefix=node_path, env={"FAKE_KORDOC_MODE": "empty_check"}).json["kordoc"]
    assert report["ok"] is False and report["problem"]


def test_other_rhwp_version_is_reported_as_not_ok(cli, fake_rhwp):
    data = cli("doctor", path_prefix=fake_rhwp, env={"FAKE_RHWP_VERSION": "0.7.0"}).json
    assert data["rhwp"]["ok"] is False


def test_installed_rhwp_takes_precedence(cli, data, fake_rhwp):
    target = data / "bin"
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
    for word in ["--fix", "rhwp", "kordoc", "OCR", "Exit codes", "data_dir"]:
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
cp "$(dirname "$0")/cli.js" "$prefix/node_modules/kordoc/dist/cli.js"
"""


@pytest.fixture
def fake_npm(tmp_path):
    folder = tmp_path / "fake-npm"
    folder.mkdir()
    (folder / "npm").write_text(FAKE_NPM)
    (folder / "npm").chmod(0o755)
    (folder / "cli.js").write_text(FAKE_KORDOC, encoding="utf-8")
    return folder


def test_doctor_reports_the_data_dir(cli, data):
    assert cli("doctor").json["data_dir"] == str(data)


def test_the_data_dir_is_the_skill_folder_s_own(cli):
    # Without the tests' override the tools live beside scripts/, whatever HOME is.
    assert cli("doctor", env={"ULTRA_READ_DATA_DIR": ""}).json["data_dir"] == str(CLI.parent.parent / "data")


def test_fix_installs_into_the_data_dir_and_leaves_no_npm_cache(cli, home, data, tmp_path, fake_rhwp, fake_npm, node_path):
    log = tmp_path / "npm-cache.txt"
    result = cli("doctor", "--fix", path_prefix=f"{fake_npm}:{node_path}:{fake_rhwp}", env={"FAKE_NPM_LOG": str(log)})
    assert result.code == 0, result.err
    report = result.json
    assert report["fixed"] == ["kordoc"] and report["kordoc"]["ok"] is True
    assert report["kordoc"]["path"] == str(data / "kordoc/node_modules/kordoc/dist/cli.js")
    npm_cache = Path(log.read_text())
    assert npm_cache.is_relative_to(data) and not npm_cache.exists()  # npm's own cache may be outside what a sandbox lets a session write
    assert not (home / ".cache").exists()


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores permissions")
@pytest.mark.parametrize("rhwp_on_path", [True, False])
def test_an_unwritable_data_dir_is_exit_4_with_a_message(cli, data, fake_rhwp, fake_npm, node_path, rhwp_on_path):
    data.write_text("not a folder")
    prefix = f"{fake_npm}:{node_path}" + (f":{fake_rhwp}" if rhwp_on_path else "")
    result = cli("doctor", "--fix", path_prefix=prefix, env={"FAKE_NPM_LOG": os.devnull})
    assert result.code == 4
    assert "Traceback" not in result.err and str(data) in result.err
    if not rhwp_on_path:
        assert "rhwp" in result.err

