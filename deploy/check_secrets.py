"""Looks for real keys in the files that would be shipped. Prints where, never what."""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SKIP = {"node_modules", ".next", ".venv", "venv", "__pycache__", ".git", ".pytest_cache", ".ruff_cache", ".import_linter_cache", "data"}
SHAPES = {"Groq key": r"gsk_[A-Za-z0-9]{40,}", "OpenAI key": r"sk-(?:proj-)?[A-Za-z0-9_-]{32,}", "Google key": r"AIza[0-9A-Za-z_-]{35}", "AWS key": r"AKIA[0-9A-Z]{16}", "GitHub token": r"gh[pousr]_[A-Za-z0-9]{36,}", "Slack token": r"xox[abpr]-[A-Za-z0-9-]{20,}", "Meta token": r"EAA[A-Za-z0-9]{60,}",
          "private key": r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----\s*[A-Za-z0-9+/=]{40}", "signed token": r"eyJ[A-Za-z0-9_-]{20,}\.eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}", "Twilio SID": r"\bAC[0-9a-f]{32}\b", "database password": r"postgres(?:ql)?://[^:\s\"'$]+:(?!CHANGE_ME|postgres@|estara@|apppass@|PASSWORD)[^@\s\"'$]{6,}@(?!localhost|127)"}
found, n = [], 0
for f in ROOT.rglob("*"):
    if not f.is_file() or SKIP & set(f.relative_to(ROOT).parts):
        continue
    if f.name == ".env" or (f.name.startswith(".env.") and f.name != ".env.example"):
        print(f"note: {f.relative_to(ROOT)} exists and is left out of the ZIP")
        continue
    n += 1
    try:
        text = f.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        continue
    found += [f"{f.relative_to(ROOT)}: looks like a {k}" for k, rx in SHAPES.items() if re.search(rx, text)]
print(f"{n} files checked, {len(found)} possible secret(s)")
print("\n".join(found))
sys.exit(1 if found else 0)
