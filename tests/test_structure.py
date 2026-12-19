"""Keeps the promises of the skill's code tree. When the structure changes on purpose, this test changes with it."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / ".claude/skills/ultra-read/scripts"
PACKAGE = SCRIPTS / "ultra_read"

UNITS = {"hancom", "pdf", "ooxml", "rhwp", "kordoc", "extract", "scan", "search", "reading", "images", "health", "normalize", "toolbox"}

# The plan's allowed edges. System units (hancom, pdf, ooxml, rhwp, kordoc) call no other unit but toolbox, the helper that says where installed tools live.
ALLOWED = {
    "search": {"scan", "rhwp", "normalize"},
    "reading": {"extract", "kordoc", "rhwp", "pdf", "ooxml", "normalize", "toolbox"},
    "images": {"extract", "pdf", "rhwp", "ooxml", "kordoc", "toolbox"},
    "health": {"rhwp", "kordoc", "toolbox"},
    "scan": {"extract", "normalize"},
    "extract": {"hancom", "pdf", "ooxml"},
    "normalize": set(),
    "hancom": set(),
    "pdf": set(),
    "ooxml": set(),
    "rhwp": {"toolbox"},
    "kordoc": {"toolbox"},
    "toolbox": set(),
}
CLI_ALLOWED = {"search", "reading", "images", "health", "scan"}


def unit_of(path: Path) -> str:
    return path.relative_to(PACKAGE).parts[0].removesuffix(".py")


def _module_exists(package: Path, parts) -> bool:
    target = package.joinpath(*parts)
    return target.is_dir() or target.with_suffix(".py").exists()


def imports_in(source: str, package_parts=(), package: Path = PACKAGE):
    """Give every import in the source as a path inside the package. Imports inside functions and the names in `from x import submodule` are seen too."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                if parts[0] == "ultra_read":
                    yield tuple(parts[1:])
        elif isinstance(node, ast.ImportFrom):
            base = list(package_parts)[: len(package_parts) - node.level + 1] if node.level else []
            parts = base + (node.module.split(".") if node.module else [])
            if not parts or parts[0] != "ultra_read":
                continue
            inner = tuple(parts[1:])
            for alias in node.names:
                if inner and not _module_exists(package, (*inner, alias.name)):
                    yield inner  # a name taken from the unit
                else:
                    yield (*inner, alias.name)


def imports_of(path: Path):
    return imports_in(path.read_text(encoding="utf-8"), path.relative_to(SCRIPTS).parts[:-1])


def python_files():
    return sorted(SCRIPTS.rglob("*.py"))


def test_top_level_names_are_fixed():
    names = {p.name for p in SCRIPTS.iterdir() if p.name != "__pycache__"}
    assert names == {"cli.py", "ultra_read"}


def test_units_exist():
    found = {unit_of(p) for p in PACKAGE.rglob("*.py") if p.name != "__init__.py" or p.parent != PACKAGE}
    assert found == UNITS


def test_import_edges_are_the_agreed_ones():
    for path in PACKAGE.rglob("*.py"):
        if path == PACKAGE / "__init__.py":
            continue
        unit = unit_of(path)
        for target in imports_of(path):
            if target and target[0] != unit:
                assert target[0] in ALLOWED[unit], f"{path}: {unit} -> {target[0]}"


def test_cli_only_calls_feature_units():
    for target in imports_of(SCRIPTS / "cli.py"):
        assert target and target[0] in CLI_ALLOWED, f"cli.py -> {target}"


def test_nothing_reaches_past_a_unit_interface():
    """A subpackage's inner modules are not imported from outside that package."""
    for path in [SCRIPTS / "cli.py", *PACKAGE.rglob("*.py")]:
        unit = unit_of(path) if path.is_relative_to(PACKAGE) and path != PACKAGE / "__init__.py" else None
        for target in imports_of(path):
            if target and target[0] != unit:
                assert len(target) == 1, f"{path}: {target}"
    for path in Path(__file__).parent.rglob("*.py"):
        for target in imports_in(path.read_text(encoding="utf-8")):
            assert len(target) <= 1, f"{path}: ultra_read.{'.'.join(target)}"


def test_nothing_edits_sys_path():
    for path in python_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr == "path":
                value = node.value
                if isinstance(value, ast.Name) and value.id == "sys":
                    raise AssertionError(f"{path}: touches sys.path")


def test_cli_declares_its_own_environment():
    head = (SCRIPTS / "cli.py").read_text(encoding="utf-8").split("\n", 30)
    text = "\n".join(head)
    assert "# /// script" in text and "requires-python" in text
    for dep in ("olefile", "pypdfium2", "pebble", "pillow", "openpyxl"):
        assert dep in text


def test_cli_has_no_heavy_import_at_module_level():
    """spawn imports main again, so a heavy unit imported at the top of cli.py costs every worker."""
    tree = ast.parse((SCRIPTS / "cli.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            assert not any(n.split(".")[0] == "ultra_read" for n in names)


def test_the_checker_sees_every_import_form(tmp_path):
    # A test of the checker itself, for when submodules appear. It decides shapes against a fake package.
    package = tmp_path / "ultra_read"
    (package / "hancom").mkdir(parents=True)
    (package / "hancom" / "probe.py").write_text("", encoding="utf-8")
    seen = lambda source: list(imports_in(source, package=package))  # noqa: E731
    assert seen("from ultra_read.hancom import probe") == [("hancom", "probe")]
    assert seen("from ultra_read.hancom.probe import x") == [("hancom", "probe")]
    assert seen("import ultra_read.hancom.probe") == [("hancom", "probe")]
    assert seen("from ultra_read import hancom") == [("hancom",)]
    assert seen("from ultra_read.hancom import hwp_text") == [("hancom",)]
