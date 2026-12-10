#!/usr/bin/env python3
"""TODO DC2: one agent session driven 8K -> 250K tokens against a served Qwen4 server.

    tools/agent-replay.py --url http://127.0.0.1:8080 --out DIR [--seed 1]

Qwen Code's system prompt + 10 tools (`bench/workloads/qwen-toolcall.json`), scripted assistant turns
with tool_calls, tool results cut from `long` / `long80k` / `long250k` (1-3 per turn, read_file median
~7K characters), fixed seed. Every turn records the client-side TTFT (time to the first `data:` event)
beside the server's `ttft_ms` and asserts `prompt_tokens == prompt_n + cache_n`. Blocks, each a fresh
session on the same server (restart the server between blocks for clean per-block stats):
  A  append-only, max_tokens 1: grow with ~8K appends to 64K / 128K / 200K / 241.5K, sweep appends
     {16, 256, 2K, 8K, 30K} at each marker; fit TTFT = a(D) + b(D) * n per depth band
  B  decode probes (512 tokens) at 64K / 128K / 200K / 245K + one 4,096-token decode at 245K
  C  build to ~200K; for edit sizes {1K, 10K, 50K}: send original -> edited (the segment e tokens
     before the end replaced by different filler) -> original again (DC9 re-reads)
  D  compact at ~222K (system + tools + the recent ~8K tokens kept) and regrow past 104,448,
     recording tier flips per turn (DC8)
Rows go to `DIR/replay.jsonl`, the summary table to `DIR/summary.txt`. Standard library only.
"""

import argparse
import json
import os
import random
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORKLOADS = os.path.join(ROOT, "bench", "workloads")
SWEEP = (16, 256, 2048, 8192, 30_000)  # Block A append sizes at every depth marker, in tokens
CAP = 261_500                          # ctx is 262144; keep headroom for the reply tokens


def load(name):
    with open(os.path.join(WORKLOADS, name), encoding="utf-8") as f:
        return f.read()


