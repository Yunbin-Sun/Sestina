"""Offline reproduction. Verify by recomputing in memory and comparing every byte."""

import argparse, hashlib, sys

sys.dont_write_bytecode = True
from common import BASE, OUTPUT, read
from validation import replay, extension
from panels import views, projection, panel_details
from costs import costs


def run():
    if not __debug__:
        raise RuntimeError("Assertions required")
    args = argparse.ArgumentParser()
    args.add_argument("--verify", action="store_true")
    check = args.parse_args().verify
    replay()
    extension()
    panels = views(read("slots"))
    panel_details(panels)
    projection(panels)
    costs(panels)
    from report import report

    report()
    files = {
        p.relative_to(BASE).as_posix(): p.read_bytes()
        for p in BASE.rglob("*")
        if p.is_file() and p.name != "SHA256SUMS" and "__pycache__" not in p.parts
    }
    for name, content in OUTPUT.items():
        data = content.encode("utf-8")
        if check and files.get(name) != data:
            raise ValueError("Recomputation differs: " + name)
        if not check:
            (BASE / name).write_bytes(data)
        files[name] = data
    manifest = "".join(
        hashlib.sha256(b).hexdigest() + "  " + k + "\n"
        for k, b in sorted(files.items())
    )
    path = BASE / "SHA256SUMS"
    if check:
        assert path.read_bytes() == manifest.encode(), "SHA256SUMS mismatch"
    else:
        path.write_text(manifest)
    print(
        "Verified" if check else "Generated",
        len(OUTPUT),
        "outputs and",
        len(files),
        "checksums",
    )


if __name__ == "__main__":
    run()
