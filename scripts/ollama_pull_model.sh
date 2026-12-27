#!/usr/bin/env bash
# Ex:
# ./ollama_pull_model.sh

# "<model> <size in GB>" per line. Size = disk, as reported by Ollama.
# nimble, nimble-v3, nemotron-3.5-decision and tev1 are decision models (use /v1/systemone, not chat).
# bonsai-2.5:27b is not here: the hf.co tag :Q2_0 resolves to the PQ2_0 file, which Ollama cannot
# load. Download Ternary-Bonsai-2.5-27B-Q2_0.gguf and import it (renderer qwen3.8, parser qwen3.5).
# nemotron-3.5-decision:8b reads each prompt in one batch: with the default num_batch (512) longer prompts
# fail with a context length error. Set num_batch 4096 and num_ctx 8192 on it; a new pull resets them.
models=(
"llama3.2:3b 2.0"
"gemma4:12b 8.0"
"tev1:4b 4.6"
"qwen3-embedding:8b 4.7"
"embeddinggemma-2:740m 1.3"
"qwen3-vl:8b 6.2"
"nimble:9b 9.5"
"nimble:9b-q4_K_M 5.6"
"nimble-v3:9b-q4_K_M 5.6"
"nemotron-3.5-decision:8b 8.9"
"gemma4:12b-it-qat 7.2"
"qwen3.5:9b 6.6"
)
stream=false
url="http://localhost:11434"

total=$(printf '%s\n' "${models[@]}" | awk '{s+=$2} END {printf "%.1f", s}')
echo "Models to pull: ${#models[@]}, total $total GB (less for models already pulled)"

for entry in "${models[@]}"; do
  read -r model_name size <<< "$entry"
  echo "Pulling model: $model_name ($size GB) from $url"
  curl "$url/api/pull" -d "{\"name\":\"$model_name\", \"stream\":$stream}"
  echo ""
done

echo "Total listed: $total GB"
echo "Listing current local models on $url"
curl "$url/api/tags"

