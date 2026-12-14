"""Fit and summarize in a new directory. Refuse to overwrite an existing analysis."""

import argparse
from pathlib import Path

from threadpoolctl import threadpool_limits

import predict
import replay
from common import HERE, frozen, hashes, sha


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    frozen()
    for path, digest in hashes(HERE / "INPUTS.sha256").items():
        assert sha((HERE / path).read_bytes()) == digest, path
    args.out.mkdir(parents=True, exist_ok=False)
    with threadpool_limits(limits=1):
        predict.analyze(HERE / "inputs", args.out)
        replay.analyze(HERE / "inputs", args.out)


if __name__ == "__main__":
    main()