class Replay:
    def __init__(self, url, out, seed):
        self.url, self.out = url.rstrip("/"), out
        self.rng = random.Random(seed)
        self.head = json.load(open(os.path.join(WORKLOADS, "qwen-toolcall.json"), encoding="utf-8"))
        self.tools = self.head["tools"]
        self.texts = {n: load(n + ".txt") for n in ("long", "long80k", "long250k")}
        os.makedirs(out, exist_ok=True)
        self.f = open(os.path.join(out, "replay.jsonl"), "w", encoding="utf-8")
        self.msgs = list(self.head["messages"])
        self.turn = 0
        self.cpt = None  # chars per rendered prompt token, from the calibration turn

    def restart(self):
        self.msgs = list(self.head["messages"])

    def ask(self, max_tokens):
        """Streamed chat completion -> (message, finish, usage, timings, seconds, t_first_s)."""
        body = {k: v for k, v in self.head.items()
                if k in ("chat_template_kwargs", "reasoning_effort")}
        body.update(model=self.head["model"], messages=self.msgs, tools=self.tools,
                    max_tokens=max_tokens, stream=True, stream_options={"include_usage": True},
                    cache_prompt=True)
        req = urllib.request.Request(self.url + "/v1/chat/completions", json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
        t0 = time.time()
        msg, calls, finish, usage, timings, t_first = {"content": "", "reasoning_content": ""}, {}, None, None, None, None
        with urllib.request.urlopen(req, timeout=3600) as r:
            for line in r:
                line = line.strip()
                if not line.startswith(b"data:") or line[5:].strip() == b"[DONE]":
                    continue
                if t_first is None:
                    t_first = time.time() - t0
                j = json.loads(line[5:])
                if "error" in j:
                    raise RuntimeError(str(j["error"])[:300])
                usage, timings = j.get("usage") or usage, j.get("timings") or timings
                for ch in j.get("choices") or []:
                    finish = ch.get("finish_reason") or finish
                    d = ch.get("delta") or {}
                    for k in ("content", "reasoning_content"):
                        msg[k] += d.get(k) or ""
                    for c in d.get("tool_calls") or []:
                        slot = calls.setdefault(c.get("index", 0), {"function": {"name": None, "arguments": ""}})
                        f = c.get("function") or {}
                        slot["function"]["name"] = f.get("name") or slot["function"]["name"]
                        slot["function"]["arguments"] += f.get("arguments") or ""
        msg["tool_calls"] = [calls[i] for i in sorted(calls)]
        return msg, finish, usage, timings, time.time() - t0, t_first

    @staticmethod
    def mchars(m):
        c = m.get("content")
        if isinstance(c, list):
            return sum(len(p.get("text", "")) for p in c)
        return len(c) if isinstance(c, str) else len(str(c or ""))

    def row(self, label, tim, secs, t_first, usage):
        self.turn += 1
        rec = {"turn": self.turn, "label": label, "client_ttft_ms": round(1e3 * t_first, 1),
               "turn_s": round(secs, 2), "usage": usage}
        if tim:
            rec.update(tim)
            rec["server_ttft_ms"] = round(tim.get("ttft_ms", 0.0), 1)
            if usage:
                assert usage["prompt_tokens"] == tim["prompt_n"] + tim["cache_n"], \
                    f"turn {self.turn}: prompt_tokens != prompt_n + cache_n"
                assert usage["prompt_tokens_details"]["cached_tokens"] == tim["cache_n"], \
                    f"turn {self.turn}: cached_tokens != cache_n"
        self.f.write(json.dumps(rec) + "\n")
        self.f.flush()
        u = usage or {}
        print(f"turn {self.turn:>3} {label:<30} prompt {u.get('prompt_tokens', 0):>7} "
              f"cache {(tim or {}).get('cache_n', 0):>7} ttft {rec.get('server_ttft_ms', 0.0):>8.1f} ms "
              f"flips {(tim or {}).get('tier_flips', 0)}", flush=True)
        return rec

    def calibrate(self):
        """First turn with a 1-token reply; chars-per-token for sizing later appends."""
        msg, _, usage, tim, secs, t_first = self.ask(1)
        self.cpt = max(1.0, sum(self.mchars(m) for m in self.msgs) / (usage or {"prompt_tokens": 1})["prompt_tokens"])
        self.push_assistant(msg)
        return self.row("calibrate", tim, secs, t_first, usage)

    def push_assistant(self, msg):
        # The server continues the final assistant message and refuses a list that ends in two
        # assistant messages; fold this reply into the previous one when they are adjacent.
        if self.msgs and self.msgs[-1].get("role") == "assistant":
            prev = self.msgs[-1]
            rc = (prev.get("reasoning_content") or "") + (msg["reasoning_content"] or "")
            if rc:
                prev["reasoning_content"] = rc
            prev["content"] = (prev.get("content") or "") + (msg["content"] or "") or None
        else:
            prev = {"role": "assistant", "content": msg["content"] or None}
            if msg["reasoning_content"]:
                prev["reasoning_content"] = msg["reasoning_content"]
            self.msgs.append(prev)
        # Every tool call needs its result message; adding them also keeps the list from ending on
        # an assistant message that carries tool calls, which the server refuses to continue.
        for j, c in enumerate(msg["tool_calls"]):
            text = self.texts["long250k"]
            at = self.rng.randrange(0, max(1, len(text) - 2048))
            prev.setdefault("tool_calls", []).append(c)
            self.msgs.append({"role": "tool", "tool_call_id": c.get("id") or f"call_{self.turn}_{j}",
                              "content": "Output:\n" + text[at:at + 2048]})

    def scripted_turn(self, label, size):
        """Assistant turn calling read_file 1-3 times; tool results cut from the sized source file."""
        text = self.texts["long" if size <= 16_000 else "long80k" if size <= 60_000 else "long250k"]
        target = max(64, int(size * self.cpt))
        at = self.rng.randrange(0, max(1, len(text) - target))
        chunk = text[at:at + target]
        n = self.rng.randint(1, 3) if target >= 3 * 512 else 1
        base = len(self.msgs)
        self.msgs.append({"role": "assistant", "content": None, "tool_calls": [{
            "id": f"call_{base}_{i}", "type": "function",
            "function": {"name": "read_file", "arguments": json.dumps({
                "file_path": f"/home/sn/project/part{i}.rs",
                "offset": self.rng.randrange(0, 4096), "limit": self.rng.randrange(256, 1024)})}}
            for i in range(n)]})
        for i in range(n):
            lo, hi = target * i // n, target * (i + 1) // n
            self.msgs.append({"role": "tool", "tool_call_id": f"call_{base}_{i}", "content": chunk[lo:hi]})
        msg, _, usage, tim, secs, t_first = self.ask(1)
        self.push_assistant(msg)
        return self.row(label, tim, secs, t_first, usage), (usage or {}).get("prompt_tokens", 0)

    def grow_to(self, target, prefix):
        """Append ~8K-token scripted turns until the prompt reaches `target` tokens."""
        rows, depth = [], 0
        while depth < target:
            size = min(8192, max(1, target - depth))
            rec, depth = self.scripted_turn(f"{prefix} grow +{size}", size)
            rows.append(rec)
        return rows, depth

    @staticmethod
    def fit(rows):
        """Least squares ttft_ms = a + b * prompt_n over rows; returns (a, b) or None."""
        pts = [(r.get("prompt_n", 0), r["server_ttft_ms"]) for r in rows if r.get("server_ttft_ms") is not None]
        n = len(pts)
        if n < 2:
            return None
        sx = sum(x for x, _ in pts)
        sy = sum(y for _, y in pts)
        sxx = sum(x * x for x, _ in pts)
        sxy = sum(x * y for x, y in pts)
        det = n * sxx - sx * sx
        if det == 0:
            return None
        b = (n * sxy - sx * sy) / det
        return (sy - b * sx) / n, b


def block_a(rp):
    """Append-only growth; sweep appends at each marker; one TTFT fit per depth band."""
    rp.calibrate()
    bands = []
    for marker in (64_000, 128_000, 200_000, 241_500):
        rows, depth = rp.grow_to(marker, f"A@{marker // 1000}K")
        for size in SWEEP:
            if depth >= CAP:
                break
            size = min(size, CAP - depth)
            rec, depth = rp.scripted_turn(f"A@{marker // 1000}K sweep +{size}", size)
            rows.append(rec)
        bands.append((marker, rows))
    return bands


def block_b(rp):
    """Decode probes at the depth markers, then a long 4,096-token decode at ~245K."""
    rp.restart()
    rp.calibrate()
    probes = []
    for depth in (64_000, 128_000, 200_000, 245_000):
        rp.grow_to(depth, f"B@{depth // 1000}K")
        msg, _, usage, tim, secs, t_first = rp.ask(512)
        rp.push_assistant(msg)
        probes.append(rp.row(f"B decode512@{depth // 1000}K", tim, secs, t_first, usage))
    msg, _, usage, tim, secs, t_first = rp.ask(4096)
    rp.push_assistant(msg)
    probes.append(rp.row("B decode4096@245K", tim, secs, t_first, usage))
    return probes


def block_c(rp):
    """Edit -> original pairs at 1K / 10K / 50K before the end of a ~200K session (DC9)."""
    rp.restart()
    rp.calibrate()
    rp.grow_to(198_000, "C build")
    rows = []
    for e in (1_000, 10_000, 50_000):
        msg, _, usage, tim, secs, t_first = rp.ask(2048)
        rp.push_assistant(msg)
        rows.append(rp.row(f"C e={e // 1000}K original", tim, secs, t_first, usage))
        cut = sum(rp.mchars(m) for m in rp.msgs) - int(e * rp.cpt)  # chars before the end minus e tokens
        idx, cum = 0, 0
        for i, m in enumerate(rp.msgs):
            if cum <= cut < cum + rp.mchars(m):
                idx = i
                break
            cum += rp.mchars(m)
        m = rp.msgs[idx]
        old = m.get("content")
        m["content"] = f"<!-- replay filler -->\n" + rp.texts["long250k"][
            rp.rng.randrange(0, 100_000):][:max(512, len(str(old or "")))]
        msg, _, usage, tim, secs, t_first = rp.ask(2048)
        rp.push_assistant(msg)
        rows.append(rp.row(f"C e={e // 1000}K edited", tim, secs, t_first, usage))
        m["content"] = old
        msg, _, usage, tim, secs, t_first = rp.ask(2048)
        rp.push_assistant(msg)
        rows.append(rp.row(f"C e={e // 1000}K again", tim, secs, t_first, usage))
    return rows


def block_d(rp):
    """Compaction at ~222K (system + tools + the recent ~8K tokens) then regrow past 104,448."""
    rp.restart()
    rp.calibrate()
    rp.grow_to(222_000, "D build")
    keep, chars = [], 0
    for m in reversed(rp.msgs):
        keep.append(m)
        chars += rp.mchars(m)
        if chars >= int(8_000 * rp.cpt):
            break
    rp.msgs = [rp.msgs[0]] + keep[::-1]
    msg, _, usage, tim, secs, t_first = rp.ask(1)
    rp.push_assistant(msg)
    rows = [rp.row("D compact", tim, secs, t_first, usage)]
    depth = (usage or {}).get("prompt_tokens", 0)
    while depth < 110_000:
        size = min(8192, max(1, 110_000 - depth))
        rec, depth = rp.scripted_turn(f"D regrow +{size}", size)
        rows.append(rec)
    return rows


def main():
    ap = argparse.ArgumentParser(description="TODO DC2 agent-session replayer")
    ap.add_argument("--url", default="http://127.0.0.1:8080")
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()
    rp = Replay(args.url, args.out, args.seed)
    lines = [f"DC2 agent replay, seed {args.seed}", ""]

    lines.append("A: append-only growth, TTFT = a(D) + b(D) * n per depth band (n = prompt_n)")
    for marker, rows in block_a(rp):
        ns = [r.get("prompt_n", 0) for r in rows]
        fit = rp.fit(rows)
        s = f"  @{marker // 1000:>3}K: {len(rows):>2} rows, n {min(ns):>6}-{max(ns):>6}"
        lines.append(s + (f", a = {fit[0]:>8.1f} ms, b = {fit[1]:.4f} ms/tok" if fit else " (fit needs >= 2 rows)"))

    lines.append("B: decode probes")
    for r in block_b(rp):
        rm = r.get("round_ms") or {}
        acc = r.get("draft_n_accepted", 0) / r["draft_n"] if r.get("draft_n") else 0.0
        lines.append(f"  {r['label']:<20} prompt {r.get('prompt_n', 0):>7} cache {r.get('cache_n', 0):>7} "
                     f"{r.get('predicted_per_second', 0.0):>6.1f} tok/s, rounds median {rm.get('median', 0.0):.2f} ms "
                     f"({rm.get('min', 0.0):.2f}-{rm.get('max', 0.0):.2f}), draft acc {acc:.1%}")

    lines.append("C: edit -> original pairs (DC9 re-reads)")
    for r in block_c(rp):
        lines.append(f"  {r['label']:<20} prompt_n {r.get('prompt_n', 0):>7} cache_n {r.get('cache_n', 0):>7} "
                     f"resume {r.get('resume_src', '?'):<10} ckpts {r.get('ckpts', 0)} ckpt_ms {r.get('ckpt_ms', 0.0):.1f} "
                     f"swap_ms {r.get('swap_ms', 0.0):.1f}")

    lines.append("D: compaction + regrow past 104,448 (DC8 flips)")
    for r in block_d(rp):
        lines.append(f"  {r['label']:<20} prompt_n {r.get('prompt_n', 0):>7} cache_n {r.get('cache_n', 0):>7} "
                     f"resume {r.get('resume_src', '?'):<10} flips {r.get('tier_flips', 0)} "
                     f"flip_ms {r.get('tier_flip_ms', 0.0):.1f} swap_ms {r.get('swap_ms', 0.0):.1f} "
                     f"pre_ms {r.get('pre_ms', {})}")

    rp.f.close()
    path = os.path.join(args.out, "summary.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()