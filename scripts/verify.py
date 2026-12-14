"""Verify Sestina in an isolated scratch tree with no browser or model service."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def check_manifest(root, name="SHA256SUMS"):
    lines = (root / name).read_text(encoding="utf-8").splitlines()
    for line in lines:
        digest, rel = line.split("  ", 1)
        file = root / rel
        if (not file.resolve().is_relative_to(root) or file.is_symlink()
                or sha256(file.read_bytes()).hexdigest() != digest):
            raise ValueError(f"Invalid file {rel}")
    print(f"Verified {len(lines)} hashes in {root.name}/{name}", flush=True)


def compare(source, target, files):
    for file in files:
        if (source / file).read_bytes() != (target / file).read_bytes():
            raise ValueError(f"Output changed: {file}")


def run(work, folder, *args, imports=False):
    print(f"\n[{folder}] python -B", *args, flush=True)
    env = os.environ.copy()
    env.update(PYTHONPATH=str(work / "src") if imports else "",
               HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
               SE_OFFLINE="true", SE_AVOID_STATS="true", OMP_NUM_THREADS="1",
               OPENBLAS_NUM_THREADS="1", PYTHONUTF8="1")
    subprocess.run([sys.executable, "-B", *args], cwd=work / folder,
                   env=env, check=True)


def reproduce(work):
    run(work, "analysis/replay", "verify.py")
    compare(work / "analysis/replay", ROOT / "analysis/replay",
            [p.name for p in (ROOT / "analysis/replay").glob("*.csv")])
    run(work, "analysis/kbs_rev1", "run_all.py", "--verify")
    run(work, "analysis/kbs_rev1", "-m", "unittest", "discover", "-s", "tests")
    run(work, "analysis/kbs_rev2", "run_verify.py")
    run(work, "experiments/wrong_source_offline_v1", "-S", "review.py")
    cb = "experiments/sestina_cb_v1"
    run(work, cb, "review.py")
    run(work, cb, "run.py", "--out", str(work / "refit"))
    compare(work / "refit", work / cb / "results",
            [p.name for p in (work / cb / "results").iterdir() if p.is_file()])
    run(work, "experiments/sestina_local_pilot_v2", "verify_outputs.py")

    semantics(work)
    h = "experiments/sestina_holdout_audit_v1"
    run(work, h, "-m", "unittest", "test_evidence.Evidence.test_sample",
        "test_evidence.Evidence.test_scores_without_encoder",
        "test_evidence.Evidence.test_nontrivial_source", imports=True)
    audit = work / "audit"
    audit.mkdir()
    shutil.copy(work / h / "natural/attempts.csv", audit)
    run(work, h, "summarize.py", str(audit))
    compare(audit, work / h / "natural",
            ["coverage.csv", "summary.csv", "models.csv", "instances.csv",
             "panels.csv", "drafts.csv", "unresolved.csv"])


def semantics(work):
    # Recreate the paths expected by the frozen study only inside the sandbox.
    shutil.copytree(work / "core/src", work / "src")
    shutil.copytree(work / "analysis/kbs_rev2",
                    work / "paper_polished/sestina/analysis/kbs_rev2")
    (work / "configs").mkdir()
    shutil.copyfile(work / "fixtures/message_oracle.json",
                    work / "configs/kbs-openapps-e1-12.json")
    v = "experiments/validator_semantics_v1"
    run(work, v, "test_controls.py")
    # Withhold the eight reference CSVs from the study subprocess.
    shutil.rmtree(work / v / "results")
    run(work, ".", str(ROOT / "scripts/semantic_replay.py"))
    reference = ROOT / v / "results"
    rebuilt = work / "diagnostics"
    files = {p.name for p in reference.glob("*.csv")}
    if len(files) != 8 or files != {p.name for p in rebuilt.iterdir()}:
        raise ValueError("Unexpected semantic study output inventory")
    compare(rebuilt, reference, sorted(files))
    print("Rebuilt 11,013 rows including 2 no-draft positions. All 8 CSVs match byte for byte.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--semantics", action="store_true", help="Rebuild all eight semantic study CSVs")
    mode.add_argument("--quick", action="store_true", help="Integrity and core tests only")
    args = parser.parse_args()
    if not __debug__ or sys.version_info < (3, 11):
        raise SystemExit("Use Python 3.11+ with assertions enabled.")
    check_manifest(ROOT)
    with tempfile.TemporaryDirectory(prefix="sestina-") as tmp:
        work = Path(tmp).resolve()
        for name in ("core", "analysis", "experiments", "fixtures"):
            shutil.copytree(ROOT / name, work / name,
                            ignore=shutil.ignore_patterns("__pycache__", ".DS_Store", "*.pyc"))
        if args.semantics:
            semantics(work)
            return
        run(work, "core", "verify_release.py")
        run(work, "core", "-m", "unittest", "discover", "-s", "tests")
        if not args.quick:
            for package in sorted(work.glob("experiments/*/SHA256SUMS")):
                check_manifest(package.parent)
            reproduce(work)
    print("PASS:", "core and integrity" if args.quick else "all public offline checks")


if __name__ == "__main__":
    main()
