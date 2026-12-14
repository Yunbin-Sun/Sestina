"""Deny Python socket connections and DNS even if offline environment flags are ignored."""

import os, sys


def guard(event, args):
    if event in {
        "socket.connect",
        "socket.sendto",
        "socket.getaddrinfo",
        "socket.gethostbyname",
    }:
        raise RuntimeError("Offline-only experiment")


sys.addaudithook(guard)
os.environ.update(
    HF_HUB_OFFLINE="1",
    TRANSFORMERS_OFFLINE="1",
    HF_HUB_DISABLE_TELEMETRY="1",
    TOKENIZERS_PARALLELISM="false",
)
