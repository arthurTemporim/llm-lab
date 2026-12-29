#!/usr/bin/env python3
"""Benchmark every model served by the LiteLLM gateway: quality, speed and hardware use, in under 10 minutes.

    python3 bench.py run [--models a,b] [--quick] [--budget 540]
    python3 bench.py report results/<run>.json            # markdown report
    python3 bench.py compare results/<a>.json results/<b>.json

Standard library only. Run it on the GPU host: it reads nvidia-smi and /proc. Metrics are defined in README.md.
"""
import argparse
import json
import math
import os
import statistics as st
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from checks import check
from report import compare, render

ROOT = Path(__file__).resolve().parent
MIN_SECONDS = 75  # reserved for each model
MAX_TOKENS = 1024  # thinking counts against it: a model that needs more is too slow to be useful here


def load_env() -> dict:
    env = {}
    for path in (ROOT.parent / ".env",):
        if path.exists():
            for line in path.read_text().splitlines():
                if "=" in line and not line.lstrip().startswith("#"):
                    key, value = line.split("=", 1)
                    env[key.strip()] = value.strip().strip("\"'")
    return {**env, **os.environ}


ENV = load_env()
GATEWAY = ENV.get("LITELLM_BASE_URL", "http://localhost:4000").rstrip("/")
OLLAMA = ENV.get("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")


# ---------------------------------------------------------------- HTTP

def http(url: str, body=None, timeout: float = 120):
    headers = {"content-type": "application/json", "authorization": f"Bearer {ENV.get('BENCH_API_KEY', '')}"}
    request = urllib.request.Request(url, None if body is None else json.dumps(body).encode(), headers)
    return urllib.request.urlopen(request, timeout=max(1, timeout))


def post(path: str, body: dict, timeout: float = 120) -> tuple[dict, float]:
    start = time.time()
    with http(GATEWAY + path, body, timeout) as response:
        return json.load(response), time.time() - start


def chat(model: str, messages: list, timeout: float = 120, **params) -> dict:
    """Streamed chat call, so the time to the first token can be measured."""
    body = {"model": model, "messages": messages, "stream": True, "stream_options": {"include_usage": True},
            "temperature": 0, "seed": 42, "max_tokens": MAX_TOKENS, "num_retries": 0, **params}
    start, first, last = time.time(), None, None
    text, thinking, calls, finish, usage = "", 0, {}, None, {}
    with http(GATEWAY + "/v1/chat/completions", body, timeout) as response:
        for raw in response:
            if time.time() - start > timeout:
                raise TimeoutError("budget")
            if not raw.startswith(b"data: {"):
                continue
            chunk = json.loads(raw[6:])
            if chunk.get("error"):
                raise RuntimeError(str(chunk["error"])[:200])
            usage = chunk.get("usage") or usage
            for choice in chunk.get("choices", []):
                delta = choice.get("delta") or {}
                finish = choice.get("finish_reason") or finish
                reasoning = delta.get("reasoning_content") or ""
                if delta.get("content") or reasoning or delta.get("tool_calls"):
                    last = time.time()
                    first = first or last
                text += delta.get("content") or ""
                thinking += len(reasoning)
                for call in delta.get("tool_calls") or []:
                    slot = calls.setdefault((call.get("index", 0), call.get("id") or ""), {"name": "", "arguments": ""})
                    function = call.get("function") or {}
                    slot["name"] += function.get("name") or ""
                    slot["arguments"] += function.get("arguments") or ""
    end = time.time()
    return {"text": text, "thinking_chars": thinking, "calls": list(calls.values()), "finish": finish,
            "tokens": usage.get("completion_tokens"), "prompt_tokens": usage.get("prompt_tokens"),
            "latency": end - start, "ttft": (first or end) - start, "gen_s": (last or end) - (first or start)}


# ---------------------------------------------------------------- Hardware

