"""The tools install themselves at the first need and replace a broken install. A fake npm stands in for the registry; test_real_tools.py installs for real."""
import os
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from tests.conftest import CLI, kordoc_result
from tests.test_extract import make_pptx
from tests.test_search_cli import LONG, docx, hwpx, pdf

READ = {"FAKE_KORDOC_RESULT": kordoc_result(markdown="읽은 글", pages=[(1, "읽은 글")])}


@pytest.fixture
def tools(fake_npm, node_path, fake_rhwp):
    """A PATH on which kordoc can be installed and rhwp is already there."""
    return f"{fake_npm}:{node_path}:{fake_rhwp}"


@pytest.fixture
def npm_runs(tmp_path):
    log = tmp_path / "npm.log"
    return lambda: len(log.read_text().splitlines()) if log.exists() else 0


@pytest.fixture
def env(tmp_path):
    return {**READ, "FAKE_RHWP_PAGES": '["쪽1"]', "FAKE_NPM_LOG": str(tmp_path / "npm.log")}


def leftovers(data):
    return [name for name in os.listdir(data) if name not in ("kordoc", "bin", ".lock", "ocr-models")]


# ---------- kordoc ----------
def test_the_first_read_installs_kordoc_and_reads(cli, data, tmp_path, tools, env, npm_runs):
    path = pdf(tmp_path / "a.pdf", "a " + LONG)
    first = cli("read", path, path_prefix=tools, env=env)
    assert first.code == 0 and "읽은 글" in first.out, first.err
    assert "kordoc" in first.err and str(data) in first.err and "MB" in first.err  # says what it downloads, where and how much
    again = cli("read", path, path_prefix=tools, env=env)
    assert again.code == 0 and again.err == "" and npm_runs() == 1
    assert leftovers(data) == []


@pytest.mark.parametrize("damage", ["empty cli.js", "other version"])
def test_a_broken_install_is_replaced(cli, data, tmp_path, tools, env, npm_runs, fake_kordoc, damage):
    if damage == "empty cli.js":
        (fake_kordoc / "dist/cli.js").write_text("")
    else:
        (fake_kordoc / "package.json").write_text('{"version": "4.0.0"}')
    result = cli("read", pdf(tmp_path / "a.pdf", "a " + LONG), path_prefix=tools, env=env)
    assert result.code == 0 and npm_runs() == 1, result.err
    assert leftovers(data) == []


@pytest.mark.parametrize("make", [lambda p: docx(p / "a.docx", "본문 " + LONG), lambda p: make_pptx(p / "a.pptx", ["하나"]), lambda p: hwpx(p / "a.hwpx", "본문 " + LONG)])
def test_a_missing_part_is_a_tool_problem_in_every_format(cli, tmp_path, tools, env, fake_kordoc, make):
    # kordoc reports a missing part as a failure to read the file. Outside pdf that came out as a corrupt document (exit 3).
    broken = {**env, "FAKE_KORDOC_RESULT": '{"success": false, "code": "MISSING_DEPENDENCY", "error": "part-x"}'}
    result = cli("read", make(tmp_path), path_prefix=tools, env=broken)
    assert result.code == 4 and "part-x" in result.err


def test_a_worker_that_dies_on_one_document_is_not_reinstalled(cli, tmp_path, tools, env, npm_runs, fake_kordoc):
    result = cli("read", pdf(tmp_path / "a.pdf", "a " + LONG), path_prefix=tools, env={**env, "FAKE_KORDOC_MODE": "crash_on_documents"})
    assert result.code == 4 and npm_runs() == 0


def test_reads_at_once_install_only_once(cli, data, tmp_path, tools, env, npm_runs):
    path = pdf(tmp_path / "a.pdf", "a " + LONG)
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda _: cli("read", path, path_prefix=tools, env={**env, "FAKE_NPM_SECONDS": "1"}), range(4)))
    assert [result.code for result in results] == [0] * 4, [result.err for result in results]
    assert npm_runs() == 1 and leftovers(data) == []


