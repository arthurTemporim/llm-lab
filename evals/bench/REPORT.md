# Model benchmark results

- **Date:** 2026-12-27
- **Setup:** LiteLLM v1.115.1, Ollama 0.40.26 (default settings, 16K context), RTX 3060 12 GB + Tesla P4 8 GB
- **Method and metric definitions:** [README.md](README.md). Raw data of the main run: [baseline.json](baseline.json)

## Conclusions

| Use | Pick | Why | Limits |
|---|---|---|---|
| Quality first (reasoning, agents, documents) | `gemma4:12b` | 42/43, and 3/3 images | Thinks before answering: p50 3.4 s, p95 11.7 s. Once it thought until the token limit and gave no answer |
| Interactive chat, extraction, classification | `gemma4:12b-chat` (same weights, no thinking) | 38/43 at p50 0.45 s, about 8× faster | Slips in arithmetic and in combining facts from a context (`pumps`, `weekday`, `rag-combine`, `rag-exception`). Invents a value when a tool argument is missing |
| Classification with confidence | `tev1:4b` | 32/36 at 0.14 s; 30/30 when confidence ≥ 0.8 (83% of the cases) | Wrong only on ambiguous tickets: send the unsure ones to `gemma4:12b` |
| Embeddings | `embeddinggemma-2:740m` | Same 53/54 as `qwen3-embedding:8b`, with 1.5 GB instead of 5.4 GB and 2.4× the documents per second | The test is easy for both: it does not prove they are equal on long or specialised documents |

Not recommended here:

- **`llama3.2:3b`**: fast (0.24 s, 120 tokens/s) but 18/43. Weak at reasoning (1/8), tools (1/5) and long context (0/3); it sends numbers as text in tool calls and calls tools when it should not. The difference to `gemma4:12b` is significant (p < 0.001).
- **`qwen3-vl:8b`**: too slow for the budget. Alone, it answered 36 of 46 cases in 9 minutes and passed 27; `gemma4:12b` passed 35 of the same 36 (p = 0.008). Seven of its nine failures are thinking that hit the 1024-token limit with no answer, so a higher limit could raise its score, at 27 s or more per answer. It has no advantage over `gemma4:12b` in images either (2/2 against 3/3).
- **`nimble:9b`**: 33/36 against 32/36 for `tev1:4b` is one case. It is split across both GPUs (9.5 GB), takes 21 s to load and is about 2× slower.

`gemma4:12b` against `gemma4:12b-chat` is **not** statistically settled (5 cases against 1, p = 0.22). The five it wins are all reasoning, RAG or tools, which is why the recommendation depends on the use.

## Hardware

- **The RTX 3060 does almost all the work:** 53% busy on average, against 2% for the P4. Peaks: 9.2 of 12 GB, 78 °C. The CPU (19%) and RAM (14.8 GB) are not limits.
- **Simultaneous requests to one model gain nothing.** Four clients get the same total speed as one (`gemma4:12b-chat` 54 against 57 tokens/s, `llama3.2:3b` 112 against 120): Ollama answers one at a time by default. `OLLAMA_NUM_PARALLEL` would change that and use more VRAM; it was not tested.
- **The two GPUs do work in parallel.** With `llama3.2:3b` generating on the P4, `gemma4:12b-chat` on the 3060 kept its speed (58.8 against 58.9 tokens/s). The P4 runs `llama3.2:3b` at 49 tokens/s, 40% of the 3060. `tev1:4b` and the embedding models also fit there.
- **Do not use `gemma4:12b` and `qwen3-vl:8b` together.** They do not fit: Ollama moved part of qwen to the CPU and one short answer took 2 min 20 s.

## The three iterations

| | 1 | 2 | 3 |
|---|---|---|---|
| Seconds (limit 540) | 535 | 535 | 534 |
| Coverage: `gemma4:12b` / `-chat` / `llama3.2` / `qwen3-vl` | 11% / 28% / 100% / 11% | 20% / 100% / 100% / 17% | **100% / 100% / 100%** / 7% |
| Requests at a time | 1 | 2 | 1 |

