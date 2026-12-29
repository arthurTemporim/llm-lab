"""Turn a results JSON into a markdown report, and compare two runs. Metrics are defined in README.md."""
import math
import statistics as st
from collections import defaultdict

MIN_COVERAGE = 80  # % of the cases a model must answer in time to be ranked
CLOSE = 5  # points: models this close to the best are a tie, and the fastest one wins


def wilson(passed: int, total: int) -> tuple:
    """95% confidence interval of a pass rate, in points."""
    if not total:
        return 0, 100
    z, p = 1.96, passed / total
    centre = (p + z * z / (2 * total)) / (1 + z * z / total)
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / (1 + z * z / total)
    return round(100 * (centre - half)), round(100 * (centre + half))


def sign_test(wins: int, losses: int) -> float:
    """Exact two-sided sign test on the cases where the two sides disagree."""
    n = wins + losses
    if not n:
        return 1.0
    return min(1.0, 2 * sum(math.comb(n, k) for k in range(min(wins, losses) + 1)) / 2 ** n)


def answered(entry: dict) -> list:
    return [c for c in entry.get("cases", []) if c["status"] != "not_run"]


def by_category(entry: dict) -> dict:
    groups = defaultdict(list)
    for c in answered(entry):
        groups[c["category"]].append(c["passed"])
    return groups


def score(entry: dict) -> dict:
    """Quality is the mean of the category pass rates (vision apart, as few models have it)."""
    rows = [c for c in answered(entry) if c["category"] != "vision"]
    planned = [c for c in entry.get("cases", []) if c["category"] != "vision"]
    rates = [st.mean(v) for k, v in by_category(entry).items() if k != "vision"]
    passed = sum(c["passed"] for c in rows)
    latencies = sorted(c["latency"] for c in rows if c.get("latency") is not None)
    return {"quality": round(100 * st.mean(rates)) if rates else 0, "passed": passed, "total": len(rows),
            "ci": wilson(passed, len(rows)), "coverage": round(100 * len(rows) / len(planned)) if planned else 0,
            "p50": st.median(latencies) if latencies else None,
            "p95": latencies[max(0, math.ceil(0.95 * len(latencies)) - 1)] if latencies else None,
            "truncated": sum(c["status"] == "truncated" for c in rows), "errors": sum(c["status"] == "error" for c in rows)}


def sec(value):
    return None if value is None else f"{value:.2f}" if value < 1 else f"{value:.1f}"


def table(header: list, rows: list) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    return "\n".join(lines + ["| " + " | ".join("–" if v is None else str(v) for v in row) + " |" for row in rows])


