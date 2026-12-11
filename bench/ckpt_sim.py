#!/usr/bin/env python3
"""The engine's checkpoint cache, replayed offline (TODO DC9).

Encodes the rules of `crates/engine/src/spec/session.rs::checkpoint` (eviction),
`crates/engine/src/spec/generate.rs` (cadence) and `crates/engine/src/decode/ckpt.rs` (slots,
resume):

- 24 slots (CKPT_SLOTS), positions kept sorted; a checkpoint holds the state of the sequence at
  its position.
- Cadence: a prompt checkpoint when `pos - last_ck >= 2,048` (`Plan::due`, pos < np-1; `last_ck`
  starts at the resume point, so the grid aligns to it), the prompt end (the pin, np-1) always,
  generation checkpoints every 256 produced tokens, and — with DC9 — the end of the system
  messages when the prompt passes it (the chunk holding it is cut to end exactly there,
  `spec/sysckpt.rs`).
- Eviction (old): when the slots are full and the position is new, drop the candidate — never the
  newest — whose loss joins the two smallest neighbouring gaps, `gap(i) = l[i+1] - (0 if i == 0
  else l[i-1])`, never the pin; ties go to the first (Rust's `min_by_key`).
- Eviction (DC9): the same, but never a position in `pins` (this request's pin, the pins the
  session carries from earlier requests, the system end); when every candidate is pinned the
  decoder's own eviction (smallest gap, pins ignored) is the last resort, as in `decode/ckpt.rs`.
- Resume: the newest checkpoint at or before the common prefix (`Decoder::checkpoint_at`); the
  checkpoints beyond it are trimmed (`checkpoint_trim`); the request re-reads `np_new - resume`
  (a restart at 0 when none fits).

The DC9 box's replayed rule ("a change 1K / 10K / 50K before the end of a 200K prompt + 2K reply
re-reads 11,584 / 11,584 / 54,592 tokens") came from a trace whose script was lost with
`bench/results/DC-20261210/`; the box did not record the trace's parameters, so the exact numbers
cannot be reproduced from them. `synthetic` replays the stated parameters from a cold session —
the same mechanism and magnitude (1,537 / 13,632 / 50,496), not the same numbers — and shows what
the rules actually leave behind: gap-joining eviction keeps a *sparse* cache (the low positions
survive because their gaps grow past the dense region's 4,096, while the dense region cycles), so
a deep edit resumes from a sparse mid-range checkpoint, not a clean window. `grown` and
`compaction` replay the session shapes the box's numbers describe. Every scenario prints the old
policy against DC9's.

    python3 bench/ckpt_sim.py            # the scenarios, old against DC9
    python3 bench/ckpt_sim.py --selftest
"""

import sys

CKPT_SLOTS = 24
CKPT_EVERY = 2048  # Config::CKPT_EVERY
CKPT_GEN = 256  # Config::CKPT_GEN
PROMPT_CHUNK = 2048  # PF_MAX_TOK of the served configuration
CHUNK_MIN = 40  # chunks.rs: below this the rest is left to the windows and steps


def evict(l, pins=None):
    """The slot that makes room for a new checkpoint, as `session.rs::evict` does.

    `l` ascending, at least 2 long; `pins` = the protected positions (DC9). Never the newest (the
    last slot); ties to the first minimum (Rust's `min_by_key`). `None` when every candidate is
    pinned — `Cache::checkpoint` then lets the decoder's own eviction (pins ignored,
    `decode/ckpt.rs`) have the last resort.
    """
    assert len(l) >= 2
    pins = frozenset(pins or ())
    best, best_gap = None, None
    for i in range(len(l) - 1):  # never the newest
        if l[i] in pins:
            continue
        gap = l[i + 1] - (0 if i == 0 else l[i - 1])
        if best_gap is None or gap < best_gap:
            best, best_gap = i, gap
    return best


