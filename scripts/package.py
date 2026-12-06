"""Build a reviewed source-only ZIP; never archive the whole working directory."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import stat
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PATTERNS = (
    ".gitignore", ".gitattributes", "LICENSE", "README*.md", "pytest.ini",
    ".github/workflows/*.yml", "backend/autoresearch/*.py",
    "backend/autoresearch/workspace_templates/**/*.md", "backend/requirements*.txt", "backend/requirements.lock",
    "frontend/package*.json", "frontend/tsconfig.json", "frontend/index.html",
    "frontend/vite.config.ts", "frontend/playwright.config.ts",
    "frontend/src/**/*.ts", "frontend/src/**/*.tsx", "frontend/src/**/*.css",
    "frontend/tests/**/*.ts", "scripts/*.sh", "scripts/*.py", "tests/*.py",
    "examples/context-selection/*.py", "examples/context-selection/*.txt", "docs/*.md",
)
PRIVATE_MATERIAL = re.compile(
    r"(?:gh[pousr]_[A-Za-z0-9]{25,}|github_pat_[A-Za-z0-9_]{25,}|"
    r"sk-proj-[A-Za-z0-9_-]{25,}|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----)"
)
PERSONAL_PATH = re.compile(r"/(?:Users|home)/[A-Za-z0-9_.-]+/")


def source_files(root: Path = ROOT) -> list[Path]:
    files = sorted({path for pattern in PATTERNS for path in root.glob(pattern) if path.is_file()})
    for required in ("LICENSE", "README.md", "README.zh-CN.md", "scripts/start.sh"):
        if root / required not in files:
            raise ValueError(f"Missing release file: {required}")
    for path in files:
        relative = path.relative_to(root)
        if any(part.startswith(".") for part in relative.parts) and relative.parts[0] not in {
            ".github", ".gitignore", ".gitattributes"
        }:
            raise ValueError(f"Unexpected hidden source: {relative}")
        if any(parent.is_symlink() for parent in (path, *path.parents) if parent.is_relative_to(root)):
            raise ValueError(f"Refusing a symlink in source package: {relative}")
        text = path.read_text(encoding="utf-8")
        if PRIVATE_MATERIAL.search(text) or PERSONAL_PATH.search(text):
            raise ValueError(f"Review possible private data before packaging: {relative}")
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="List reviewed release files without writing a ZIP")
    args = parser.parse_args()
    files = source_files()
    if args.list:
        print("\n".join(str(path.relative_to(ROOT)) for path in files))
        return
    version = json.loads((ROOT / "frontend/package.json").read_text())["version"]
    if not re.fullmatch(r"[0-9A-Za-z.+-]+", version):
        raise ValueError("Invalid package version")
    name = f"auto-research-{version}"
    output = ROOT / "dist"
    output.mkdir(exist_ok=True)
    archive = output / f"{name}.zip"
    temporary = archive.with_suffix(".tmp")
    with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as bundle:
        for path in files:
            entry = zipfile.ZipInfo(f"{name}/{path.relative_to(ROOT).as_posix()}", date_time=(2026, 1, 1, 0, 0, 0))
            entry.create_system = 3
            mode = 0o755 if path.suffix == ".sh" else 0o644
            entry.external_attr = (stat.S_IFREG | mode) << 16
            entry.compress_type = zipfile.ZIP_DEFLATED
            bundle.writestr(entry, path.read_bytes())
    temporary.replace(archive)
    checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_suffix(".zip.sha256").write_text(f"{checksum}  {archive.name}\n")
    print(json.dumps({"archive": str(archive), "files": len(files), "bytes": archive.stat().st_size,
                      "sha256": checksum}, indent=2))


if __name__ == "__main__":
    main()
