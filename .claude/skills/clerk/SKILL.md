---
name: clerk
description: Use to read or summarize local Hancom (hwp, hwpx), PDF, Word (docx), PowerPoint (pptx) and Excel (xlsx) files, and to find words, figures or cases in folders holding such files or check whether they are there. Use it even when the user names only a folder or a document, if the targets are in these formats. Triggers: hwp, hwpx, 한글 파일, pdf, 워드, docx, 파워포인트, pptx, 엑셀, xlsx, 문서 읽어줘, 요약해줘, 폴더에서 찾아줘, 자료에 있는지 확인, read this document, search these files. For web pages and PDF or Office documents at a URL use ultra-search; for plain text such as md, csv, html and code use rg and Read. Writing and converting documents are out of scope.
allowed-tools: Bash(uv run "${CLAUDE_SKILL_DIR}/scripts/cli.py":*), Read(./.clerk/**)
---

# clerk

Reads and searches Hancom, PDF and Office documents with the same commands. It does not split calls by format and searches mixed folders in one go. `Read` opens only PDF, and `rg` returns 0 hits on these files without any error, so that 0 is no evidence the words are absent.

Call it as `uv run "${CLAUDE_SKILL_DIR}/scripts/cli.py" <search|read|image|text|doctor> …`. Arguments, output and failures are in `--help` and `<command> --help`.

## What the results do not show

- Search sees text only. Text inside images is never found, in any document, even when `coverage` is empty.
- A table read as text gives values that are images as empty cells, while the table itself looks intact. Two-column pages and spreads can be taken for tables, cutting sentences across rows. The warnings are heuristics and can miss. The page image (`image`, pdf, hwp, hwpx) shows them as they are.
- Same-named files are each searched on their own, and their contents can differ.
- OCR takes several seconds per page and is hard to stop once running.
