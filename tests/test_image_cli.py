"""image's contract. The PNGs made are opened again with Pillow."""
import json
import os
import stat
import struct
import time
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from tests import builders as b
from tests.test_extract import make_pptx
from tests.test_search_cli import LONG, docx, hwp, hwpx, pdf


def png_bytes(size=(10, 10), kind="PNG"):
    import io

    buffer = io.BytesIO()
    Image.new("RGB", size).save(buffer, kind)
    return buffer.getvalue()


def test_pdf_page_is_rendered_with_long_side_1568(cli, tmp_path):
    path = pdf(tmp_path / "a.pdf", "one " + LONG, "two " + LONG)
    work = tmp_path / "작업"
    work.mkdir()
    result = cli("image", path, "--pages", "2", cwd=work)
    assert result.code == 0, result.err
    data = result.json
    assert data["kind"] == "pdf" and data["source"] == "render" and data["page_basis"] == "physical"
    entry = data["images"][0]
    assert entry["page"] == 2 and os.path.isabs(entry["path"]) and __import__("re").search(r"_p0002_[0-9a-f]{6}\.png$", entry["path"])
    with Image.open(entry["path"]) as image:
        assert max(image.size) == 1568 and image.size == (entry["width"], entry["height"])
    assert Path(entry["path"]).parent == (work / ".ultra-read/pages").resolve()
    assert (work / ".ultra-read/.gitignore").read_text().strip() == "*"


def test_pdf_requires_pages(cli, tmp_path):
    assert cli("image", pdf(tmp_path / "a.pdf", "one " + LONG)).code == 2


def test_out_of_range_says_the_count(cli, tmp_path):
    result = cli("image", pdf(tmp_path / "a.pdf", "one " + LONG), "--pages", "5")
    assert result.code == 2 and "page count is 1" in result.err


def test_several_pages_get_unique_paths(cli, tmp_path):
    path = pdf(tmp_path / "a.pdf", "one " + LONG, "two " + LONG, "three " + LONG)
    images = cli("image", path, "--pages", "1,3", cwd=tmp_path).json["images"]
    assert [i["page"] for i in images] == [1, 3] and len({i["path"] for i in images}) == 2


def test_hwp_page_goes_through_rhwp(cli, tmp_path, fake_rhwp):
    path = hwp(tmp_path / "a.hwp", "x " + LONG)
    env = {"FAKE_RHWP_PAGES": json.dumps(["1", "2", "3"])}
    data = cli("image", path, "--pages", "2", cwd=tmp_path, path_prefix=fake_rhwp, env=env).json
    assert data["kind"] == "hwp" and data["source"] == "render" and data["page_basis"] == "estimated"
    # Drawn at 2x to see the page at the same resolution as pdf (at the default 794px charts are unreadable and scripts get rewritten).
    with Image.open(data["images"][0]["path"]) as image:
        assert image.size == (242, 160)


def test_hwp_without_rhwp_is_exit_4(cli, tmp_path):
    result = cli("image", hwp(tmp_path / "a.hwp", "x " + LONG), "--pages", "1", cwd=tmp_path)
    assert result.code == 4 and "doctor --fix" in result.err


def test_long_file_name_goes_through_a_short_link(cli, tmp_path, fake_rhwp):
    path = hwpx(tmp_path / ("가" * 78 + ".hwpx"), "x " + LONG)
    env = {"FAKE_RHWP_PAGES": json.dumps(["1"]), "FAKE_RHWP_MAX_NAME": "32"}
    result = cli("image", path, "--pages", "1", cwd=tmp_path, path_prefix=fake_rhwp, env=env)
    assert result.code == 0, result.err
    assert os.path.exists(result.json["images"][0]["path"])


# The shape of a real EMF header. Pillow recognises the format but cannot draw it outside Windows.
EMF_HEADER = bytes.fromhex("01000000") + b"\x6c\0\0\0" + struct.pack("<4i", 0, 0, 100, 100) + struct.pack("<4i", 0, 0, 2000, 2000) + b" EMF" + b"\0" * 64


def make_docx_with_media(path, **media):
    members = b.docx_members("<w:p><w:r><w:t>글</w:t></w:r></w:p>")
    members.update({f"word/media/{name.replace('__', '.')}": data for name, data in media.items()})
    return b.write_zip(path, members)


