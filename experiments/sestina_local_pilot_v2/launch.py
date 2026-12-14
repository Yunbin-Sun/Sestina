"""Ollama 0.40.13 reports the v2 registry manifest digest for the same model."""

import generate as g
import hashlib, json, sys
from pathlib import Path


def run():
    root = Path.home() / ".ollama/models"
    p = "library/qwen2.5/14b-instruct-q4_K_M"
    old = (root / "manifests/registry.ollama.ai" / p).read_bytes()
    new = (root / "manifests-v2/ollama.com" / p).read_bytes()
    assert hashlib.sha256(old).hexdigest() == g.DIGEST
    assert json.loads(old)["layers"][:-1] == json.loads(new)["layers"]
    assert (
        json.loads(old)["layers"][-1]["digest"]
        == "sha256:" + hashlib.sha256(new).hexdigest()
    )
    assert json.loads(old)["config"] == json.loads(new)["config"]
    g.DIGEST = hashlib.sha256(new).hexdigest()
    assert (
        g.DIGEST == "7cdf5a0187d5c58cc5d369b255592f7841d1c4696d45a8c8a9489440385b22f6"
    )
    g.collect(*map(Path, sys.argv[1:]))


if __name__ == "__main__":
    run()
