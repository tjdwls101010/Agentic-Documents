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


def test_a_backup_is_kept_until_a_new_install_works(isolated, data, monkeypatch, tools, env, fake_kordoc):
    # The backup could not be checked in time and npm then failed: the only working install must still be there.
    from ultra_read import kordoc

    backup = data / ".old-kordoc-ab12cd34"
    (data / "kordoc").rename(backup)
    for key, value in {**isolated, **env, "PATH": f"{tools}:/usr/bin:/bin", "FAKE_KORDOC_MODE": "slow_check", "FAKE_NPM_ERROR": "npm error"}.items():
        monkeypatch.setenv(key, value)
    with pytest.raises(kordoc.ToolError):
        kordoc.ensure(time.monotonic() + 2)
    assert (backup / "node_modules/kordoc/dist/cli.js").exists()


def test_a_missing_part_is_retried_once_after_the_check(cli, tmp_path, tools, env, npm_runs, fake_kordoc):
    result = cli("read", pdf(tmp_path / "a.pdf", "a " + LONG), path_prefix=tools, env={**env, "FAKE_KORDOC_MISSING_ONCE": str(tmp_path / "once")})
    assert result.code == 0 and "읽은 글" in result.out and npm_runs() == 0, result.err


def test_ctrl_c_stops_npm_too(isolated, data, tmp_path, tools, env, npm_runs):
    path = pdf(tmp_path / "a.pdf", "a " + LONG)
    started = subprocess.Popen([sys.executable, str(CLI), "read", str(path)], env={**isolated, **env, "PATH": f"{tools}:/usr/bin:/bin", "FAKE_NPM_SECONDS": "2"}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + 30
    while npm_runs() == 0 and time.monotonic() < deadline:
        time.sleep(0.05)
    started.send_signal(signal.SIGINT)
    assert started.wait(timeout=10) == 130
    time.sleep(2.5)  # past the moment npm would have written into the folder its caller removed
    assert leftovers(data) == []


def test_an_interrupt_after_the_child_ended_stays_an_interrupt(isolated, monkeypatch, node_path, fake_kordoc, tmp_path):
    from ultra_read import kordoc

    for key, value in {**isolated, "PATH": f"{node_path}:/usr/bin:/bin"}.items():
        monkeypatch.setenv(key, value)
    real = subprocess.Popen.communicate

    def interrupted(process, *args, **kwargs):
        monkeypatch.setattr(subprocess.Popen, "communicate", real)
        real(process, *args, **kwargs)
        raise KeyboardInterrupt

    monkeypatch.setattr(subprocess.Popen, "communicate", interrupted)
    with pytest.raises(KeyboardInterrupt):
        kordoc.parse(str(pdf(tmp_path / "a.pdf", "a " + LONG)), {})


def test_nothing_starts_once_the_time_is_up(isolated, data, monkeypatch, capfd, tools, env, npm_runs):
    from ultra_read import kordoc, rhwp

    for key, value in {**isolated, **env, "PATH": f"{tools.rsplit(':', 1)[0]}:/usr/bin:/bin"}.items():
        monkeypatch.setenv(key, value)
    for tool in (kordoc, rhwp):
        with pytest.raises(tool.ToolError):
            tool.ensure(time.monotonic() - 1)
    assert npm_runs() == 0 and "installing" not in capfd.readouterr().err


def test_a_trickling_download_is_cut_at_the_deadline(isolated, data, tmp_path, monkeypatch):
    # A server that keeps sending a little never trips the socket timeout.
    import http.server
    import threading

    from ultra_read import rhwp

    class Trickle(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", "100000")
            self.end_headers()
            try:
                for _ in range(200):
                    self.wfile.write(b"x")
                    self.wfile.flush()
                    time.sleep(0.1)
            except OSError:
                pass

        def log_message(self, *_):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Trickle)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    for key, value in {**isolated, "PATH": "/usr/bin:/bin", "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(rhwp, "_RELEASE", f"http://127.0.0.1:{server.server_port}/{{version}}/{{name}}")
    began = time.monotonic()
    with pytest.raises(rhwp.InstallError) as caught:
        rhwp.ensure(time.monotonic() + 1.5)
    server.shutdown()
    assert time.monotonic() - began < 5 and "time limit" in str(caught.value)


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
    assert "counting its pages fails in every session" in result.out and "this fails" not in result.out  # the read itself worked


def test_search_and_text_install_nothing(cli, data, tmp_path, tools, env, npm_runs):
    folder = tmp_path / "자료"
    folder.mkdir()
    hwpx(folder / "a.hwpx", "찾는말 " + LONG)
    pdf(folder / "b.pdf", "word " + LONG)
    for command in (["search", "찾는말"], ["text"]):
        assert cli(*command, folder, env=env).code == 0
    assert not data.exists() and npm_runs() == 0


# ---------- what exit 4 says ----------
LASTING = "every session"  # two sessions met the old message, worked around it and told no one for over two weeks


def test_a_failed_install_says_the_cause_the_fix_and_what_works_now(cli, tmp_path, tools, env):
    result = cli("read", pdf(tmp_path / "a.pdf", "a " + LONG), path_prefix=tools, env={**env, "FAKE_NPM_ERROR": "npm error code ENOTFOUND"})
    assert result.code == 4 and result.out == ""
    assert "network" in result.err and "ENOTFOUND" in result.err
    assert LASTING in result.err and "user" in result.err
    assert f'uv run "{CLI}" doctor --fix' in result.err
    assert "`text" in result.err and "`image" in result.err


def test_an_npm_error_keeps_its_first_lines(cli, tmp_path, tools, env):
    # npm names the cause first and the path of its log last; only the last 300 characters used to be kept.
    long_error = "npm error the cause " + "x" * 2000 + " npm error log path"
    result = cli("read", pdf(tmp_path / "a.pdf", "a " + LONG), path_prefix=tools, env={**env, "FAKE_NPM_ERROR": long_error})
    assert "the cause" in result.err and "log path" in result.err and len(result.err) < 2500


def test_an_unwritable_data_dir_is_named(cli, data, tmp_path, tools, env):
    data.write_text("not a folder")
    result = cli("read", pdf(tmp_path / "a.pdf", "a " + LONG), path_prefix=tools, env=env)
    assert result.code == 4 and "cannot write" in result.err and str(data) in result.err and LASTING in result.err


@pytest.mark.parametrize(
    "make, ways, absent",
    [
        (lambda p: docx(p / "a.docx", "본문 " + LONG), ["`text"], ["`image", "--pages all"]),
        (lambda p: make_pptx(p / "a.pptx", ["하나"]), ["`text"], ["`image", "--pages all"]),
        (lambda p: hwpx(p / "a.hwpx", "본문 " + LONG), ["`text", "--pages all"], []),
    ],
)
def test_what_works_without_kordoc_depends_on_the_format(cli, tmp_path, tools, env, make, ways, absent):
    result = cli("read", make(tmp_path), path_prefix=tools, env={**env, "FAKE_NPM_ERROR": "npm error"})
    assert result.code == 4
    assert all(way in result.err for way in ways) and not any(way in result.err for way in absent), result.err


def test_without_npm_the_message_names_npm(cli, tmp_path, env, node_path):
    only_node = tmp_path / "node만"
    only_node.mkdir()
    (only_node / "node").symlink_to(os.path.join(node_path, "node"))
    result = cli("read", pdf(tmp_path / "a.pdf", "a " + LONG), path_prefix=only_node, env=env)
    assert result.code == 4 and "npm" in result.err and "doctor --fix" not in result.err


def test_waiting_out_another_install_is_not_a_lasting_fault(isolated, data, monkeypatch, tmp_path, tools, env):
    import fcntl

    from ultra_read import reading, toolbox

    for key, value in {**isolated, **env, "PATH": f"{tools}:/usr/bin:/bin"}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(toolbox, "AUTOMATIC_SECONDS", 2)
    data.mkdir()
    with open(data / ".lock", "a") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        with pytest.raises(reading.ToolUnavailable) as caught:
            reading.read(str(pdf(tmp_path / "a.pdf", "a " + LONG)))
    assert "again" in str(caught.value) and LASTING not in str(caught.value)


def test_without_node_the_fix_is_node_not_doctor(cli, tmp_path, fake_npm, env):
    result = cli("read", pdf(tmp_path / "a.pdf", "a " + LONG), path_prefix=fake_npm, env=env)
    assert result.code == 4 and "Node.js" in result.err and "doctor --fix" not in result.err and LASTING in result.err


def test_a_failure_on_one_file_is_not_called_a_broken_tool(cli, tmp_path, tools, env, fake_kordoc):
    result = cli("read", pdf(tmp_path / "a.pdf", "a " + LONG), path_prefix=tools, env={**env, "FAKE_KORDOC_MODE": "crash_on_documents"})
    assert result.code == 4 and "this file" in result.err
    assert "doctor --fix" not in result.err and LASTING not in result.err
    failed = cli("image", hwpx(tmp_path / "a.hwpx", "본문 " + LONG), "--pages", "1", path_prefix=tools, env={**env, "FAKE_RHWP_MODE": "fail"})
    assert failed.code == 4 and "this file" in failed.err and "doctor --fix" not in failed.err and LASTING not in failed.err


def test_the_fix_command_keeps_the_path_it_was_called_by(isolated, tmp_path, tools, env):
    # The skill's pre-approval matches the text of the command, so a resolved symlink would ask for permission.
    link = tmp_path / "링크"
    link.symlink_to(CLI.parent.parent)
    called = link / "scripts/cli.py"
    environment = {**isolated, **env, "PATH": f"{tools}:/usr/bin:/bin", "FAKE_NPM_ERROR": "npm error"}
    completed = subprocess.run([sys.executable, str(called), "read", str(pdf(tmp_path / "a.pdf", "a " + LONG))], env=environment, capture_output=True, text=True)
    assert completed.returncode == 4 and f'uv run "{called}" doctor --fix' in completed.stderr


@pytest.mark.parametrize("command", ["read", "image"])
def test_without_rhwp_the_text_is_still_pointed_to(cli, tmp_path, command):
    result = cli(command, hwpx(tmp_path / "a.hwpx", "본문 " + LONG), "--pages", "1")
    assert "uses kordoc" in result.err  # that way out needs a tool of its own
    assert result.code == 4 and LASTING in result.err and "`text" in result.err and "without --pages" in result.err


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores permissions")
def test_a_sound_install_in_a_read_only_folder_is_not_called_broken(cli, data, tmp_path, tools, env, fake_kordoc):
    # A sandboxed worker can use the installed tools but not write beside them.
    data.chmod(0o555)
    try:
        result = cli("read", pdf(tmp_path / "a.pdf", "a " + LONG), path_prefix=tools, env={**env, "FAKE_KORDOC_MODE": "crash_on_documents"})
    finally:
        data.chmod(0o755)
    assert result.code == 4 and "this file" in result.err and LASTING not in result.err