def render(run: dict) -> str:
    out = [f"# Benchmark {run['date']}", "",
           f"{run['seconds']} s of a {run['budget']} s budget, {run['parallel']} request(s) at a time per model"
           + (", QUICK run (do not use to choose a model)" if run["quick"] else "") + ". Metrics: [README](README.md)."]
    contended = [n for n, e in run["models"].items() if e.get("contended")]
    if contended:
        out.append(f"\n> Another client used Ollama while these were tested: {', '.join(contended)}. "
                   "Their speed and coverage are not valid: run them again with `--models`.")
    groups = defaultdict(dict)
    for name, entry in run["models"].items():
        groups[entry["mode"]][name] = (entry, score(entry))

    if groups["chat"]:
        chat = dict(sorted(groups["chat"].items(), key=lambda x: (x[1][1]["coverage"] < MIN_COVERAGE, -x[1][1]["quality"])))
        full = {n: v for n, v in chat.items() if v[1]["coverage"] >= MIN_COVERAGE}
        partial = [n for n in chat if n not in full]
        best = max(full or chat, key=lambda n: chat[n][1]["quality"])
        if full:
            close = [n for n in full if full[n][1]["quality"] >= full[best][1]["quality"] - CLOSE]
            fast = min(close, key=lambda n: full[n][1]["p50"] or 1e9)
            verdict = f"Best quality: **{best}**. Pick (fastest within {CLOSE} points of it): **{fast}**."
        else:
            verdict = "No model answered enough cases to be ranked."
        out += ["", "## Chat", "", verdict, ""]
        if partial:
            out += [f"Not ranked, under {MIN_COVERAGE}% of the cases answered in time: {', '.join(partial)}.", ""]
        out.append(table(["Model", "Quality", "Passed", "95% CI", "Coverage", "p50 s", "p95 s", "Truncated", "Errors"],
                         [[n, s["quality"], f"{s['passed']}/{s['total']}", f"{s['ci'][0]}–{s['ci'][1]}", f"{s['coverage']}%",
                           sec(s["p50"]), sec(s["p95"]), s["truncated"], s["errors"]] for n, (_, s) in chat.items()]))
        categories = sorted({k for e, _ in chat.values() for k in by_category(e)}, key=lambda k: (k == "vision", k))
        out += ["", "Passed by category:", "", table(["Category", *chat], [
            [k, *(f"{sum(g[k])}/{len(g[k])}" if k in g else None for g in (by_category(e) for e, _ in chat.values()))]
            for k in categories])]
        reference = {c["id"]: c["passed"] for c in answered(chat[best][0])}
        rows = []
        for n, (e, _) in chat.items():
            if n != best:
                pairs = [(c["passed"], reference[c["id"]]) for c in answered(e) if c["id"] in reference]
                wins, losses = sum(a and not b for a, b in pairs), sum(b and not a for a, b in pairs)
                rows.append([n, wins, losses, f"{sign_test(wins, losses):.3f}"])
        if rows:
            out += ["", f"Same cases, against {best} (p < 0.05 means the difference is unlikely to be luck):", "",
                    table(["Model", "Only it passed", f"Only {best} passed", "p"], rows)]

    if groups["evaluation"]:
        rows = []
        for n, (e, s) in groups["evaluation"].items():
            sure = [c for c in answered(e) if c.get("confidence", 0) >= 0.8]
            rows.append([n, f"{s['passed']}/{s['total']}", f"{s['ci'][0]}–{s['ci'][1]}", f"{sum(c['passed'] for c in sure)}/{len(sure)}",
                         f"{round(100 * len(sure) / max(1, s['total']))}%", sec(s["p50"]), sec(s["p95"])])
        out += ["", "## Decision", "", table(["Model", "Right", "95% CI", "Right when sure (≥ 0.8)", "Share sure", "p50 s", "p95 s"], rows)]

    if groups["embedding"]:
        rows = []
        for n, (e, s) in groups["embedding"].items():
            cases = answered(e)
            if cases:
                rows.append([n, e["dimensions"], f"{s['passed']}/{s['total']}", f"{st.mean(1 / c['rank'] for c in cases):.3f}",
                             f"{st.mean(c['margin'] for c in cases):.3f}", e["query_ms"], e["docs_per_s"]])
        out += ["", "## Embedding", "", table(["Model", "Dims", "Hit@1", "MRR", "Mean margin", "Query ms", "Docs/s"], rows)]

    rows = []
    for n, e in run["models"].items():
        p = e.get("speed") or {}
        hardware = p.get("hardware") or {}
        rows.append([n, p.get("load_s"), p.get("ttft_s"), p.get("tokens_per_s"), p.get("tokens_per_s_4_clients"), p.get("joules_per_token"),
                     " + ".join(f"{v / 1024:.1f}" for v in p.get("vram_mb", [])), " / ".join(map(str, hardware.get("temp_max_c", []))), e["total_s"]])
    out += ["", "## Speed and hardware (each model alone)", "",
            table(["Model", "Load s", "TTFT s", "Tokens/s", "Tokens/s, 4 clients", "J/token", "VRAM GB per GPU", "Max °C per GPU", "Total s"], rows)]
    h = run["hardware"]
    out += ["", "Whole run: " + "; ".join(
        f"{g[0]} {u}% busy, peak {v / 1024:.1f} of {int(g[1]) / 1024:.1f} GB, {w} W, max {t} °C"
        for g, u, v, w, t in zip(run["gpus"], h["gpu_util"], h["vram_peak_mb"], h["power_w"], h["temp_max_c"]))
        + f"; CPU {h['cpu_util']}%, RAM peak {h['ram_peak_gb']} GB."]

    out += ["", "## Failures", ""]
    for n, e in run["models"].items():
        if e.get("error"):
            out.append(f"- **{n}**: did not run: {e['error']}")
        bad = [c for c in answered(e) if not c["passed"]]
        if bad:
            out.append(f"- **{n}** ({len(bad)}): " + ", ".join(
                c["id"] + (f" ({c['status']})" if c["status"] != "ok" else "") for c in bad))
    return "\n".join(out) + "\n"


def compare(a: dict, b: dict) -> str:
    out = [f"# {a['date']} → {b['date']}", ""]
    rows, notes = [], []
    for n in b["models"]:
        if n not in a["models"]:
            continue
        x, y = ({c["id"]: c["passed"] for c in answered(r["models"][n])} for r in (a, b))
        shared = [i for i in y if i in x]
        fixed, broken = [i for i in shared if y[i] and not x[i]], [i for i in shared if x[i] and not y[i]]
        rows.append([n, score(a["models"][n])["quality"], score(b["models"][n])["quality"], len(shared), len(fixed), len(broken),
                     f"{sign_test(len(fixed), len(broken)):.3f}", a["models"][n]["total_s"], b["models"][n]["total_s"]])
        if fixed or broken:
            notes.append(f"- **{n}**: now passes {fixed or 'none'}; now fails {broken or 'none'}")
    out.append(table(["Model", "Quality before", "after", "Shared cases", "Now pass", "Now fail", "p", "Seconds before", "after"], rows))
    return "\n".join(out + [""] + notes) + "\n"
