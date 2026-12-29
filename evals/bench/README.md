# Model benchmark

Compares every model served by the LiteLLM gateway (quality, speed and hardware use) in **under 10 minutes**, to answer three questions: which model is best, which one is worth using, and where does each one fail. The latest results are in [REPORT.md](REPORT.md).

It complements the DeepEval suites in the [parent folder](../README.md): there is no judge model and nothing to install (Python 3.10+, standard library only). Every answer is checked by code, so a run costs only the time of the models themselves.

## Setup

The benchmark uses its own LiteLLM user, `evals`, so its requests and tokens are separate from the other clients in the LiteLLM UI. Create it once with the master key, and put the returned `key` in `evals/.env` as `BENCH_API_KEY`:

```sh
curl http://localhost:4000/user/new -H "Authorization: Bearer $LITELLM_MASTER_KEY" -H 'Content-Type: application/json' \
  -d '{"user_id": "evals", "user_alias": "evals", "user_role": "internal_user", "key_alias": "evals"}'
```

## Run

Run it on the GPU host (it reads `nvidia-smi` and `/proc`):

```sh
cd evals/bench
python3 bench.py run                              # every model, at most 9 minutes
python3 bench.py run --models gemma4:12b,tev1:4b  # some models
python3 bench.py run --quick --budget 120         # smoke test, not for choosing a model
python3 bench.py compare results/A.json results/B.json
```

Each run writes `results/<date>.json` (every answer) and `.md` (the report). `results/` is git-ignored. New models need no configuration: they are read from the gateway, and `mode` in `modules/litellm/models.yaml` selects the suite.

The run stops if Ollama already has a model loaded, because another client would distort the speed of both. `--wait 600` waits up to 10 minutes for it to finish (outside the budget), and `--force` runs anyway.

## What runs

| Model type (LiteLLM `mode`) | Suite | Cases |
|---|---|---|
| `chat` | [tasks/chat.json](tasks/chat.json), mostly in Portuguese: reasoning, instructions, JSON extraction, tool calls, RAG (with questions the context does not answer), knowledge, plus tickets to classify and a 220-line record list (long context) | 43, and 3 images for vision models |
| `evaluation` (decision) | [../datasets/decisions.json](../datasets/decisions.json): ticket routing and yes/no | 36 |
| `embedding` | [../datasets/embeddings.json](../datasets/embeddings.json): retrieval, English and Portuguese | 54 queries, 50 documents |

Every model goes through the same steps, one model at a time:

1. **Speed probe**, with the model alone: cold load, two fixed generations, then four simultaneous requests.
2. **Suite**, one request at a time, temperature 0, seed 42, at most 1024 output tokens (thinking included).

Models run from fast to slow (by the previous run's latency). Each one can use all the time left except 75 s reserved for each model still waiting. The categories are interleaved, so a model cut by the budget has still seen a mix of them.

## Metrics

**Quality**

| Metric | Definition | Read it as |
|---|---|---|
| Passed | Answers accepted by [checks.py](checks.py). A wrong format, an empty or a truncated answer is a failure | |
| Quality | Mean of the pass rates of the categories, 0–100, without vision | Each category weighs the same |
| 95% CI | Wilson interval of the pass rate | Overlapping intervals: probably no real difference |
| Coverage | Cases answered before the time ran out | Under 80% the model is not ranked |
| p (paired) | Exact sign test on the cases where only one of the two models passed | Under 0.05: unlikely to be luck |
| Truncated | Answers that hit the 1024-token limit | Thinking that does not end |
| Right when sure | Decision models: accuracy among answers with confidence ≥ 0.8, and their share | Can the unsure ones go to a better model? |
| Hit@1, MRR | Embeddings: right document first; mean of 1/rank | |
| Mean margin | Similarity of the right document minus the best wrong one | Compare one model with itself, not across models |

**Speed and hardware**

| Metric | Definition |
|---|---|
| p50, p95 | Seconds per suite answer, thinking included. What a user waits |
| Load | First answer with the model out of memory |
| TTFT | Time to the first token, thinking tokens included |
| Tokens/s | Generation speed after the first token |
| Tokens/s, 4 clients | Total speed with four simultaneous requests. Close to Tokens/s: the server queues them |
| J/token | Power of all GPUs (idle ones included) divided by Tokens/s |
| VRAM per GPU | Peak minus what was in use before the run, from `nvidia-smi`. Two values above zero: the model is split, which is slower. Ollama's `/api/ps` under-reports some models |
| Whole run | GPU use, power and temperature; CPU and RAM of the host, sampled every second |

## How to choose a model

1. Ignore models under 80% coverage: they are too slow for the budget. Test one alone with `--models` to learn more.
2. Take the best quality. Models within 5 points of it are a tie, and the report picks the fastest of them (p50).
3. Read the category table for *your* use: a model that is bad at `tools` is out for agents, whatever its total.
4. Check the paired p-value before replacing a model in use.
5. Check VRAM: two models that do not fit together reload on every switch.

## Limits of the benchmark

- **Small.** Five cases per category show a weakness, not a precise rate. Only big differences between models are significant.
- **Easy for the best models.** When a model passes almost everything, add harder cases.
- **Not covered:** writing quality, long conversations, code generation, contexts above about 8K tokens.
- **Other clients.** The report flags a model when *another* model was loaded during its test. It cannot see a client that uses the *same* model.
- **Hardware is what the host sees.** On a virtual machine, the hypervisor's own load is not included.

To add a case, edit `tasks/chat.json`. It needs one verifiable answer and one of the check types in `checks.py`. Results before and after a change of cases are compared only on the shared case ids, so give a changed case a new id.