def test_docx_media_are_extracted_with_unique_paths_and_bmp_becomes_png(cli, tmp_path):
    path = make_docx_with_media(tmp_path / "a.docx", image1__png=png_bytes(), image2__jpeg=png_bytes(kind="JPEG"), image3__bmp=png_bytes(kind="BMP"), image4__emf=EMF_HEADER, image5__png=b"broken")
    data = cli("image", path, cwd=tmp_path).json
    assert data["kind"] == "docx" and data["source"] == "embedded" and data["page_basis"] == "none"
    names = {entry["source_name"]: entry for entry in data["images"]}
    assert set(names) == {"image1.png", "image2.jpeg", "image3.bmp"}
    assert all(entry["page"] is None for entry in names.values())
    assert names["image3.bmp"]["path"].endswith(".png")
    with Image.open(names["image3.bmp"]["path"]) as image:
        assert image.format == "PNG" and image.size == (10, 10) == (names["image3.bmp"]["width"], names["image3.bmp"]["height"])
    assert len({entry["path"] for entry in data["images"]}) == 3
    skipped = {entry["source_name"] for entry in data["skipped"]}
    assert skipped == {"image4.emf", "image5.png"}


def test_docx_refuses_pages(cli, tmp_path):
    assert cli("image", make_docx_with_media(tmp_path / "a.docx", image1__png=png_bytes()), "--pages", "1").code == 2


def test_xlsx_media(cli, tmp_path):
    path = b.write_zip(tmp_path / "a.xlsx", {"xl/workbook.xml": "<workbook/>", "xl/media/image1.png": png_bytes()})
    data = cli("image", path, cwd=tmp_path).json
    assert data["kind"] == "xlsx" and data["page_basis"] == "none" and data["images"][0]["source_name"] == "image1.png"


def make_pptx_with_pictures(path):
    import io

    import pptx
    from pptx.util import Inches

    presentation = pptx.Presentation()
    for colour_size in [(11, 11), (22, 22), (33, 33)]:
        slide = presentation.slides.add_slide(presentation.slide_layouts[5])
        slide.shapes.add_picture(io.BytesIO(png_bytes(colour_size)), Inches(1), Inches(1))
    ids = presentation.slides._sldIdLst
    items = list(ids)
    for element in items:
        ids.remove(element)
    for position in [2, 0, 1]:
        ids.append(items[position])
    presentation.save(path)
    return path


def test_pptx_images_follow_display_order_and_pages_select(cli, tmp_path):
    path = make_pptx_with_pictures(tmp_path / "a.pptx")
    data = cli("image", path, cwd=tmp_path).json
    assert data["kind"] == "pptx" and data["source"] == "embedded" and data["page_basis"] == "slide"
    assert [(entry["page"], entry["width"]) for entry in data["images"]] == [(1, 33), (2, 11), (3, 22)]
    second = cli("image", path, "--pages", "2", cwd=tmp_path).json["images"]
    assert [(entry["page"], entry["width"]) for entry in second] == [(2, 11)]
    assert cli("image", path, "--pages", "9", cwd=tmp_path).code == 2


def test_media_name_cannot_escape_the_folder(cli, tmp_path):
    work = tmp_path / "작업"
    work.mkdir()
    members = b.docx_members("<w:p/>")
    members["word/media/../../../탈출.png"] = png_bytes()
    path = b.write_zip(tmp_path / "a.docx", members)
    data = cli("image", path, cwd=work).json
    assert [entry["source_name"] for entry in data["images"]] == ["탈출.png"]
    for entry in data["images"]:
        assert Path(entry["path"]).resolve().is_relative_to((work / ".ultra-read").resolve())
    assert not (tmp_path / "탈출.png").exists()


def test_out_dir_is_used_and_old_files_are_kept(cli, tmp_path):
    out = tmp_path / "그림"
    out.mkdir()
    mine = out / "사용자의 옛 파일.png"
    mine.write_bytes(b"x")
    old = time.time() - 3 * 86400
    os.utime(mine, (old, old))
    path = pdf(tmp_path / "a.pdf", "one " + LONG)
    work = tmp_path / "작업"
    work.mkdir()
    data = cli("image", path, "--pages", "1", "--out-dir", out, cwd=work).json
    assert Path(data["images"][0]["path"]).parent == out.resolve()
    assert mine.exists()
    assert not (work / ".ultra-read").exists() and not (out / ".gitignore").exists()