class Monitor(threading.Thread):
    """Samples both GPUs, CPU and RAM once per second."""

    def __init__(self):
        super().__init__(daemon=True)
        self.samples, self.stop = [], threading.Event()
        self.expected, self.contended = None, {}  # backend under test, foreign models seen while testing it
        self.gpus = [line.split(", ") for line in self.smi("name,memory.total")]

    @staticmethod
    def smi(fields: str) -> list:
        out = subprocess.run(["nvidia-smi", f"--query-gpu={fields}", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True)
        return out.stdout.strip().splitlines()

    @staticmethod
    def cpu_times() -> tuple:
        values = [int(x) for x in Path("/proc/stat").read_text().split("\n", 1)[0].split()[1:9]]
        return sum(values), values[3] + values[4]

    def run(self):
        previous = self.cpu_times()
        while not self.stop.wait(1):
            expected = self.expected
            foreign = set(loaded()) - expected if expected else set()
            if foreign and expected is self.expected:
                self.contended.setdefault(id(expected), set()).update(foreign)
            gpus = [[float(x) if x.replace(".", "").isdigit() else 0.0 for x in line.split(", ")]
                    for line in self.smi("utilization.gpu,memory.used,power.draw,temperature.gpu")]
            now = self.cpu_times()
            total, idle = now[0] - previous[0], now[1] - previous[1]
            previous = now
            memory = dict(line.split(":") for line in Path("/proc/meminfo").read_text().splitlines())
            used = (int(memory["MemTotal"].split()[0]) - int(memory["MemAvailable"].split()[0])) / 1048576
            self.samples.append({"t": time.time(), "gpus": gpus, "cpu": 100 * (1 - idle / max(total, 1)), "ram": used})

    def window(self, start: float, end: float) -> dict:
        rows = [s for s in self.samples if start <= s["t"] <= end + 0.5] or self.samples[-1:]
        columns = list(zip(*(s["gpus"] for s in rows)))
        return {"gpu_util": [round(st.mean(g[0] for g in col)) for col in columns],
                "vram_peak_mb": [round(max(g[1] for g in col)) for col in columns],
                "power_w": [round(st.mean(g[2] for g in col)) for col in columns],
                "temp_max_c": [round(max(g[3] for g in col)) for col in columns],
                "cpu_util": round(st.mean(s["cpu"] for s in rows)), "ram_peak_gb": round(max(s["ram"] for s in rows), 1)}


def loaded() -> list:
    with urllib.request.urlopen(OLLAMA + "/api/ps", timeout=10) as response:
        return [m["name"] for m in json.load(response)["models"]]


def unload(names) -> None:
    """Unload only the models this run loaded, and wait until the memory is free."""
    for name in names:
        http(OLLAMA + "/api/generate", {"model": name, "keep_alive": 0}, 30).read()
    for _ in range(40):
        if not set(names) & set(loaded()):
            break
        time.sleep(0.25)
    time.sleep(1)


# ---------------------------------------------------------------- Suites

def chat_cases(vision: bool) -> list:
    data = json.loads((ROOT / "tasks" / "chat.json").read_text())
    cases = [dict(c, category=name) for name, items in data["categories"].items() for c in items]
    spec = json.loads((ROOT.parent / "datasets" / "decisions.json").read_text())["choice"]
    options = "\n".join(f"- {k}: {v}" for k, v in spec["criteria"].items())
    for c in [c for c in spec["cases"] if c["category"] != "ambiguous"][::3]:
        cases.append({"id": f"ticket-{c['id']}", "category": "classification",
                      "prompt": f"{spec['instructions']}\n{options}\nReply with only the team name.\n\nTicket: {c['text']}",
                      "check": {"type": "choice", "options": list(spec["criteria"]), "value": c["gold"]}})
    ledger = [f"{i:04d} | 2026-{i % 12 + 1:02d}-{i % 28 + 1:02d} | fornecedor {(i * 37) % 911:03d} | R$ {(i * 7919) % 9000 + 100},00"
              for i in range(1, 221)]
    for c in data["long_context"]:
        cases.append(dict(c, category="long_context", prompt="Registros:\n" + "\n".join(ledger) + "\n\n" + c["prompt"]))
    cases = [c for c in cases if vision or "image" not in c]
    # Interleave the categories, so a run cut by the budget still covers all of them
    groups = {}
    for c in cases:
        groups.setdefault(c["category"], []).append(c)
    ranked = [((i + 0.5) / len(g), c) for g in groups.values() for i, c in enumerate(g)]
    return [c for _, c in sorted(ranked, key=lambda x: x[0])]


def run_case(model: str, case: dict, tools: list, deadline: float) -> dict:
    import base64
    row = {"id": case["id"], "category": case["category"]}
    left = deadline - time.time()
    if left < 1:
        return {**row, "status": "not_run"}
    content = case["prompt"]
    if "image" in case:
        data = base64.b64encode((ROOT / "tasks" / case["image"]).read_bytes()).decode()
        content = [{"type": "text", "text": content}, {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{data}"}}]
    messages = [{"role": "system", "content": case["system"]}] if "system" in case else []
    messages.append({"role": "user", "content": content})
    try:
        answer = chat(model, messages, timeout=left, **({"tools": tools} if case["category"] == "tools" else {}))
    except (TimeoutError, OSError, RuntimeError, ValueError) as error:
        if time.time() >= deadline - 1:
            return {**row, "status": "not_run"}
        return {**row, "status": "error", "passed": False, "error": str(error)[:200]}
    passed, reason = check(case["check"], answer)
    status = "truncated" if answer["finish"] == "length" else "ok"
    return {**row, "status": status, "passed": passed and status == "ok", "reason": reason, "latency": round(answer["latency"], 2),
            "tokens": answer["tokens"], "prompt_tokens": answer["prompt_tokens"], "output": answer["text"][:300], "calls": answer["calls"]}


def suite_chat(model: str, info: dict, options, deadline: float) -> dict:
    tools = json.loads((ROOT / "tasks" / "chat.json").read_text())["tools"]
    cases = chat_cases(info["vision"])
    if options.quick:
        cases = cases[:12]
    with ThreadPoolExecutor(options.parallel) as pool:
        rows = list(pool.map(lambda c: run_case(model, c, tools, deadline), cases))
    return {"cases": rows}


def suite_decision(model: str, info: dict, options, deadline: float) -> dict:
    data = json.loads((ROOT.parent / "datasets" / "decisions.json").read_text())
    jobs = [(kind, c) for kind in ("choice", "noul") for c in data[kind]["cases"]]

    def one(job):
        kind, case = job
        row = {"id": case["id"], "category": case["category"]}
        if time.time() > deadline - 1:
            return {**row, "status": "not_run"}
        question = {"type": kind, "instructions": data[kind]["instructions"]}
        if kind == "choice":
            question["criteria"] = data[kind]["criteria"]
        try:
            result, seconds = post("/v1/systemone", {"model": model, "state": case["text"], "questions": {"q": question}},
                                   deadline - time.time())
            answer = result["answers"]["q"]
        except (OSError, KeyError, ValueError) as error:
            return {**row, "status": "error", "passed": False, "error": str(error)[:200]}
        if kind == "choice":
            predicted, confidence = answer["choice"], answer["confidence"]
        else:
            predicted, confidence = answer["noul"] > 0.5, max(answer["noul"], 1 - answer["noul"])
        return {**row, "status": "ok", "passed": str(predicted).lower() == str(case["gold"]).lower(),
                "confidence": round(confidence, 3), "latency": round(seconds, 3), "output": str(predicted)}

    with ThreadPoolExecutor(options.parallel) as pool:
        return {"cases": list(pool.map(one, jobs[::3] if options.quick else jobs))}


def suite_embedding(model: str, info: dict, options, deadline: float) -> dict:
    data = json.loads((ROOT.parent / "datasets" / "embeddings.json").read_text())
    docs, queries = data["documents"], data["queries"]

    def embed(texts):
        result, seconds = post("/v1/embeddings", {"model": model, "input": texts}, deadline - time.time())
        vectors = [d["embedding"] for d in sorted(result["data"], key=lambda d: d["index"])]
        norms = [math.sqrt(sum(x * x for x in v)) for v in vectors]
        return [[x / norm for x in v] for v, norm in zip(vectors, norms)], seconds

    doc_vectors, doc_seconds = embed([d["text"] for d in docs])
    query_vectors, _ = embed([q["text"] for q in queries])
    single = [post("/v1/embeddings", {"model": model, "input": [q["text"]]})[1] for q in queries[:8]]
    rows = []
    for query, vector in zip(queries, query_vectors):
        scores = {d["id"]: sum(a * b for a, b in zip(vector, dv)) for d, dv in zip(docs, doc_vectors)}
        rank = sorted(scores, key=scores.get, reverse=True).index(query["gold"]) + 1
        margin = scores[query["gold"]] - max(v for k, v in scores.items() if k != query["gold"])
        rows.append({"id": query["id"], "category": query["type"], "status": "ok", "passed": rank == 1, "rank": rank,
                     "margin": round(margin, 4)})
    return {"cases": rows, "dimensions": len(doc_vectors[0]), "docs_per_s": round(len(docs) / doc_seconds, 1),
            "query_ms": round(st.median(single) * 1000)}


SUITES = {"chat": suite_chat, "embedding": suite_embedding, "evaluation": suite_decision}


# ---------------------------------------------------------------- Run

def discover() -> dict:
    with http(GATEWAY + "/v1/model/info", timeout=20) as response:
        data = json.load(response)["data"]
    models = {}
    for m in data:
        info = m.get("model_info") or {}
        models[m["model_name"]] = {"mode": info.get("mode") or "chat", "vision": bool(info.get("supports_vision")),
                                   "backend": m["litellm_params"]["model"].split("/", 1)[-1]}
    return models


def speed_probe(model: str, info: dict, monitor: Monitor, idle: list) -> dict:
    """Cold load, then speed with the model alone on the server. The only source of the speed and hardware metrics."""
    start = time.time()
    if info["mode"] == "embedding":
        load = post("/v1/embeddings", {"model": model, "input": ["warm-up"]})[1]
    elif info["mode"] == "evaluation":
        load = post("/v1/systemone", {"model": model, "state": "warm-up", "questions": {"q": {"type": "noul", "instructions": "Is this a test?"}}})[1]
    else:
        load = chat(model, [{"role": "user", "content": "Say OK."}], max_tokens=1)["ttft"]
    result = {"load_s": round(load, 1)}
    if info["mode"] == "chat":
        prompt = [{"role": "user", "content": "Escreva um texto de 400 palavras sobre a história da eletricidade."}]
        begin = time.time()
        runs = [chat(model, prompt, max_tokens=200) for _ in range(2)]
        result.update(ttft_s=round(st.median(r["ttft"] for r in runs), 2),
                      tokens_per_s=round(st.median((r["tokens"] - 1) / r["gen_s"] for r in runs), 1))
        with ThreadPoolExecutor(4) as pool:  # does the server gain anything from simultaneous requests?
            burst = time.time()
            many = list(pool.map(lambda _: chat(model, prompt, max_tokens=100), range(4)))
            wall = time.time() - burst
        result["tokens_per_s_4_clients"] = round(sum(r["tokens"] for r in many) / wall, 1)
        hardware = monitor.window(begin, time.time())
        result["joules_per_token"] = round(sum(hardware["power_w"]) / result["tokens_per_s"], 2)
    else:
        time.sleep(1.2)
    result["hardware"] = monitor.window(start, time.time())
    result["vram_mb"] = [max(0, a - b) for a, b in zip(result["hardware"]["vram_peak_mb"], idle)]
    return result


def last_pace() -> dict:
    """Median chat latency per model over the previous runs of this machine (latest wins)."""
    pace = {}
    for path in sorted((ROOT / "results").glob("*.json")):
        for name, entry in json.loads(path.read_text())["models"].items():
            seconds = [c["latency"] for c in entry.get("cases", []) if c.get("latency")]
            if entry["mode"] == "chat" and seconds:
                pace[name] = st.median(seconds)
    return pace


def run(options) -> Path:
    models = discover()
    if options.models:
        wanted = options.models.split(",")
        unknown = set(wanted) - set(models)
        if unknown:
            sys.exit(f"Unknown models: {sorted(unknown)}. Served: {sorted(models)}")
        models = {k: models[k] for k in wanted}
    give_up = time.time() + options.wait
    while (busy := loaded()) and time.time() < give_up:
        time.sleep(5)
    if busy and not options.force:
        sys.exit(f"Ollama already has models loaded ({busy}): another client is using it. Pass --wait SECONDS, or --force.")
    monitor = Monitor()
    started = time.time()
    deadline = started + options.budget
    idle = [int(line) for line in monitor.smi("memory.used")]
    monitor.start()
    # Fast suites first, then the chat models from fast to slow (as measured by the last run), because
    # whatever a fast model does not spend goes to the slower ones.
    pace = last_pace()
    order = sorted(models, key=lambda m: (models[m]["mode"] == "chat", pace.get(m, 1e9), models[m]["backend"], m))
    results, previous = {}, None
    for i, name in enumerate(order):
        info = models[name]
        if previous and previous != info["backend"]:
            unload([previous])
        previous = info["backend"]
        begin = time.time()
        # A model may use all the time left, except a minimum reserved for each model still waiting
        share = max(begin + MIN_SECONDS, deadline - 10 - MIN_SECONDS * (len(order) - i - 1))
        entry = dict(info)
        monitor.expected = expected = {info["backend"]}
        try:
            entry["speed"] = speed_probe(name, info, monitor, idle)
            suite_start = time.time()
            entry.update(SUITES[info["mode"]](name, info, options, share))
            entry["suite_s"] = round(time.time() - suite_start, 1)
            entry["suite_hardware"] = monitor.window(suite_start, time.time())
        except (OSError, RuntimeError, KeyError, ValueError) as error:
            entry["error"] = str(error)[:300]
        monitor.expected = None
        entry["contended"] = sorted(monitor.contended.pop(id(expected), []))
        entry["total_s"] = round(time.time() - begin, 1)
        results[name] = entry
        rows = [c for c in entry.get("cases", []) if c["status"] != "not_run"]
        print(f"{name:<24} {sum(c['passed'] for c in rows)}/{len(rows)} of {len(entry.get('cases', []))}  {entry['total_s']}s"
              f"  {entry.get('error', '')}{' CONTENDED by ' + str(entry['contended']) if entry['contended'] else ''}", flush=True)
    unload([previous])
    monitor.stop.set()
    seconds = round(time.time() - started)
    payload = {"date": datetime.now().isoformat(timespec="seconds"), "seconds": seconds, "budget": options.budget,
               "quick": options.quick, "parallel": options.parallel, "gpus": monitor.gpus,
               "hardware": monitor.window(started, time.time()), "models": results}
    out = ROOT / "results" / f"{datetime.now():%Y%m%d-%H%M%S}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(payload, indent=1, ensure_ascii=False))
    out.with_suffix(".md").write_text(render(payload))
    print(f"{seconds}s total. Saved {out} and {out.with_suffix('.md').name}")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("run")
    p.add_argument("--models", help="comma-separated names (default: every model of the gateway)")
    p.add_argument("--quick", action="store_true", help="12 chat cases and a third of the decisions: a smoke test")
    p.add_argument("--budget", type=int, default=540, help="hard limit in seconds (default 540)")
    p.add_argument("--parallel", type=int, default=1, help="simultaneous requests per model")
    p.add_argument("--wait", type=int, default=0, help="seconds to wait for the other clients to finish (outside the budget)")
    p.add_argument("--force", action="store_true", help="run even if another client has models loaded")
    p = commands.add_parser("report")
    p.add_argument("file")
    p = commands.add_parser("compare")
    p.add_argument("before")
    p.add_argument("after")
    options = parser.parse_args()
    if options.command == "run":
        run(options)
    elif options.command == "report":
        print(render(json.loads(Path(options.file).read_text())))
    else:
        print(compare(*(json.loads(Path(f).read_text()) for f in (options.before, options.after))))


if __name__ == "__main__":
    main()
