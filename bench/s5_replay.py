#!/usr/bin/env python3
"""S5(a) offline replay: margin-gated depth 3 from a depth-3 round log (TODO S5).

The card half (one server restart + one bench run) produces a Fixed(3) round log:
every MTP round verifies all three drafts, so each draft's true acceptance (the
confirmed prefix) and its top-2 margin are known per round. This script replays
every margin gate (m1, m2, m3) over that log, following S3's replay pattern (its
results dir is gone; the S3/S5 box texts are the spec):

- Replayed round cost of a gate: the width-3 draft call (the per-round `draft_ms`
  of the depth-3 log -- a Margins3 round always creates three drafts, the gate
  only cuts the verified window) + verify_ms(w) from a per-prompt table: widths 1
  and 2 are the medians of the serving run's own log (B7 serve.rounds.jsonl, same
  build aea3d34), width 3 the median of the depth-3 log.
- Replayed tokens: min(accepted, w) + 1 per MTP round (prefix property: a narrower
  window verifies a prefix of the same columns; S4's tests), suffix rounds taken
  as logged (accepted + 1 tokens, round_ms).
- Replayed tok/s of a request = sum(tokens) / sum(round cost), the same rate the
  bench reports (predicted_n / predicted_ms); the gate changes how many rounds a
  512-token request needs, not the per-round rate the log records.

Verification mode (no --depth3) replays the serving gate on its own log and checks
it against the bench rows: sum(round_ms) == predicted_ms and sum(accepted+1) ==
predicted_n per request, then the per-prompt medians.

--causal (with --depth3) adds S5(a)'s follow-up: the static (m1, m2, m3) family
is closed by the 2026-12-10 depth-3 run, so it sweeps the third threshold keyed
on the round's region and on its generated position (both known at the decision),
per prompt, against the static ceiling and the per-round oracle.

Caveats (standard for this replay, same as S3's): the gate changes the generated
tokens, so the depth-3 log's suffix hits and region tracking are exact only for
the gate that produced them (suffix is ~3.7 % of rounds); stop positions are the
logged ones; draft/verify costs are assumed stable across the two server sessions
(same build, same card, K11: the decode kernel no longer moves the number).
"""
import argparse
import collections
import datetime
import json
import statistics
import sys

MAXN = 512  # bench-endpoint's default --n; length-capped requests


def load_rounds(path):
    out = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def load_rows(path):
    out = {}
    with open(path) as f:
        for line in f:
            d = json.loads(line)
            if d.get("type") == "row":
                out[(d["prompt_n"], d["seed"])] = d
    return out


# `t` is per request (every round of one request carries its completion time),
# and the bench processes run back to back: B7's last serve request completed
# 0.467 s after the twoturn process was launched, while the twoturn run's first
# completion (8192 generated tokens) lands ~25 s later. The grace window keeps
# the in-flight serve request on the serve side of the split.
GRACE_S = 10.0


def split_serve(rounds, split_iso):
    """Serve-window rounds: everything before the twoturn run's env time (+ grace)."""
    if not split_iso:
        return rounds
    cut = datetime.datetime.fromisoformat(split_iso).timestamp() + GRACE_S
    return [r for r in rounds if r["t"] < cut]


def group_requests(rounds):
    """{(prompt_n, seed): [rounds in logged order]} -- requests are contiguous."""
    g = collections.OrderedDict()
    for r in rounds:
        g.setdefault((r["prompt_n"], r["seed"]), []).append(r)
    return g


def verify_table(serve_rounds):
    """{prompt_n: {width: median verify_ms}} from the serving gate's own log."""
    acc = collections.defaultdict(lambda: collections.defaultdict(list))
    for r in serve_rounds:
        if r["source"] == "mtp" and r["verified"] in (1, 2):
            acc[r["prompt_n"]][r["verified"]].append(r["verify_ms"])
    return {p: {w: statistics.median(v) for w, v in d.items()} for p, d in acc.items()}


def gate_width(margins, m1, m2, m3):
    """Margins3([m1, m2, m3]).verify: draft 2 when the first two margins pass,
    draft 3 when the third does too (spec/depth.rs). A round near the token
    budget creates fewer drafts (short margins); a missing margin fails its gate."""
    if len(margins) > 0 and margins[0] >= m1:
        if len(margins) > 1 and margins[1] >= m2:
            return 3 if (len(margins) > 2 and margins[2] >= m3) else 2
    return 1