def test_default_folder_drops_only_its_own_day_old_pictures(cli, tmp_path):
    folder = tmp_path / ".ultra-read/pages"
    folder.mkdir(parents=True)
    old = time.time() - 2 * 86400
    (old_picture := folder / "0123456789ab_p0001.png").write_bytes(b"x")
    (recent := folder / "0123456789ac_p0001.png").write_bytes(b"x")
    (note := folder / "메모.txt").write_bytes(b"x")
    (other := folder / "내그림.png").write_bytes(b"x")
    for path in (old_picture, note, other):
        os.utime(path, (old, old))
    assert cli("image", pdf(tmp_path / "a.pdf", "one " + LONG), "--pages", "1", cwd=tmp_path).code == 0
    assert not old_picture.exists()
    assert recent.exists() and note.exists() and other.exists()


@pytest.mark.parametrize("linked", [".ultra-read", ".ultra-read/pages"])
def test_symlinked_default_folder_is_refused_and_nothing_is_deleted(cli, tmp_path, linked):
    # Files outside the working folder must not be deleted or written (reproduced in independent review).
    outside = tmp_path / "바깥"
    (outside / "pages").mkdir(parents=True)
    old = time.time() - 2 * 86400
    valuable = outside / "0123456789ab_p0001.png"
    valuable.write_bytes(b"x")
    os.utime(valuable, (old, old))
    work = tmp_path / "작업"
    (work / ".ultra-read").mkdir(parents=True)
    link = work / linked
    if linked == ".ultra-read":
        (work / ".ultra-read").rmdir()
        target = outside
    else:
        target = outside
    link.symlink_to(target, target_is_directory=True)
    result = cli("image", pdf(tmp_path / "a.pdf", "one " + LONG), "--pages", "1", cwd=work)
    assert result.code == 3 and "--out-dir" in result.json["error"]["message"]
    assert valuable.exists()
    assert [p.name for p in outside.iterdir() if p.is_file()] == [valuable.name]


def test_symlink_in_the_folder_is_not_written_through(cli, tmp_path):
    path = pdf(tmp_path / "a.pdf", "one " + LONG)
    first = cli("image", path, "--pages", "1", cwd=tmp_path).json["images"][0]["path"]
    os.unlink(first)
    victim = tmp_path / "남의파일.txt"
    victim.write_text("지키기")
    os.symlink(victim, first)
    second = cli("image", path, "--pages", "1", cwd=tmp_path)
    assert second.code == 0 and second.json["images"][0]["path"] != first
    assert victim.read_text() == "지키기"


def test_existing_gitignore_is_left_alone(cli, tmp_path):
    (tmp_path / ".ultra-read").mkdir()
    (ignore := tmp_path / ".ultra-read/.gitignore").write_text("내 규칙\n")
    assert cli("image", pdf(tmp_path / "a.pdf", "one " + LONG), "--pages", "1", cwd=tmp_path).code == 0
    assert ignore.read_text() == "내 규칙\n"


def test_nothing_is_created_on_failure(cli, tmp_path):
    cli("image", pdf(tmp_path / "a.pdf", "one " + LONG), "--pages", "9", cwd=tmp_path)
    assert not (tmp_path / ".ultra-read").exists()


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores permissions")
def test_unwritable_work_folder_is_exit_3_and_mentions_out_dir(cli, tmp_path):
    work = tmp_path / "잠김"
    work.mkdir()
    path = pdf(tmp_path / "a.pdf", "one " + LONG)
    work.chmod(stat.S_IRUSR | stat.S_IXUSR)
    try:
        result = cli("image", path, "--pages", "1", cwd=work)
    finally:
        work.chmod(stat.S_IRWXU)
    assert result.code == 3 and "--out-dir" in result.json["error"]["message"]


def test_exit_codes(cli, tmp_path):
    assert cli("image", tmp_path / "없다.pdf", "--pages", "1").code == 2
    (tmp_path / "메모.md").write_text("글")
    assert cli("image", tmp_path / "메모.md").code == 2
    encrypted = Path(__file__).parent / "fixtures/encrypted.pdf"
    result = cli("image", encrypted, "--pages", "1", cwd=tmp_path)
    assert result.code == 3 and result.json["error"]["code"] == "encrypted"


def test_source_is_untouched(cli, tmp_path):
    path = pdf(tmp_path / "a.pdf", "one " + LONG)
    before = (path.stat().st_mtime_ns, path.read_bytes())
    cli("image", path, "--pages", "1", cwd=tmp_path)
    assert (path.stat().st_mtime_ns, path.read_bytes()) == before


def test_image_help_states_the_contract(cli):
    text = cli("image", "--help").out
    for word in ["--out-dir", ".ultra-read/pages", "render", "embedded", "Read", "Exit codes", "permission"]:
        assert word in text, word


