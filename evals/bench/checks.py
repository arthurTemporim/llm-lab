"""Deterministic checks: every answer is scored by code, never by another model."""
import json
import re


def numbers(text: str) -> list:
    """Numbers in Brazilian (1.234,56) or English (1,234.56) notation."""
    found = []
    for raw in re.findall(r"-?\d[\d.,]*", text):
        raw = raw.rstrip(".,")
        if "," in raw and "." in raw:
            decimal = max(raw.rfind(","), raw.rfind("."))
            raw = re.sub(r"[.,]", "", raw[:decimal]) + "." + raw[decimal + 1:]
        elif raw.count(",") == 1 and len(raw.split(",")[1]) != 3:
            raw = raw.replace(",", ".")
        elif raw.count(".") != 1 or (len(raw.split(".")[1]) == 3 and not raw.startswith("0.")):
            raw = re.sub(r"[.,]", "", raw)
        found.append(float(raw))
    return found


def parse_json(text: str):
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    return json.loads(text)


def same(got, want) -> bool:
    if isinstance(want, dict):
        return isinstance(got, dict) and set(got) == set(want) and all(same(got[k], v) for k, v in want.items())
    if isinstance(want, list):
        return isinstance(got, list) and len(got) == len(want) and all(same(g, w) for g, w in zip(got, want))
    if isinstance(want, bool) or want is None:
        return got is want
    if isinstance(want, (int, float)):
        return isinstance(got, (int, float)) and not isinstance(got, bool) and abs(got - want) < 0.005
    return isinstance(got, str) and got.strip().casefold() == want.casefold()


def argument_ok(got, want) -> bool:
    if isinstance(want, dict) and "contains" in want:
        return isinstance(got, str) and want["contains"] in got.casefold()
    return same(got, want)


def check_tools(want: list, calls: list) -> tuple:
    if len(calls) != len(want):
        return False, f"{len(calls)} calls, expected {len(want)}"
    left = list(calls)
    for expected in want:
        for call in left:
            try:
                arguments = json.loads(call["arguments"] or "{}")
            except ValueError:
                return False, "arguments are not JSON"
            if call["name"] == expected["name"] and all(
                    argument_ok(arguments.get(k), v) for k, v in expected["arguments"].items()):
                left.remove(call)
                break
        else:
            return False, f"no matching call to {expected['name']}"
    return True, ""


def check(spec: dict, answer: dict) -> tuple:
    """Return (passed, reason)."""
    text, kind = answer["text"].strip(), spec["type"]
    if kind == "tools":
        return check_tools(spec["calls"], answer["calls"])
    if not text:
        return False, "empty answer"
    if kind == "number":  # the last number is the final answer
        found = numbers(text)
        ok = bool(found) and abs(found[-1] - spec["value"]) <= spec.get("tolerance", 0.005)
        return ok, "" if ok else f"expected {spec['value']}, got {found[-1:] or 'no number'}"
    if kind == "exact":
        ok = re.sub(r"\s+", " ", text) == spec["value"]
    elif kind == "regex":
        ok = re.search(spec["value"], text, re.I | re.S) is not None
    elif kind == "json":
        try:
            ok = same(parse_json(text), spec["value"])
        except ValueError:
            return False, "invalid JSON"
    elif kind == "choice":
        found = [o for o in spec["options"] if re.search(rf"\b{o}\b", text, re.I)]
        ok = found == [spec["value"]]
    elif kind == "bullets":
        lines = [line for line in text.splitlines() if line.strip()]
        ok = (len(lines) == spec["count"] and all(line.startswith("- ") for line in lines)
              and all(len(line[2:].split()) <= spec["max_words"] for line in lines))
    elif kind == "sentence":
        sentences = [s for s in re.split(r"(?<=[.!?])\s+", text) if s]
        ok = (len(sentences) == 1 and len(text.split()) >= 5
              and not any(re.search(rf"\b{w}", text, re.I) for w in spec["forbidden"]))
    else:
        raise ValueError(f"unknown check {kind}")
    return ok, "" if ok else f"failed {kind}"
