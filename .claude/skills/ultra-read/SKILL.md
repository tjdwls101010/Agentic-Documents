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

Run `uv run "${CLAUDE_SKILL_DIR}/scripts/cli.py" <command> …` written out as it is, because the pre-approval matches the command text. `--help` lists the commands, and `<command> --help` is each one's contract.

`rg` and Grep see these files' raw bytes, not their text, so their 0 hits are no evidence the words are absent. Read cannot open hwp or Office files.

Read does open a PDF, and gives each page's text together with its picture, so charts, pasted tables and layout are visible at once, at the cost of a picture per page; a `pages` range fails when poppler is not installed. `read` here gives a PDF's text without the pictures, which costs far less on a long file, and `image` draws only the pages asked for.

## What the text does not show

- Words that exist only inside images (scans without a text layer, charts and tables pasted as pictures) are never found by search, even when it reports nothing unread.
- A table can come out with empty cells where the values are pictures while still looking complete, and a two-column page or a spread can be read as a table, cutting sentences across rows. A picture of the page shows both.
- Office text leaves out the numbers plotted in charts, Word comments and slide layout, and Office pages cannot be drawn here.
- hwp and hwpx page numbers come from a layout engine and PDF page numbers from file order, so the same passage can carry different numbers in an hwp and its PDF twin, whose contents can differ too, and either number can differ from the printed label.