class Cache:
    """The 24 checkpoint slots of one decoder, with both eviction policies."""

    def __init__(self, dc9=False):
        self.slots = []
        self.dc9 = dc9
        self.pins = []  # the session's carried pins (DC9: `Session::pins`)

    def checkpoint(self, pos, pin=None, sys_end=None):
        """One checkpoint at `pos`; `pin` = this request's prompt end (protected by both
        policies, as the old code's filter did), `sys_end` its system end (DC9 only)."""
        if pos in self.slots:
            return
        pins = {pin} if pin is not None else set()
        if self.dc9:
            if sys_end is not None:
                pins.add(sys_end)
            pins.update(self.pins)
        if len(self.slots) >= CKPT_SLOTS:
            i = evict(self.slots, pins)
            if i is None:
                i = evict(self.slots)  # the decoder's own eviction, pins ignored
            if i is not None:
                self.slots.pop(i)
        self.slots.append(pos)
        self.slots.sort()

    def resume_at(self, prefix_end):
        """`Decoder::checkpoint_at`: the newest checkpoint at or before `prefix_end` (None = reset
        at 0). The checkpoints beyond the prefix are trimmed, as a resume does."""
        r = None
        for c in self.slots:
            if c <= prefix_end:
                r = c
        self.slots = [c for c in self.slots if c <= prefix_end]
        return r

    def feed_prompt(self, np, start=0, sys_end=None):
        """The prompt loop from `start`: due checkpoints at chunk boundaries, the system end when
        the prompt passes it, the pin (np-1) at the end."""
        pin = np - 1
        last_ck, pos = start, start
        while pos < pin:
            chunk = min(PROMPT_CHUNK, pin - pos)
            if sys_end is not None and pos < sys_end < pos + chunk and sys_end - pos >= CHUNK_MIN:
                chunk = sys_end - pos  # `SysCkpt::cut`: the chunk ends exactly at the system end
            pos += chunk
            if pos < pin and pos - last_ck >= CKPT_EVERY:
                self.checkpoint(pos, pin, sys_end)
                last_ck = pos
            if sys_end is not None and pos == sys_end:
                self.checkpoint(sys_end, pin, sys_end)
                sys_end = None
        if pin not in self.slots:
            self.checkpoint(pin, pin, sys_end)

    def feed_gen(self, np, gen_tokens):
        """The generation loop: a checkpoint every 256 produced tokens. The real positions depend
        on the accepted tokens per round (1-4); stepping one at a time is the cadence's spacing,
        ±a few tokens per checkpoint."""
        pos0, last_ck, end = np - 1, np - 1, np - 1 + gen_tokens
        while pos0 < end:
            pos0 += 1
            if pos0 - last_ck >= CKPT_GEN:
                self.checkpoint(pos0, np - 1)
                last_ck = pos0

    def set_pins(self, np, sys_end=None):
        """`Session::set_pins`: the pins the next request protects."""
        self.pins = [np - 1] + ([sys_end] if sys_end is not None else [])


def reread(cache, prefix, np_new):
    """The tokens a request reprocesses: from the newest checkpoint in the common prefix, or 0."""
    r = cache.resume_at(prefix)
    return np_new - r if r is not None else np_new


def selftest():
    # the eviction cases of `spec::session::tests::checkpoint_eviction`
    l = [2048, 4096, 6144, 50000, 50256, 50512]
    assert evict(l) == 4  # the smallest joined gap goes (inside the cluster), the newest stays
    assert evict(l, {50256}) == 0  # a pinned position is not taken: the next-smallest gap goes
    assert evict(l, {2048, 4096, 6144, 50000, 50256}) is None  # every candidate pinned: none
    # goes (the decoder's own eviction is the last resort, pins ignored)
    assert evict([100, 300, 500, 60000]) == 0  # the oldest's gap is its distance from 0
    # gap-joining eviction keeps a sparse cache, not a clean window: the low positions survive
    # (their gaps grow past the dense region's 4,096) while the dense region cycles
    c = Cache()
    for p in range(2048, 2048 * 41, 2048):
        c.checkpoint(p)
    assert len(c.slots) == CKPT_SLOTS
    assert c.slots[0] == 2 * 2048 and c.slots[-1] == 40 * 2048
    assert c.slots[1] == 4 * 2048  # the evens of the dense run, then the newest of all
    # resume: the newest at or before the prefix, the rest trimmed
    c = Cache()
    for p in [1000, 2000, 3000, 5000, 5100]:
        c.checkpoint(p)
    assert c.resume_at(2500) == 2000 and c.slots == [1000, 2000]
    # the prompt loop takes the pin and (DC9) the system end; the generation loop the cluster
    c = Cache(True)
    c.feed_prompt(60000, sys_end=7400)
    assert 59999 in c.slots and 7400 in c.slots
    c.feed_gen(60000, 2048)
    assert 59999 in c.slots and 7400 in c.slots  # the pins survive the reply's checkpoints
    assert any(s > 60000 for s in c.slots)  # generation checkpoints were taken
    c = Cache(False)
    c.feed_prompt(60000)
    assert 59999 in c.slots and not any(s == 7400 for s in c.slots)
    print("selftest: ok")