def test_an_install_whose_caller_was_killed_is_waited_for(cli, isolated, data, tmp_path, tools, env, npm_runs):
    # npm runs in its own session and outlives its caller. Were the lock to go with the caller, the next install would delete the folder npm is still filling.
    path = pdf(tmp_path / "a.pdf", "a " + LONG)
    started = subprocess.Popen([sys.executable, str(CLI), "read", str(path)], env={**isolated, **env, "PATH": f"{tools}:/usr/bin:/bin", "FAKE_NPM_SECONDS": "3"}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + 30
    while npm_runs() == 0 and time.monotonic() < deadline:
        time.sleep(0.05)
    began = time.monotonic()
    started.send_signal(signal.SIGKILL)
    started.wait()
    result = cli("read", path, path_prefix=tools, env=env)
    assert result.code == 0, result.err
    assert time.monotonic() - began > 2 and npm_runs() == 2  # waited for the first npm, then installed itself
    assert leftovers(data) == []


def test_an_interrupted_swap_is_undone_without_the_network(cli, data, tmp_path, node_path, fake_rhwp, env, fake_kordoc):
    # Killed between the two renames: nothing at the install location, the working install still beside it.
    (data / "kordoc").rename(data / ".old-kordoc-ab12cd34")
    result = cli("read", pdf(tmp_path / "a.pdf", "a " + LONG), path_prefix=f"{node_path}:{fake_rhwp}", env=env)
    assert result.code == 0, result.err
    assert leftovers(data) == []


def test_doctor_fix_replaces_a_half_broken_install(cli, data, tools, env, fake_kordoc):
    (fake_kordoc / "dist/cli.js").write_text("")
    result = cli("doctor", "--fix", path_prefix=tools, env=env)
    assert result.code == 0 and result.json["fixed"] == ["kordoc"] and result.json["kordoc"]["ok"] is True


def test_an_install_that_does_not_work_is_refused(cli, data, tmp_path, tools, env):
    result = cli("doctor", "--fix", path_prefix=tools, env={**env, "FAKE_KORDOC_MODE": "empty_check"})
    assert result.code == 4 and not (data / "kordoc").exists() and leftovers(data) == []


def test_the_time_limit_covers_the_whole_install(isolated, data, monkeypatch, tools, env):
    from ultra_read import kordoc

    for key, value in {**isolated, **env, "PATH": f"{tools}:/usr/bin:/bin", "FAKE_NPM_SECONDS": "30"}.items():
        monkeypatch.setenv(key, value)
    began = time.monotonic()
    with pytest.raises(kordoc.ToolError) as caught:
        kordoc.ensure(time.monotonic() + 2)
    assert time.monotonic() - began < 10 and caught.value.reason == "install_failed" and "time" in str(caught.value)


# ---------- rhwp ----------
@pytest.mark.parametrize("command", ["read", "image"])
def test_rhwp_that_cannot_be_downloaded_is_exit_4(cli, tmp_path, command):
    # The download itself is checked for real in test_real_tools.py: its hash is pinned, so nothing can stand in for it.
    result = cli(command, hwpx(tmp_path / "a.hwpx", "본문 " + LONG), "--pages", "1")
    assert result.code == 4 and "rhwp" in result.err and "MB" in result.err


def test_a_whole_hwp_read_goes_on_when_rhwp_cannot_be_installed(cli, tmp_path, node_path, env, fake_kordoc):
    result = cli("read", hwpx(tmp_path / "a.hwpx", "본문 " + LONG), path_prefix=node_path, env=env)
    assert result.code == 0 and "page_count_unavailable" in result.out


def test_search_and_text_install_nothing(cli, data, tmp_path, tools, env, npm_runs):
    folder = tmp_path / "자료"
    folder.mkdir()
    hwpx(folder / "a.hwpx", "찾는말 " + LONG)
    pdf(folder / "b.pdf", "word " + LONG)
    for command in (["search", "찾는말"], ["text"]):
        assert cli(*command, folder, env=env).code == 0
    assert not data.exists() and npm_runs() == 0
