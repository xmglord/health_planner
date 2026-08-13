#!/usr/bin/env bash
#
# Phase 1, task 1 — capacity and throughput probe for local inference on a
# 6 GB RTX 3060 Laptop.
#
# Per (model, context length) it answers:
#   1. Does the whole model stay on the GPU, or does Ollama spill layers to CPU?
#   2. How much VRAM does it actually take?
#   3. How fast does it run on a workload shaped like the real one?
#
# Three things this script does that a naive benchmark does not, each because
# the naive version was tried first and produced numbers that were wrong:
#
#   Spilling is read from /api/ps (size vs size_vram), never inferred from
#   timings. Partial CPU offload is the failure mode this project cannot afford
#   and it must be observed directly.
#
#   Each cell discards two calls before measuring. A single call after loading a
#   model reported prompt-eval speeds up to 200x too low (30 tok/s where the
#   steady state is ~6000), and one warm-up call did not clear it.
#
#   Each cell waits for the GPU to cool below COOL_C first. Without it, the GPU
#   reaches 88 C and the driver drops the SM clock from 2100 MHz to 247 MHz,
#   an 8.5x cut. An uncooled run measures the heatsink, not the model, and the
#   penalty accumulates down the table so row order decides the winner. Die
#   temperature and clock are recorded per cell so any residual effect stays
#   visible in the data instead of living in someone's memory.
#
# Burst numbers are the ceiling, not the steady state. See sustained.sh for what
# survives continuous load.
#
# Usage: ./bench.sh [results.csv]
#   MODELS / CONTEXTS / COOL_C can be overridden from the environment.

set -euo pipefail

HOST="${OLLAMA_HOST:-http://127.0.0.1:11434}"
PROMPT_FILE="$(dirname "$0")/prompt_extraction.txt"
OUT="${1:-$(dirname "$0")/results.csv}"

read -r -a MODELS <<<"${MODELS:-qwen3:4b gemma3:4b}"
read -r -a CONTEXTS <<<"${CONTEXTS:-4096 8192 16384 32768}"
COOL_C="${COOL_C:-62}"
COOL_TIMEOUT_S="${COOL_TIMEOUT_S:-420}"
NUM_PREDICT=200
REPS=3

gpu() { nvidia-smi --query-gpu="$1" --format=csv,noheader,nounits | head -1 | tr -d ' '; }

# Waits for the die to drop below COOL_C so the cell starts from a comparable
# thermal state. Gives up after COOL_TIMEOUT_S; the recorded temperature then
# shows the cell ran hot rather than silently pretending it did not.
cool_down() {
  local waited=0
  while [ "$(gpu temperature.gpu)" -gt "$COOL_C" ] && [ "$waited" -lt "$COOL_TIMEOUT_S" ]; do
    sleep 15
    waited=$((waited + 15))
  done
  echo "$waited"
}

unload_all() {
  local m
  for m in "${MODELS[@]}"; do
    curl -s "$HOST/api/generate" -d "$(jq -n --arg m "$m" '{model:$m,keep_alive:0}')" >/dev/null 2>&1 || true
  done
  sleep 2
}

# Deterministic sampling: this probe measures capacity and speed, not answer
# quality, and run-to-run variance would only add noise.
#
# think=false matters more than it looks. Reasoning models default to emitting a
# thinking block, which on this workload spends the whole token budget before
# producing any JSON — mapping free text to database entries needs no chain of
# thought. Left on, the comparison would measure reasoning verbosity instead of
# extraction throughput. A model that rejects the field is recorded as think=n/a
# rather than silently compared against the others.
THINK_MODE="off"
generate() {
  local model="$1" ctx="$2" n="$3" body
  body="$(curl -s --max-time 900 "$HOST/api/generate" \
    -d "$(jq -n --arg m "$model" --rawfile p "$PROMPT_FILE" --argjson ctx "$ctx" --argjson n "$n" \
          '{model:$m, prompt:$p, stream:false, format:"json", think:false,
            options:{num_ctx:$ctx, num_predict:$n, temperature:0, seed:42}}')" \
    2>/dev/null || echo '{}')"
  if [ -n "$(echo "$body" | jq -r '.error // empty')" ]; then
    THINK_MODE="n/a"
    body="$(curl -s --max-time 900 "$HOST/api/generate" \
      -d "$(jq -n --arg m "$model" --rawfile p "$PROMPT_FILE" --argjson ctx "$ctx" --argjson n "$n" \
            '{model:$m, prompt:$p, stream:false, format:"json",
              options:{num_ctx:$ctx, num_predict:$n, temperature:0, seed:42}}')" \
      2>/dev/null || echo '{}')"
  fi
  printf '%s' "$body"
}

