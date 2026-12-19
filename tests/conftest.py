import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

CLI = Path(__file__).resolve().parent.parent / ".claude/skills/ultra-read/scripts/cli.py"


class Run:
    def __init__(self, completed):
        self.code = completed.returncode
        self.out = completed.stdout
        self.err = completed.stderr

    @property
    def json(self):
        return json.loads(self.out)

    @property
    def lines(self):
        return [json.loads(line) for line in self.out.splitlines() if line.strip()]


@pytest.fixture
def home(tmp_path):
    path = tmp_path / "빈홈"
    path.mkdir()
    return path


@pytest.fixture
def data(tmp_path):
    """The skill's data folder for this test. It does not exist yet: no tool is installed."""
    return tmp_path / "설치본"


# Nothing a fast test starts may download: npm and urllib both take these and fail at once.
NO_NETWORK = {name: "http://127.0.0.1:9" for name in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY")} | {"npm_config_fetch_retries": "0", "NO_PROXY": "", "no_proxy": ""}


@pytest.fixture
def isolated(home, data):
    """The environment every process a test starts must get, so that no test reads or writes the real installed tools."""
    return {**{k: v for k, v in os.environ.items() if k != "COLUMNS"}, **NO_NETWORK, "HOME": str(home), "ULTRA_READ_DATA_DIR": str(data)}


@pytest.fixture
def cli(isolated, tmp_path):
    """Call cli.py as a real subprocess. By default rhwp is not on PATH."""

    def run(*args, cwd=None, path_prefix=None, env=None, timeout=120, stdin=None):
        system_path = "/usr/bin:/bin"
        environment = {**isolated, "PATH": f"{path_prefix}:{system_path}" if path_prefix else system_path, **(env or {})}
        completed = subprocess.run(
            [sys.executable, str(CLI), *map(str, args)],
            cwd=cwd or tmp_path,
            env=environment,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="surrogateescape",
            timeout=timeout,
            stdin=stdin,
        )
        return Run(completed)

    return run


# The kernel splits a shebang at spaces, so a checkout under a folder such as "Ultra Read" cannot name its Python there. sh runs line 2, which Python reads as a string.
FAKE_RHWP = """#!/bin/sh
''''exec "{python}" "$0" "$@" # '''
import json, os, sys, time
args = sys.argv[1:]
mode = os.environ.get("FAKE_RHWP_MODE", "ok")
if os.environ.get("FAKE_RHWP_LOG") and args[:1] != ["--version"]:
    open(os.environ["FAKE_RHWP_LOG"], "a").write(" ".join(args) + "\\n")
if args[:1] == ["--version"]:
    print("rhwp v" + os.environ.get("FAKE_RHWP_VERSION", "0.8.7"))
    sys.exit(0)
if os.environ.get("FAKE_RHWP_MAX_NAME") and args[0] in ("export-markdown", "export-png") and len(os.path.basename(args[1]).encode()) > int(os.environ["FAKE_RHWP_MAX_NAME"]):
    print("error: output name exceeds the file name limit", file=sys.stderr)
    sys.exit(1)
if mode == "fail":
    print("error: failed", file=sys.stderr)
    sys.exit(1)
if mode == "garbage":
    print("not json")
    sys.exit(0)
if mode == "truncated":
    print(json.dumps({{"pageCount": 1, "pages": [], "truncated": True, "omittedCount": 1}}))
    sys.exit(0)
if args[:1] == ["export-text"] and os.environ.get("FAKE_RHWP_TEXT_MODE") == "truncated":
    print(json.dumps({{"pageCount": 1, "pages": [], "truncated": True, "omittedCount": 1}}))
    sys.exit(0)
if args[:1] == ["export-text"]:
    print("LAYOUT_OVERFLOW noise", file=sys.stderr)
    pages = json.loads(os.environ["FAKE_RHWP_PAGES"])
    print(json.dumps({{"pageCount": len(pages), "pages": [{{"page": i, "text": t}} for i, t in enumerate(pages)], "truncated": False, "omittedCount": 0}}))
    sys.exit(0)
if args[:1] == ["export-markdown"]:
    pages = json.loads(os.environ["FAKE_RHWP_PAGES"])
    out = args[args.index("-o") + 1]
    os.makedirs(out, exist_ok=True)
    source = os.path.basename(args[1]).rsplit(".", 1)[0]
    chosen = [int(args[args.index("-p") + 1])] if "-p" in args else list(range(len(pages)))
    entries = []
    skipped = {{int(n) - 1 for n in os.environ.get("FAKE_RHWP_SKIP_MARKDOWN", "").split(",") if n}}
    for page in chosen:
        if page in skipped:
            continue
        target = os.path.join(out, f"{{source}}_{{page + 1:03}}.md")
        open(target, "w", encoding="utf-8").write(pages[page])
        entries.append({{"page": page, "path": target}})
    print(json.dumps({{"pageCount": len(pages), "pages": entries}}))
    sys.exit(0)
if args[:1] == ["export-png"]:
    from PIL import Image
    out = args[args.index("-o") + 1]
    os.makedirs(out, exist_ok=True)
    source = os.path.basename(args[1]).rsplit(".", 1)[0]
    page = int(args[args.index("-p") + 1])
    pages = json.loads(os.environ["FAKE_RHWP_PAGES"])
    if page >= len(pages):
        sys.exit(1)
    scale = float(args[args.index("--scale") + 1]) if "--scale" in args else 1.0
    Image.new("RGB", (int((120 + page) * scale), int(80 * scale))).save(os.path.join(out, source + ".png"))
    sys.exit(0)
sys.exit(9)
"""


@pytest.fixture
def fake_rhwp(tmp_path):
    folder = tmp_path / "가짜도구"
    folder.mkdir()
    binary = folder / "rhwp"
    binary.write_text(FAKE_RHWP.format(python=sys.executable), encoding="utf-8")
    binary.chmod(binary.stat().st_mode | stat.S_IEXEC)
    return folder


FAKE_KORDOC = r"""
const fs = require("fs");
const lines = fs.readFileSync(0, "utf8").split("\n").filter(Boolean);
const mode = process.env.FAKE_KORDOC_MODE || "ok";
if (mode === "hang") {
  const child = require("child_process").spawn("sleep", ["300"], { stdio: "ignore" });
  fs.writeFileSync(process.env.FAKE_KORDOC_PIDFILE, process.pid + " " + child.pid);
  setInterval(() => {}, 1000);
} else if (mode === "bad_protocol") {
  console.log(JSON.stringify({ ready: true, protocol: 1 }));
} else if (mode === "crash") {
  process.exit(7);
} else {
  console.log(JSON.stringify({ ready: true, protocol: 2 }));
  const request = JSON.parse(lines[0]);
  // The install check hands over a small PDF of its own and looks for the words in it.
  const check = fs.existsSync(request.file) ? /\((.*)\) Tj/.exec(fs.readFileSync(request.file, "latin1")) : null;
  if (check && check[1].includes("install check")) {
    if (process.env.FAKE_KORDOC_CHECKS_LEFT) {
      const left = Number(fs.readFileSync(process.env.FAKE_KORDOC_CHECKS_LEFT, "utf8"));
      fs.writeFileSync(process.env.FAKE_KORDOC_CHECKS_LEFT, String(left - 1));
      if (left <= 0) process.exit(7);
    }
    if (mode === "slow_check") require("child_process").execSync("sleep 5");
    console.log(JSON.stringify({ id: request.id, result: { success: true, markdown: mode === "empty_check" ? "" : check[1], pages: [], warnings: [] } }));
    process.exit(0);
  }
  if (mode === "crash_on_documents") process.exit(7);
  if (process.env.FAKE_KORDOC_MISSING_ONCE && !fs.existsSync(process.env.FAKE_KORDOC_MISSING_ONCE)) {
    fs.writeFileSync(process.env.FAKE_KORDOC_MISSING_ONCE, "");
    console.log(JSON.stringify({ id: request.id, result: { success: false, code: "MISSING_DEPENDENCY", error: "part-x" } }));
    process.exit(0);
  }
  if (process.env.FAKE_KORDOC_LOG) fs.writeFileSync(process.env.FAKE_KORDOC_LOG, JSON.stringify({ request, cwd: process.cwd() }));
  console.log(JSON.stringify({ id: request.id, result: JSON.parse(process.env.FAKE_KORDOC_RESULT) }));
}
"""


@pytest.fixture
def node_path():
    found = __import__("shutil").which("node")
    if not found:
        pytest.skip("node is not installed")
    return os.path.dirname(found)


@pytest.fixture
def fake_kordoc(data):
    """Put a fake kordoc at the install location. The slow tests check the real contract."""
    folder = data / "kordoc/node_modules/kordoc"
    (folder / "dist").mkdir(parents=True)
    (folder / "package.json").write_text(json.dumps({"version": "4.24.43"}), encoding="utf-8")
    (folder / "dist/cli.js").write_text(FAKE_KORDOC, encoding="utf-8")
    return folder


FAKE_NPM = """#!/bin/sh
# Logs one line per run, the npm cache it was given, then lays out a working fake kordoc where --prefix says.
prefix=""
while [ $# -gt 0 ]; do
  if [ "$1" = "--prefix" ]; then prefix="$2"; fi
  shift
done
echo "$npm_config_cache" >> "$FAKE_NPM_LOG"
sleep "${FAKE_NPM_SECONDS:-0}"
if [ -n "$FAKE_NPM_ERROR" ]; then echo "$FAKE_NPM_ERROR" >&2; exit 1; fi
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


def kordoc_result(markdown="", pages=None, page_count=None, warnings=None, **extra):
    result = {"success": True, "markdown": markdown, "metadata": {"pageMode": "layout"}, "warnings": warnings or []}
    if pages is not None:
        result["pages"] = [{"pageNumber": number, "markdown": text} for number, text in pages]
    if page_count is not None:
        result["pageCount"] = page_count
    result.update(extra)
    return json.dumps(result)
