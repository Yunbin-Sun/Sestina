"""Verify fixed inputs, re-run into a new directory, and compare every result byte."""

import offline
import argparse, hashlib, subprocess, sys, tempfile
from pathlib import Path

D = Path(__file__).resolve().parent
ROOT = D.parents[1]


def verify(manifest, root):
    for line in manifest.read_text().splitlines():
        h, p = line.split("  ", 1)
        f = root / p
        if hashlib.sha256(f.read_bytes()).hexdigest() != h:
            raise ValueError(f"Hash mismatch: {f}")


def inputs():
    for f in ["DESIGN.sha256", "INPUTS.sha256"]:
        verify(D / f, ROOT)
    for line in (D / "INPUTS.sha256").read_text().splitlines():
        manifest = ROOT / line.split("  ", 1)[1]
        if manifest.name == "SHA256SUMS":
            verify(manifest, manifest.parent)
    verify(D.parent / "sestina_holdout_audit_v1/ENGINE.sha256", ROOT)


def main():
    if not __debug__ or not sys.dont_write_bytecode:
        raise RuntimeError("Use python -B without -O")
    cli = argparse.ArgumentParser()
    cli.add_argument("--model-dir", type=Path)
    cli.add_argument("--out", type=Path, help="New output directory, default temporary")
    a = cli.parse_args()
    inputs()
    verify(D / "SHA256SUMS", D)
    with tempfile.TemporaryDirectory() as tmp:
        out = a.out.resolve() if a.out else Path(tmp) / "replay"
        if out.exists():
            raise FileExistsError(out)
        cmd = [sys.executable, "-B"]
        subprocess.run(cmd + [D / "test_controls.py"], cwd=ROOT, check=True)
        subprocess.run(
            cmd
            + [D / "study.py", out]
            + ([a.model_dir.resolve()] if a.model_dir else []),
            cwd=ROOT,
            check=True,
        )
        ref = D / "results"
        assert sorted(x.name for x in ref.iterdir()) == sorted(
            x.name for x in out.iterdir()
        )
        for x in ref.iterdir():
            assert x.read_bytes() == (out / x.name).read_bytes(), x
    inputs()
    verify(D / "SHA256SUMS", D)
    print(
        "All input manifests and eight result files verified. MiniLM re-encoded:",
        bool(a.model_dir),
    )


if __name__ == "__main__":
    main()
