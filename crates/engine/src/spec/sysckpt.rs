//! DC9: the system-message checkpoint — a restore point that eviction never takes.
//!
//! Rewrites and compactions keep the system prompt, so the prompt loop gives its end a checkpoint
//! (the chunk that holds it is cut to end exactly there) and every checkpoint call of the request
//! protects it, beside the request's own prompt end and the pins the session carries from earlier
//! requests ([`Session::pins`]). [`SysCkpt`] is that bookkeeping for one [`generate_in`] call.

use super::*;

/// The system-message checkpoint of one generation: where it is due, and the positions every
/// checkpoint call of the request protects from eviction.
pub(super) struct SysCkpt {
    /// The position the checkpoint is due at: `None` when this request needs none (no system end in
    /// range, resumed past it, or the checkpoint is already held).
    due: Option<usize>,
    /// The positions the request's checkpoints protect (see [`checkpoint`]).
    pub(super) prot: Vec<u32>,
}

impl SysCkpt {
    /// `sys_end` = [`Session::sys_end`] (the server's rendered token index of the system messages'
    /// end), `start` = where the prompt decoding begins, `np` = the prompt length, `pins` = the
    /// session's carried pins. The position is due only when the prompt is decoded past it and the
    /// checkpoint is not held already.
    pub(super) fn new(
        dec: &Decoder,
        sys_end: Option<u32>,
        start: usize,
        np: usize,
        pins: &[u32],
    ) -> SysCkpt {
        // the last prompt token is never checkpointed (its step produces the first prediction)
        let sys = sys_end
            .map(|k| k as usize)
            .filter(|&k| k > start && k < np - 1);
        let due = sys.filter(|&k| dec.checkpoint_at(k as u32) != Some(k as u32));
        let mut prot = Vec::with_capacity(4);
        prot.push(np as u32 - 1);
        prot.extend_from_slice(pins);
        if let Some(k) = sys {
            prot.push(k as u32);
        }
        SysCkpt { due, prot }
    }

    /// The chunk at `pos` cut to end at the system end, when the rest up to it is at least
    /// [`CHUNK_MIN`] cells (a shorter rest is left to the windows and steps).
    pub(super) fn cut(&self, pos: usize, chunk: usize) -> usize {
        match self.due {
            Some(k) if k >= pos && k - pos >= CHUNK_MIN && chunk > k - pos => k - pos,
            _ => chunk,
        }
    }

    /// The checkpoint when the prompt reaches `pos` — the decoder stands there, and `mtp` is the
    /// MTP catch-up token of the form it is in. Past the position the checkpoint is missed and
    /// none is taken.
    pub(super) fn reach(
        &mut self,
        dec: &mut Decoder,
        st: &mut Stats,
        pos: usize,
        mtp: Option<u32>,
    ) -> Result<()> {
        match self.due {
            Some(k) if pos == k => {
                checkpoint(dec, st, pos, mtp, &self.prot)?;
                self.due = None;
            }
            Some(k) if pos > k => self.due = None,
            _ => {}
        }
        Ok(())
    }
}
