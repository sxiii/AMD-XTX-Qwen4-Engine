//! What the HTTP layer hands to the one thread that owns the GPU.
//!
//! Jobs go through a channel and are served one at a time, in order ([`crate::engine_worker::run`];
//! the tests put a scripted worker behind the same channel).

use std::sync::Arc;
use std::sync::atomic::AtomicBool;

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Sampling {
    /// ≤ 0: greedy.
    pub temp: f32,
    /// The GPU sampler keeps 64 candidates: anything outside 1..=64 means 64.
    pub top_k: i32,
    pub top_p: f32,
    pub min_p: f32,
    /// Penalties over the last `last_n` tokens of prompt + answer (llama.cpp's penalties sampler):
    /// 1.0 / 0.0 / 0.0 are neutral.
    pub repeat: f32,
    pub freq: f32,
    pub present: f32,
    /// 0..=64 (the GPU sampler's history); 0 = no penalties.
    pub last_n: u32,
}

impl Sampling {
    /// The model card's settings with thinking ...
    pub const THINKING: Sampling = Sampling {
        temp: 1.0,
        top_k: 20,
        top_p: 0.95,
        min_p: 0.0,
        repeat: 1.0,
        freq: 0.0,
        present: 0.0,
        last_n: 64,
    };
    /// ... and without.
    pub const PLAIN: Sampling = Sampling {
        temp: 0.7,
        top_p: 0.8,
        present: 1.5,
        ..Sampling::THINKING
    };
}

/// One image of a prompt (TODO V7): its cells start at `prompt[at]` (all `<|image_pad|>`), `px` is what
/// the vision tower encodes, `id` names its content.
pub struct ImageInput {
    pub at: usize,
    pub id: u64,
    pub px: vision::prep::Pixels,
}

pub struct GenRequest {
    pub cache_prompt: bool,
    pub prompt: Vec<u32>,
    /// DC9: the end of the leading system messages in `prompt` — the engine checkpoints it and
    /// protects it from eviction, so a compaction or a rewritten history resumes there.
    pub sys_end: Option<u32>,
    /// The prompt's images, in order.
    pub images: Vec<ImageInput>,
    /// ≥ 1, and prompt + max_tokens fit the context.
    pub max_tokens: usize,
    pub sampling: Sampling,
    /// `None`: a different stream every request.
    pub seed: Option<u32>,
}

#[derive(Default, Clone, Debug)]
pub struct GenStats {
    /// Prompt tokens decoded for this request / taken from state the decoder still held.
    pub prompt_n: usize,
    pub cache_n: usize,
    pub prompt_s: f64,
    pub predicted_n: usize,
    pub predicted_s: f64,
    /// Drafts offered to the trunk / confirmed by it.
    pub draft_n: usize,
    pub draft_n_accepted: usize,
    /// An end-of-generation token ended it.
    pub eog: bool,
    /// The model was loaded for this request: seconds.
    pub load_s: f64,
    /// Seconds from the start of the prompt to the first produced token, and for the whole
    /// generation (prompt included; not the time in the queue or the load).
    pub first_s: f64,
    pub total_s: f64,
    /// Milliseconds of each generation round (draft + window, or one plain step), in order.
    pub round_ms: Vec<f32>,
    /// Host timeline of the generation, µs per round by part (TODO B4,
    /// `engine::spec::Timeline::per_round_us`); empty when unknown.
    pub host_us: Vec<(&'static str, f64)>,
    /// Rejected drafts whose target token was outside the draft shortlist (TODO B6).
    pub short_miss: usize,
    /// Images in the prompt, how many of them the vision tower encoded for this request (the others
    /// came from its cache), and the seconds that took (part of `total_s`, not of `prompt_s`).
    pub image_n: usize,
    pub image_encoded: usize,
    pub image_s: f64,
    /// The decoder's sequence was moved to host memory for this request / a parked one was brought
    /// back, and the seconds of both (part of `total_s`; of `prompt_s` unless the request reset the
    /// decoder with `cache_prompt: false`).
    pub parked: bool,
    pub unparked: bool,
    pub swap_s: f64,
    /// Checkpoints taken (prompt and generation) and their seconds (DC2).
    pub ckpt_n: usize,
    pub ckpt_s: f64,
    /// Where the prompt started from (DC2): reset, the live sequence's end, a checkpoint, a parked one.
    pub resume_src: engine::spec::ResumeSrc,
    /// Form flips of the tiered recordings and their seconds (DC2).
    pub tier_flips: usize,
    pub tier_flip_s: f64,
    /// Host seconds before the first token, in parts (DC2): resume, shortlist, suffix join.
    pub pre_resume_s: f64,
    pub pre_shortlist_s: f64,
    pub pre_suffix_s: f64,
    /// Slots `attn_promote` gave out per cache during the request (DC2).
    pub slot_promos: Vec<u32>,
}

impl GenStats {
    /// What the engine worker reports after a generation (DC2): the engine's counters and the
    /// tokens the request produced, with the wall seconds around it (`load_s`, `total_s`) and the
    /// cold-request parking folded in (`parked`, `swap_s`).
    #[allow(clippy::too_many_arguments)]
    pub fn new(
        g: &engine::spec::Generated,
        prompt_new: usize,
        images_n: usize,
        load_s: f64,
        total_s: f64,
        image_encoded: usize,
        image_s: f64,
        parked: bool,
        swap_s: f64,
    ) -> Self {
        let s = &g.stats;
        Self {
            prompt_n: prompt_new,
            cache_n: s.reused,
            prompt_s: s.prompt_s,
            predicted_n: g.tokens.len(),
            predicted_s: s.gen_s,
            draft_n: s.drafted,
            draft_n_accepted: s.accepted,
            eog: g.eog,
            load_s,
            first_s: s.first_s,
            total_s,
            round_ms: s.round_s.iter().map(|x| x * 1e3).collect(),
            host_us: s.host.per_round_us(s.gen_s, s.rounds + s.plain_steps),
            short_miss: s.short_miss,
            image_n: images_n,
            image_encoded,
            image_s,
            parked,
            unparked: s.unparked,
            swap_s,
            ckpt_n: s.ckpts,
            ckpt_s: s.ckpt_s,
            resume_src: s.resume_src,
            tier_flips: s.tier_flips,
            tier_flip_s: s.tier_flip_s,
            pre_resume_s: s.pre_resume_s,
            pre_shortlist_s: s.pre_shortlist_s,
            pre_suffix_s: s.pre_suffix_s,
            slot_promos: s.slot_promos.clone(),
        }
    }
}

#[derive(Debug, Clone)]
pub enum Failure {
    /// The engine cannot take the request now (card busy, an earlier GPU error): 503.
    Unavailable(String),
    Internal(String),
}

/// Receives one generation. Runs on the worker thread.
pub trait Sink: Send {
    /// The produced tokens as they are taken; `false` ends the generation.
    fn tokens(&mut self, toks: &[u32]) -> bool;
    fn finish(self: Box<Self>, result: Result<GenStats, Failure>);
}

pub struct Job {
    pub req: GenRequest,
    pub sink: Box<dyn Sink>,
    /// Set when nobody waits for the answer any more.
    pub cancel: Arc<AtomicBool>,
}
