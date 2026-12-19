---
name: ultra-read
description: >-
  Use for local HWP, HWPX, PDF, DOCX, PPTX and XLSX files and the folders holding them.
  Find words, figures or cases in them, check whether something is there, and read or summarize them with page or sheet references where the format has them;
  draw PDF, HWP and HWPX pages as images, or extract the pictures embedded in Office files.
  Use it even when the user names only a folder or a document, if the targets are in these formats.
  Typical requests include hwp, hwpx, 한글 파일, pdf, 워드, docx, 파워포인트, pptx, 엑셀, xlsx, 문서 읽어줘, 요약해줘, 폴더에서 찾아줘, 자료에 있는지 확인, read this document, search these files.
  Not for web pages or files at a URL, plain text such as md, csv, html or code, or writing, editing and converting documents.
allowed-tools: Bash(uv run "${CLAUDE_SKILL_DIR}/scripts/cli.py" *), Read(./.ultra-read/**)
---

# ultra-read

Finds and reads hwp, hwpx, pdf, docx, pptx and xlsx with the same commands, and searches a folder of mixed formats in one call. The built-in tools fail on these files without saying so: `rg` and Grep see the raw bytes, not the documents' text, so their 0 hits are no evidence the words are absent. Read cannot open hwp or Office files; it opens a PDF only when poppler is installed, needs a `pages` range past 10 pages, and reads at most 20 pages per call.

The pre-approval covers `uv run "${CLAUDE_SKILL_DIR}/scripts/cli.py" <search|read|image|text|doctor> …` written out as it is; a pipe, `$(…)` or a variable in place of the script path may ask the user for permission. Arguments, output, warnings and failures are in `--help` and `<command> --help`.

## What the results do not show

- Search sees extracted text only. Text that exists only inside images (scans without a text layer, charts and tables pasted as pictures) is never found, even when `coverage` is empty.
- A table read as text gives values that are pictures as empty cells while still looking complete, and a two-column page or a spread can be read as a table, cutting sentences across rows. The warnings for these are heuristics, so an empty warning list still leaves both possible. A drawn page (`image`) keeps what text extraction loses.
- Office text leaves out data stored inside chart objects and Word comments, and slide text does not keep the slide's layout. For docx, pptx and xlsx, `image` extracts the embedded pictures; it does not draw the pages.
- hwp and hwpx page numbers come from rhwp's own layout and PDF page numbers from file order, so the same passage can carry different page numbers in the two files even when their page counts agree, and either can differ from the printed page label.
- Search groups same-named files in one folder, but each file is matched on its own and their contents can differ.
- PDF OCR takes a few seconds per page and is hard to stop once it is running.