def test_docx_with_no_media_is_an_empty_list(cli, tmp_path):
    data = cli("image", docx(tmp_path / "a.docx", "글 " + LONG), cwd=tmp_path).json
    assert data["images"] == [] and data["skipped"] == []


def test_dangling_gitignore_link_is_not_written_through(cli, tmp_path):
    outside = tmp_path / "밖에생길파일"
    (tmp_path / "작업/.ultra-read").mkdir(parents=True)
    (tmp_path / "작업/.ultra-read/.gitignore").symlink_to(outside)
    assert cli("image", pdf(tmp_path / "a.pdf", "one " + LONG), "--pages", "1", cwd=tmp_path / "작업").code == 0
    assert not outside.exists()


def test_hard_link_at_the_output_name_is_not_overwritten(cli, tmp_path):
    path = make_docx_with_media(tmp_path / "a.docx", image1__png=png_bytes())
    work = tmp_path / "작업"
    work.mkdir()
    made = cli("image", path, cwd=work).json["images"][0]["path"]
    os.unlink(made)
    victim = tmp_path / "남의파일.txt"
    victim.write_text("지키기")
    os.link(victim, made)
    again = cli("image", path, cwd=work)
    assert again.code == 0 and again.json["images"][0]["path"] != made
    assert victim.read_text() == "지키기"
    with Image.open(again.json["images"][0]["path"]) as image:
        assert image.format == "PNG"


def test_no_partial_file_is_left_behind(cli, tmp_path):
    path = pdf(tmp_path / "a.pdf", "one " + LONG)
    cli("image", path, "--pages", "1", cwd=tmp_path)
    assert not [name for name in os.listdir(tmp_path / ".ultra-read/pages") if name.endswith(".part")]


def rendered(cli, path, *args, cwd, **options):
    result = cli("image", path, *args, cwd=cwd, **options)
    assert result.code == 0, result.err
    return result.json["images"]


def test_pdf_crop_zooms_a_region_to_the_long_side(cli, tmp_path):
    path = pdf(tmp_path / "a.pdf", "one " + LONG)
    whole = rendered(cli, path, "--pages", "1", cwd=tmp_path)[0]
    half = rendered(cli, path, "--pages", "1", "--crop", "0,0,1,0.5", cwd=tmp_path)[0]
    assert half["path"] != whole["path"]
    # The top half of a 612x792 page is 612x396, so the width becomes the long side.
    assert half["width"] == 1568 and abs(half["height"] - 1568 * 396 / 612) <= 2
    with Image.open(half["path"]) as image:
        assert image.size == (half["width"], half["height"])


def test_crop_keeps_top_left_origin(cli, tmp_path):
    # The synthetic PDF's text is at the top and the bottom is empty. If the origin were flipped the empty part would be cropped.
    path = pdf(tmp_path / "a.pdf", "dark text " * 8)
    top = rendered(cli, path, "--pages", "1", "--crop", "0,0,1,0.2", cwd=tmp_path)[0]
    bottom = rendered(cli, path, "--pages", "1", "--crop", "0,0.8,1,1", cwd=tmp_path)[0]
    with Image.open(top["path"]) as image:
        assert image.convert("L").getextrema()[0] < 128
    with Image.open(bottom["path"]) as image:
        assert image.convert("L").getextrema()[0] > 128


def test_hwp_crop_renders_larger_then_cuts(cli, tmp_path, fake_rhwp):
    path = hwp(tmp_path / "a.hwp", "x " + LONG)
    env = {"FAKE_RHWP_PAGES": json.dumps(["1"])}
    entry = rendered(cli, path, "--pages", "1", "--crop", "0,0,0.5,0.5", cwd=tmp_path, path_prefix=fake_rhwp, env=env)[0]
    # Half the width and height, so the scale doubles (to 4x) and 240x160 is cropped from 480x320 of the 120x80 page.
    assert (entry["width"], entry["height"]) == (240, 160)


@pytest.mark.parametrize("value", ["1,2,3", "a,b,c,d", "0.5,0,0.5,1", "0,0,1,1.5", "-0.1,0,1,1", "0.9,0,0.1,1", "0.5,0.5,0.5000000001,0.5000000001", "0.1,0.1,0.100001,0.5", "nan,0,1,1", "0,0,inf,1"])
def test_bad_crop_is_exit_2(cli, tmp_path, value):
    assert cli("image", pdf(tmp_path / "a.pdf", "one " + LONG), "--pages", "1", f"--crop={value}", cwd=tmp_path).code == 2