def causal_width(margins, m1, m2, m3):
    """The Margins3 structure with the third threshold resolved per round — the
    static sweep's (m1, m2, m3) family generalised: S5(a)'s card run closed the
    static family (its best long gate 281.2 < serving 284.6); what is left is
    whether a threshold keyed on a signal the round knows — its region, its
    generated position — beats it towards the per-round oracle (308.4 on long).
    Short margins fail their gate exactly as in gate_width."""
    if len(margins) > 0 and margins[0] >= m1:
        if len(margins) > 1 and margins[1] >= m2:
            return 3 if (len(margins) > 2 and margins[2] >= m3) else 2
    return 1


def replay_policy(d3_rounds, vt, width_of):
    """{(prompt_n, seed): tok/s} for one per-round width policy width_of(round,
    prompt_n, state); the cost model is replay()'s (the width-3 draft call is
    fixed under Margins3, the gate only cuts the verified window). `state`
    carries what the policy itself has committed so far in the request
    (`prev`: the last round's committed draft tokens), so momentum policies are
    causal by construction."""
    out = {}
    for key, rounds in group_requests(d3_rounds).items():
        prompt_n = key[0]
        tokens = 0
        cost = 0.0
        st = {}
        for r in rounds:
            if r["source"] == "mtp":
                w = width_of(r, prompt_n, st)
                tokens += min(r["accepted"], w) + 1
                cost += r["draft_ms"] + vt[prompt_n][w]
                st["prev"] = min(r["accepted"], w)
            else:
                tokens += r["accepted"] + 1
                cost += r["round_ms"]
        if cost > 0:
            out[key] = tokens / (cost / 1000.0)
    return out


def replay(d3_rounds, vtable, m1, m2, m3):
    """{(prompt_n, seed): tok/s} for one gate over the depth-3 log."""
    out = {}
    for key, rounds in group_requests(d3_rounds).items():
        prompt_n = key[0]
        tokens = 0
        cost = 0.0
        for r in rounds:
            if r["source"] == "mtp":
                w = gate_width(r["margins"], m1, m2, m3)
                tokens += min(r["accepted"], w) + 1
                cost += r["draft_ms"] + vtable[prompt_n][w]
            else:
                tokens += r["accepted"] + 1
                cost += r["round_ms"]
        if cost > 0:
            out[key] = tokens / (cost / 1000.0)
    return out


def medians(per_seed):
    return {p: statistics.median(v) for p, v in per_seed.items()}


def by_prompt(replay_out):
    d = collections.defaultdict(list)
    for (prompt_n, _seed), v in replay_out.items():
        d[prompt_n].append(v)
    return medians(d)


def verify_mode(args):
    """Replay the serving gate on its own log; check the machinery against the
    bench rows (exact identity) and the replayed rate against the measured one."""
    rounds = split_serve(load_rounds(args.serve_rounds), args.split)
    rows = load_rows(args.rows) if args.rows else {}
    vt = verify_table(rounds)
    bad = 0
    checked = 0
    per_prompt = collections.defaultdict(list)
    meas = collections.defaultdict(list)
    for key, rs in group_requests(rounds).items():
        if rows and key not in rows:
            continue  # background probes (e.g. prompt_n=25 keepalives): not bench requests
        checked += 1
        tok = sum(r["accepted"] + 1 for r in rs)
        ms = sum(r["round_ms"] for r in rs)
        if key in rows:
            row = rows[key]
            pm = row["timings"]["predicted_ms"]
            if row["predicted_n"] != tok or abs(pm - ms) > 0.51:
                bad += 1
                print(f"  MISMATCH {key}: log {tok} tok / {ms:.1f} ms vs row "
                      f"{row['predicted_n']} tok / {pm:.1f} ms")
            meas[key[0]].append(row["tok_s"])
        # same machinery as the depth-3 sweep: draft_ms + median verify_ms(w)
        r_out = replay_like(rs, vt, lambda r: r["verified"])
        if r_out:
            per_prompt[key[0]].append(r_out)
    print(f"requests checked: {checked}, mismatches: {bad}")
    print(f"{'prompt_n':>9}  {'replayed':>9}  {'measured':>9}")
    for p in sorted(per_prompt):
        rp = statistics.median(per_prompt[p])
        mp = statistics.median(meas[p]) if meas.get(p) else float("nan")
        print(f"{p:>9}  {rp:>9.1f}  {mp:>9.1f}")
    return 0 if bad == 0 else 1


