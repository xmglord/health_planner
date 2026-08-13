#!/usr/bin/env bash
#
# Phase 1, task 1 — what survives continuous load.
#
# bench.sh measures a cooled GPU answering one request at a time: the ceiling.
# That is the wrong number for a service that answers requests all day. This
# script holds the GPU under continuous generation and records the decay, so the
# difference between burst and steady state is a measured curve rather than an
# assumption.
#
# The result feeds a decision larger than model choice: whether an always-on
# development host can serve inference at all, or whether the thermal envelope
# pushes production toward the hosted API.
#
# Usage: ./sustained.sh <model> [num_ctx] [duration_s] [out.csv]

set -euo pipefail

HOST="${OLLAMA_HOST:-http://127.0.0.1:11434}"
PROMPT_FILE="$(dirname "$0")/prompt_extraction.txt"
MODEL="${1:?usage: sustained.sh <model> [num_ctx] [duration_s] [out.csv]}"
CTX="${2:-8192}"
DURATION="${3:-300}"
OUT="${4:-$(dirname "$0")/sustained_${MODEL//[:\/]/_}.csv}"
COOL_C="${COOL_C:-62}"
NUM_PREDICT=200

gpu() { nvidia-smi --query-gpu="$1" --format=csv,noheader,nounits | head -1 | tr -d ' '; }

curl -s "$HOST/api/generate" -d "$(jq -n --arg m "$MODEL" '{model:$m,keep_alive:0}')" >/dev/null 2>&1 || true
while [ "$(gpu temperature.gpu)" -gt "$COOL_C" ]; do sleep 15; done

# Warm the model so the first recorded sample is inference, not load.
curl -s --max-time 900 "$HOST/api/generate" \
  -d "$(jq -n --arg m "$MODEL" --rawfile p "$PROMPT_FILE" --argjson c "$CTX" \
        '{model:$m,prompt:$p,stream:false,format:"json",think:false,options:{num_ctx:$c,num_predict:8,temperature:0,seed:42}}')" >/dev/null

echo "elapsed_s,gen_tokens,gen_tok_s,temp_c,sm_clock_mhz,power_w" | tee "$OUT"

start="$(date +%s)"
while [ $(( $(date +%s) - start )) -lt "$DURATION" ]; do
  run="$(curl -s --max-time 900 "$HOST/api/generate" \
    -d "$(jq -n --arg m "$MODEL" --rawfile p "$PROMPT_FILE" --argjson c "$CTX" --argjson n "$NUM_PREDICT" \
          '{model:$m,prompt:$p,stream:false,format:"json",think:false,options:{num_ctx:$c,num_predict:$n,temperature:0,seed:42}}')" \
    2>/dev/null || echo '{}')"
  echo "$(( $(date +%s) - start )),$(echo "$run" | jq -r '.eval_count // 0'),$(echo "$run" | jq -r '((.eval_count // 0)/(((.eval_duration // 1)/1e9)))|floor'),$(gpu temperature.gpu),$(gpu clocks.sm),$(gpu power.draw)" | tee -a "$OUT"
done

curl -s "$HOST/api/generate" -d "$(jq -n --arg m "$MODEL" '{model:$m,keep_alive:0}')" >/dev/null 2>&1 || true
echo "Results written to $OUT" >&2
