"""scan's promise: discovery rules, the grouping key, and isolated execution where one file cannot stop the whole run."""
import os
import sys
import unicodedata
from pathlib import Path

import pytest

from ultra_read import scan
from tests import builders as b
from tests import workers


def rels(discovery):
    return sorted(target.relative for target in discovery.targets)


def touch(path: Path, data: bytes = b"%PDF-1.4\n"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_document_extensions_are_targets_and_known_others_are_not_read(tmp_path):
    for name in ["a.hwp", "b.HWPX", "c.pdf", "d.docx", "e.pptx", "f.xlsx", "g.hwtx", "h.xlsm"]:
        touch(tmp_path / name)
    # Known non-targets are not opened even when their content is PDF.
    for name in ["x.zip", "y.jpg", "z.md", "w.doc", "v.xls"]:
        touch(tmp_path / name)
    found = scan.discover([str(tmp_path)])
    assert rels(found) == ["a.hwp", "b.HWPX", "c.pdf", "d.docx", "e.pptx", "f.xlsx", "g.hwtx", "h.xlsm"]
    assert found.not_read == {"zip": 1, "jpg": 1, "md": 1, "doc": 1, "xls": 1}


def test_unknown_extension_is_decided_by_content(tmp_path):
    touch(tmp_path / "잘린.pd", b"%PDF-1.4\n")
    touch(tmp_path / "잘린.hw", bytes.fromhex("D0CF11E0A1B11AE1"))
    touch(tmp_path / "확장자없음", b"PK\x03\x04rest")
    touch(tmp_path / "메모.xyz", b"just text")
    touch(tmp_path / "빈이름", b"plain")
    found = scan.discover([str(tmp_path)])
    assert rels(found) == ["잘린.hw", "잘린.pd", "확장자없음"]
    assert found.not_read == {"xyz": 1, "(none)": 1}


def test_fifo_is_not_opened(tmp_path):
    os.mkfifo(tmp_path / "파이프.xyz")
    found = scan.discover([str(tmp_path)])  # opening it would hang here forever
    assert found.targets == []


def test_hidden_entries_are_skipped_inside_folders_but_opened_when_named(tmp_path):
    touch(tmp_path / ".숨김.pdf")
    touch(tmp_path / ".숨김폴더" / "안.pdf")
    touch(tmp_path / ".ultra-read" / "pages" / "x.pdf")
    touch(tmp_path / "보임.pdf")
    assert rels(scan.discover([str(tmp_path)])) == ["보임.pdf"]
    assert rels(scan.discover([str(tmp_path / ".숨김.pdf")])) == [".숨김.pdf"]
    assert rels(scan.discover([str(tmp_path / ".숨김폴더")])) == ["안.pdf"]


def test_symlink_cycle_duplicates_outside_and_broken(tmp_path):
    root = tmp_path / "root"
    outside = tmp_path / "outside"
    touch(root / "b" / "진짜.pdf")
    touch(outside / "밖.pdf")
    (root / "순환").symlink_to(root, target_is_directory=True)
    (root / "a_같은파일.pdf").symlink_to(root / "b" / "진짜.pdf")
    (root / "밖으로").symlink_to(outside, target_is_directory=True)
    (root / "깨진.pdf").symlink_to(root / "없다.pdf")
    found = scan.discover([str(root)])
    assert rels(found) == ["a_같은파일.pdf", "밖으로/밖.pdf"]
    assert [os.path.basename(path) for path in found.broken] == ["깨진.pdf"]


def test_same_file_through_two_arguments_is_read_once(tmp_path):
    touch(tmp_path / "sub" / "a.pdf")
    found = scan.discover([str(tmp_path), str(tmp_path / "sub"), str(tmp_path / "sub" / "a.pdf")])
    assert len(found.targets) == 1


def test_missing_argument_is_refused(tmp_path):
    with pytest.raises(scan.MissingPath):
        scan.discover([str(tmp_path / "없다")])


def test_glob_matches_nfc_relative_path_and_star_crosses_slash(tmp_path):
    nfd = unicodedata.normalize("NFD", "공정위")
    touch(tmp_path / nfd / "깊이" / "보도.pdf")
    touch(tmp_path / "다른" / "보도.pdf")
    touch(tmp_path / nfd / "메모.txt")
    found = scan.discover([str(tmp_path)], ["공정위*"])
    assert [unicodedata.normalize("NFC", rel) for rel in rels(found)] == ["공정위/깊이/보도.pdf"]
    assert found.not_read == {"txt": 1}
    # Output paths are as on disk.
    assert nfd in found.targets[0].path


def test_paths_keep_the_form_the_caller_gave(tmp_path, monkeypatch):
    touch(tmp_path / "폴더" / "a.pdf")
    monkeypatch.chdir(tmp_path)
    assert [t.path for t in scan.discover([]).targets] == ["폴더/a.pdf"]
    assert [t.path for t in scan.discover(["폴더"]).targets] == ["폴더/a.pdf"]


def test_document_key_groups_same_stem_in_same_folder_only():
    key = scan.document_key
    assert key("f/이름.hwp") == key("f/이름.pdf")
    assert key("f/이름  둘.hwp") == key("f/이름 둘.pdf")
    assert key("f/합니다..pdf") == key("f/합니다.hwp")
    assert key(unicodedata.normalize("NFD", "f/이름.hwp")) == key("f/이름.pdf")
    assert key("f/이름.hwp") != key("g/이름.pdf")
    assert key("f/이름.hwp") != key("f/이름2.hwp")


def outcomes(fn, items, **options):
    return {o.item: (o.value, o.failure) for o in scan.run_isolated(fn, items, **options)}


def test_all_items_come_back():
    items = [f"item{n}" for n in range(30)]
    result = outcomes(workers.echo, items)
    assert result == {item: (item.upper(), None) for item in items}


def test_crash_does_not_stop_the_rest():
    result = outcomes(workers.echo, ["a", "crash", "b", "crash2", "c"])
    assert result["crash"] == (None, "crashed")
    assert result["a"] == ("A", None) and result["b"] == ("B", None) and result["c"] == ("C", None)


def test_hang_times_out_and_the_rest_finishes():
    result = outcomes(workers.echo, ["hang", "a", "b"], timeout=2)
    assert result["hang"] == (None, "timeout")
    assert result["a"] == ("A", None) and result["b"] == ("B", None)


def test_worker_exception_is_reported_not_raised():
    assert outcomes(workers.echo, ["raise", "a"])["raise"] == (None, "crashed")


def test_empty_input_starts_nothing():
    assert list(scan.run_isolated(workers.echo, [])) == []


def test_children_do_not_inherit_the_parent_state(monkeypatch):
    # Switching to fork turns this red. On macOS a fork child dies in the objc runtime and Pool waits forever.
    monkeypatch.setattr(workers, "INHERITED_FROM_PARENT", True)
    assert outcomes(workers.inherited, ["x"])["x"] == (False, None)


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS system framework path")
def test_system_framework_is_usable_in_workers():
    assert outcomes(workers.objc_runtime, ["x", "y", "z"], timeout=30) == {k: ("ok", None) for k in "xyz"}


def test_coverage_summary_lists_and_caps(tmp_path):
    coverage = scan.Coverage(item_limit=2)
    coverage.add_failure("c.pdf", "timeout")
    coverage.add_failure("a.pdf", "encrypted")
    coverage.add_failure("b.pdf", "corrupt")
    coverage.add_facts(scan.FileFacts("t.pdf", no_text=True, image_only_pages=[1, 2], embedded_images=0))
    coverage.add_facts(scan.FileFacts("u.hwp", no_text=False, image_only_pages=[], embedded_images=3))
    coverage.not_read.update({"zip": 2})
    summary = coverage.summary()
    assert summary["unreadable"]["count"] == 3 and summary["unreadable"]["more"] == 1
    assert summary["unreadable"]["items"] == [{"path": "a.pdf", "reason": "encrypted"}, {"path": "b.pdf", "reason": "corrupt"}]
    assert summary["no_text"] == {"count": 1, "items": ["t.pdf"], "more": 0}
    assert summary["image_only_pages"] == {"files": 1, "pages": 2, "items": [{"path": "t.pdf", "pages": [1, 2]}], "more": 0}
    assert summary["embedded_images"] == {"files": 1, "images": 3}
    assert summary["not_read"] == {"zip": 2}


def test_facts_from_extracted(tmp_path):
    long_text = "Hello searchable pdf text body and it goes on past fifty letters here"
    path = b.write_pdf(tmp_path / "a.pdf", [long_text, None])
    from ultra_read import extract

    facts = scan.facts_of(str(path), extract.extract(path))
    assert facts.image_only_pages == [2] and facts.no_text is False
    short = b.write_pdf(tmp_path / "b.pdf", ["short"])
    assert scan.facts_of(str(short), extract.extract(short)).no_text is True


# ---------- several roots and globs ----------
def test_repeated_globs_are_a_union(tmp_path):
    for name in ["2601_a.pdf", "2602_b.pdf", "2603_c.pdf"]:
        touch(tmp_path / name)
    assert rels(scan.discover([str(tmp_path)], ["2601*", "2602*"])) == ["2601_a.pdf", "2602_b.pdf"]


def test_exclude_globs_and_a_literal_bang(tmp_path):
    for name in ["26_a.pdf", "26_b.hwp", "25_c.pdf", "!note.pdf"]:
        touch(tmp_path / name)
    assert rels(scan.discover([str(tmp_path)], ["26*", "!*.pdf"])) == ["26_b.hwp"]
    assert rels(scan.discover([str(tmp_path)], ["!*.pdf"])) == ["26_b.hwp"]
    assert rels(scan.discover([str(tmp_path)], ["\\!*"])) == ["!note.pdf"]


def test_parse_globs_splits_include_and_exclude():
    assert scan.parse_globs(["a*", "!b*", "\\!c*"]) == scan.Globs(include=["a*", "!c*"], exclude=["b*"])
    assert scan.parse_globs([]) == scan.Globs(include=[], exclude=[])


@pytest.mark.parametrize("order", [0, 1])
def test_root_order_does_not_change_the_scope(tmp_path, order):
    touch(tmp_path / "sub" / "two_pages.pdf")
    roots = [str(tmp_path), str(tmp_path / "sub")]
    if order:
        roots.reverse()
    found = scan.discover(roots, ["two*"])
    assert [t.path for t in found.targets] == [str(tmp_path / "sub" / "two_pages.pdf")]
    assert found.targets[0].relative == "two_pages.pdf"


@pytest.mark.parametrize("order", [0, 1])
def test_the_reported_alias_is_the_smallest_path_whatever_the_order(tmp_path, order):
    touch(tmp_path / "b_root" / "real.pdf")
    (tmp_path / "a_root").mkdir()
    (tmp_path / "a_root" / "link.pdf").symlink_to(tmp_path / "b_root" / "real.pdf")
    roots = [str(tmp_path / "b_root"), str(tmp_path / "a_root")]
    if order:
        roots.reverse()
    found = scan.discover(roots)
    assert [t.path for t in found.targets] == [str(tmp_path / "a_root" / "link.pdf")]


def test_an_alias_outside_the_globs_does_not_hide_one_inside(tmp_path):
    # The first root reaches the file under a name the glob refuses; the second under one it accepts.
    touch(tmp_path / "real" / "keep_me.pdf")
    (tmp_path / "links").mkdir()
    (tmp_path / "links" / "aaa.pdf").symlink_to(tmp_path / "real" / "keep_me.pdf")
    found = scan.discover([str(tmp_path / "links"), str(tmp_path / "real")], ["keep*"])
    assert [t.path for t in found.targets] == [str(tmp_path / "real" / "keep_me.pdf")]


def test_a_folder_reached_through_a_symlink_is_also_walked_under_its_own_name(tmp_path):
    touch(tmp_path / "root" / "z_real" / "a.pdf")
    (tmp_path / "root" / "a_link").symlink_to(tmp_path / "root" / "z_real", target_is_directory=True)
    found = scan.discover([str(tmp_path / "root")], ["z_real/*"])
    assert [t.relative for t in found.targets] == ["z_real/a.pdf"]
    assert rels(scan.discover([str(tmp_path / "root")])) == ["a_link/a.pdf"]


def test_a_plain_text_alias_does_not_hide_a_document_alias(tmp_path):
    touch(tmp_path / "z_real.pdf")
    (tmp_path / "a_note.txt").symlink_to(tmp_path / "z_real.pdf")
    found = scan.discover([str(tmp_path)])
    assert rels(found) == ["z_real.pdf"] and found.not_read == {}


def test_a_dangling_link_is_reported_once_and_only_in_scope(tmp_path):
    (tmp_path / "root" / "sub").mkdir(parents=True)
    (tmp_path / "root" / "sub" / "lost.pdf").symlink_to(tmp_path / "nowhere.pdf")
    found = scan.discover([str(tmp_path / "root"), str(tmp_path / "root" / "sub")])
    assert found.broken == [str(tmp_path / "root" / "sub" / "lost.pdf")]
    assert scan.discover([str(tmp_path / "root")], ["*.docx"]).broken == []


def test_a_folder_named_like_a_lock_file_is_still_walked(tmp_path):
    touch(tmp_path / "~$budget.xlsx" / "a.pdf")
    assert rels(scan.discover([str(tmp_path)])) == ["~$budget.xlsx/a.pdf"]


def test_office_lock_files_are_skipped_in_folders_but_opened_when_named(tmp_path):
    for name in ["~$a.xlsx", "~$b.docx", "~$c.pptm", "~$d.XLSM", "~$e.docm", "~$f.pptx"]:
        touch(tmp_path / name, b"owner")
    touch(tmp_path / "~$g.pdf")
    touch(tmp_path / "보고.xlsx", b"PK\x03\x04rest")
    found = scan.discover([str(tmp_path)])
    assert rels(found) == ["~$g.pdf", "보고.xlsx"]
    assert found.not_read == {} and found.broken == []
    assert rels(scan.discover([str(tmp_path / "~$a.xlsx")])) == ["~$a.xlsx"]


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores permissions")
def test_an_unreadable_folder_reached_twice_is_reported_once(tmp_path):
    touch(tmp_path / "z_real" / "k.pdf")
    (tmp_path / "a_link").symlink_to(tmp_path / "z_real", target_is_directory=True)
    (tmp_path / "z_real").chmod(0)
    try:
        found = scan.discover([str(tmp_path)])
    finally:
        (tmp_path / "z_real").chmod(0o755)
    assert found.targets == [] and found.broken == [str(tmp_path / "a_link")]


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores permissions")
def test_a_failed_content_check_does_not_hide_a_document_name(tmp_path):
    touch(tmp_path / "z.pdf")
    (tmp_path / "0.txt").symlink_to(tmp_path / "z.pdf")
    (tmp_path / "a.unknown").symlink_to(tmp_path / "z.pdf")
    (tmp_path / "z.pdf").chmod(0)
    try:
        found = scan.discover([str(tmp_path)])
    finally:
        (tmp_path / "z.pdf").chmod(0o644)
    assert rels(found) == ["z.pdf"] and found.broken == []