def replay_like(rs, vt, width_of):
    tokens, cost = 0, 0.0
    for r in rs:
        if r["source"] == "mtp":
            w = width_of(r)
            tokens += min(r["accepted"], w) + 1
            cost += r["draft_ms"] + vt.get(r["prompt_n"], {}).get(
                w, statistics.median(vt[q][w] for q in vt if w in vt[q]))
        else:
            tokens += r["accepted"] + 1
            cost += r["round_ms"]
    return tokens / (cost / 1000.0) if cost > 0 else None


def sweep_mode(args):
    serve = split_serve(load_rounds(args.serve_rounds), args.split)
    d3 = load_rounds(args.depth3)
    vt = verify_table(serve)
    # drop background probes: only prompts the serving log gave verify times for
    d3 = [r for r in d3 if r["prompt_n"] in vt]
    prompts = sorted(set(r["prompt_n"] for r in d3) & set(vt))
    # width-3 verify times from the depth-3 log itself (all MTP rounds verify 3)
    w3 = collections.defaultdict(list)
    for r in d3:
        if r["source"] == "mtp":
            w3[r["prompt_n"]].append(r["verify_ms"])
    for p, v in w3.items():
        vt.setdefault(p, {})[3] = statistics.median(v)
    for p in vt:
        for w in (1, 2, 3):
            vt[p].setdefault(w, statistics.median(
                vt[q][w] for q in vt if w in vt[q]))

    rows = load_rows(args.rows) if args.rows else {}
    meas = collections.defaultdict(list)
    for key, row in rows.items():
        meas[key[0]].append(row["tok_s"])

    # measured Fixed(3): the depth-3 log on its own rounds
    f3 = collections.defaultdict(list)
    for key, rs in group_requests(d3).items():
        tok = sum(r["accepted"] + 1 for r in rs)
        ms = sum(r["round_ms"] for r in rs)
        if ms > 0:
            f3[key[0]].append(tok / (ms / 1000.0))

    print("serving gate (measured, B7 serve):",
          {p: round(statistics.median(v), 1) for p, v in sorted(meas.items())})
    print("fixed 3 (measured, depth-3 log):  ",
          {p: round(statistics.median(v), 1) for p, v in sorted(f3.items())})
    print()
    print(f"{'m3':>5} | " + " | ".join(f"{p:>9}" for p in prompts))
    best = {p: (-1, None) for p in prompts}
    for m1, m2 in ((0.5, 1.0), (0.25, 0.5), (1.0, 2.0), (0.0, 0.5)):
        for m3 in (0.0, 0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0):
            out = by_prompt(replay(d3, vt, m1, m2, m3))
            line = f"{m3:>5.2f} | " + " | ".join(
                f"{out.get(p, float('nan')):>9.1f}" for p in prompts)
            tag = " <- serving m1/m2" if (m1, m2) == (0.5, 1.0) else ""
            print(line + tag)
            for p, v in out.items():
                if v > best[p][0]:
                    best[p] = (v, (m1, m2, m3))
    print()
    for p, (v, g) in sorted(best.items()):
        print(f"best gate for {p}: {g} -> {v:.1f} tok/s")

    # oracle: per round, the width with the best committed-tokens-per-ms
    orc = collections.defaultdict(list)
    for key, rs in group_requests(d3).items():
        tokens = cost = 0.0
        for r in rs:
            if r["source"] == "mtp":
                bw, bc = 1, (min(r["accepted"], 1) + 1) / (r["draft_ms"] + vt[r["prompt_n"]][1])
                for w in (2, 3):
                    c = (min(r["accepted"], w) + 1) / (r["draft_ms"] + vt[r["prompt_n"]][w])
                    if c > bc:
                        bw, bc = w, c
                tokens += min(r["accepted"], bw) + 1
                cost += r["draft_ms"] + vt[r["prompt_n"]][bw]
            else:
                tokens += r["accepted"] + 1
                cost += r["round_ms"]
        if cost > 0:
            orc[key[0]].append(tokens / (cost / 1000.0))
    print("oracle (per-round best width):",
          {p: round(statistics.median(v), 1) for p, v in sorted(orc.items())})
    if args.causal:
        causal_sweep(d3, vt, prompts)
    return 0


