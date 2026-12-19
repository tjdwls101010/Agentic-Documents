"""doctor's contract. State branches are checked with fake install locations; test_real_tools.py checks a real install."""
import os
import stat
import sys
from pathlib import Path

import pytest

from tests.conftest import CLI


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


def test_doctor_reports_the_data_dir(cli, data):
    assert cli("doctor").json["data_dir"] == str(data)


def test_the_data_dir_is_the_skill_folder_s_own(monkeypatch):
    # Asked of the unit, not of a running doctor: no test process may work on the real folder.
    from ultra_read import toolbox

    monkeypatch.delenv("ULTRA_READ_DATA_DIR", raising=False)
    assert toolbox.data_dir() == CLI.parent.parent / "data"


def test_fix_that_ends_with_a_tool_that_does_not_work_is_exit_4(cli, tmp_path, fake_rhwp, node_path, fake_kordoc):
    # The check passes once, when --fix decides there is nothing to do, and fails in the final report.
    left = tmp_path / "checks"
    left.write_text("1")
    result = cli("doctor", "--fix", path_prefix=f"{node_path}:{fake_rhwp}", env={"FAKE_KORDOC_CHECKS_LEFT": str(left)})
    assert result.code == 4 and "kordoc" in result.err


def test_an_answer_of_another_shape_is_a_problem_not_a_traceback(cli, node_path, fake_kordoc):
    (fake_kordoc / "dist/cli.js").write_text('console.log(JSON.stringify({ready: true, protocol: 2})); console.log(JSON.stringify({id: 1, result: {success: true, markdown: 42}}))')
    result = cli("doctor", path_prefix=node_path)
    assert result.code == 0 and result.json["kordoc"]["ok"] is False and "Traceback" not in result.err


def test_fix_installs_into_the_data_dir_and_leaves_no_npm_cache(cli, home, data, tmp_path, fake_rhwp, fake_npm, node_path):
    log = tmp_path / "npm-cache.txt"
    result = cli("doctor", "--fix", path_prefix=f"{fake_npm}:{node_path}:{fake_rhwp}", env={"FAKE_NPM_LOG": str(log)})
    assert result.code == 0, result.err
    report = result.json
    assert report["fixed"] == ["kordoc"] and report["kordoc"]["ok"] is True
    assert report["kordoc"]["path"] == str(data / "kordoc/node_modules/kordoc/dist/cli.js")
    npm_cache = Path(log.read_text().strip())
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

