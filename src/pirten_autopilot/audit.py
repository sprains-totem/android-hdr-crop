"""Content checks that report only file ordinals, line numbers and rule names."""

from pathlib import Path
import re

RULES = {
    "private-key": r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----",
    "api-token": r"(?<![\w-])(?:sk-[a-z0-9_-]{16,}|gh[pousr]_[a-z0-9]{12,}|github_pat_[a-z0-9_]{16,}|AIza[\w-]{30,}|AKIA[A-Z0-9]{16})",
    "email": r"(?<![\w.%+-])[\w.%+-]{1,64}@(?!example\.(?:org|net|com)\b|[\w.-]+\.invalid\b)[\w.-]+\.[a-z]{2,}\b",
    "phone": r"(?<![a-z0-9])1[3-9][0-9]{9}(?![a-z0-9])",
    "secret-assignment": r"""(?<!\w)(?:[a-z0-9]+[_-])*(?:token|secret|password|passwd|api[_-]?key|access[_-]?key|authorization)["']?\s*[:=]\s*(?:["'][^"'\r\n]+["']|[a-z0-9_+/.-]{5,}(?![\w.(]))""",
    "copyleft": r"\b(?:[al]?g[p]l(?:-?v?\d+(?:\.\d+)?|\b)|gnu (?:affero |lesser )?general public licen[s]e)",
    "private-path": r"(?:/(?:home|Users)/[^/\s]+/|[A-Z]:\\Users\\[^\\\s]+\\)",
    "private-network": r"(?<![\d.])(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b",
}
PATTERNS = {key: re.compile(pattern, re.I) for key, pattern in RULES.items()}


def matches(text):
    for key, pattern in PATTERNS.items():
        if key == "copyleft" and re.search(
            r"\b(?:zero|no|reject|forbid|exclude|disallow)\s+(?:[AL]?G[P]L)\b", text, re.I
        ):
            text = re.sub(r"\b(?:zero|no|reject|forbid|exclude|disallow)\s+(?:[AL]?G[P]L)(?:\s*/\s*[AL]?G[P]L)*", "", text, flags=re.I)
        if pattern.search(text):
            yield key


def safe_text(text, limit=600):
    if any(matches(text)):
        return "[redacted]"
    return " ".join(text.split())[:limit]


def files(root):
    if root.is_symlink():
        raise ValueError("symbolic link in audited tree")
    if root.is_file():
        yield root
    elif root.is_dir():
        for child in sorted(root.iterdir()):
            if child.name not in {".git", "__pycache__"}:
                yield from files(child)
    else:
        raise ValueError("missing or nonregular audit input")


def audit(roots):
    findings = []
    index = 0
    for root in roots:
        for file in files(Path(root)):
            index += 1
            with file.open("rb") as stream:
                line = 1
                tail = b""
                while chunk := stream.readline(65536):
                    data = tail + chunk
                    for rule in matches(data.decode("utf-8", "replace")):
                        findings.append({"file": index, "line": line, "rule": rule})
                    if chunk.endswith(b"\n"):
                        line += 1
                        tail = b""
                    else:
                        tail = data[-512:]
    return findings
