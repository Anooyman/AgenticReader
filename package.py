"""Build the upload ZIP from reviewed files only. Run with Python 3.10+."""
from pathlib import Path
import sys
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parent
FILES = ("SKILL.md", "scripts/read_pdf.py", "requirements.txt", "LICENSE")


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
    with ZipFile(target, "x") as archive:
        for name, data in entries.items():
            entry = ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data, compress_type=ZIP_DEFLATED)
    with ZipFile(target) as archive:
        if archive.testzip() or tuple(archive.namelist()) != FILES:
            raise ValueError("Archive verification failed.")
    print(target, target.stat().st_size, "bytes")


if __name__ == "__main__":
    build(Path(sys.argv[1] if len(sys.argv) == 2 else "agenticreader-pdf.zip"))
