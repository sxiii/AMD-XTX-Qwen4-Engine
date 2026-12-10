#!/usr/bin/env bash
#export AMD_ENGINE_MODEL=$HOME/ai-models/qwen4/UD-IQ4_XS/Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf
#target/release/amd-engine info
#target/release/amd-engine-server --port 8090 --ctx 131072

set -euo pipefail

# Путь к OBLITERATED shard 1
MODEL_DIR="$HOME/ai-models/Qwen4-35B-A3B-OBLITERATED/UD-IQ4_XS"

# Путь к оригинальному shard 2 (Engram)
STOCK_SHARD2="$HOME/ai-models/UD-IQ4_XS/Qwen4-35B-A3B-UD-IQ4_XS-00002-of-00002.gguf"

# Временная папка с правильными именами обоих файлов
RUN_DIR="$HOME/.cache/qwen4-obliterated"

mkdir -p "$RUN_DIR"

ln -sfn \
  "$MODEL_DIR/Qwen4-35B-A3B-OBLITERATED-UD-IQ4_XS-00001-of-00002.gguf" \
  "$RUN_DIR/Qwen4-35B-A3B-OBLITERATED-UD-IQ4_XS-00001-of-00002.gguf"

ln -sfn \
  "$STOCK_SHARD2" \
  "$RUN_DIR/Qwen4-35B-A3B-OBLITERATED-UD-IQ4_XS-00002-of-00002.gguf"

export AMD_ENGINE_MODEL="$RUN_DIR/Qwen4-35B-A3B-OBLITERATED-UD-IQ4_XS-00001-of-00002.gguf"

exec "$HOME/ai-models/AMD-XTX-Qwen4-Engine/target/release/amd-engine-server" \
  --port 18090 \
  --ctx 131072 \
  --kv q8 \
  --spec 2 \
  --margins 0.5,1