def line(name, old, dc9, note=""):
    fmt = lambda v: f"{v:,}" if v is not None else "restart"
    print(f"  {name:<34} old: {fmt(old):>9}   dc9: {fmt(dc9):>9}{note}")


def main():
    if "--selftest" in sys.argv:
        selftest()
        return
    print("synthetic (the DC9 box's stated parameters, cold session): a 200,000-token prompt")
    print("plus a 2,048-token reply, an edit before the end of the sequence. The box's numbers")
    print("for the same edits are 11,584 / 11,584 / 54,592 — from a trace whose parameters were")
    print("not recorded (the script is lost); the replay is the same mechanism at the stated")
    print("parameters, not the same numbers.\n")
    for e, box in ((1000, 11584), (10000, 11584), (50000, 54592)):
        c = Cache(False)
        c.feed_prompt(200000)
        c.feed_gen(200000, 2048)
        end = 200000 + 2048
        old = reread(c, end - e, end)
        c = Cache(True)
        c.feed_prompt(200000)
        c.feed_gen(200000, 2048)
        dc9 = reread(c, end - e, end)
        line(f"edit {e // 1000}K before the end", old, dc9, f"(box {box:,})")
    print("\ngrown session (19 turns of 10,000 new prompt tokens + 2,000 reply to ≈228K, then an")
    print("edit before the end): DC9 keeps the previous turn's pin, so a deep edit resumes there")
    print("instead of falling back through the window. The box's grown range was")
    print("1.5-12.5K / 12.5-17K / 53-63K.\n")
    for e in (1000, 10000, 50000):
        rs = []
        for dc9 in (False, True):
            c = Cache(dc9)
            start, seq_end, sys_end = 0, 0, None
            for t in range(19):
                np_new = start + 10000
                c.feed_prompt(np_new, start=start, sys_end=sys_end)
                c.feed_gen(np_new, 2000)
                seq_end = np_new + 2000
                start = seq_end
                if t == 0:
                    sys_end = 7400  # the system prompt's end, from the first turn on
                c.set_pins(np_new, sys_end)
            rs.append(reread(c, seq_end - e, seq_end))
        line(f"grown, edit {e // 1000}K", rs[0], rs[1])
    print("\nG2c's compaction: the session grew past a ≈7,400-token system prompt (the box: the")
    print("lowest surviving checkpoint was 8,192, restart at 0, 30,438 tokens in 7.4 s, ≈7K of")
    print("them avoidable). The compacted request shares only the system prompt; DC9's protected")
    print("system-end checkpoint is the one it resumes from.\n")
    for dc9 in (False, True):
        c = Cache(dc9)
        c.feed_prompt(200000, sys_end=7400 if dc9 else None)
        c.feed_gen(200000, 2048)
        compacted = 30438
        r = c.resume_at(7400)
        where = f"resume at {r:,}" if r is not None else "restart at 0"
        n = compacted - r if r is not None else compacted
        print(f"  compaction ({'dc9' if dc9 else 'old'}):    {where}, re-reads {n:,}")
    print("\n(the old policy's compaction restarts at 0 because nothing in the cache reaches back")
    print("into the system prompt; DC9's system end is taken when the prompt first passes it and")
    print("protected by the pins of every request after.)")


if __name__ == "__main__":
    main()