1. **Baseline.** Not usable: too little coverage, and another client loaded `gemma4:12b` in the middle, unnoticed.
2. **Tests and metrics.** Flags models tested while another client is active; ranks only models with enough coverage; two unclear cases fixed and three redundant ones removed. Two requests at a time only added queueing to the latency.
3. **Time and parallelism.** Back to one request, so latency is real. Fixed a bug in the benchmark itself that wasted about 90 s on the embedding similarity. Models now run from fast to slow with a reserved minimum. Thinking capped at 1024 tokens (was 1500), and ambiguous tickets left out of the chat suite. Running small models on the P4 in parallel was measured and rejected: it would save under 30 s and distort their latency.

Between runs 2 and 3, no case answered in both changed its result.

## Main run

534 s of a 540 s budget, 1 request(s) at a time per model. Metrics: [README](README.md).

### Chat

Best quality: **gemma4:12b**. Pick (fastest within 5 points of it): **gemma4:12b**.

Not ranked, under 80% of the cases answered in time: qwen3-vl:8b.

| Model | Quality | Passed | 95% CI | Coverage | p50 s | p95 s | Truncated | Errors |
|---|---|---|---|---|---|---|---|---|
| gemma4:12b | 98 | 42/43 | 88–100 | 100% | 3.4 | 11.7 | 1 | 0 |
| gemma4:12b-chat | 89 | 38/43 | 76–95 | 100% | 0.45 | 1.9 | 0 | 0 |
| llama3.2:3b | 40 | 18/43 | 28–57 | 100% | 0.24 | 1.0 | 0 | 0 |
| qwen3-vl:8b | 100 | 3/3 | 44–100 | 7% | 13.9 | 27.7 | 0 | 0 |

Passed by category:

| Category | gemma4:12b | gemma4:12b-chat | llama3.2:3b | qwen3-vl:8b |
|---|---|---|---|---|
| classification | 8/8 | 8/8 | 6/8 | 1/1 |
| extraction | 5/5 | 5/5 | 2/5 | – |
| instructions | 4/5 | 5/5 | 2/5 | 1/1 |
| knowledge | 4/4 | 4/4 | 2/4 | – |
| long_context | 3/3 | 3/3 | 0/3 | – |
| rag | 5/5 | 3/5 | 4/5 | – |
| reasoning | 8/8 | 6/8 | 1/8 | 1/1 |
| tools | 5/5 | 4/5 | 1/5 | – |
| vision | 3/3 | 3/3 | – | – |

Same cases, against gemma4:12b (p < 0.05 means the difference is unlikely to be luck):

| Model | Only it passed | Only gemma4:12b passed | p |
|---|---|---|---|
| gemma4:12b-chat | 1 | 5 | 0.219 |
| llama3.2:3b | 1 | 25 | 0.000 |
| qwen3-vl:8b | 0 | 0 | 1.000 |

### Decision

| Model | Right | 95% CI | Right when sure (≥ 0.8) | Share sure | p50 s | p95 s |
|---|---|---|---|---|---|---|
| nimble:9b | 33/36 | 78–97 | 31/31 | 86% | 0.33 | 1.2 |
| tev1:4b | 32/36 | 75–96 | 30/30 | 83% | 0.14 | 0.48 |

### Embedding

| Model | Dims | Hit@1 | MRR | Mean margin | Query ms | Docs/s |
|---|---|---|---|---|---|---|
| embeddinggemma-2:740m | 768 | 53/54 | 0.991 | 0.081 | 87 | 37.7 |
| qwen3-embedding:8b | 4096 | 53/54 | 0.991 | 0.192 | 120 | 15.5 |

### Speed and hardware (each model alone)