rate() { jq -r "((.$1 // 0) / (((.$2 // 1) / 1e9))) | floor"; }
median() { printf '%s\n' "$@" | grep -v '^$' | sort -n | awk '{a[NR]=$1} END{ if (NR==0) print "NA"; else printf "%.0f", (NR%2 ? a[(NR+1)/2] : (a[NR/2]+a[NR/2+1])/2) }'; }

echo "model,num_ctx,status,think,gpu_resident_pct,size_mib,size_vram_mib,ctx_reported,vram_smi_delta_mib,temp_start_c,temp_end_c,sm_clock_mhz,cooldown_s,prompt_tokens,prompt_tok_s_med,gen_tokens,gen_tok_s_med,response_chars" | tee "$OUT"

for model in "${MODELS[@]}"; do
  for ctx in "${CONTEXTS[@]}"; do
    unload_all
    cooled="$(cool_down)"
    temp_start="$(gpu temperature.gpu)"
    base_vram="$(gpu memory.used)"
    THINK_MODE="off"

    first="$(generate "$model" "$ctx" 8)"
    if [ -z "$(echo "$first" | jq -r '.model // empty')" ]; then
      err="$(echo "$first" | jq -r '.error // "no response"' | tr ',\n' '; ')"
      echo "$model,$ctx,LOAD_FAILED,$THINK_MODE,,,,,,$temp_start,,,$cooled,,,,,\"$err\"" | tee -a "$OUT"
      continue
    fi
    generate "$model" "$ctx" "$NUM_PREDICT" >/dev/null

    ps_json="$(curl -s "$HOST/api/ps" | jq --arg m "$model" '.models[] | select(.model==$m or .name==$m)')"
    size="$(echo "$ps_json" | jq -r '.size // 0')"
    size_vram="$(echo "$ps_json" | jq -r '.size_vram // 0')"
    ctx_reported="$(echo "$ps_json" | jq -r '.context_length // "NA"')"
    smi_vram="$(gpu memory.used)"

    p_rates=(); g_rates=(); p_tok=0; g_tok=0; resp_chars=0
    for _ in $(seq 1 "$REPS"); do
      run="$(generate "$model" "$ctx" "$NUM_PREDICT")"
      p_rates+=("$(echo "$run" | rate prompt_eval_count prompt_eval_duration)")
      g_rates+=("$(echo "$run" | rate eval_count eval_duration)")
      p_tok="$(echo "$run" | jq -r '.prompt_eval_count // 0')"
      g_tok="$(echo "$run" | jq -r '.eval_count // 0')"
      resp_chars="$(echo "$run" | jq -r '.response // "" | length')"
    done

    status="OK"
    if awk -v v="$size_vram" -v s="$size" 'BEGIN{exit !(s>0 && v<s)}'; then
      status="SPILLED_TO_CPU"
    fi

    printf '%s,%s,%s,%s,%.2f,%.0f,%.0f,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s\n' \
      "$model" "$ctx" "$status" "$THINK_MODE" \
      "$(awk -v v="$size_vram" -v s="$size" 'BEGIN{print (s>0? v*100/s : 0)}')" \
      "$(awk -v s="$size" 'BEGIN{print s/1048576}')" \
      "$(awk -v s="$size_vram" 'BEGIN{print s/1048576}')" \
      "$ctx_reported" "$((smi_vram - base_vram))" \
      "$temp_start" "$(gpu temperature.gpu)" "$(gpu clocks.sm)" "$cooled" \
      "$p_tok" "$(median "${p_rates[@]}")" "$g_tok" "$(median "${g_rates[@]}")" "$resp_chars" | tee -a "$OUT"
  done
done

unload_all
echo "Results written to $OUT" >&2
