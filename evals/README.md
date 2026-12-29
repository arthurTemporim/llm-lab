# Model evals

[bench/](bench/README.md) compares every model served by the LiteLLM gateway (quality, speed and hardware use) in under 10 minutes, with nothing to install. Results: [bench/REPORT.md](bench/REPORT.md).

## Layout

```text
bench/        the benchmark: runner, checks, chat tasks, report and baseline
datasets/     decisions.json (ticket routing, yes/no) and embeddings.json (retrieval), used by bench
example.env   template of evals/.env
```

`evals/.env` is created by `make configure` / `make init` from `example.env`, with `LITELLM_BASE_URL` set to the local gateway. Add `BENCH_API_KEY` by hand (see [bench/README.md](bench/README.md#setup)). `.env` is git-ignored.