def causal_sweep(d3, vt, prompts):
    """S5(a) after its card run: the static (m1, m2, m3) family is closed, so the
    question is whether a third threshold keyed on a signal the round knows beats
    it. Two families, both inside the Margins3 structure (the width-3 draft call
    is created whatever the gate — S5(a)'s floor):

    - region: the oracle's width-3 rate on long is 25.0 % on `think` rounds and
      41.3 % on `answer` rounds; region is logged per round and known at the
      decision (the engine tracks it for the chat template).
    - gen: the oracle's width-3 rate on long rises with the generated position
      (25.2 % in the first 128 tokens to 40.8 % in 384–512), so the threshold
      falls with the generated count: m3 = max(0, a − b·gen/256).
    - run: momentum — a round after one that committed no draft token caps its
      width at 2 (the engine sees its own commits; the last causal signal left).

    Per prompt the best parameters of each family are reported next to the
    static sweep's per-prompt best (the margin-only ceiling) and the oracle
    (the hindsight bound); a family that cannot pass the bar on long even with
    per-prompt parameters does not earn an engine controller."""
    print("\ncausal policies (Margins3 structure, per-round third threshold):")
    m12 = ((0.5, 1.0), (0.25, 0.5), (1.0, 2.0))
    ths = (0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0)
    families = {
        "region": [(
            (m1, m2, t, a),
            lambda r, p, st, m1=m1, m2=m2, t=t, a=a: causal_width(
                r["margins"], m1, m2, t if r.get("region") == "think" else a),
            f"m1={m1} m2={m2} m3/think={t} m3/else={a}",
        ) for m1, m2 in m12 for t in ths for a in ths],
        "gen": [(
            (m1, m2, a, b),
            lambda r, p, st, m1=m1, m2=m2, a=a, b=b: causal_width(
                r["margins"], m1, m2, max(0.0, a - b * (r["pos"] - p + 1) / 256.0)),
            f"m1={m1} m2={m2} m3=max(0,{a}−{b}·gen/256)",
        ) for m1, m2 in m12[:2] for a in (0.0, 1.0, 2.0, 3.0) for b in (0.0, 0.5, 1.0, 2.0)],
        "run": [(
            (m1, m2, t),
            lambda r, p, st, m1=m1, m2=m2, t=t: (
                min(causal_width(r["margins"], m1, m2, t), 2)
                if st.get("prev", 1) == 0
                else causal_width(r["margins"], m1, m2, t)
            ),
            f"m1={m1} m2={m2} m3={t}, w≤2 after a 0-commit round",
        ) for m1, m2 in m12 for t in ths],
    }
    for name, family in families.items():
        best = {p: (-1.0, None) for p in prompts}
        for params, width_of, label in family:
            out = by_prompt(replay_policy(d3, vt, width_of))
            for p, v in out.items():
                if v > best[p][0]:
                    best[p] = (v, label)
        for p, (v, label) in sorted(best.items()):
            print(f"  best {name} for {p}: {label} -> {v:.1f} tok/s")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("serve_rounds", help="the serving gate's round log (B7 serve.rounds.jsonl)")
    ap.add_argument("--rows", help="its bench rows jsonl (verification mode)")
    ap.add_argument("--split", help="twoturn env time; rounds before it are the serve window")
    ap.add_argument("--depth3", help="Fixed(3) round log from the card run -> sweep mode")
    ap.add_argument("--causal", action="store_true",
                    help="with --depth3: also sweep per-round-threshold policies (S5(a) after its card run)")
    args = ap.parse_args()
    return verify_mode(args) if not args.depth3 else sweep_mode(args)


if __name__ == "__main__":
    sys.exit(main())
