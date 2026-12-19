"""Read the six formats for real with the real rhwp and kordoc. `uv run --group test pytest -q -m slow`."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

from tests import builders as b
from tests.conftest import CLI
from tests.test_extract import make_pptx, make_xlsx

pytestmark = pytest.mark.slow
FIXTURES = Path(__file__).parent / "fixtures"
ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"


def real(*args, cwd=None, env=None, timeout=300):
    completed = subprocess.run([sys.executable, str(CLI), *map(str, args)], capture_output=True, text=True, cwd=cwd, env={**os.environ, **(env or {})}, timeout=timeout)
    return completed


def split(completed):
    assert completed.returncode == 0, completed.stderr
    head, _, body = completed.stdout.partition("\n")
    return json.loads(head), body


def test_doctor_fix_makes_everything_ok_here():
    # A new clone or worktree starts without the tools.
    fixed = real("doctor", "--fix", timeout=900)
    assert fixed.returncode == 0, fixed.stderr
    data = json.loads(fixed.stdout)
    assert data["rhwp"]["ok"] and data["kordoc"]["ok"] and data["node"]["ok"]


def test_real_hwp_whole_and_pages():
    head, body = split(real("read", FIXTURES / "equation_real.hwp"))
    assert head["kind"] == "hwp" and head["page_basis"] == "estimated" and head["page_count"] == 6
    assert "유강종합건설" in body and "![" not in body and "**" not in body
    head, body = split(real("read", FIXTURES / "equation_real.hwp", "--pages", "2"))
    assert body.startswith("[p.2]\n") and head["pages_returned"] == [2]


def test_real_hwpx():
    # A synthetic HWPX is not the full format rhwp and kordoc accept, so a real file is used.
    real_files = sorted(DOCS.glob("공정거래위원회/250722_유강*/*.hwpx"))
    if not real_files:
        pytest.skip("docs is missing")
    head, body = split(real("read", real_files[0], "--pages", "1"))
    assert head["kind"] == "hwpx" and body.startswith("[p.1]\n") and "유강종합건설" in body
    head, body = split(real("read", real_files[0]))
    assert head["page_count"] and "유강종합건설" in body and "[p." not in body


def test_real_pdf_pages_and_no_tables():
    head, body = split(real("read", FIXTURES / "two_pages_real.pdf"))
    assert head["page_count"] == 2 and "[p.1]\n" in body and "[p.2]\n" in body
    head, body = split(real("read", FIXTURES / "two_pages_real.pdf", "--pages", "2", "--no-tables"))
    assert body.startswith("[p.2]\n") and "실질적인 기업지원 혜택" in " ".join(body.split())


def test_real_docx_math_with_python_docx(tmp_path):
    import docx
    from docx.oxml import parse_xml

    document = docx.Document()
    document.add_paragraph("워드 본문 글")
    math = parse_xml(f'<w:p xmlns:w="{b.W}" xmlns:m="{b.M}"><m:oMath><m:r><m:t>수식안말</m:t></m:r></m:oMath></w:p>')
    document.element.body.insert(0, math)
    path = tmp_path / "수식.docx"
    document.save(path)
    head, body = split(real("read", path))
    assert head["kind"] == "docx" and "워드 본문 글" in body and "수식안말" in body
    found = json.loads(real("search", "수식안말", path).stdout)
    assert found["results"][0]["files"][0]["exact"] == 1


def test_real_pptx_reordered_read_and_search_agree(tmp_path):
    path = make_pptx(tmp_path / "발표.pptx", ["첫 파일 슬라이드", "둘째 파일 슬라이드", "셋째 파일 슬라이드"], order=[2, 0, 1])
    head, body = split(real("read", path, "--pages", "1"))
    assert head["page_basis"] == "slide" and "셋째 파일" in body
    assert json.loads(real("search", "셋째 파일", path).stdout)["results"][0]["files"][0]["pages"] == [1]


def test_real_xlsx(tmp_path):
    head, body = split(real("read", make_xlsx(tmp_path / "표.xlsx")))
    assert head["kind"] == "xlsx" and "쿠팡 변동" in body


def test_real_image_of_hwp_page(tmp_path):
    data = json.loads(real("image", FIXTURES / "equation_real.hwp", "--pages", "1", cwd=tmp_path).stdout)
    entry = data["images"][0]
    assert entry["page"] == 1 and data["source"] == "render" and data["page_basis"] == "estimated"
    with Image.open(entry["path"]) as image:
        assert image.size == (entry["width"], entry["height"]) and max(image.size) == 1568


def test_real_long_name_image(tmp_path):
    # 83 characters are 249 bytes. rhwp's output name (`…_001.md`) exceeds the 255-byte file name limit.
    long_name = tmp_path / ("가" * 83 + ".hwp")
    shutil.copy(FIXTURES / "equation_real.hwp", long_name)
    data = json.loads(real("image", long_name, "--pages", "1", cwd=tmp_path).stdout)
    assert os.path.exists(data["images"][0]["path"])
    head, _ = split(real("read", long_name, "--pages", "1"))
    assert head["path"] == str(long_name)


def test_real_timeout_is_not_hit_by_ordinary_read():
    assert real("read", FIXTURES / "two_pages_real.pdf", "--pages", "1", timeout=60).returncode == 0


def test_real_image_only_pdf_warning_can_be_followed(tmp_path):
    path = tmp_path / "그림뿐.pdf"
    Image.new("RGB", (400, 400), "white").save(path, "PDF")
    head, _ = split(real("read", path))
    warning = next(w for w in head["warnings"] if w["code"] == "NEEDS_OCR")
    assert warning["pages"] == [1] and "--ocr --pages" in warning["message"] and "image" in warning["message"]


def test_real_kordoc_read_of_encrypted_is_exit_3():
    completed = real("read", FIXTURES / "encrypted.pdf")
    assert completed.returncode == 3 and json.loads(completed.stdout)["error"]["code"] == "encrypted"


@pytest.mark.skipif(shutil.which("npm") is None, reason="npm is not installed")
def test_fix_recovers_an_empty_environment(tmp_path):
    data_dir = tmp_path / "빈환경"
    env = {"ULTRA_READ_DATA_DIR": str(data_dir)}
    fixed = real("doctor", "--fix", env=env, timeout=900)
    assert fixed.returncode == 0, fixed.stderr
    data = json.loads(fixed.stdout)
    assert "kordoc" in data["fixed"] and data["kordoc"]["ok"] and data["rhwp"]["ok"]
    assert str(data_dir) in data["kordoc"]["path"]
    # If the rhwp on PATH is already the right version nothing is downloaded. PATH is emptied to check the download path too.
    shutil.rmtree(data_dir / "bin", ignore_errors=True)
    env_no_rhwp = {**env, "PATH": ":".join(p for p in os.environ["PATH"].split(":") if not os.path.exists(os.path.join(p, "rhwp")))}
    fixed = real("doctor", "--fix", env=env_no_rhwp, timeout=300)
    assert fixed.returncode == 0, fixed.stderr
    data = json.loads(fixed.stdout)
    assert data["fixed"] == ["rhwp"] and data["rhwp"]["path"] == str(data_dir / "bin/rhwp")
    assert data["data_dir"] == str(data_dir)
    assert data["rhwp"]["ok"]
    head, body = split(real("read", FIXTURES / "equation_real.hwp", "--pages", "1", env=env_no_rhwp))
    assert body.startswith("[p.1]\n")


@pytest.mark.skipif(shutil.which("npm") is None, reason="npm is not installed")
def test_first_reads_install_for_real_and_a_lost_part_is_repaired(tmp_path):
    data_dir = tmp_path / "data"
    env = {"ULTRA_READ_DATA_DIR": str(data_dir), "PATH": ":".join(p for p in os.environ["PATH"].split(":") if not os.path.exists(os.path.join(p, "rhwp")))}
    head, body = split(real("read", FIXTURES / "two_pages_real.pdf", env=env))
    assert head["page_count"] == 2 and "소비자" in body
    for command in ("read", "image"):
        shutil.rmtree(data_dir / "bin", ignore_errors=True)
        drawn = real(command, FIXTURES / "equation_real.hwp", "--pages", "1", env=env, cwd=tmp_path)
        assert drawn.returncode == 0 and "installing rhwp" in drawn.stderr, drawn.stderr
    # Without pdfjs-dist the worker still starts and says it is ready; only a PDF shows the loss.
    shutil.rmtree(data_dir / "kordoc/node_modules/pdfjs-dist")
    assert json.loads(real("doctor", env=env).stdout)["kordoc"]["ok"] is False
    repaired = real("read", FIXTURES / "two_pages_real.pdf", env=env)
    assert repaired.returncode == 0 and "installing kordoc" in repaired.stderr
    assert sorted(os.listdir(data_dir)) == [".lock", "bin", "kordoc"]


def test_ocr_models_are_kept_with_the_tools(tmp_path):
    installed = json.loads(real("doctor").stdout)
    assert installed["kordoc"]["ok"]
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "kordoc").symlink_to(Path(installed["data_dir"]) / "kordoc")
    completed = real("read", FIXTURES / "two_pages_real.pdf", "--pages", "1", "--ocr", env={"ULTRA_READ_DATA_DIR": str(data_dir), "HOME": str(tmp_path)})
    assert completed.returncode == 0, completed.stderr
    assert any(path.is_file() for path in (data_dir / "ocr-models").rglob("*")) and not (tmp_path / ".cache/kordoc").exists()


def test_real_hwp_page_of_a_spaced_phrase_skips_a_page_where_it_is_one_word():
    # rhwp lays out '재발방지명령' as '재발\n방지명령' on page 1; the spaced '재발 방지' is on page 2 (reproduced in independent review).
    data = json.loads(real("search", "재발 방지", FIXTURES / "equation_real.hwp").stdout)
    entry = data["results"][0]["files"][0]
    assert entry["exact"] == 1 and entry["pages"] == [2]
