//! DC1: the parts of a prefill submission ([`Decoder::prefill_cells`]) and its indexer selections,
//! printed with `PF_TRACE=1` and dumped with [`Decoder::enable_pf_sel_dump`].

use super::prefill::ATT_ROUND;
use super::{pf_max, prefill_format};
use crate::attn::TOP_BLOCKS;
use gpu::{Heap, Result};

/// Parts of one prefill submission ([`Decoder::prefill_cells`]), read by
/// [`Decoder::pf_trace_line`] (DC1).
#[derive(Clone, Copy)]
pub struct PfParts {
    /// Start position of the chunk, its tokens (padded to 64) and the real ones.
    pub pos: u32,
    pub n: u32,
    pub nr: u32,
    /// Wall of the whole call and its parts: flush, the two [`Decoder::tier_before`] calls (tier
    /// copies and a form-flip rerecord), staging + recording, and the submit / wait split of the
    /// submission ([`gpu::HostClock`]).
    pub wall_s: f64,
    pub flush_s: f64,
    pub tier_s: f64,
    pub copy_s: f64,
    pub rerecord_s: f64,
    pub rec_s: f64,
    pub submit_s: f64,
    pub wait_s: f64,
    /// GPU time of the submission, when it was recorded timed or spanned.
    pub gpu_us: Option<f64>,
}

/// Whether `PF_TRACE=1` (DC1): [`Decoder::pf_trace_line`] then prints one line per prefill
/// submission.
pub fn pf_trace_on() -> bool {
    static ON: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    *ON.get_or_init(|| std::env::var("PF_TRACE").is_ok_and(|v| v == "1"))
}

impl<'g> crate::decode::Decoder<'g> {
    /// DC1: from now on every prefill chunk also copies each attention layer's per-round indexer
    /// selection into a side buffer, read with [`Decoder::pf_selections`].
    pub fn enable_pf_sel_dump(&mut self) -> Result<()> {
        if self.pf_snap.is_none() {
            // per attention layer, one piece per round of the largest chunk: ATT_ROUND columns of
            // TOP_BLOCKS + 4 words each
            let rb = (ATT_ROUND * (TOP_BLOCKS + 4) * 4) as u64;
            let rounds = (pf_max() / ATT_ROUND) as u64;
            self.pf_snap = Some(self.gpu.buffer(Heap::Device, 10 * rounds * rb)?);
        }
        Ok(())
    }

    /// DC1: the last prefill chunk's selections: per attention layer (0..10) and per round of the
    /// chunk (`nr / 64`, the last one possibly short) the round's selection region — per column
    /// [`TOP_BLOCKS`] block ids (u32, ascending) and a u32 count, [`ATT_ROUND`] columns per round.
    pub fn pf_selections(&self) -> Result<Vec<u8>> {
        let sn = self
            .pf_snap
            .as_ref()
            .expect("pre-fill selection dump not enabled");
        let rounds = self.pf_last.0.div_ceil(ATT_ROUND) as usize;
        let rmax = pf_max() as usize / ATT_ROUND as usize;
        let rb = (ATT_ROUND * (TOP_BLOCKS + 4) * 4) as usize;
        let mut b = vec![0u8; 10 * rounds * rb];
        for l in 0..10 {
            self.gpu.download(
                sn,
                l as u64 * rmax as u64 * rb as u64,
                &mut b[l * rounds * rb..(l + 1) * rounds * rb],
            )?;
        }
        Ok(b)
    }

    /// DC1: the `PF_TRACE=1` line of the last prefill submission (nothing without `PF_TRACE=1`):
    /// monotonic stamp in ms (since the first traced prefill of this process) and unix seconds,
    /// position and tokens, the number format, and the wall split — flush / tier copies / rerecord /
    /// recording / submit / wait / GPU time — plus the checkpoint that followed (`ckpt_s`). `slow`
    /// marks a chunk whose wall is above 100 ms.
    pub fn pf_trace_line(&self, ckpt_s: f64) {
        if !pf_trace_on() {
            return;
        }
        static T0: std::sync::OnceLock<std::time::Instant> = std::sync::OnceLock::new();
        let t0 = *T0.get_or_init(std::time::Instant::now);
        let p = self.pf_parts.expect("no prefill yet");
        let ms = |s: f64| format!("{:.3}", s * 1e3);
        let w = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|d| d.as_secs_f64())
            .unwrap_or(0.0);
        println!(
            "pf-trace t={:.1} w={w:.3} pos={} n={} nr={} form={} kv={} hot={} wall={} flush={} tier={} copy={} rerecord={} rec={} submit={} wait={} gpu={} ckpt={}{}",
            t0.elapsed().as_secs_f64() * 1e3,
            p.pos,
            p.n,
            p.nr,
            prefill_format().name(),
            if self.kv_q8 { "q8" } else { "f16" },
            self.kv_hot,
            ms(p.wall_s),
            ms(p.flush_s),
            ms(p.tier_s),
            ms(p.copy_s),
            ms(p.rerecord_s),
            ms(p.rec_s),
            ms(p.submit_s),
            ms(p.wait_s),
            p.gpu_us
                .map_or_else(|| "-".to_string(), |v| format!("{v:.1}")),
            ms(ckpt_s),
            if p.wall_s > 0.1 { " slow" } else { "" },
        );
    }
}
