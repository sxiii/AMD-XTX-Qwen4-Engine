//! Counters, the per-round log and the result of a generation.

use super::*;

/// Where a request's prompt started from (DC2): the state the decoder was brought to before the first
/// prompt token. See [`resume`](super::resume).
#[derive(Clone, Copy, Debug, PartialEq, Eq, Default)]
pub enum ResumeSrc {
    /// The decoder was reset: nothing of the old sequence is at hand.
    #[default]
    Reset,
    /// The live sequence ends at the resume point: only the tokens after it are decoded.
    Live,
    /// The sequence was cut back to a checkpoint inside the common prefix.
    Checkpoint,
    /// A parked sequence was brought back (whole, or up to the branch point).
    Parked,
}

impl ResumeSrc {
    pub fn as_str(self) -> &'static str {
        match self {
            ResumeSrc::Reset => "reset",
            ResumeSrc::Live => "live",
            ResumeSrc::Checkpoint => "checkpoint",
            ResumeSrc::Parked => "parked",
        }
    }
}

/// Counters of one generation.
#[derive(Default, Clone, Debug)]
pub struct Stats {
    /// Speculation rounds (draft + window) and plain steps of the generation phase.
    pub rounds: usize,
    pub plain_steps: usize,
    /// Drafts offered to the trunk and drafts it confirmed.
    pub drafted: usize,
    pub accepted: usize,
    /// accepted_at[i] / drafted_at[i] = acceptance of draft position i + 1.
    pub drafted_at: [usize; MAX_COLS],
    pub accepted_at: [usize; MAX_COLS],
    /// Wall seconds: prompt, generation (from the first round), and inside it the draft calls, the
    /// windows / steps and the host-side PLE gather.
    pub prompt_s: f64,
    pub gen_s: f64,
    pub draft_s: f64,
    pub trunk_s: f64,
    pub ple_s: f64,
    /// GPU seconds of the generation phase (only with [`Decoder::set_span`]).
    pub gpu_s: f64,
    /// Prompt tokens that were not decoded again: the decoder still held their state ([`Session`]).
    pub reused: usize,
    /// Wall seconds from the call until the first produced token is known (prompt + first round).
    pub first_s: f64,
    /// Checkpoints taken (prompt and generation) and their wall seconds (TODO 7.6).
    pub ckpts: usize,
    pub ckpt_s: f64,
    /// The decoder's sequence was moved to host memory / a parked one was brought back; wall seconds of
    /// both together.
    pub parked: bool,
    pub unparked: bool,
    pub swap_s: f64,
    /// Where the prompt started from (DC2): reset, the live sequence's end, a checkpoint, a parked one.
    pub resume_src: ResumeSrc,
    /// Wall seconds of each round (or plain step) of the generation phase, in order (TODO B2): the
    /// per-round latency whose spread the benchmarks report.
    pub round_s: Vec<f32>,
    /// Where the host time of the generation phase goes (TODO B4).
    pub host: Timeline,
    /// The rounds sampled by the expert log ([`Decoder::set_expert_log`], TODO B5), in order.
    pub experts: Vec<ExpertRound>,
    /// Rejected drafts whose target token the draft shortlist did not hold: certain rejections, the
    /// head could not have proposed it (TODO B6). 0 without a shortlist.
    pub short_miss: usize,
    /// Rounds whose drafts came from the suffix index, and how many of those drafts were accepted
    /// (TODO C3; included in `rounds`, `drafted`, `accepted`).
    pub suffix_rounds: usize,
    pub suffix_accepted: usize,
    /// Form flips of the tiered recordings (shallow ↔ deep) during the request and their wall seconds
    /// (DC2).
    pub tier_flips: usize,
    pub tier_flip_s: f64,
    /// Host seconds before the first token, in parts (DC2): bringing the decoder to the resume point,
    /// the shortlist ring over the prompt, the suffix index join.
    pub pre_resume_s: f64,
    pub pre_shortlist_s: f64,
    pub pre_suffix_s: f64,
    /// Slots `attn_promote` gave out per cache during the request (delta of each cache's `hand`
    /// counter, DC2); one entry per cache with a slot cache, empty without one.
    pub slot_promos: Vec<u32>,
    /// Every round and plain step of the generation phase, with [`Config::round_log`] (TODO B6).
    pub log: Vec<RoundLog>,
}

/// Where the drafts of a round came from.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum DraftSource {
    /// A plain step: nothing drafted.
    None,
    /// The MTP block.
    Mtp,
    /// The request-local suffix index (TODO C3).
    Suffix,
}

impl DraftSource {
    pub fn as_str(self) -> &'static str {
        match self {
            DraftSource::None => "none",
            DraftSource::Mtp => "mtp",
            DraftSource::Suffix => "suffix",
        }
    }
}

