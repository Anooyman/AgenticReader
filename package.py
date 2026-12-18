"""Build the upload ZIP from reviewed files only. Run with Python 3.10+."""
from pathlib import Path
import sys
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parent
FILES = ("SKILL.md", "scripts/read_pdf.py", "requirements.txt", "LICENSE")
# Flatten first-party source at release time. No package imports or code downloads
# at execution time. The CLI and standalone scripts use the same implementations.
STAGES = {"parse": ["runtime", "vision_prompt", "parse"],
          "chapters": ["runtime", "chapter_prompts", "sections", "chapters"],
          "store": ["runtime", "documents", "store"]}


def standalone(modules):
    parts = []
    for module in modules:
        code = (ROOT / "src" / (module + ".py")).read_text(encoding="utf-8")
        lines = [line for line in code.splitlines() if not line.startswith("from src.")]
        parts.append("# --- " + module + " ---\n" + "\n".join(lines))
    source = "\n\n".join(parts) + "\n"
    compile(source, modules[-1], "exec")
    return source.encode()


def build(target):
    entries = {}
    for name in FILES:
        path = ROOT / name
        if path.resolve() != path or not path.is_file():
            raise ValueError(f"Missing or linked file: {name}")
        data = path.read_bytes()
        data.decode("utf-8")
        if name.endswith(".py") and len(data) >= 20000:
            raise ValueError("Review script length before packaging.")
        entries[name] = data
    for name, modules in STAGES.items():
        data = standalone(modules)
        if len(data) >= 20000:
            raise ValueError(f"Review {name} script length: {len(data)}")
        entries[f"scripts/{name}.py"] = data
    for name, data in entries.items():
        if any(0x3400 <= ord(c) <= 0x9fff for c in data.decode("utf-8")):
            raise ValueError(f"Review non-English release text in {name}")
    with ZipFile(target, "x") as archive:
        for name, data in entries.items():
            entry = ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data, compress_type=ZIP_DEFLATED)
    with ZipFile(target) as archive:
        if archive.testzip() or tuple(archive.namelist()) != tuple(entries):
            raise ValueError("Archive verification failed.")
    print(target, target.stat().st_size, "bytes")


if __name__ == "__main__":
    build(Path(sys.argv[1] if len(sys.argv) == 2 else "agenticreader-pdf.zip"))
