# AgenticReader PDF

A single-document edition of AgenticReader for agents that answer questions from PDFs. This release branch starts at `f085ef2`. Its tree contains only the reading skill, its local helper and release tooling. Keep this branch separate from the full app. Merging it into main would remove the rest of the app.

## What changed

The helper keeps the one-based PDF page convention and adapts the PyMuPDF rendering in `src/utils/helpers.py` from the parent revision to stream one page at a time. It uses embedded bookmarks and the PDF text layer for navigation. The host agent follows SKILL.md to locate evidence, check surrounding pages and answer with citations. The CLI itself returns evidence and cannot generate natural-language answers.

No web service, provider configuration, conversation store, persistent index, cross-session memory, background ingestion or web access is used by the helper. A host may handle files and conversation history according to its own settings. The helper has no OCR. Scanned pages require an agent that can inspect images. Page numbers include covers.

## Local use

With Python 3.10+ in an isolated environment, run from this directory.

```sh
python -m pip install -r requirements.txt
python scripts/read_pdf.py report.pdf --info
python scripts/read_pdf.py report.pdf --find "eligibility"
python scripts/read_pdf.py report.pdf --read --pages 2-4
```

Use `--render 3` to stream a PNG of page 3 to a viewer or a fresh temporary file. Use only an unlocked PDF you have permission to read. With a native page-aware PDF tool, an agent can also follow the skill without the Python helper.

## Test and package

```sh
python -m unittest discover -s tests -v
python package.py agenticreader-pdf.zip
```

The builder creates a new archive and refuses to overwrite an existing file. Upload the generated ZIP, which contains SKILL.md, the standalone script, requirements.txt and LICENSE. The test suite generates its own temporary files. PyMuPDF is a separate dependency and is not redistributed in this archive.
