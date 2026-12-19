"""The search and text contracts, through the real entry point. The contract must hold in trees without twins too (D7)."""
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

import pytest

from tests import builders as b
from tests.conftest import CLI


def para(text):
    return f"<hp:p><hp:run><hp:t>{text}</hp:t></hp:run></hp:p>"


def hwpx(path: Path, *paragraphs, **options):
    path.parent.mkdir(parents=True, exist_ok=True)
    return b.write_hwpx(path, [b.hwpx_section("".join(para(text) for text in paragraphs))], **options)


def hwp(path: Path, *paragraphs, **options):
    path.parent.mkdir(parents=True, exist_ok=True)
    return b.write_hwp(path, [[b.hwp_paragraph(text) for text in paragraphs]], **options)


def pdf(path: Path, *pages):
    path.parent.mkdir(parents=True, exist_ok=True)
    return b.write_pdf(path, list(pages))


def docx(path: Path, *paragraphs):
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "".join(f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>" for text in paragraphs)
    return b.write_zip(path, b.docx_members(body))


def by_name(result):
    return {os.path.basename(f["path"]): f for doc in result["results"] for f in doc["files"]}


LONG = "x" * 60  # filler past the no_text threshold (50 characters)


# ---------- trees without twins ----------
def test_single_hwp_argument(cli, tmp_path):
    path = hwp(tmp_path / "문서.hwp", "담합 제재 " + LONG)
    result = cli("search", "담합", path)
    assert result.code == 0
    data = result.json
    assert data["summary"]["files_scanned"] == 1 and data["summary"]["documents_hit"] == 1
    doc = data["results"][0]
    assert doc["other_files"] == [] and len(doc["files"]) == 1
    assert doc["files"][0]["kind"] == "hwp" and doc["files"][0]["exact"] == 1


def test_flat_docx_only_folder(cli, tmp_path):
    docx(tmp_path / "a.docx", "찾는 말 " + LONG)
    docx(tmp_path / "b.docx", "다른 글 " + LONG)
    data = cli("search", "찾는 말", tmp_path).json
    assert data["summary"]["files_scanned"] == 2
    assert [os.path.basename(doc["files"][0]["path"]) for doc in data["results"]] == ["a.docx"]
    assert data["results"][0]["files"][0]["page_basis"] == "none"


def test_deep_folder_and_default_is_current_folder(cli, tmp_path):
    hwpx(tmp_path / "가" / "나" / "다" / "깊은.hwpx", "깊은 말 " + LONG)
    data = cli("search", "깊은 말", cwd=tmp_path).json
    assert data["results"][0]["files"][0]["path"] == "가/나/다/깊은.hwpx"
    assert data["summary"]["by_folder"] == {"가": 1}


def test_zero_hits_is_success(cli, tmp_path):
    hwpx(tmp_path / "a.hwpx", "다른 글 " + LONG)
    result = cli("search", "없는말", tmp_path)
    assert result.code == 0
    assert result.json["results"] == [] and result.json["summary"]["documents_hit"] == 0


# ---------- exact matches and variants ----------
def test_exact_and_variants_are_separated(cli, tmp_path):
    hwpx(tmp_path / "표기.hwpx", "주민등록번호 처리제한 " + LONG)
    hwpx(tmp_path / "변형.hwpx", "주민 등록번호 처리제한 " + LONG)
    data = cli("search", "주민등록번호 처리제한", tmp_path).json
    assert data["summary"]["exact_documents"] == 1 and data["summary"]["spacing_only_documents"] == 1
    files = by_name(data)
    assert (files["표기.hwpx"]["exact"], files["표기.hwpx"]["spacing_variants"]) == (1, 0)
    assert (files["변형.hwpx"]["exact"], files["변형.hwpx"]["spacing_variants"]) == (0, 1)
    assert [doc["files"][0]["path"].endswith("표기.hwpx") for doc in data["results"]] == [True, False]


def test_damhap_false_friend_is_only_a_variant(cli, tmp_path):
    hwpx(tmp_path / "오탐.hwpx", "고객 부담 합리화 방안 " + LONG)
    data = cli("search", "담합", tmp_path).json
    file = data["results"][0]["files"][0]
    assert file["exact"] == 0 and file["spacing_variants"] == 1
    assert data["results"][0]["snippets"][0]["exact"] is False


def test_paragraph_boundary_is_not_a_match_but_pdf_line_is(cli, tmp_path):
    hwpx(tmp_path / "문단.hwpx", "의무화", "노사정 합의안 " + LONG)
    assert cli("search", "의무화 노사정", tmp_path).json["results"] == []


def test_folding_finds_circled_and_keeps_bullet_jamo(cli, tmp_path):
    hwpx(tmp_path / "주식회사.hwpx", "㈜코스모 " + LONG, "ㅇ 글머리표")
    data = cli("search", "(주)코스모", tmp_path).json
    assert data["results"][0]["files"][0]["exact"] == 1
    assert "(주)코스모" in data["results"][0]["snippets"][0]["text"]
    assert cli("search", "ㅇ 글머리표", tmp_path).json["results"][0]["files"][0]["exact"] == 1


def test_regex_counts_as_exact_and_is_not_folded(cli, tmp_path):
    hwpx(tmp_path / "a.hwpx", "제12조 위반 " + LONG, "제3조 위반", "㈜회사")
    data = cli("search", r"^제\d+조", tmp_path, "--regex").json
    file = data["results"][0]["files"][0]
    assert file["exact"] == 2 and file["spacing_variants"] == 0
    assert cli("search", "㈜", tmp_path, "--regex").json["results"] == []
    assert cli("search", r"\(주\)회사", tmp_path, "--regex").json["results"][0]["files"][0]["exact"] == 1


def test_regex_empty_matches_are_not_counted(cli, tmp_path):
    hwpx(tmp_path / "a.hwpx", "글 " + LONG)
    assert cli("search", "z*", tmp_path, "--regex").json["results"] == []


def test_and_requires_every_word_in_the_same_file(cli, tmp_path):
    hwpx(tmp_path / "둘다.hwpx", "과징금 처분", "담합 사건 " + LONG)
    hwpx(tmp_path / "하나.hwpx", "과징금 처분 " + LONG)
    data = cli("search", "과징금", tmp_path, "--and", "담합").json
    assert [os.path.basename(doc["files"][0]["path"]) for doc in data["results"]] == ["둘다.hwpx"]
    assert data["results"][0]["files"][0]["exact"] == 1  # only the main query counts


# ---------- file names ----------
def test_filename_match_with_no_body_hit(cli, tmp_path):
    hwpx(tmp_path / "담합 제재 자료.hwpx", "본문에는 없음 " + LONG)
    data = cli("search", "담합제재", tmp_path).json
    doc = data["results"][0]
    assert doc["filename_match"] is True and doc["files"] == []
    assert [os.path.basename(p) for p in doc["other_files"]] == ["담합 제재 자료.hwpx"]
    assert data["summary"]["filename_only_documents"] == 1


def test_filename_is_ignored_with_and(cli, tmp_path):
    hwpx(tmp_path / "담합.hwpx", "본문에는 없음 " + LONG)
    assert cli("search", "담합", tmp_path, "--and", "본문").json["results"] == []


def test_body_hit_ranks_before_filename_only(cli, tmp_path):
    hwpx(tmp_path / "a 담합.hwpx", "없음 " + LONG)
    hwpx(tmp_path / "z.hwpx", "담합 " + LONG)
    data = cli("search", "담합", tmp_path).json
    assert [os.path.basename(d["document"]) for d in data["results"]] == ["z", "a 담합"]


# ---------- groups ----------
def test_twins_are_each_searched_and_grouped_for_display(cli, tmp_path):
    hwpx(tmp_path / "보도.hwpx", "남운수 상병 " + LONG)
    pdf(tmp_path / "보도.pdf", "Namwoonsu sergeant first class " + LONG)
    hwp(tmp_path / "보도.hwp", "남운수 상병 " + LONG)
    data = cli("search", "상병", tmp_path).json
    assert data["summary"]["documents_hit"] == 1
    doc = data["results"][0]
    assert sorted(os.path.basename(f["path"]) for f in doc["files"]) == ["보도.hwp", "보도.hwpx"]
    assert [os.path.basename(p) for p in doc["other_files"]] == ["보도.pdf"]
    # With different contents, different files match.
    other = cli("search", "sergeant", tmp_path).json["results"][0]
    assert [os.path.basename(f["path"]) for f in other["files"]] == ["보도.pdf"]
    assert sorted(os.path.basename(p) for p in other["other_files"]) == ["보도.hwp", "보도.hwpx"]


def test_same_text_snippet_appears_once_in_a_group(cli, tmp_path):
    hwpx(tmp_path / "보도.hwpx", "같은 문장을 찾는다 " + LONG)
    hwp(tmp_path / "보도.hwp", "같은 문장을 찾는다 " + LONG)
    doc = cli("search", "같은 문장", tmp_path).json["results"][0]
    assert len(doc["files"]) == 2 and len(doc["snippets"]) == 1


def test_different_folders_are_not_grouped(cli, tmp_path):
    hwpx(tmp_path / "a" / "같은이름.hwpx", "찾는말 " + LONG)
    hwpx(tmp_path / "b" / "같은이름.hwpx", "찾는말 " + LONG)
    assert cli("search", "찾는말", tmp_path).json["summary"]["documents_hit"] == 2


# ---------- location by format ----------
def test_pdf_pages_are_physical(cli, tmp_path):
    pdf(tmp_path / "a.pdf", "first page text " + LONG, None, "needle in third " + LONG)
    data = cli("search", "needle", tmp_path).json
    file = data["results"][0]["files"][0]
    assert file["pages"] == [3] and file["page_basis"] == "physical"
    assert data["results"][0]["snippets"][0]["page"] == 3


def test_pdf_query_crosses_typeset_lines(cli, tmp_path):
    # A typeset line break within one page is crossed by a run of spaces. The synthetic PDF splits lines with Td.
    path = tmp_path / "줄.pdf"
    stream = b"BT /F1 12 Tf 50 700 Td (alpha) Tj 0 -20 Td (omega) Tj ET " + b"BT /F1 12 Tf 50 600 Td (" + LONG.encode() + b") Tj ET"
    b.write_pdf_stream(path, stream)
    file = cli("search", "alpha omega", tmp_path).json["results"][0]["files"][0]
    assert file["exact"] == 1


def test_xlsx_cells_give_sheet_and_address_and_cap(cli, tmp_path):
    import openpyxl

    workbook = openpyxl.Workbook()
    workbook.active.title = "표지"
    sheet = workbook.create_sheet("Sheet1")
    for row in range(1, 13):
        sheet[f"C{row}"] = "쿠팡 변동"
    workbook.save(tmp_path / "표.xlsx")
    file = cli("search", "쿠팡", tmp_path).json["results"][0]["files"][0]
    assert file["kind"] == "xlsx" and file["page_basis"] == "sheet" and file["exact"] == 12
    assert file["cells"] == [f"2:Sheet1!C{row}" for row in range(1, 11)]
    assert file["cells_more"] == 2
    assert "pages" not in file


def test_pptx_page_is_display_order(cli, tmp_path):
    from tests.test_extract import make_pptx

    make_pptx(tmp_path / "발표.pptx", ["첫 파일 " + LONG, "찾을 말 " + LONG, "셋째 " + LONG], order=[1, 2, 0])
    file = cli("search", "찾을 말", tmp_path).json["results"][0]["files"][0]
    assert file["pages"] == [1] and file["page_basis"] == "slide"


def test_hwp_pages_come_from_rhwp(cli, tmp_path, fake_rhwp):
    hwp(tmp_path / "a.hwp", "담합 사건 " + LONG)
    pages = json.dumps(["표지", "담\n합 사건", "무관", "또 담합"])
    file = cli("search", "담합", tmp_path, path_prefix=fake_rhwp, env={"FAKE_RHWP_PAGES": pages}).json
    entry = file["results"][0]["files"][0]
    assert entry["pages"] == [2, 4] and entry["page_basis"] == "estimated"
    assert file["results"][0]["snippets"][0]["page"] is None
    assert file["summary"]["notes"] == []


def test_hwp_pages_of_a_file_with_exact_matches_skip_variant_only_pages(cli, tmp_path, fake_rhwp):
    hwpx(tmp_path / "a.hwpx", "가상자산 이용자 보호와 가상자산이용자 " + LONG)
    pages = json.dumps(["가상자산 \n이용자 보호", "가상자산이용자", "가상자\n산 이용자", "무관"])
    entry = cli("search", "가상자산 이용자", tmp_path, path_prefix=fake_rhwp, env={"FAKE_RHWP_PAGES": pages}).json["results"][0]["files"][0]
    assert (entry["exact"], entry["spacing_variants"]) == (1, 1)
    assert entry["pages"] == [1, 3]


def test_hwp_pages_of_a_variant_only_file_use_the_variant(cli, tmp_path, fake_rhwp):
    hwpx(tmp_path / "a.hwpx", "가상자산이용자 " + LONG)
    pages = json.dumps(["표지", "가상자산이용자"])
    entry = cli("search", "가상자산 이용자", tmp_path, path_prefix=fake_rhwp, env={"FAKE_RHWP_PAGES": pages}).json["results"][0]["files"][0]
    assert entry["exact"] == 0 and entry["pages"] == [2]


def test_hwp_page_undetermined_is_empty_list(cli, tmp_path, fake_rhwp):
    hwpx(tmp_path / "a.hwpx", "담합 사건 " + LONG)
    entry = cli("search", "담합", tmp_path, path_prefix=fake_rhwp, env={"FAKE_RHWP_PAGES": json.dumps(["다른 글"])}).json["results"][0]["files"][0]
    assert entry["pages"] == [] and entry["page_basis"] == "estimated"


def test_regex_page_uses_same_regex_and_and_words_do_not_mark_pages(cli, tmp_path, fake_rhwp):
    hwp(tmp_path / "a.hwp", "제12조 위반", "과징금 " + LONG)
    env = {"FAKE_RHWP_PAGES": json.dumps(["제12조 위반", "과징금", "줄\n제12조"])}
    entry = cli("search", r"^제\d+조", tmp_path, "--regex", path_prefix=fake_rhwp, env=env).json["results"][0]["files"][0]
    assert entry["pages"] == [1, 3]
    anded = cli("search", "위반", tmp_path, "--and", "과징금", path_prefix=fake_rhwp, env=env).json["results"][0]["files"][0]
    assert anded["pages"] == [1]


@pytest.mark.parametrize("mode", ["fail", "garbage", "truncated"])
def test_rhwp_failure_gives_null_pages_and_a_note(cli, tmp_path, fake_rhwp, mode):
    hwp(tmp_path / "a.hwp", "담합 " + LONG)
    data = cli("search", "담합", tmp_path, path_prefix=fake_rhwp, env={"FAKE_RHWP_MODE": mode, "FAKE_RHWP_PAGES": "[]"}).json
    entry = data["results"][0]["files"][0]
    assert entry["pages"] is None and entry["page_basis"] == "none"
    assert any("doctor --fix" in note for note in data["summary"]["notes"])


def test_missing_rhwp_gives_null_pages_and_a_note(cli, tmp_path):
    hwp(tmp_path / "a.hwp", "담합 " + LONG)
    data = cli("search", "담합", tmp_path).json
    assert data["results"][0]["files"][0]["pages"] is None
    assert any("doctor --fix" in note for note in data["summary"]["notes"])


def test_other_rhwp_version_is_not_used(cli, tmp_path, fake_rhwp):
    hwp(tmp_path / "a.hwp", "담합 " + LONG)
    env = {"FAKE_RHWP_VERSION": "0.7.0", "FAKE_RHWP_PAGES": json.dumps(["담합"])}
    assert cli("search", "담합", tmp_path, path_prefix=fake_rhwp, env=env).json["results"][0]["files"][0]["pages"] is None


# ---------- content detection and coverage ----------
def test_extension_mismatch_and_truncated_names(cli, tmp_path):
    hwp(tmp_path / "속은.hwpx", "찾는말 " + LONG)
    hwpx(tmp_path / "속은2.hwp", "찾는말 " + LONG)
    pdf(tmp_path / "잘린.pd", "needle " + LONG)
    pdf(tmp_path / "확장자없음", "needle " + LONG)
    files = by_name(cli("search", "찾는말", tmp_path).json)
    assert files["속은.hwpx"]["kind"] == "hwp" and files["속은2.hwp"]["kind"] == "hwpx"
    files = by_name(cli("search", "needle", tmp_path).json)
    assert files["잘린.pd"]["kind"] == "pdf" and files["확장자없음"]["kind"] == "pdf"


def test_coverage_reports_every_kind(cli, tmp_path):
    hwpx(tmp_path / "정상.hwpx", "정상 글 " + LONG, bindata=["i1.png", "i2.png"])
    hwp(tmp_path / "암호.hwp", "x", encrypted=True)
    hwp(tmp_path / "배포.hwp", "x", distribution=True)
    (tmp_path / "깨짐.hwpx").write_bytes(b"PK\x03\x04broken")
    (tmp_path / "가짜.pdf").write_bytes(b"<html>")
    hwpx(tmp_path / "빈글.hwpx", "짧다")
    pdf(tmp_path / "그림쪽.pdf", "text page " + LONG, None)
    b.write_zip(tmp_path / "압축.docx", {"x.txt": "y"})
    (tmp_path / "자료.zip").write_bytes(b"PK")
    (tmp_path / "사진.jpg").write_bytes(b"x")
    (tmp_path / "확장자없음").write_bytes(b"plain")
    (tmp_path / "깨진링크.pdf").symlink_to(tmp_path / "없음.pdf")
    coverage = cli("search", "정상", tmp_path).json["coverage"]
    all_records = cli("search", "정상", tmp_path, "--coverage-only").lines
    reasons = {os.path.basename(i["path"]): i["reason"] for i in all_records if i["type"] == "unreadable"}
    assert reasons == {"암호.hwp": "encrypted", "배포.hwp": "distribution", "깨짐.hwpx": "corrupt", "가짜.pdf": "not_a_document", "압축.docx": "unsupported", "깨진링크.pdf": "io"}
    assert coverage["unreadable"]["count"] == 6 and len(coverage["unreadable"]["items"]) == 5 and coverage["unreadable"]["more"] == 1
    assert [os.path.basename(p) for p in coverage["no_text"]["items"]] == ["빈글.hwpx"]
    assert coverage["image_only_pages"]["files"] == 1 and coverage["image_only_pages"]["pages"] == 1
    assert coverage["image_only_pages"]["items"][0]["pages"] == [2]
    assert coverage["embedded_images"] == {"files": 1, "images": 2}
    assert coverage["not_read"] == {"zip": 1, "jpg": 1, "(none)": 1}


def test_coverage_only_is_ndjson_without_cap(cli, tmp_path):
    for number in range(25):
        hwp(tmp_path / f"암호{number:02}.hwp", "x", encrypted=True)
    (tmp_path / "자료.zip").write_bytes(b"PK")
    capped = cli("search", "x", tmp_path).json["coverage"]["unreadable"]
    assert capped["count"] == 25 and len(capped["items"]) == 5 and capped["more"] == 20
    lines = cli("search", "x", tmp_path, "--coverage-only").lines
    assert sum(line["type"] == "unreadable" for line in lines) == 25
    assert [line for line in lines if line["type"] == "not_read"][0]["extension"] == "zip"
    assert all("results" not in line for line in lines)


# ---------- paths ----------
def test_nfd_path_and_glob(cli, tmp_path):
    folder = unicodedata.normalize("NFD", "공정위")
    hwpx(tmp_path / folder / "보도.hwpx", "찾는말 " + LONG)
    hwpx(tmp_path / "다른" / "보도.hwpx", "찾는말 " + LONG)
    data = cli("search", "찾는말", tmp_path, "--glob", "공정위/*").json
    assert data["summary"]["files_scanned"] == 1
    # Output paths are as on disk, so they open as they are.
    assert os.path.exists(data["results"][0]["files"][0]["path"])


def test_repeated_globs_widen_the_scope_and_the_summary_states_them(cli, tmp_path):
    for month in ["2601", "2602", "2603"]:
        hwpx(tmp_path / f"{month}_보도" / "a.hwpx", "찾는말 " + LONG)
    pdf(tmp_path / "2601_보도" / "a.pdf", "x " + LONG)
    data = cli("search", "찾는말", tmp_path, "--glob", "2601*", "--glob", "2602*", "--glob", "!*.pdf").json
    assert data["summary"]["files_scanned"] == 2 and data["summary"]["documents_hit"] == 2
    assert cli("search", "찾는말", tmp_path, "--glob", "2601*").json["summary"]["files_scanned"] == 2
    assert list(data["summary"])[0] == "globs"
    assert data["summary"]["globs"] == {"include": ["2601*", "2602*"], "exclude": ["*.pdf"]}
    assert cli("search", "찾는말", tmp_path).json["summary"]["globs"] == {"include": [], "exclude": []}


def test_root_order_does_not_change_what_a_glob_selects(cli, tmp_path):
    hwpx(tmp_path / "sub" / "two_pages.hwpx", "찾는말 " + LONG)
    for roots in ([".", "sub"], ["sub", "."]):
        data = cli("search", "찾는말", *roots, "--glob", "two*", cwd=tmp_path).json
        assert data["summary"]["files_scanned"] == 1 and data["results"][0]["files"][0]["path"] == "sub/two_pages.hwpx", roots


def test_by_folder_does_not_depend_on_root_order(cli, tmp_path):
    hwpx(tmp_path / "root" / "sub" / "a.hwpx", "찾는말 " + LONG)
    seen = [cli("search", "찾는말", *roots, cwd=tmp_path).json["summary"]["by_folder"] for roots in (["root", "root/sub"], ["root/sub", "root"])]
    assert seen[0] == seen[1]


def test_lock_files_in_a_folder_are_not_reported(cli, tmp_path):
    (tmp_path / "~$보고.xlsx").write_bytes(b"owner")
    hwpx(tmp_path / "a.hwpx", "찾는말 " + LONG)
    data = cli("search", "찾는말", tmp_path).json
    assert data["summary"]["files_scanned"] == 1 and data["coverage"]["unreadable"]["count"] == 0
    named = cli("search", "찾는말", tmp_path / "~$보고.xlsx").json
    assert named["coverage"]["unreadable"]["items"][0]["reason"] == "not_a_document"


def test_symlinks_in_a_tree(cli, tmp_path):
    root = tmp_path / "root"
    outside = tmp_path / "밖"
    hwpx(root / "진짜.hwpx", "찾는말 " + LONG)
    hwpx(outside / "밖.hwpx", "찾는말 " + LONG)
    (root / "순환").symlink_to(root, target_is_directory=True)
    (root / "z복제.hwpx").symlink_to(root / "진짜.hwpx")
    (root / "밖으로").symlink_to(outside, target_is_directory=True)
    data = cli("search", "찾는말", root).json
    assert data["summary"]["files_scanned"] == 2


def test_hidden_files_are_skipped_unless_named(cli, tmp_path):
    hwpx(tmp_path / ".ultra-read" / "x.hwpx", "찾는말 " + LONG)
    hwpx(tmp_path / ".숨김.hwpx", "찾는말 " + LONG)
    assert cli("search", "찾는말", tmp_path).json["summary"]["files_scanned"] == 0
    assert cli("search", "찾는말", tmp_path / ".숨김.hwpx").json["summary"]["documents_hit"] == 1


def tree_state(root):
    state = {}
    for folder, _, names in os.walk(root):
        for name in names:
            path = os.path.join(folder, name)
            info = os.lstat(path)
            state[path] = (info.st_mtime_ns, info.st_size, hashlib.sha256(open(path, "rb").read()).hexdigest() if os.path.isfile(path) else None)
    return state


def test_source_tree_is_untouched_and_nothing_is_left_behind(cli, tmp_path):
    work = tmp_path / "작업"
    work.mkdir()
    hwpx(work / "a.hwpx", "찾는말 " + LONG)
    pdf(work / "b.pdf", "needle " + LONG)
    before = tree_state(work)
    cli("search", "찾는말", work, cwd=work)
    with open(os.devnull, "w"):
        cli("text", work, cwd=work)
    assert tree_state(work) == before


# ---------- continuing ----------
def test_limit_offset_cover_all_results_once(cli, tmp_path):
    for number in range(7):
        hwpx(tmp_path / f"문서{number}.hwpx", "찾는말 " * (number + 1) + LONG)
    seen = []
    offset = 0
    while offset is not None:
        data = cli("search", "찾는말", tmp_path, "--limit", "3", "--offset", offset).json
        seen += [os.path.basename(doc["document"]) for doc in data["results"]]
        assert data["summary"]["returned"] == len(data["results"])
        offset = data["summary"]["next_offset"]
    assert seen == [f"문서{n}" for n in range(6, -1, -1)]  # exact, descending


def test_output_is_cut_by_size_with_next_offset(cli, tmp_path):
    for number in range(30):
        hwpx(tmp_path / f"문서{number:02}.hwpx", ("찾는말 " + "가" * 300 + " ") * 3)
    data = cli("search", "찾는말", tmp_path, "--limit", "30", "--context", "300").json
    size = len(json.dumps(data["results"], ensure_ascii=False))
    assert size <= 20000
    assert 0 < data["summary"]["returned"] < 30
    assert data["summary"]["next_offset"] == data["summary"]["returned"]
    next_page = cli("search", "찾는말", tmp_path, "--limit", "30", "--context", "300", "--offset", data["summary"]["next_offset"]).json
    assert next_page["results"]


def test_single_result_larger_than_the_cap_still_progresses(cli, tmp_path):
    hwpx(tmp_path / "큰결과.hwpx", ("찾는말 " + "가" * 3000 + " ") * 4)
    hwpx(tmp_path / "작은결과.hwpx", "찾는말 " + LONG)
    data = cli("search", "찾는말", tmp_path, "--snippets", "4", "--context", "30000").json
    assert data["summary"]["returned"] >= 1
    assert data["summary"]["next_offset"] is None or data["summary"]["next_offset"] >= 1


# ---------- exit codes and help ----------
def test_exit_codes_for_bad_arguments(cli, tmp_path):
    hwpx(tmp_path / "a.hwpx", "글 " + LONG)
    assert cli("search", "말", tmp_path / "없는경로").code == 2
    assert cli("search", "(", tmp_path, "--regex").code == 2
    assert cli("search", "   ", tmp_path).code == 2
    assert cli("search", "말", tmp_path, "--limit", "0").code == 2
    assert cli("search", "말", tmp_path, "--offset", "-1").code == 2
    assert cli("text", tmp_path / "없는경로").code == 2
    assert cli("없는명령").code == 2
    assert cli().code == 2


def test_broken_file_is_exit_zero(cli, tmp_path):
    (tmp_path / "깨짐.pdf").write_bytes(b"%PDF-1.4 garbage")
    assert cli("search", "말", tmp_path).code == 0


@pytest.mark.parametrize("command", ["search", "text"])
def test_help_states_arguments_output_and_failures(cli, command):
    result = cli(command, "--help")
    assert result.code == 0
    assert "Exit codes" in result.out and "Output" in result.out
    assert "options" in result.out


def test_search_help_explains_what_the_output_means(cli):
    text = cli("search", "--help").out
    for word in ["exact", "spacing_variants", "physical", "estimated", "slide", "sheet", "coverage", "next_offset", "case-sensitive"]:
        assert word in text, word


def test_help_is_not_rewrapped(cli):
    # Help is read line by line, so descriptions must not be cut to the width.
    wide = cli("search", "--help", env={"COLUMNS": "40"}).out
    assert any(len(line) > 60 for line in wide.splitlines())


def test_top_level_help_lists_commands(cli):
    text = cli("--help").out
    assert "search" in text and "text" in text


# ---------- text ----------
def parse_text(output):
    return [line.split("\t") for line in output.splitlines()]


def test_text_records_for_each_format(cli, tmp_path):
    hwpx(tmp_path / "a.hwpx", "첫 문단", "둘째 문단")
    pdf(tmp_path / "b.pdf", "pdf page text", None)
    docx(tmp_path / "c.docx", "워드 문단")
    result = cli("text", ".", cwd=tmp_path)
    assert result.code == 0
    records = parse_text(result.out)
    assert ["a.hwpx", "", "첫 문단"] in records and ["a.hwpx", "", "둘째 문단"] in records
    assert ["b.pdf", "1", "pdf page text"] in [[a, b, c.strip()] for a, b, c in records]
    assert ["c.docx", "", "워드 문단"] in records
    report = json.loads(result.err.strip().splitlines()[-1])
    assert report["coverage"]["image_only_pages"]["files"] == 1


def test_text_xlsx_unit_is_cell_address(cli, tmp_path):
    import openpyxl

    workbook = openpyxl.Workbook()
    workbook.active.title = "표지"
    workbook.active["B2"] = "칸 글"
    workbook.save(tmp_path / "표.xlsx")
    assert ["표.xlsx", "1:표지!B2", "칸 글"] in parse_text(cli("text", ".", cwd=tmp_path).out)


def test_text_escapes_tabs_newlines_and_backslashes_in_path_and_text(cli, tmp_path):
    name = "탭\t줄\n바꿈\\경로.hwpx"
    b.write_hwpx(tmp_path / name, [b.hwpx_section("<hp:p><hp:run><hp:t>글\\자<hp:tab/>칸</hp:t></hp:run></hp:p>")])
    output = cli("text", ".", cwd=tmp_path).out
    assert output.count("\n") == 1 and output.count("\t") == 2
    path, unit, text = output.rstrip("\n").split("\t")
    assert path == "탭\\t줄\\n바꿈\\\\경로.hwpx" and unit == "" and text == "글\\\\자 칸"


def test_text_is_folded(cli, tmp_path):
    hwpx(tmp_path / "a.hwpx", "㈜회사")
    assert parse_text(cli("text", ".", cwd=tmp_path).out)[0][2] == "(주)회사"


def test_text_glob(cli, tmp_path):
    hwpx(tmp_path / "가" / "a.hwpx", "첫째")
    hwpx(tmp_path / "나" / "b.hwpx", "둘째")
    assert [r[2] for r in parse_text(cli("text", ".", "--glob", "나/*", cwd=tmp_path).out)] == ["둘째"]


def test_text_follows_the_same_scope_rules(cli, tmp_path):
    hwpx(tmp_path / "2601" / "a.hwpx", "첫째")
    hwpx(tmp_path / "2602" / "b.hwpx", "둘째")
    hwpx(tmp_path / "2603" / "c.hwpx", "셋째")
    (tmp_path / "2601" / "~$잠금.docx").write_bytes(b"owner")
    result = cli("text", ".", "--glob", "2601/*", "--glob", "2602/*", cwd=tmp_path)
    assert sorted(r[2] for r in parse_text(result.out)) == ["둘째", "첫째"]
    assert '"unreadable": {"count": 0' in result.err
    for roots in (["2602", "."], [".", "2602"]):
        reordered = cli("text", *roots, "--glob", "b*", cwd=tmp_path)
        assert [r[2] for r in parse_text(reordered.out)] == ["둘째"], roots


def test_text_into_a_closed_pipe_ends_quietly(tmp_path, isolated):
    for number in range(30):
        hwpx(tmp_path / f"{number}.hwpx", "글 " + LONG)
    process = subprocess.Popen([sys.executable, str(CLI), "text", str(tmp_path)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=isolated)
    process.stdout.readline()
    process.stdout.close()
    _, err = process.communicate(timeout=60)
    assert b"Traceback" not in err
    assert process.returncode in (0, 141)


# ---------- interruption ----------
def test_interrupt_ends_with_130(tmp_path, isolated):
    for number in range(400):
        pdf(tmp_path / f"{number}.pdf", "text " + LONG)
    process = subprocess.Popen([sys.executable, str(CLI), "search", "x", str(tmp_path)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=isolated, start_new_session=True)
    time.sleep(0.5)
    os.killpg(process.pid, signal.SIGINT)
    _, err = process.communicate(timeout=60)
    assert process.returncode == 130, err.decode(errors="replace")
    assert b"Traceback" not in err


# ---------- the real environment ----------
def test_pep723_environment_runs_the_real_entry_point(tmp_path):
    hwpx(tmp_path / "a.hwpx", "찾는말 " + LONG)
    completed = subprocess.run(["uv", "run", str(CLI), "search", "찾는말", str(tmp_path)], capture_output=True, text=True, cwd=tmp_path, timeout=300)
    assert completed.returncode == 0, completed.stderr
    assert json.loads(completed.stdout)["summary"]["documents_hit"] == 1


# ---------- cases reproduced in independent review ----------
def test_and_regex_matching_only_empty_is_not_met(cli, tmp_path):
    docx(tmp_path / "a.docx", "hello " + LONG)
    assert cli("search", "hello", tmp_path, "--regex", "--and", "q*").json["results"] == []


def test_page_marking_ignores_empty_regex_matches(cli, tmp_path, fake_rhwp):
    hwp(tmp_path / "a.hwp", "aaa " + LONG)
    entry = cli("search", "a*", tmp_path, "--regex", path_prefix=fake_rhwp, env={"FAKE_RHWP_PAGES": json.dumps(["bbb", "aaa"])}).json["results"][0]["files"][0]
    assert entry["pages"] == [2]


@pytest.mark.parametrize(
    "body, query, expected",
    [
        ("담합 담 합 담합", "담합", (2, 1)),  # two exact, one variant
        ("a aa", "aa", (1, 0)),  # the leading `a a` must not swallow the exact match after it
        ("aa aa", "aa", (2, 0)),
        ("a aa a", "aa", (1, 0)),  # counted separately, one exact match would also count as a variant
        ("a a", "aa", (0, 1)),
        ("aa a a aa", "aa", (2, 1)),
    ],
)
def test_exact_is_found_first_and_variants_are_counted_outside_it(cli, tmp_path, body, query, expected):
    docx(tmp_path / "a.docx", body + " " + LONG.replace("x", "z"))
    file = cli("search", query, tmp_path).json["results"][0]["files"][0]
    assert (file["exact"], file["spacing_variants"]) == expected


# ---------- output size: most of the skill's cost is output piling up in context ----------
def test_long_paths_are_not_repeated_in_a_result(cli, tmp_path):
    folder = tmp_path / ("긴폴더이름" * 8)
    hwpx(folder / "보도.hwpx", "찾는말 " + LONG)
    pdf(folder / "보도.pdf", "other " + LONG)
    hwp(folder / "보도.hwp", "찾는말 " + LONG)
    doc = cli("search", "찾는말", folder, cwd=tmp_path).json["results"][0]
    assert doc["document"] == "보도"
    assert all("path" not in snippet for snippet in doc["snippets"])
    assert doc["files"][doc["snippets"][0]["file"]]["kind"] in ("hwp", "hwpx")
    assert sum(json.dumps(doc, ensure_ascii=False).count("긴폴더이름" * 8) for _ in [0]) == 3  # only in the three files' paths


def test_snippet_points_to_its_file_even_with_two_of_the_same_kind(cli, tmp_path):
    # Two files of the same format grouped because their names differ only in spaces (reproduced in independent review).
    docx(tmp_path / "same.docx", "needle alpha " + LONG)
    docx(tmp_path / "same .docx", "needle beta " + LONG)
    doc = cli("search", "needle", tmp_path).json["results"][0]
    assert len(doc["files"]) == 2 and len(doc["snippets"]) == 2
    for snippet in doc["snippets"]:
        word = "alpha" if "alpha" in snippet["text"] else "beta"
        expected = "same.docx" if word == "alpha" else "same .docx"
        assert os.path.basename(doc["files"][snippet["file"]]["path"]) == expected


def test_coverage_lists_only_on_the_first_page(cli, tmp_path):
    for number in range(4):
        hwpx(tmp_path / f"{number}.hwpx", "찾는말 " + LONG)
    hwp(tmp_path / "암호.hwp", "x", encrypted=True)
    first = cli("search", "찾는말", tmp_path, "--limit", "2").json
    second = cli("search", "찾는말", tmp_path, "--limit", "2", "--offset", "2").json
    assert len(first["coverage"]["unreadable"]["items"]) == 1
    assert second["coverage"]["unreadable"] == {"count": 1, "items": [], "more": 1}


def test_max_chars_lets_one_call_return_everything(cli, tmp_path):
    for number in range(30):
        hwpx(tmp_path / f"문서{number:02}.hwpx", ("찾는말 " + "가" * 300 + " ") * 3)
    capped = cli("search", "찾는말", tmp_path, "--limit", "30", "--context", "300", "--max-chars", "3000").json
    assert 0 < capped["summary"]["returned"] < 30
    everything = cli("search", "찾는말", tmp_path, "--limit", "30", "--context", "300", "--max-chars", "1000000").json
    assert everything["summary"]["returned"] == 30 and everything["summary"]["next_offset"] is None


def test_argument_errors_name_the_expected_value(cli, tmp_path):
    zero = cli("search", "말", tmp_path, "--limit", "0")
    assert zero.code == 2 and "must be 1 or more" in zero.err
    word = cli("search", "말", tmp_path, "--limit", "x")
    assert word.code == 2 and "invalid positive integer value" in word.err and "_positive" not in word.err



def test_a_line_break_where_the_source_had_no_space_is_not_an_exact_page(cli, tmp_path, fake_rhwp):
    # The real fixture: '재발방지명령' laid out as '재발\n방지명령' on page 1; the spaced match is on page 2. rhwp keeps a source space before a line break.
    hwpx(tmp_path / "a.hwpx", "재발방지명령과 재발 방지 " + LONG)
    pages = json.dumps(["명령(재발\n방지명령", "도록 재발 방지를", "향후 재발방지를"])
    entry = cli("search", "재발 방지", tmp_path, path_prefix=fake_rhwp, env={"FAKE_RHWP_PAGES": pages}).json["results"][0]["files"][0]
    assert entry["exact"] == 1 and entry["pages"] == [2]
    wrapped = json.dumps(["표지", "도록 재발 \n방지를"])
    entry = cli("search", "재발 방지", tmp_path, path_prefix=fake_rhwp, env={"FAKE_RHWP_PAGES": wrapped}).json["results"][0]["files"][0]
    assert entry["pages"] == [2]
# ---------- lighter output and case ----------
def three_files(tmp_path):
    hwpx(tmp_path / "a.hwpx", "찾는말 찾는말 " + LONG)
    hwpx(tmp_path / "b.hwpx", "찾는 말 " + LONG)
    hwpx(tmp_path / "c.hwpx", "찾는말 " + LONG)
    hwpx(tmp_path / "찾는말 제목.hwpx", "다른 글 " + LONG)


SAME_IN_EVERY_MODE = ("files_scanned", "documents_hit", "exact_documents", "spacing_only_documents", "filename_only_documents", "by_folder", "globs")


def test_output_modes_agree_on_the_summary_and_coverage(cli, tmp_path, fake_rhwp):
    three_files(tmp_path)
    (tmp_path / "x.zip").write_bytes(b"PK")
    calls = {mode: cli("search", "찾는말", tmp_path, "--output", mode, path_prefix=fake_rhwp, env={"FAKE_RHWP_PAGES": "[]"}).json for mode in ("documents", "files", "count")}
    for mode, data in calls.items():
        assert {key: data["summary"][key] for key in SAME_IN_EVERY_MODE} == {key: calls["documents"]["summary"][key] for key in SAME_IN_EVERY_MODE}, mode
        assert data["coverage"] == calls["documents"]["coverage"], mode
    assert set(calls["files"]) == {"summary", "files", "coverage"} and set(calls["count"]) == {"summary", "coverage"}
    assert calls["count"]["summary"]["returned"] == 0 and calls["count"]["summary"]["next_offset"] is None


def test_files_output_lists_body_hits_by_count_without_snippets_or_pages(cli, tmp_path, fake_rhwp):
    three_files(tmp_path)
    log = tmp_path / "rhwp-called"
    data = cli("search", "찾는말", tmp_path, "--output", "files", path_prefix=fake_rhwp, env={"FAKE_RHWP_PAGES": "[]", "FAKE_RHWP_LOG": str(log)}).json
    assert [(os.path.basename(f["path"]), f["exact"], f["spacing_variants"]) for f in data["files"]] == [("a.hwpx", 2, 0), ("c.hwpx", 1, 0), ("b.hwpx", 0, 1)]
    assert all(set(f) == {"path", "kind", "exact", "spacing_variants"} for f in data["files"])
    assert data["summary"]["filename_only_documents"] == 1 and data["summary"]["returned"] == 3
    assert not log.exists()
    cli("search", "찾는말", tmp_path, path_prefix=fake_rhwp, env={"FAKE_RHWP_PAGES": "[]", "FAKE_RHWP_LOG": str(log)})
    assert log.exists()  # the documents mode does call rhwp, so the check above can fail


def test_files_output_pages_through_the_list(cli, tmp_path):
    for n in range(5):
        hwpx(tmp_path / f"{n}.hwpx", "찾는말 " * (5 - n) + LONG)
    first = cli("search", "찾는말", tmp_path, "--output", "files", "--limit", "2").json
    assert [os.path.basename(f["path"]) for f in first["files"]] == ["0.hwpx", "1.hwpx"] and first["summary"]["next_offset"] == 2
    rest = cli("search", "찾는말", tmp_path, "--output", "files", "--offset", "2").json
    assert [os.path.basename(f["path"]) for f in rest["files"]] == ["2.hwpx", "3.hwpx", "4.hwpx"] and rest["summary"]["next_offset"] is None
    tiny = cli("search", "찾는말", tmp_path, "--output", "files", "--max-chars", "1").json
    assert len(tiny["files"]) == 1 and tiny["summary"]["next_offset"] == 1


def test_files_output_default_limit_is_500(cli, tmp_path):
    for n in range(25):
        hwpx(tmp_path / f"{n:02}.hwpx", "찾는말 " + LONG)
    assert len(cli("search", "찾는말", tmp_path, "--output", "files").json["files"]) == 25
    assert cli("search", "찾는말", tmp_path).json["summary"]["returned"] == 20


def test_coverage_only_with_another_output_is_exit_2(cli, tmp_path):
    assert cli("search", "말", tmp_path, "--coverage-only", "--output", "count").code == 2


def test_ignore_case_applies_to_text_names_and_and_words(cli, tmp_path):
    hwpx(tmp_path / "Report.hwpx", "The STABLECOIN rules and Basel " + LONG)
    assert cli("search", "stablecoin", tmp_path).json["summary"]["documents_hit"] == 0
    data = cli("search", "stablecoin", tmp_path, "-i", "--and", "basel").json
    assert data["results"][0]["files"][0]["exact"] == 1 and "STABLECOIN" in data["results"][0]["snippets"][0]["text"]
    assert cli("search", "report", tmp_path, "--ignore-case").json["results"][0]["filename_match"] is True


def test_ignore_case_keeps_a_regex_as_written(cli, tmp_path):
    # Folding the pattern's case would turn `\D` into `\d`.
    hwpx(tmp_path / "a.hwpx", "Code AB12 " + LONG)
    assert cli("search", r"ab\D", tmp_path, "--regex", "-i").json["summary"]["documents_hit"] == 0
    assert cli("search", r"ab\d\d", tmp_path, "--regex", "-i").json["summary"]["documents_hit"] == 1


def test_ignore_case_marks_hwp_pages_with_the_same_rule(cli, tmp_path, fake_rhwp):
    hwpx(tmp_path / "a.hwpx", "Basel III rules and basel iii " + LONG)
    pages = json.dumps(["표지", "BASEL\nIII", "baseliii"])
    entry = cli("search", "basel iii", tmp_path, "-i", path_prefix=fake_rhwp, env={"FAKE_RHWP_PAGES": pages}).json["results"][0]["files"][0]
    assert entry["exact"] == 2 and entry["pages"] == [2]



def test_files_output_counts_separators_against_max_chars(cli, tmp_path):
    hwpx(tmp_path / "a.hwpx", "찾는말 " + LONG)
    hwpx(tmp_path / "b.hwpx", "찾는말 " + LONG)
    whole = cli("search", "찾는말", tmp_path, "--output", "files").json["files"]
    budget = sum(len(json.dumps(entry, ensure_ascii=False)) for entry in whole)
    capped = cli("search", "찾는말", tmp_path, "--output", "files", "--max-chars", str(budget)).json
    assert len(json.dumps(capped["files"], ensure_ascii=False)) <= budget or len(capped["files"]) == 1
    assert capped["summary"]["next_offset"] == 1


# ---------- results that would be misread ----------
@pytest.mark.parametrize("output", ["documents", "files", "count"])
def test_no_file_in_scope_says_so(cli, tmp_path, output):
    # The only document sits in a hidden folder: 0 hits, an empty coverage and nothing else to show that nothing was opened.
    hwpx(tmp_path / "자료/.보관/a.hwpx", "찾는말 " + LONG)
    (tmp_path / "자료/memo.txt").write_text("찾는말")
    data = cli("search", "찾는말", tmp_path / "자료", "--output", output).json
    assert data["summary"]["files_scanned"] == 0
    assert any("0 hits says nothing" in note and "Hidden" in note for note in data["summary"]["notes"])
    direct = cli("search", "찾는말", tmp_path / "자료/.보관", "--output", output).json
    assert direct["summary"]["documents_hit"] == 1 and not any("0 hits" in note for note in direct["summary"]["notes"])


def test_zero_hits_in_files_that_were_opened_carry_no_such_note(cli, tmp_path):
    hwpx(tmp_path / "a.hwpx", "다른 글 " + LONG)
    assert cli("search", "찾는말", tmp_path).json["summary"]["notes"] == []


@pytest.mark.parametrize("extra", [[], ["--coverage-only"], ["--output", "count"]])
def test_words_given_after_the_path_are_told_the_order(cli, tmp_path, extra):
    hwpx(tmp_path / "a.hwpx", "하나 " + LONG)
    result = cli("search", tmp_path, "하나", "둘", *extra)
    assert result.code == 2 and "no such path: 하나" in result.err
    assert "QUERY first" in result.err and "--and" in result.err and "--regex 'a|b'" in result.err


def test_text_has_no_query_to_be_told_about(cli, tmp_path):
    result = cli("text", tmp_path / "없음")
    assert result.code == 2 and "no such path" in result.err and "QUERY" not in result.err
