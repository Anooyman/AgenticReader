"""Read one local PDF. Emit JSON lines, or one PNG on standard output."""
import argparse
import json
import sys
import unicodedata
from pathlib import Path

try:
    import pymupdf
except ImportError:
    sys.exit("Requires PyMuPDF>=1.26.3,<2 in the active Python environment.")


def emit(**record):
    print(json.dumps(record, ensure_ascii=False))


def page_range(spec, count):
    if not spec:
        return range(1, count + 1)
    start, _, end = spec.partition("-")
    if not start.isdecimal() or not (end or start).isdecimal() or spec.endswith("-"):
        raise ValueError("Use --pages N or --pages N-M (inclusive).")
    first, last = int(start), int(end or start)
    if not 1 <= first <= last <= count:
        raise ValueError(f"Expected page numbers in order from 1 to {count}.")
    return range(first, last + 1)


def normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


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
        number = page_range(str(args.render), doc.page_count).start
        render(doc[number - 1])
        return
    pages = page_range(args.pages, doc.page_count)
    emit(file=args.pdf.name, pages=doc.page_count)
    if args.info:
        for level, title, number in doc.get_toc():
            if 1 <= number <= doc.page_count:
                emit(level=level, title=title, page=number)
        return

    query = normalize(args.find) if args.find is not None else None
    if query == "":
        raise ValueError("Specify a non-empty search phrase.")
    hits = 0
    unreadable = 0
    for number in pages:
        page = doc[number - 1]
        text = page.get_text("text", sort=True).strip()
        if not text:
            unreadable += 1
            emit(page=number, warning="No extractable text. Inspect the page visually.")
        elif query is None:
            emit(page=number, text=text)
        else:
            folded = normalize(text)
            pos = folded.find(query)
            if pos >= 0:
                hits += 1
                emit(page=number, preview=folded[max(0, pos-85):pos+len(query)+110])
    emit(pages_checked=len(pages), without_text=unreadable, matching_pages=hits if query else None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--info", action="store_true", help="page count and embedded bookmarks")
    mode.add_argument("--read", action="store_true", help="extract text with page numbers")
    mode.add_argument("--find", metavar="PHRASE", help="literal case-insensitive page search")
    mode.add_argument("--render", type=int, metavar="N", help="send one page to stdout as PNG")
    parser.add_argument("--pages", help="limit --read or --find to N or N-M (1-based)")
    args = parser.parse_args()
    if args.pages is not None and (args.info or args.render is not None or not args.pages):
        parser.error("Use --pages N or N-M with --read or --find only.")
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
