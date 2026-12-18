"""Inspect bookmarks or render one PDF page. Emit JSON lines, or one PNG on standard output."""
import argparse
import json
import sys
from pathlib import Path

try:
    import pymupdf
except ImportError:
    sys.exit("Requires PyMuPDF>=1.26.3,<2 in the active Python environment.")


def emit(**record):
    print(json.dumps(record, ensure_ascii=False))


def render(page):
    # Adapted from AgenticReader src/utils/helpers.py. Bound the longest edge
    # and stream one image instead of creating a permanent document cache.
    if sys.stdout.isatty():
        raise ValueError("Capture PNG output in a temporary file or image viewer.")
    scale = min(2.0, 2200 / max(page.rect.width, page.rect.height))
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False, annots=True)
    sys.stdout.buffer.write(pix.tobytes("png"))


def read(doc, args):
    if not doc.is_pdf:
        raise ValueError("Only PDF files are supported.")
    if doc.needs_pass:
        raise ValueError("Password required. Provide an unlocked copy.")
    if not doc.page_count:
        raise ValueError("No pages found.")
    if args.render is not None:
        number = args.render
        if not 1 <= number <= doc.page_count:
            raise ValueError('Page out of bounds')
        render(doc[number - 1])
        return
    emit(file=args.pdf.name, pages=doc.page_count)
    if args.info:
        for level, title, number in doc.get_toc():
            if 1 <= number <= doc.page_count:
                emit(level=level, title=title, page=number)
        return


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--info", action="store_true", help="page count and embedded bookmarks")
    mode.add_argument("--render", type=int, metavar="N", help="send one page to stdout as PNG")
    args = parser.parse_args()
    if args.pdf.suffix.lower() != ".pdf" or not args.pdf.is_file():
        parser.error("Provide a local .pdf file.")
    sys.stdout.reconfigure(encoding="utf-8")
    pymupdf.TOOLS.mupdf_display_errors(False)
    pymupdf.TOOLS.mupdf_display_warnings(False)
    try:
        with pymupdf.open(str(args.pdf)) as doc:
            read(doc, args)
    except (ValueError, OSError, RuntimeError, pymupdf.FileDataError) as exc:
        parser.error(f"Cannot read PDF: {exc}")


if __name__ == "__main__":
    main()
