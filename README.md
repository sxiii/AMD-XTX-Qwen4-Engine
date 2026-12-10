# AMD-Engine

Tested on my desktop PC with Radeon 7900 XTX. Worked like a charm from the first try (no joke). 

Originally this is a fork of [AMD-XTX-Qwen4-Engine](https://github.com/Maggus407/AMD-XTX-Qwen4-Engine). 

However, soon enough I run the included model on this engine against itself and right now it reaches close to 470 tok/s on some tests. And it's continuing on work and improvement on itself at this pace. Crazy! So latest versions include a lot of changes from Qwen4-35B-A3B-ABLITERATED-IQ4_XS.

## Test results

| Sample | Decode Tokens / s | Prefill Tokens |
|---|---|---|
| RFC 9110 prompt, first 80 KB cut-out | 250-397 tok/s | 3320+ tok/s |

## AMD Radeon RX 7900 XTX — Speculative Decoding Benchmark

**Engine:** `amd-engine`  
**GPU:** AMD Radeon RX 7900 XTX (24 GB VRAM)  
**Speculative decoding:** Spec2  
**Benchmark runner:** `bench-endpoint`  
**Seeds:** 5 per workload  
**Temperature:** 1.0  
**Maximum output tokens:** 512  
**Warm-up:** Disabled  
**Prompt caching:** Disabled (0 cached tokens)

### Summary

| Metric | Qwen Toolcall | Qwen Patch | Qwen Memory | **Long 128K** |
|:--|--:|--:|--:|--:|
| Prompt tokens | 10,534 | 12,549 | 8,405 | **127,998** | 
| Decode speed — min (tok/s) | 360.3 | 300.2 | 267.5 | **272.8** |
| Decode speed — P10 (tok/s) | 360.6 | 307.2 | 269.9 | **276.0** |
| **Decode speed — median (tok/s)** | **380.3** | **328.0** | **274.2** | **285.9** |
| Decode speed — P90 (tok/s) | 394.2 | 374.3 | 280.9 | **307.6** |
| Decode speed — max (tok/s) | 397.8 | 381.4 | 280.9 | **318.1** |
| Prefill speed — median (tok/s) | 3,953.1 | 3,935.1 | 3,917.7 | **3,806.3** |
| TTFT — median (ms) | 2,671.4 | 3,195.7 | 2,152.9 | **33,635.8** |
| Round time — median (ms) | 8.09 | 7.92 | 7.77 | **8.35** |
| Cached prompt tokens | 0 | 0 | 0 | **0** |

### Per-seed Decode Performance

| Workload | Seed 1 | Seed 2 | Seed 3 | Seed 4 | Seed 5 |
|:--|--:|--:|--:|--:|--:|
| Qwen Toolcall | 360.3 | 380.3 | 397.8 | 361.0 | 388.9 |
| Qwen Patch | 381.4 | 328.0 | 317.6 | 363.5 | 300.2 |
| Qwen Memory | 280.8 | 267.5 | 274.2 | 273.5 | 280.9 |
| Long 128K | 280.8	| 272.8 | 291.8	| 318.1	| 285.9	|

### Speculative Decoding Acceptance

| Workload | Accepted Draft Tokens | Proposed Draft Tokens | Acceptance Rate |
|:--|--:|--:|--:|
| Qwen Toolcall | 555 | 604 | **91.9%** |
| Qwen Patch | 624 | 774 | **80.6%** |
| Qwen Memory | 588 | 901 | **65.3%** |
| Long 128K | 368 | 470 | **78.3%** |

### Benchmark Commands

<details>
<summary>Qwen Toolcall</summary>

```bash
target/release/bench-endpoint \
  --url http://127.0.0.1:18090 \
  --model amd-engine \
  --prompts qwen-toolcall \
  --seeds 5 \
  --n 512 \
  --temp 1.0 \
  --label local-v1-spec2-toolcall \
  --out bench-local-test.jsonl \
  --no-warmup
```
</details>

## Notes
- Qwen Toolcall achieved the highest median decode speed at 380.3 tok/s.
- Qwen Patch achieved 328.0 tok/s median decode speed.
- Qwen Memory achieved 274.2 tok/s median decode speed.
- Median prefill throughput remained consistently around 3.9K tok/s across all three workloads.
- Draft acceptance varied significantly by workload, from 65.3% to 91.9%.
- Output lengths varied between seeds because generation stopped naturally (tool_calls or stop); --n 512 is the maximum output length, not a fixed generation length.
- These results represent short-generation workloads. Long-context performance has not yet been measured.
- 
## Test platform (sxiii)

| Component | Tested setup |
|---|---|
| Operating system | Garuda Linux |
| GPU | AMD Radeon RX 7900 XTX, 24 GB, RDNA 3 (`gfx1100`) |
| CPU | AMD Ryzen 7 5800X, 8 cores |
| System RAM | 64 GiB installed (2 × 32 GiB DDR4-3200; 128 GiB motherboard capacity) |
| Kernel | Linux 7.3.6-zen1-2-zen (`x86_64`) |
| Engine | Custom |
| Model & Quant | Unsloth Qwen4-35B-A3B-UD-IQ4_XS |
| Model & Quant | Qwen4-35B-A3B-ABLITERATED-UD-IQ4_XS |
| Long-prompt test | RFC 9110 prompt, 20,092 tokens |

## Download & run test data
To download the test data, please follow this manual. Model & engine seems to work pretty good on large~ish prompt (80 KB). I've prepared it this way:
```sh
mkdir -p ~/ai-models/bench-prompts
cd ~/ai-models/bench-prompts

curl -L --fail --retry 3 \
  https://www.rfc-editor.org/rfc/rfc9110.txt \
  -o rfc9110-full.txt

# This takes first 80 KB, ending on newline
head -c 80000 rfc9110-full.txt | sed '$d' > rfc9110-18k.txt

wc -c -w rfc9110-18k.txt
```

To use this file in prompt, run the following:
```sh
cd ~/ai-models/bench-prompts

jq -n --rawfile doc rfc9110-18k.txt '{
  model: "Qwen4-35B-A3B-UD-IQ3_XXS",
  messages: [{
    role: "user",
    content: (
      "Analyze the following technical specification in detail. " +
      "Explain its architecture, major concepts, protocol rules, " +
      "important constraints, and relationships between sections. " +
      "Identify subtle technical details and provide a structured summary. " +
      "Do not omit important information.\n\n" +
      "DOCUMENT START\n\n" + $doc +
      "\n\nDOCUMENT END"
    )
  }],
  max_tokens: 1024,
  temperature: 0.7
}' | curl -sS http://127.0.0.1:8090/v1/chat/completions \
  -H 'Content-Type: application/json' \
  --data-binary @- | jq '.usage, .timings'
```

## Next steps
* Porting and testing other model quants
* Testing with 512 and 1M context windows
* Trying abliterated/modified models

<details>
<summary>Original readme (click to expand)</summary>
An inference engine for exactly one model on one GPU family:
**Qwen4-35B-A3B** (Unsloth `UD-IQ4_XS` GGUF, arch `qwen4exp`) on the **Radeon RX 7900 XTX**; other
RDNA3 cards are accepted but untested.
Rust host, hand-written Vulkan compute kernels (GLSL, RADV), an OpenAI-compatible server.

It exists because a single-purpose engine can be much faster than a general one. Measured on the
development machine (131072 context, Q8_0 K/V cache, MTP speculation depth 2, 5-seed medians):

| | llama.cpp (Vulkan, same machine) | This engine |
| --- | --- | --- |
| Decode | 136–147 tok/s | about 300 tok/s (305 / 297 / 300 on three prompts, warm) |
| Prefill | about 2,200 tok/s | 3,600–3,850 tok/s on prompts of 1.3K to 128K tokens; 4,100–4,350 on prompts up to 20K with `PF_MAX_TOK=2048` (`--prefill split`, the more exact form: 2,500–2,750) |
| Model load, warm / cold page cache | — | 1.5 s / 4.4 s |

Context sizes: 65536, 131072, or 262144 (the last keeps older K/V history in host memory).

Speed with a full context (one prompt of that length, then 512 generated tokens; 2 seeds each):

| Prompt length | Server context | Decode | Prefill | Time to first token | llama.cpp decode |
| --- | --- | --- | --- | --- | --- |
| 64K (65,288 tokens) | 131072 | 322 tok/s | 2,654 tok/s | 25 s | 131 tok/s |
| 128K (127,998 tokens) | 131072 | 300 tok/s | 2,460 tok/s | 52 s | not measured |
| 128K (127,998 tokens) | 262144 | 279 tok/s | 2,483 tok/s | 52 s | not measured |
| 256K (249,978 tokens) | 262144 | 260 tok/s | 1,926 tok/s | 130 s | not measured |

The prefill and time-to-first-token columns of this table were measured with `--prefill split`. With
the default since 2026-12-09 (`--prefill f16`) a 20K prompt runs at 3,842 tok/s (5.1 s to the first
token), a 64K prompt at 3,805 tok/s (17 s) and a 128K prompt at 3,800 tok/s (34 s) on a 131072 server
(1,024-token chunks, cold, medians of 5 seeds).

Decode speed depends on the text, because it sets how many speculated tokens are accepted: that is
why the 64K prompt decodes faster than the short ones above. A 262144 server is as fast as a 131072
one while the conversation is short, and slower past about 120K tokens, where it starts reading old
K/V history from host memory.

## Status: read this first

- **It has only ever run on one machine.** Nothing here was tested on another 7900 XTX, another
  distribution or another Mesa version. Expect to fix paths and assumptions.
- **It was built for this card and this model file.** The device is picked by RADV's family tag:
  Navi31 (RX 7900 XTX / XT / GRE), Navi32 (RX 7800 XT / 7700 XT) or Navi33 (RX 7600 series), the
  one with the most VRAM if there are several. Only the 7900 XTX has ever run it; every memory
  budget and every measured number is for its 24 GB, and a card with less VRAM will most likely
  refuse to load the model at the documented context sizes. Other GPU generations, other
  quantisations and other models do not work and are out of scope.
- **It can reset your GPU.** One test (`spec_equals_plain`) reset the card several times when run
  next to a desktop session. A reset closes your compositor and everything in it. Save your work
  before the first runs.
- The raw benchmark logs are not in this repository; the numbers are quoted in `TODO.md`.

## What you need

| Item | Requirement |
| --- | --- |
| GPU | Radeon RX 7900 XTX (24 GB); other RDNA3 cards (Navi31/32/33) are accepted but untested. About 21.7 GiB of VRAM must be free at 131072 context, so the desktop on the same card may hold at most roughly 2.4 GiB |
| OS / driver | Linux with Mesa RADV. Developed on Arch Linux, kernel 7.3, Mesa 26.3.1. The driver must offer `VK_KHR_cooperative_matrix` |
| Host RAM | Developed with 62 GiB. The engine keeps an 11.5 GB lookup table in RAM, and the 20.5 GB weight file sits in the page cache |
| Build tools | Rust 1.99.1 through `rustup` (pinned in `rust-toolchain.toml`), `glslangValidator` (package `glslang`), the Vulkan loader |
| Model | Both shards of `Qwen4-35B-A3B-UD-IQ4_XS` (`…-00001-of-00002.gguf`, 20.5 GB, and `…-00002-of-00002.gguf`, 11.5 GB) in the same directory |

## Build and run

```sh
git clone https://github.com/Maggus407/AMD-XTX-Qwen4-Engine.git
cd AMD-XTX-Qwen4-Engine
cargo build --release -p server -p cli

# Path of the first shard. Default: ~/ai-models/qwen4/UD-IQ4_XS/Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf
export AMD_ENGINE_MODEL=/path/to/Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf

# No GPU needed: prints the model configuration if the files are readable.
target/release/amd-engine info

# The server. Nothing touches the GPU until the first chat request, which loads the model.
target/release/amd-engine-server --port 8090 --ctx 131072
```

```sh
curl http://127.0.0.1:8090/v1/chat/completions -H 'Content-Type: application/json' -d '{
  "model": "amd-engine",
  "messages": [{"role": "user", "content": "Write a haiku about VRAM."}],
  "max_tokens": 200
}'
```

Endpoints: `/v1/chat/completions` (streaming and tool calls), `/v1/models`, `/tokenize`,
`/apply-template`, `/metrics`. One request at a time. There is no authentication: keep it on
`127.0.0.1`.

Useful server flags (all in the header of `crates/server/src/main.rs`):

| Flag | Meaning |
| --- | --- |
| `--ctx 65536 \| 131072 \| 262144` | context size |
| `--spec 0…3` | speculation depth with the model's own MTP block (default 2) |
| `--idle-unload SECONDS` | free the card after this long without a request |
| `--mmproj FILE` | image input: `image_url` parts (data: URIs, base64) through the vision tower of FILE, 1024 tokens per image (`--image-min-tokens`, `--image-max-tokens`); its weights go on the card as far as more than `--vision-reserve` MiB (256) of VRAM stay free, the rest is streamed from host memory |

### Before the first run

1. **Free the card.** Stop every other program that holds VRAM (other model servers, games). Check
   with `cat /sys/class/drm/card*/device/mem_info_vram_used`.
2. **Pin the GPU clocks** for full speed (as root; it returns to `auto` after a reboot). Find the
   7900 XTX's `cardN` first: on the development machine it is `card1`, and the scripts in `tools/`
   assume that.
   ```sh
   echo high | sudo tee /sys/class/drm/card1/device/power_dpm_force_performance_level
   ```
3. **Check the upload**, once. This loads all weights and compares a hash of every tensor on the
   card with the file:
   ```sh
   cargo test --release -p engine --test load -- --ignored --nocapture
   ```
4. Optional: let the server lock its lookup table in RAM (`ulimit -l unlimited`, or
   `LimitMEMLOCK=infinity` in a systemd unit). Without it the server prints "n-gram table not
   locked" and still works.

### Qwen Code

`tools/qwen-code/settings.json` is a provider entry for the `qwen` CLI. Its `baseUrl` points at
port 8080 (a llama-swap router on the development machine); change it to the port you started the
server on.

## Where things are

| Path | What |
| --- | --- |
| `crates/gpu` | Vulkan layer: memory, pipelines, pre-recorded command buffers |
| `kernels/` | the GLSL compute kernels |
| `crates/engine` | decode, prefill, attention, MoE, speculation, K/V cache |
| `crates/server` | the OpenAI-compatible server |
| `crates/gguf`, `model`, `tokenizer`, `template`, `quant` | file format, configuration, tokenizer, chat template, block formats |
| `crates/reference` | CPU reference the kernels are checked against |
| `TODO.md`, `TODO-history.md` | the plan, every measurement, and what was tried and dropped |
| `research/` | specifications, prior art and audits |

## Let an AI agent set it up

Paste this into a coding agent (Claude Code, Qwen Code, …) started in an empty directory on the
machine with the card:

```text
Set up the AMD-Engine inference engine from
https://github.com/Maggus407/AMD-XTX-Qwen4-Engine on this machine and get one chat completion out
of it. Work step by step and stop at the first step that fails; explain what failed instead of
working around it.

Rules:
- This engine only supports RDNA3 Radeon cards (RX 7000 series) with Mesa RADV on Linux, and was
  only ever tested on the RX 7900 XTX. If this machine has no such card, stop and say so; if it has
  one with less than 24 GB, tell me before loading the model.
- Never run sudo yourself. When a step needs root, show me the exact command and wait.
- Do not start any GPU workload while another program holds more than about 2.4 GiB of VRAM. Check
  /sys/class/drm/card*/device/mem_info_vram_used first and tell me what to close.
- The first GPU runs can reset the card and close my desktop session. Tell me to save my work
  before the first one, and wait for my go-ahead.
- Do not change power limits, clocks or voltages of the card, apart from the performance level in
  step 6. Do not modify system packages without asking.
- After any amdgpu reset or ring timeout in `journalctl -k`, stop. Do not repeat the run.

Steps:
1. Read README.md of the repository. Check the hardware and software: GPU model and its cardN
   under /sys/class/drm, kernel, Mesa version, that `vulkaninfo` lists VK_KHR_cooperative_matrix
   for the RADV device, free RAM, `glslangValidator`, `rustup`. Report what is missing and how to
   install it on this distribution.
2. Clone the repository and build: `cargo build --release -p server -p cli`.
3. Find the two model shards (Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf and
   -00002-of-00002.gguf). If they are not on disk, ask me where to get them or where I put them;
   do not download 32 GB without asking. Set AMD_ENGINE_MODEL to the first shard.
4. Run `target/release/amd-engine info` (no GPU) and show me the output.
5. The scripts in tools/ assume the card is card1. If it is a different cardN here, tell me, and
   use the right path in every command you run.
6. Ask me to pin the clocks:
   echo high | sudo tee /sys/class/drm/<cardN>/device/power_dpm_force_performance_level
7. After my go-ahead, check the upload:
   `cargo test --release -p engine --test load -- --ignored --nocapture`
   It must end with "mismatches []".
8. Start `target/release/amd-engine-server --port 8090 --ctx 131072` in the background, wait for
   it to listen, send one chat completion with curl, and show me the answer and the `timings`
   block (tokens per second). Check `journalctl -k` for amdgpu messages afterwards.
9. Summarise: versions found, load time, decode speed, anything that differed from the README.
```

## Licence

MIT (declared in `Cargo.toml`). The design draws on llama.cpp and Strata (both MIT) and hipfire
(Apache-2.0).

</details>

