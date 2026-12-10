//! The MTP tail (TODO F27, `research/10` §5, bet 7): MTP draft cells for the last positions of a
//! prompt only.

static MTP_TAIL: std::sync::OnceLock<u32> = std::sync::OnceLock::new();

/// Sets this process's MTP tail where `PF_MTP_TAIL` does not name one; before the first use, once.
pub fn set_mtp_tail(n: u32) {
    MTP_TAIL.set(n).expect("the MTP tail is already set");
}

/// Write MTP cache cells for the last `k` positions of a prompt only. `PF_MTP_TAIL` sets `k`, else
/// what [`set_mtp_tail`] gave (the server: `--mtp-tail`), else `0`: every position — today's full
/// MTP pass. The tail is *at least* `k`: the chunk that contains the boundary runs the whole MTP
/// pass (chunks are multiples of 64 tokens), so a `k` below a chunk width costs at most one chunk
/// of extra cells. Drafts are verified against the trunk, so skipped cells (holes the later drafts
/// attend to) can only lower acceptance, never move the distribution.
pub fn mtp_tail() -> u32 {
    static M: std::sync::OnceLock<u32> = std::sync::OnceLock::new();
    *M.get_or_init(|| match std::env::var("PF_MTP_TAIL") {
        Ok(v) => v.parse().expect("PF_MTP_TAIL"),
        Err(_) => MTP_TAIL.get().copied().unwrap_or(0),
    })
}
