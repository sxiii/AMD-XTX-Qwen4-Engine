//! The help panel of the HUD (`h` hotkey), split out to keep `hud.rs` under the length lint.

use super::*;

/// The help lines: the hotkeys, then the two facts about the charts' range and the speed colours.
pub(super) fn panel(l: &mut Vec<String>, w: usize) {
    l.push(top("├", "┤", w));
    l.push(format!("  {MAG}{BOLD}HELP{RST}"));
    for (k, t) in [
        (
            "d",
            "debug panel — the load-time memory report, the last request, events",
        ),
        (
            "g",
            "the 2×2 history grid — GPU load, card power, decode rate, VRAM",
        ),
        ("h", "this help"),
        ("q", "hide / show the HUD (the server keeps running)"),
        ("x", "stop the server (graceful; Ctrl-C too)"),
        (
            "+ - 0",
            "scale the frame to the terminal's width (0 fills it, and resets both zooms)",
        ),
        (
            "< >",
            "time zoom: < fits more history into the charts (each column the loudest of its samples), > stretches the recent history",
        ),
    ] {
        l.push(format!("  {DIM}{k}{RST}  {t}"));
    }
    l.push(format!("  {DIM}the range above a chart is the absolute min–max since the server started, not just what is on screen{RST}"));
    l.push(format!(
        "  {DIM}speed colours: ≥ 300 green · ≥ 150 yellow · below cyan{RST}"
    ));
}
