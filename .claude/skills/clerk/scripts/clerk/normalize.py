"""Fold text and query into the same shape, and build patterns that count spacing variants separately."""
import re
import unicodedata
from typing import NamedTuple

# NFKC turns compatibility jamo into leading-consonant jamo, but documents use them as bullets (ㅇ) and middle dots (ㆍ).
_NOT_COMPAT_JAMO = re.compile(r"[^ㄱ-ㆎ]+")

# In paragraph-structured formats a line break is a paragraph boundary, so a run of spaces does not cross it. PDF line breaks are only typesetting, so it does.
_INLINE_SPACE = r"[^\S\n]"
_ANY_SPACE = r"\s"
_SPACES = re.compile(r"\s+")


class Patterns(NamedTuple):
    exact: re.Pattern
    loose: re.Pattern


def _nfkc(match: re.Match) -> str:
    return unicodedata.normalize("NFKC", match.group())


def fold(text: str) -> str:
    """Fold with NFKC but keep compatibility jamo. Enclosed characters such as `㈜` become their parenthesized form."""
    if text.isascii():
        return text
    return _NOT_COMPAT_JAMO.sub(_nfkc, text)


def patterns(query: str, *, line_wrapped: bool, ignore_case: bool = False) -> Patterns:
    """Build the query's exact match and the match that also allows spaces between letters (loose).

    Variants with punctuation in between are not caught. line_wrapped is true for formats whose line breaks are typeset lines (PDF).
    """
    words = fold(query).split()
    if not words:
        raise ValueError("the query is empty")
    space = _ANY_SPACE if line_wrapped else _INLINE_SPACE
    exact = (space + "+").join(re.escape(word) for word in words)
    loose = (space + "*").join(re.escape(letter) for letter in "".join(words))
    flags = re.IGNORECASE if ignore_case else 0
    return Patterns(re.compile(exact, flags), re.compile(loose, flags))


def typeset_exact(query: str, ignore_case: bool = False, *, strict: bool = True) -> re.Pattern:
    """The exact match on laid-out page text (rhwp), where a line break may fall inside a word: letters may be split by a line break but not by a space.

    rhwp keeps a source space before a line break, so strict requires a space between words; a bare line break between them marks words that had no space in the source. Not strict accepts any whitespace there.
    """
    words = fold(query).split()
    if not words:
        raise ValueError("the query is empty")
    between = r"[^\S\n]+\s*" if strict else r"\s+"
    return re.compile(between.join("\n?".join(re.escape(letter) for letter in word) for word in words), re.IGNORECASE if ignore_case else 0)


def document_stem(name: str) -> str:
    """The stem that identifies same-named files: NFC, spaces folded, trailing dots and spaces removed, extension dropped."""
    stem = name.rsplit(".", 1)[0] if "." in name.lstrip(".") else name
    return _SPACES.sub(" ", unicodedata.normalize("NFC", stem)).rstrip(". ")


def regex(query: str, ignore_case: bool = False) -> re.Pattern:
    """A `--regex` query. Not folded; matched line by line against the folded text. An invalid regex raises re.error.

    ignore_case adds re.IGNORECASE and leaves the pattern as written: folding its case would turn `\\D` into `\\d`.
    """
    return re.compile(query, re.M | (re.IGNORECASE if ignore_case else 0))