def test_smallest_allowed_crop_shows_the_page_content(cli, tmp_path):
    # At an extreme scale the renderer must not produce an empty image (reproduced in independent review). Checked with a PDF whose whole page is red.
    path = b.write_pdf_stream(tmp_path / "빨강.pdf", b"1 0 0 rg 0 0 612 792 re f")
    entry = rendered(cli, path, "--pages", "1", "--crop", "0.5,0.5,0.51,0.51", cwd=tmp_path)[0]
    with Image.open(entry["path"]) as image:
        assert image.convert("RGB").getpixel((image.width // 2, image.height // 2)) == (255, 0, 0)


def test_image_help_states_the_zoom_limit(cli):
    assert "8 times" in cli("image", "--help").out


def test_crop_on_embedded_formats_is_exit_2(cli, tmp_path):
    result = cli("image", make_docx_with_media(tmp_path / "a.docx", image1__png=png_bytes()), "--crop", "0,0,1,1", cwd=tmp_path)
    assert result.code == 2 and "pdf" in result.err


def test_two_calls_at_once_for_the_same_page_get_their_own_files(cli, tmp_path):
    # Two sessions drawing the same page at the same moment used to share one name and one `.part` file.
    import re
    from concurrent.futures import ThreadPoolExecutor

    path = pdf(tmp_path / "a.pdf", "one " + LONG)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: cli("image", path, "--pages", "1", cwd=tmp_path), range(2)))
    paths = [result.json["images"][0]["path"] for result in results]
    assert all(result.code == 0 for result in results) and paths[0] != paths[1]
    for made in paths:
        assert re.fullmatch(r"[0-9a-f]{12}_p0001_[0-9a-f]{6}\.png", os.path.basename(made))
        with Image.open(made) as image:
            image.load()
    assert sorted(os.listdir(tmp_path / ".ultra-read/pages")) == sorted(os.path.basename(made) for made in paths)


def test_a_page_is_drawn_again_rather_than_reused(cli, tmp_path):
    path = pdf(tmp_path / "a.pdf", "one " + LONG)
    first = cli("image", path, "--pages", "1", cwd=tmp_path).json["images"][0]["path"]
    second = cli("image", path, "--pages", "1", cwd=tmp_path).json["images"][0]["path"]
    assert first != second and os.path.exists(first) and os.path.exists(second)


def test_embedded_pictures_get_unique_names_too(cli, tmp_path):
    path = make_docx_with_media(tmp_path / "a.docx", image1__png=png_bytes())
    first = cli("image", path, cwd=tmp_path).json["images"][0]["path"]
    second = cli("image", path, cwd=tmp_path).json["images"][0]["path"]
    assert first != second and os.path.exists(first) and os.path.exists(second)


def test_pictures_get_the_usual_file_mode(cli, tmp_path):
    made = cli("image", pdf(tmp_path / "a.pdf", "one " + LONG), "--pages", "1", cwd=tmp_path).json["images"][0]["path"]
    mask = os.umask(0)
    os.umask(mask)
    assert stat.S_IMODE(os.stat(made).st_mode) == 0o666 & ~mask


def test_a_name_already_taken_is_never_overwritten(tmp_path, monkeypatch):
    # Randomness is the boundary doubled here: a repeated suffix forces the collision a real run meets once in millions.
    import secrets

    from ultra_read import images

    path = make_docx_with_media(tmp_path / "a.docx", image1__png=png_bytes((10, 10)), image1__PNG=png_bytes((20, 20)))
    suffixes = iter(["aaaaaa", "aaaaaa", "bbbbbb"])
    monkeypatch.setattr(secrets, "token_hex", lambda _n: next(suffixes))
    made = images.make_images(str(path), out_dir=str(tmp_path / "out"))["images"]
    assert len({entry["path"] for entry in made}) == 2
    assert sorted(Image.open(entry["path"]).size[0] for entry in made) == [10, 20]


def test_old_temporary_files_of_killed_calls_are_cleaned(cli, tmp_path):
    folder = tmp_path / ".ultra-read/pages"
    folder.mkdir(parents=True)
    old = time.time() - 2 * 86400
    (left := folder / ".0123456789ab_p0001_aaaaaa.x1y2z3.part").write_bytes(b"x")
    (fresh := folder / ".0123456789ab_p0002_bbbbbb.x1y2z3.part").write_bytes(b"x")
    os.utime(left, (old, old))
    assert cli("image", pdf(tmp_path / "a.pdf", "one " + LONG), "--pages", "1", cwd=tmp_path).code == 0
    assert not left.exists() and fresh.exists()
