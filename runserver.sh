pkill -f amd-engine-server 2>/dev/null; sleep 2

export AMD_ENGINE_MODEL=$HOME/ai-models/qwen4/UD-IQ4_XS/Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf
cat "${AMD_ENGINE_MODEL%-00001-of-00002.gguf}-00002-of-00002.gguf" >/dev/null
export PF_F16=f16 PF_TRACE=1 KV_Q8=1
unset PF_EXACT PF_ATTN_WMMA PF_MOE_MV PF_DENSE_CORRECTION PF_EXPERT_CORRECTION PF_MTP_BATCH PF_INT2 PF_INT2_OFF

out=bench/results/DC2-$(date +%Y%m%d-%H%M%S); mkdir -p "$out"
port=18090; url=http://127.0.0.1:$port
server=target/release/amd-engine-server

for pmt in 2048 1024; do
  PF_MAX_TOK=$pmt "$server" --port "$port" --ctx 262144 --kv q8 --spec 2 \
      --margins 0.5,1 --prefill f16 --mtp-tail 0 \
      --round-log "$out/dc2.rounds.jsonl" >"$out/dc2.server.log" 2>&1 &
  pid=$!
  for _ in $(seq 1 60); do
    curl --fail --silent --max-time 1 "$url/v1/models" >/dev/null && { echo "served prefill chunk PF_MAX_TOK=$pmt" | tee -a "$out/server-args.txt"; break; }
    kill -0 "$pid" 2>/dev/null || break
    sleep 1
  done
  curl --fail --silent --max-time 1 "$url/v1/models" >/dev/null && break
  kill "$pid" 2>/dev/null; wait "$pid" 2>/dev/null; sleep 4
done

python3 tools/agent-replay.py --url "$url" --out "$out" --seed 1 2>&1 | tee "$out/replay.runner.log"