/// One round (or plain step) of the generation phase ([`Config::round_log`], TODO B6).
#[derive(Clone, Debug)]
pub struct RoundLog {
    /// Position of the window's first column (the token decoded first).
    pub pos: u32,
    pub source: DraftSource,
    /// Drafts made, drafts verified (fewer when the margin gate cut the round), drafts accepted (the
    /// confirmed prefix); tokens taken = accepted + 1.
    pub drafted: u8,
    pub verified: u8,
    pub accepted: u8,
    /// Suffix rounds: length of the matched gram (3 … 8, 8 = 8 or longer); 0 otherwise (TODO M2).
    pub match_k: u8,
    /// Where the round started, when a suffix policy tracks it (also on its MTP rounds).
    pub region: Option<suffix::Region>,
    /// Top-2 logit margin of each draft made, in order.
    pub margins: Vec<f32>,
    /// The first rejected draft's target token was outside the draft shortlist.
    pub short_miss: bool,
    /// Wall milliseconds of the draft call, of the window (or step) call and of the whole round.
    pub draft_ms: f32,
    pub verify_ms: f32,
    pub round_ms: f32,
}

impl RoundLog {
    /// All fields at once: the two call sites of `generate_in` build one per round (DC2). `counts` =
    /// (drafted, verified, accepted, match_k); the three wall seconds become the `*_ms` fields.
    #[allow(clippy::too_many_arguments)]
    pub fn new(
        pos: u32,
        source: DraftSource,
        counts: (u8, u8, u8, u8),
        region: Option<suffix::Region>,
        margins: Vec<f32>,
        short_miss: bool,
        draft_s: f64,
        trunk_s: f64,
        round_s: f32,
    ) -> Self {
        let (drafted, verified, accepted, match_k) = counts;
        Self {
            pos,
            source,
            drafted,
            verified,
            accepted,
            match_k,
            region,
            margins,
            short_miss,
            draft_ms: (1e3 * draft_s) as f32,
            verify_ms: (1e3 * trunk_s) as f32,
            round_ms: 1e3 * round_s,
        }
    }
}

/// One round sampled by the expert log (TODO B5).
#[derive(Clone, Debug)]
pub struct ExpertRound {
    /// Window columns and how many of them became part of the sequence.
    pub cols: u8,
    pub taken: u8,
    /// Distinct routed experts per layer over the columns ([`crate::decode::ExpertIds::distinct`]).
    pub distinct: [u8; crate::decode::N_LAYER],
    /// Wall seconds of the window call and of the whole round.
    pub trunk_s: f32,
    pub round_s: f32,
}

/// Checks [`Stats::log`] against the counters and tokens of `g` (TODO B6): one entry per round and plain
/// step, positions back to back from the end of the prompt, the taken tokens add up to the produced
/// ones, drafts and certain misses add up to [`Stats`]. `np` = prompt length.
pub fn check_log(g: &Generated, np: usize) -> std::result::Result<(), String> {
    let (s, l) = (&g.stats, &g.stats.log);
    let sum = |f: fn(&RoundLog) -> usize| l.iter().map(f).sum::<usize>();
    let want = [
        ("entries", l.len(), s.rounds + s.plain_steps),
        ("tokens", sum(|r| r.accepted as usize + 1), g.tokens.len()),
        ("verified", sum(|r| r.verified as usize), s.drafted),
        ("accepted", sum(|r| r.accepted as usize), s.accepted),
        ("short_miss", sum(|r| r.short_miss as usize), s.short_miss),
        (
            "plain steps",
            l.iter().filter(|r| r.source == DraftSource::None).count(),
            s.plain_steps,
        ),
    ];
    for (k, got, want) in want {
        if got != want {
            return Err(format!("round log: {k} {got}, stats {want}"));
        }
    }
    let mut pos = np as u32 - 1;
    for (i, r) in l.iter().enumerate() {
        if r.pos != pos
            || r.accepted > r.verified
            || r.verified > r.drafted
            || (r.source == DraftSource::Mtp && r.margins.len() != r.drafted as usize)
            || (r.source == DraftSource::Suffix && !r.margins.is_empty())
            || (r.short_miss && r.accepted == r.verified)
        {
            return Err(format!(
                "round log: entry {i} {r:?} (expected position {pos})"
            ));
        }
        pos += r.accepted as u32 + 1;
    }
    Ok(())
}

impl ExpertRound {
    /// Distinct experts summed over the layers.
    pub fn total(&self) -> u32 {
        self.distinct.iter().map(|&d| d as u32).sum()
    }
}

impl Stats {
    /// One round sampled by the expert log (TODO B5); `None` = no window sampled since the last
    /// call (`Decoder::take_expert_ids`).
    pub(super) fn push_expert(
        &mut self,
        e: Option<crate::decode::ExpertIds>,
        taken: usize,
        trunk_s: f64,
        round_s: f32,
    ) {
        if let Some(e) = e {
            self.experts.push(ExpertRound {
                cols: e.cols as u8,
                taken: taken as u8,
                distinct: e.distinct(),
                trunk_s: trunk_s as f32,
                round_s,
            });
        }
    }
}

/// Result of [`generate`].
pub struct Generated {
    /// The produced tokens (the end-of-generation token included).
    pub tokens: Vec<u32>,
    /// True if an end-of-generation token stopped it.
    pub eog: bool,
    pub stats: Stats,
    /// Per round: (pos0, the drafts as the MTP block made them).
    pub drafts: Vec<(u32, Vec<u32>)>,
    /// Logits behind the first produced token ([`Config::first_logits`]).
    pub first_logits: Option<Vec<f32>>,
    /// [`Config::cancel`] or [`Config::on_tokens`] ended the generation.
    pub cancelled: bool,
}