| Model | Load s | TTFT s | Tokens/s | Tokens/s, 4 clients | J/token | VRAM GB per GPU | Max °C per GPU | Total s |
|---|---|---|---|---|---|---|---|---|
| embeddinggemma-2:740m | 7.8 | – | – | – | – | 1.5 + 0.0 | 46 / 63 | 12.5 |
| nimble:9b | 20.7 | – | – | – | – | 5.5 + 4.0 | 49 / 62 | 36.7 |
| qwen3-embedding:8b | 14.3 | – | – | – | – | 5.4 + 0.0 | 51 / 66 | 23.9 |
| tev1:4b | 12.2 | – | – | – | – | 5.4 + 0.0 | 54 / 61 | 19.5 |
| llama3.2:3b | 3.9 | 0.12 | 119.5 | 112.3 | 1.35 | 3.9 + 0.1 | 67 / 59 | 26.7 |
| gemma4:12b-chat | 24.7 | 0.25 | 57.1 | 53.8 | 2.84 | 8.9 + 0.1 | 70 / 56 | 75.9 |
| gemma4:12b | 0.4 | 0.27 | 68.6 | 61.6 | 2.41 | 9.0 + 0.0 | 74 / 50 | 211.1 |
| qwen3-vl:8b | 17.2 | 0.17 | 38.2 | 38.1 | 3.61 | 8.8 + 0.0 | 71 / 48 | 94.7 |

Whole run: NVIDIA GeForce RTX 3060 53% busy, peak 9.2 of 12.0 GB, 114 W, max 78 °C; Tesla P4 2% busy, peak 4.0 of 7.5 GB, 12 W, max 67 °C; CPU 19%, RAM peak 14.8 GB.

### Failures

- **embeddinggemma-2:740m** (1): h01
- **nimble:9b** (3): c10, c21, n07
- **qwen3-embedding:8b** (1): h01
- **tev1:4b** (4): c10, c21, c22, n07
- **llama3.2:3b** (25): discount, invoice, tool-expense, rag-combine, dom-casmurro, needle, pumps, ticket-c04, months, statement, tool-search, weekday, tool-none, needle-supplier, ages, compound, system-format, brick, needle-absent, lgpd, csv, relative-date, tool-missing-info, decimals, ticket-c26
- **gemma4:12b-chat** (5): rag-combine, pumps, rag-exception, weekday, tool-missing-info
- **gemma4:12b** (1): forbidden (truncated)

## `qwen3-vl:8b` alone

535 s of a 540 s budget, 1 request(s) at a time per model. Metrics: [README](README.md).

### Chat

No model answered enough cases to be ranked.

Not ranked, under 80% of the cases answered in time: qwen3-vl:8b.

| Model | Quality | Passed | 95% CI | Coverage | p50 s | p95 s | Truncated | Errors |
|---|---|---|---|---|---|---|---|---|
| qwen3-vl:8b | 69 | 25/34 | 57–85 | 79% | 10.6 | 27.4 | 7 | 0 |

Passed by category:

| Category | qwen3-vl:8b |
|---|---|
| classification | 6/6 |
| extraction | 1/4 |
| instructions | 1/4 |
| knowledge | 2/3 |
| long_context | 1/2 |
| rag | 4/4 |
| reasoning | 6/7 |
| tools | 4/4 |
| vision | 2/2 |

### Speed and hardware (each model alone)

| Model | Load s | TTFT s | Tokens/s | Tokens/s, 4 clients | J/token | VRAM GB per GPU | Max °C per GPU | Total s |
|---|---|---|---|---|---|---|---|---|
| qwen3-vl:8b | 5.7 | 0.16 | 38.0 | 38.2 | 3.58 | 8.8 + 0.0 | 68 / 61 | 530.0 |

Whole run: NVIDIA GeForce RTX 3060 58% busy, peak 9.1 of 12.0 GB, 131 W, max 77 °C; Tesla P4 0% busy, peak 0.0 of 7.5 GB, 8 W, max 61 °C; CPU 43%, RAM peak 9.6 GB.

### Failures

- **qwen3-vl:8b** (9): invoice (truncated), dom-casmurro, needle (truncated), months (truncated), statement (truncated), weekday, forbidden (truncated), system-format (truncated), inspection (truncated)
