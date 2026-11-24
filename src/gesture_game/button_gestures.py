"""Timing rules for the top and ring buttons of the five-button handle.

One place decides what a press or release of these two buttons means, so a single release can
never produce two commands:

  top alone      release before 0.7 s: Escape. Held 0.7–2.5 s, then released: Back. Longer: nothing.
  ring alone     quick, still release: middle-click. A longer hold, or tilting, scrolls or steps a
                 menu (the controller does that); its release then sends nothing.
  ring + top     ring held first, top tapped twice: Teach. Both held together for 1.0 s, in either
                 order: open the console (once per hold).

Any overlap of ring and top turns both presses into part of a chord: their own releases send
nothing. After a chord, presses within the tap gap are swallowed too, so a fumbled chord ends
quietly instead of sending Escape or a middle-click.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

TOP, RING = 0x01, 0x10  # GAZE (top button) and SCROLL (ring finger) bits of the frame flags.


@dataclass
class GestureTiming:
    teach_tap_s: float = 0.35      # Each top press of the Teach double tap lasts at most this long.
    teach_gap_s: float = 0.45      # First top release to second top release.
    back_s: float = 0.7            # Top held at least this long, then released: Back.
    back_cancel_s: float = 2.5     # Top held longer than this: release sends nothing.
    console_s: float = 1.0         # Ring + top held together this long: open the console.
    console_cue_s: float = 0.5     # Show the "Opening console" cue from here.
    ring_tap_s: float = 0.3        # A ring press up to this long (and still) is a middle-click.


class ButtonGestures:
    def __init__(self, timing: GestureTiming | None = None) -> None:
        self.timing = timing or GestureTiming()
        self.reset()

    def reset(self, buttons: int = 0) -> None:
        """Forget every pending press (disarm, disconnect). Buttons already down stay swallowed."""
        self._previous = buttons
        self._top_down: float | None = None
        self._ring_down: float | None = None
        self._top_used = bool(buttons & TOP)
        self._ring_used = bool(buttons & RING)
        self._ring_active = False
        self._overlap_since: float | None = None
        self._console_fired = False
        self._ring_chord_done = False  # This ring hold already taught or opened the console.
        self._tap_release: float | None = None
        self._quiet_until = -math.inf

    # Facts the controller reads ----------------------------------------------------------------

    def ring_free(self) -> bool:
        """Ring is down on its own: its tilt may scroll or step a menu."""
        return self._ring_down is not None and not self._ring_used

    def ring_held_for(self, now: float) -> float:
        return 0.0 if self._ring_down is None else now - self._ring_down

    def mark_ring_active(self) -> None:
        """The wrist tilted, scrolled or stepped during this ring hold: release is not a tap."""
        self._ring_active = True

    def cue(self, now: float) -> dict | None:
        timing = self.timing
        if self._overlap_since is not None and not self._console_fired:
            held = now - self._overlap_since
            if held >= timing.console_cue_s:
                return {"kind": "console", "message": "Opening console",
                        "progress": round(min(1.0, held / timing.console_s), 2)}
        if self._top_down is not None and not self._top_used:
            held = now - self._top_down
            if timing.back_s <= held <= timing.back_cancel_s:
                return {"kind": "back", "message": "Release for Back"}
        return None

    # Frame update -----------------------------------------------------------------------------

    def update(self, buttons: int, now: float) -> list[str]:
        """Return the commands this frame finishes: escape, back, middle_click, teach, console."""
        timing = self.timing
        events: list[str] = []
        top, ring = bool(buttons & TOP), bool(buttons & RING)
        was_top, was_ring = bool(self._previous & TOP), bool(self._previous & RING)
        self._previous = buttons
        quiet = now < self._quiet_until

        if ring and not was_ring:
            self._ring_down = now
            self._ring_used = top or quiet
            self._ring_active = False
            self._ring_chord_done = False
            self._tap_release = None
            if top:
                self._top_used = True
        if top and not was_top:
            self._top_down = now
            self._top_used = ring or quiet
            if ring:
                self._ring_used = True  # Stops ring output and discards its pending middle-click.

        if top and ring:
            if self._overlap_since is None:
                self._overlap_since = now
            if not self._console_fired and now - self._overlap_since >= timing.console_s:
                self._console_fired = True
                self._ring_chord_done = True
                self._tap_release = None
                events.append("console")
        else:
            self._overlap_since = None
            self._console_fired = False

        if was_top and not top:
            held = now - (self._top_down if self._top_down is not None else now)
            if self._top_used:
                self._quiet_until = now + timing.teach_gap_s
                teach_tap = (
                    ring
                    and not self._ring_chord_done
                    and self._ring_down is not None
                    and self._top_down is not None
                    and self._ring_down < self._top_down
                    and held <= timing.teach_tap_s
                )
                if not teach_tap:
                    self._tap_release = None
                elif self._tap_release is not None and now - self._tap_release <= timing.teach_gap_s:
                    self._tap_release = None
                    self._ring_chord_done = True
                    events.append("teach")
                else:
                    self._tap_release = now
            elif held < timing.back_s:
                events.append("escape")
            elif held <= timing.back_cancel_s:
                events.append("back")
            self._top_down = None
            self._top_used = False

        if was_ring and not ring:
            held = now - (self._ring_down if self._ring_down is not None else now)
            if self._ring_used:
                self._quiet_until = now + timing.teach_gap_s
            elif not self._ring_active and held <= timing.ring_tap_s:
                events.append("middle_click")
            self._ring_down = None
            self._ring_used = False
            self._ring_active = False
            self._tap_release = None
        return events
