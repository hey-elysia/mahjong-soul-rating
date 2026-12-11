"""Check tracked source and optionally compare local ZIPs with their build inputs."""

import re
import hashlib
import json
import subprocess
import sys
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
SKILL = "mahjong-soul-rating"
PRIVATE_DIRECTORIES = {
    "rating_out", ".scratch", ".local-mortal", ".venv", "audit", "dist", "build",
    ".browser_profile", ".codex", "__pycache__",
}
PRIVATE_FILES = {
    "implementation_plan.md", "project_state.md", "final_privacy_audit.md", "credentials.json", "cookies.json",
    "paipu-service.local.json", "koromo-access.json", "results.json", "replay_progress.json", "settings.json",
}
PRIVATE_SUFFIXES = {".onnx", ".pth", ".pt", ".safetensors", ".whl", ".zip", ".log", ".pyc",
                    ".csv", ".xls", ".xlsx", ".xlsm", ".pem", ".key", ".pfx"}
RULES = {
    "local user path": re.compile(r"[A-Z]:[\\/]+Users[\\/]+", re.I),
    "known token prefix": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{35,}|sk-[A-Za-z0-9_-]{24,})"),
    "private key header": re.compile(r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----"),
}


def check_repository():
    tracked = subprocess.check_output(["git", "-C", str(ROOT), "ls-files", "-z"]).decode("utf-8").split("\0")
    checked = 0
    for name in filter(None, tracked):
        rel = PurePosixPath(name)
        if (PRIVATE_DIRECTORIES.intersection(part.casefold() for part in rel.parts[:-1])
                or rel.name.casefold() in PRIVATE_FILES or rel.name.startswith(".env")
                or rel.suffix.casefold() in PRIVATE_SUFFIXES):
            raise SystemExit(f"Private/generated path in Git: {rel}")
        path = ROOT / rel
        if path.is_symlink():
            raise SystemExit(f"Tracked symlink: {rel}")
        if rel.as_posix() == "docs/images/sample-report.png":
            if not path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"):
                raise SystemExit("Expected synthetic report PNG")
            continue
        try:
            source = path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            raise SystemExit(f"Unexpected binary in Git: {rel}") from None
        for label, pattern in RULES.items():
            # Keep the diagnostic free of matched text.
            if match := pattern.search(source):
                line = source.count("\n", 0, match.start()) + 1
                raise SystemExit(f"{rel}:{line}: possible {label}")
        if path.suffix in {".py", ".pyw"}:
            compile(source, str(rel), "exec")
            checked += 1
    if not checked:
        raise SystemExit("No Python source was checked")
    print(f"Git file screening passed; compiled {checked} Python files.")


def check_archive(path, *, windows, onnx=None):
    template = ROOT / "skill" / SKILL
    expected = {f"{SKILL}/{file.relative_to(template).as_posix()}": file
                for file in template.rglob("*") if file.is_file()}
    expected.update({f"{SKILL}/assets/app/{file.name}": file for file in (ROOT / "app").iterdir()
                     if file.is_file() and file.suffix in {".py", ".pyw", ".cmd"}})
    expected[f"{SKILL}/assets/VERSION"] = ROOT / "VERSION"
    for name in ("README.md", "README.en.md", "SECURITY.md", "CONTRIBUTING.md", "THIRD_PARTY_NOTICES.md", "docs/installation.md", "docs/usage.md",
                 "docs/metrics.md", "docs/privacy.md", "docs/troubleshooting.md", "docs/source-provenance.md",
                 "docs/development.md", "docs/release.md", "docs/images/sample-report.png"):
        expected[f"{SKILL}/assets/documentation/{name}"] = ROOT / name
    if windows:
        expected["Install.cmd"] = ROOT / "installer/Install.cmd"
    if onnx is not None:
        model = json.loads((template / "assets/runtime.json").read_text(encoding="utf-8"))["directml_model"]
        if hashlib.sha256(onnx.read_bytes()).hexdigest() != model["sha256"]:
            raise SystemExit("ONNX does not match the locked model")
        expected[f"{SKILL}/assets/{model['file']}"] = onnx
    with ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len(expected) or set(names) != set(expected):
            raise SystemExit(f"Unexpected archive member set: {path.name}")
        for name, source in expected.items():
            content = source.read_bytes() if source.suffix in {".png", ".onnx"} else source.read_text(encoding="utf-8-sig").encode("utf-8")
            if source.suffix in {".ps1", ".cmd", ".bat"}:
                content = content.replace(b"\n", b"\r\n")
            if archive.read(name) != content:
                raise SystemExit(f"Archive member differs: {name}")
        print(f"{path.name}: {len(names)} expected members match build inputs.")


if __name__ == "__main__":
    check_repository()
    if len(sys.argv) in (3, 4):
        onnx = Path(sys.argv[3]) if len(sys.argv) == 4 else None
        check_archive(Path(sys.argv[1]), windows=True, onnx=onnx)
        check_archive(Path(sys.argv[2]), windows=False, onnx=onnx)
    elif len(sys.argv) != 1:
        raise SystemExit("Usage: check_repository.py [windows.zip skill.zip [model.onnx]]")
