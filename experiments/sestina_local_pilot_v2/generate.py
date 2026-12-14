"""Local-only sampler. No answer, fixture, provider credential, or validator in this process."""

import hashlib, json, os, subprocess, sys, time, threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from http.client import HTTPConnection
from contextlib import contextmanager

D = Path(__file__).resolve().parent
MODEL = "qwen2.5:14b-instruct-q4_K_M"
DIGEST = "6cc76debadf2078edb12cb46b2da3ecf32334b5636f95221da8512e76b36e2a5"
PORT = 21746


def local(path, payload=None):
    con = HTTPConnection("127.0.0.1", PORT, timeout=1200)
    try:
        con.request(
            "GET" if payload is None else "POST",
            "/api/" + path,
            json.dumps(payload, ensure_ascii=False).encode()
            if payload is not None
            else None,
            {"Content-Type": "application/json"},
        )
        response = con.getresponse()
        data = response.read()
        assert response.status == 200, response.status
        return data
    finally:
        con.close()


@contextmanager
def server():
    env = {
        k: os.environ[k] for k in ("HOME", "PATH", "TMPDIR", "USER") if k in os.environ
    }
    env.update(
        OLLAMA_HOST=f"127.0.0.1:{PORT}",
        OLLAMA_NO_CLOUD="1",
        OLLAMA_NUM_PARALLEL="6",
        OLLAMA_MAX_LOADED_MODELS="1",
        OLLAMA_CONTEXT_LENGTH="4096",
    )
    proc = subprocess.Popen(
        ["ollama", "serve"],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(80):
            time.sleep(0.25)
            assert proc.poll() is None
            try:
                tags = json.loads(local("tags"))
                break
            except OSError:
                pass
        else:
            raise RuntimeError("Local Ollama startup failed")
        assert any(
            m["name"] == MODEL and m["digest"] == DIGEST for m in tags["models"]
        ), [(m["name"], m["digest"]) for m in tags["models"]]
        yield
    finally:
        proc.terminate()
        proc.wait(timeout=60)


def schedule():
    for f, base in [("Checkout", 882000), ("Order", 882100), ("Message", 882200)]:
        for i in range(1, 11):
            for j in range(2):
                yield f + "-%02d" % i, j, 2 * (base + i) + j


def collect(panel, out):
    out.mkdir(exist_ok=True)

    def one(item):
        name, j, seed = item
        tag = f"{name}-{j}"
        path = out / (tag + ".response.json")
        if path.exists() or (out / (tag + ".request.json")).exists():
            return
        a, b = [
            json.loads((panel / (name + "." + k + ".json")).read_bytes())
            for k in ("positive", "negative")
        ]
        assert (a["reward"], b["reward"]) == (1, 0) and a["messages"] == b["messages"]
        data = dict(
            model=MODEL,
            messages=a["messages"],
            stream=False,
            options=dict(
                seed=seed, num_ctx=4096, num_predict=2048, temperature=0.7, top_p=0.9
            ),
        )
        (out / (tag + ".request.json")).open("x").write(
            json.dumps(data, ensure_ascii=False)
        )
        response = local("chat", data)
        path.open("xb").write(response)
        x = json.loads(response)
        assert x["model"] == MODEL and x["done"]
        print(tag, x["eval_count"], x.get("done_reason"), flush=True)

    with server(), ThreadPoolExecutor(6) as workers:
        print("verified local model", json.loads(local("version")), flush=True)
        pending = list(schedule())
        end = time.time() + 900
        jobs = []
        while pending and time.time() < end:
            for item in pending.copy():
                if (panel / (item[0] + ".negative.json")).is_file():
                    jobs.append(workers.submit(one, item))
                    pending.remove(item)
            if pending:
                time.sleep(2)
            for job in jobs:
                if job.done():
                    job.result()
        for job in jobs:
            job.result()
        if pending:
            print("unverified cases", pending)


if __name__ == "__main__":
    collect(*map(Path, sys.argv[1:]))
