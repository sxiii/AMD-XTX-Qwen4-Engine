#!/usr/bin/env bash
# TODO F27: the --mtp-tail sweep — MTP cells for the last k prompt positions only.
#
# One fresh server per k (131072 ctx, Q8_0, --spec 2 --margins 0.5,1, the serving config), the B7
# serve workloads copy,long,reason,long80k at the runner's defaults (seeds 1-5, 512 tokens, temp 1.0).
# What lands per k: acceptance (accepted / drafted) per workload, decode and prompt tok/s — the card
# half of F27 (todo/2026-12-09-prefill.md). The restore cases (cancel -> resume inside the skipped
# range; a second turn from the pin) are tested after the sweep, not here.
# MTP_TAIL_KS="0 1024 ..." overrides the k list (default: 0 1024 2048 4096 8192; 0 = off, the full
# MTP pass, the reference row). Needs: llama-swap down (`llm down`), VRAM holding only the desktop.
set -euo pipefail
# The idle daemon may suspend the machine after 30 idle minutes: hold an idle and sleep inhibitor for the run.
if [[ -z ${AMD_ENGINE_INHIBIT:-} ]] && command -v systemd-inhibit >/dev/null; then
    AMD_ENGINE_INHIBIT=1 exec systemd-inhibit --what=idle:sleep --who="${0##*/}" --why="GPU benchmark" "$0" "$@"
fi
cd "$(dirname "$0")/.."

gpu=/sys/class/drm/card1/device
vram_mib=$(($(<"$gpu/mem_info_vram_used") / 1048576))
if systemctl --user is-active --quiet llama-swap.service; then
    echo "llama-swap is running: \`llm down\` first." >&2
    exit 1
fi
if ((vram_mib > 3072)); then
    echo "VRAM holds $vram_mib MiB: more than the desktop. Free the card first." >&2
    exit 1
fi
level_before=$(<"$gpu/power_dpm_force_performance_level")
if [[ $level_before != high ]]; then
    systemctl start amdgpu-perf-high.service
fi
restore_level() {
    if [[ $level_before != high ]]; then
        systemctl stop amdgpu-perf-high.service || true
    fi
}

export AMD_ENGINE_MODEL=${AMD_ENGINE_MODEL:-$HOME/ai-models/qwen4/UD-IQ4_XS/Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf}
# the flag carries the tail; no PF_MTP_TAIL in the environment to override it
unset PF_MAX_TOK PF_F16 PF_EXACT PF_ATTN_WMMA PF_MOE_MV
unset PF_DENSE_CORRECTION PF_EXPERT_CORRECTION PF_MTP_BATCH PF_INT2 PF_INT2_OFF PF_MTP_TAIL
out=bench/results/mtp-tail-$(date +%Y%m%d-%H%M%S)
mkdir "$out"
echo "Writing results to $out (desktop VRAM $vram_mib MiB, level $level_before before)"
start=$(date +%s)

cargo build --offline --release -p server -p benchrun --bin amd-engine-server --bin bench-endpoint
target=${CARGO_TARGET_DIR:-target}
server=$target/release/amd-engine-server
runner=$target/release/bench-endpoint
sha256sum "$server" "$runner" > "$out/binaries.sha256"
echo "Warming the PLE shard in the host file cache"
cat "${AMD_ENGINE_MODEL%-00001-of-00002.gguf}-00002-of-00002.gguf" >/dev/null

declare -A tokens=([reason]=410 [copy]=1328 [long]=20043 [long80k]=65288)
prompts=copy,long,reason,long80k
counts=1328,20043,410,65288

port=${MTP_TAIL_PORT:-18090}
url=http://127.0.0.1:$port
pid=
stop_server() {
    if [[ -n $pid ]]; then
        kill "$pid" 2>/dev/null || true
        wait "$pid" 2>/dev/null || true
        pid=
    fi
}
trap 'stop_server; restore_level' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

for k in ${MTP_TAIL_KS:-0 1024 2048 4096 8192}; do
    name=mtp-tail-k$k
    echo "== k = $k" | tee -a "$out/server-args.txt"
    echo "  --spec 2 --margins 0.5,1 --mtp-tail $k" >> "$out/server-args.txt"
    if curl --silent --max-time 1 "$url/v1/models" >/dev/null; then
        echo "$url is already in use" >&2
        exit 1
    fi
    "$server" --port "$port" --ctx 131072 --kv q8 --spec 2 --margins 0.5,1 \
        --mtp-tail "$k" > "$out/$name.server.log" 2>&1 &
    pid=$!
    ok=
    for ((attempt = 0; attempt < 30; attempt++)); do
        kill -0 "$pid" || break
        if curl --fail --silent --max-time 1 "$url/v1/models" >/dev/null; then
            ok=1
            break
        fi
        sleep 1
    done
    if [[ -z $ok ]]; then
        echo "Server did not start at k = $k. See $out/$name.server.log" >&2
        exit 1
    fi
    "$runner" --url "$url" --prompts "$prompts" --expect-prompt-tokens "$counts" \
        --label "mtp-tail k=$k" --out "$out/$name.jsonl" 2>&1 | tee "$out/$name.runner.log"
    stop_server
    sleep 4
done

echo "Kernel amdgpu messages during the run:"
journalctl -k --since "@$start" --no-pager 2>/dev/null | grep -i amdgpu | tee "$out/kernel.log" || echo "none"
echo "Done in $(($(date +%s) - start)) s: $out"