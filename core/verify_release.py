"""Inspect all text and compare the entire extracted release with its ZIP."""

import argparse
from pathlib import Path, PurePosixPath
import re, stat
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
FORBIDDEN = re.compile(
    r"(?i)(?:^|/)(?:\.en[v](?:\..*)?|[^/]*\.sesske[y]|[^/]*\.(?:db|sqlite[3]?|pem|key)(?:-.*)?|__pycache__|\.git)(?:/|$)"
)
PATTERNS = {
    "credential": r"(?i)\b(?:s[k]-[a-z0-9_-]+|bear[e]r\s+\S+|gh[pousr]_[a-z0-9_]{16,}|github_pat_[a-z0-9_]{16,}|AKIA[A-Z0-9]{16}|AIza[\w-]{30,})",
    "key assignment": r"""(?i)\b(?:api[_-]?key|access[_-]?token|secret|password|authorization)["']?\s*[:=]\s*["'][^"'\s]{5,}""",
    "local path": r"(?i)/(?:Use[r]s|home|private/var|var/folders)/[^/\s]+|[A-Z]:[\\/]Users[\\/]",
    "email": r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}",
    "private key": r"-----BEGIN [^\n]*PRIVATE KE[Y]-----",
    "private file": r"(?i)\.(?:en[v]|sesske[y]|sqlite[3])\b",
    "embedded login": r"(?i)https?://[^/\s:]+:[^/\s]+@",
}


def scan(name, data):
    path = PurePosixPath(name)
    if (
        path.is_absolute()
        or ".." in path.parts
        or "\\" in name
        or FORBIDDEN.search(name)
    ):
        raise ValueError("Unsafe member: " + name)
    body = name + "\n" + data.decode("utf-8")
    if "\x00" in body:
        raise ValueError("Binary content: " + name)
    for issue, pattern in PATTERNS.items():
        if re.search(pattern, body):
            raise ValueError(f"{issue} in {name}")


def verify(archive=None):
    local = {}
    for f in ROOT.rglob("*"):
        name = f.relative_to(ROOT).as_posix()
        if f.is_symlink():
            raise ValueError("Symlink: " + name)
        scan(name, b"")
        if f.is_file():
            local[name] = f.read_bytes()
            scan(name, local[name])
    print(len(local), "files, 0 findings in directory")
    if archive:
        seen = set()
        with ZipFile(archive) as z:
            if z.comment:
                raise ValueError("Unexpected archive comment")
            for entry in z.infolist():
                name = entry.filename
                if (
                    entry.comment
                    or entry.extra
                    or name in seen
                    or stat.S_ISLNK(entry.external_attr >> 16)
                ):
                    raise ValueError("Unexpected metadata or duplicate member")
                data = z.read(entry)
                scan(name, data)
                if local.get(name) != data:
                    raise ValueError("Archive mismatch: " + name)
                seen.add(name)
        if set(local) != seen:
            raise ValueError("Incomplete archive")
        print(len(seen), "identical members, 0 findings in ZIP")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", nargs="?")
    verify(parser.parse_args().archive)
