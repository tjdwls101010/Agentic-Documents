"""Read PDF with pypdfium2. pdfium is opened only inside the process (the premise of worker isolation)."""
from typing import NamedTuple

# A page with fewer non-space characters than this is in effect an image (fragments such as page numbers do not count as text).
IMAGE_ONLY_BELOW = 20
# Columns: ignoring the top and bottom 10% (header, footer), are the text positions split left and right by one empty vertical gap inside the middle band?
_LAYOUT_MARGIN = 0.1
_GUTTER_MIN = 0.012
_GUTTER_BAND = (0.3, 0.75)
_EDGE_BAND = (0.15, 0.85)
_SIDE_SEGMENTS_MIN = 6
_SEGMENTS_MIN = 8


class DocumentError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class Pages(NamedTuple):
    texts: list
    image_only: list


class PageLayout(NamedTuple):
    images: int
    image_area: float  # image area as a fraction of the page area
    multi_column: bool


def _open(path):
    import pypdfium2

    try:
        return pypdfium2.PdfDocument(str(path))
    except pypdfium2.PdfiumError as error:
        raise DocumentError("encrypted" if "password" in str(error).lower() else "corrupt") from error


def _page_text(document, index: int) -> str:
    import pypdfium2

    try:
        page = document[index]
    except pypdfium2.PdfiumError:
        return ""
    try:
        textpage = page.get_textpage()
        try:
            return textpage.get_text_bounded().replace("\r\n", "\n").replace("\r", "\n")
        finally:
            textpage.close()
    except pypdfium2.PdfiumError:
        return ""
    finally:
        page.close()


def read_pages(path) -> Pages:
    document = _open(path)
    try:
        texts = [_page_text(document, index) for index in range(len(document))]
    finally:
        document.close()
    image_only = [number for number, text in enumerate(texts, 1) if sum(not c.isspace() for c in text) < IMAGE_ONLY_BELOW]
    return Pages(texts, image_only)


def page_count(path) -> int:
    document = _open(path)
    try:
        return len(document)
    finally:
        document.close()


def _gutters(segments, width: float) -> list:
    occupied = bytearray(int(width) + 2)
    for left, _, right, _ in segments:
        occupied[max(0, int(left)) : min(int(width) + 1, int(right) + 1)] = b"\x01" * (min(int(width) + 1, int(right) + 1) - max(0, int(left)))
    columns = [index for index, value in enumerate(occupied) if value]
    if not columns:
        return []
    gaps = []
    start = None
    for index in range(columns[0], columns[-1] + 1):
        if not occupied[index]:
            start = index if start is None else start
        elif start is not None:
            if index - start >= width * _GUTTER_MIN:
                gaps.append((start, index))
            start = None
    return gaps


def _is_multi_column(segments, width: float, height: float) -> bool:
    # Seongjin: a heuristic on text positions only. It misses pages with a title across both columns and false-alarms on two-column tables with wide cells (about 1.5% of 2,032 pages in 400 PDFs). Re-measure the thresholds as real cases build up.
    body = [s for s in segments if s[2] > s[0] and height * _LAYOUT_MARGIN < (s[1] + s[3]) / 2 < height * (1 - _LAYOUT_MARGIN)]
    if len(body) < _SEGMENTS_MIN:
        return False
    # Gaps at the page edge, such as bookmark tabs, are not counted.
    gaps = [(a, b) for a, b in _gutters(body, width) if b > width * _EDGE_BAND[0] and a < width * _EDGE_BAND[1]]
    if len(gaps) != 1:
        return False
    start, end = gaps[0]
    if start < width * _GUTTER_BAND[0] or end > width * _GUTTER_BAND[1]:
        return False
    left = sum(1 for s in body if s[2] <= end)
    right = sum(1 for s in body if s[0] >= start)
    return left >= _SIDE_SEGMENTS_MIN and right >= _SIDE_SEGMENTS_MIN


def _layout_of(page) -> PageLayout:
    from pypdfium2 import raw

    width, height = page.get_size()
    objects = list(page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE], max_depth=5))
    area = 0.0
    for item in objects:
        try:
            left, bottom, right, top = item.get_bounds()
        except Exception:  # objects without a box are left out of the area
            continue
        area += max(0.0, min(right, width) - max(left, 0.0)) * max(0.0, min(top, height) - max(bottom, 0.0))
    textpage = page.get_textpage()
    try:
        segments = [textpage.get_rect(index) for index in range(textpage.count_rects())]
    finally:
        textpage.close()
    return PageLayout(len(objects), round(min(1.0, area / (width * height)), 2) if width and height else 0.0, _is_multi_column(segments, width, height))


def page_layouts(path, pages) -> dict:
    """For each page number (from 1), give the image count, area fraction and whether it has columns. kordoc's image marks gather at the end of the page and cannot be used."""
    import pypdfium2

    document = _open(path)
    try:
        layouts = {}
        for number in pages:
            try:
                page = document[number - 1]
            except pypdfium2.PdfiumError:
                continue
            try:
                layouts[number] = _layout_of(page)
            finally:
                page.close()
        return layouts
    finally:
        document.close()


def render_page(path, number: int, target, long_side: int = 1568, crop=None) -> tuple:
    """Draw the page, write it as PNG and give (width, height). With crop (left, top, right, bottom as fractions of the page), enlarge that region to long_side."""
    import pypdfium2

    left, top, right, bottom = crop or (0.0, 0.0, 1.0, 1.0)
    document = _open(path)
    try:
        try:
            page = document[number - 1]
        except pypdfium2.PdfiumError as error:
            raise DocumentError("corrupt") from error
        try:
            width, height = page.get_size()
            scale = long_side / max(width * (right - left), height * (bottom - top))
            cut = (left * width, (1 - bottom) * height, (1 - right) * width, top * height)
            image = page.render(scale=scale, crop=cut).to_pil()
        finally:
            page.close()
    finally:
        document.close()
    if max(image.size) != long_side:  # correct rounding error
        ratio = long_side / max(image.size)
        image = image.resize((max(1, round(image.width * ratio)), max(1, round(image.height * ratio))))
    image.save(target, "PNG")
    return image.size
