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
    image_area: float  # image area as a fraction of the page area, rounded for display
    multi_column: bool
    image_cover: float = 0.0  # the same fraction unrounded, for thresholds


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


_UNION_LIMIT = 64
# Images can sit inside nested form objects; the reported case was five levels deep. Deeper than any real document seen, so a page is not wrongly called blank.
_FORM_DEPTH = 32


def _union_area(boxes) -> float:
    """Area covered by axis-aligned boxes, counting overlaps once (a picture drawn twice at one spot is one picture)."""
    if len(boxes) > _UNION_LIMIT:  # rare; the sum overcounts overlaps but stays bounded by the caller
        return sum((right - left) * (top - bottom) for left, bottom, right, top in boxes)
    xs = sorted({x for left, _, right, _ in boxes for x in (left, right)})
    area = 0.0
    for x0, x1 in zip(xs, xs[1:]):
        spans = sorted((bottom, top) for left, bottom, right, top in boxes if left <= x0 and right >= x1)
        covered, reach = 0.0, None
        for bottom, top in spans:
            if reach is None or bottom > reach:
                covered += top - bottom
                reach = top
            elif top > reach:
                covered += top - reach
                reach = top
        area += (x1 - x0) * covered
    return area


def _layout_of(page, columns: bool = True) -> PageLayout:
    from pypdfium2 import raw

    width, height = page.get_size()
    try:
        # The visible page is the CropBox (pdfium falls back to the MediaBox), within the MediaBox.
        media, crop = page.get_mediabox(), page.get_cropbox()
        page_left, page_bottom = max(media[0], crop[0]), max(media[1], crop[1])
        page_right, page_top = min(media[2], crop[2]), min(media[3], crop[3])
    except Exception:  # no usable box: assume the page starts at the origin
        page_left, page_bottom, page_right, page_top = 0.0, 0.0, width, height
    objects = list(page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE], max_depth=_FORM_DEPTH))
    boxes = []
    for item in objects:
        try:
            left, bottom, right, top = item.get_bounds()
        except Exception:  # objects without a box are left out of the area
            continue
        clipped = (max(left, page_left), max(bottom, page_bottom), min(right, page_right), min(top, page_top))
        if clipped[2] > clipped[0] and clipped[3] > clipped[1]:
            boxes.append(clipped)
    page_area = (page_right - page_left) * (page_top - page_bottom)
    cover = min(1.0, _union_area(boxes) / page_area) if page_area > 0 else 0.0
    if not columns:
        return PageLayout(len(objects), round(cover, 2), False, cover)
    textpage = page.get_textpage()
    try:
        segments = [textpage.get_rect(index) for index in range(textpage.count_rects())]
    finally:
        textpage.close()
    return PageLayout(len(objects), round(cover, 2), _is_multi_column(segments, width, height), cover)


def blank_pages(path, pages) -> set:
    """Of the given page numbers (from 1), those with no text character and no image object: pages whose absence loses nothing that is read.

    A page drawn only with vector shapes counts as blank here.
    """
    import pypdfium2
    from pypdfium2 import raw

    document = _open(path)
    try:
        blank = set()
        for number in pages:
            if _page_text(document, number - 1).strip():
                continue
            try:
                page = document[number - 1]
            except pypdfium2.PdfiumError:
                continue
            try:
                if not any(True for _ in page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE], max_depth=_FORM_DEPTH)):
                    blank.add(number)
            finally:
                page.close()
        return blank
    finally:
        document.close()


def page_layouts(path, pages, *, columns=None) -> dict:
    """For each page number (from 1), give the image count, area fraction and whether it has columns. kordoc's image marks gather at the end of the page and cannot be used.

    columns: the pages to check for columns (all when None); the others get images only, which is cheaper.
    """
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
                layouts[number] = _layout_of(page, columns is None or number in columns)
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
