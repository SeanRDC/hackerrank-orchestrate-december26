"""Per-case state machine (spec §3.2): explicit transition table + validator.

    NEW → SCREEN → TRIAGE → EVIDENCE → ENRICH → SYNTHESIZE → VERIFY ─┬→ CHECKPOINT → DONE
             │                               │                       ├→ REPAIR (≤ 2) → VERIFY
             └→ QUARANTINE → TRIAGE          └→ FALLBACK_SKELETON ←──┘ (repairs exhausted / LLM down)
                                                    └→ VERIFY
    any non-terminal state → FAILED (hard invariant broken even by the skeleton; the run fails closed)

``StateMachine`` records every transition in the case's ``TraceRecorder`` and raises ``IllegalTransition``
for anything not in the table, including a third REPAIR round.
"""
from __future__ import annotations

from typing import Mapping

from .trace import CaseState as S
from .trace import TraceRecorder

MAX_REPAIR_ROUNDS = 2

TRANSITIONS: Mapping[S, frozenset[S]] = {
    S.NEW: frozenset({S.SCREEN}),
    S.SCREEN: frozenset({S.TRIAGE, S.QUARANTINE}),
    S.QUARANTINE: frozenset({S.TRIAGE}),
    S.TRIAGE: frozenset({S.EVIDENCE}),
    S.EVIDENCE: frozenset({S.ENRICH}),
    S.ENRICH: frozenset({S.SYNTHESIZE, S.FALLBACK_SKELETON}),
    S.SYNTHESIZE: frozenset({S.VERIFY, S.FALLBACK_SKELETON}),
    S.VERIFY: frozenset({S.CHECKPOINT, S.REPAIR, S.FALLBACK_SKELETON}),
    S.REPAIR: frozenset({S.VERIFY, S.FALLBACK_SKELETON}),
    S.FALLBACK_SKELETON: frozenset({S.VERIFY}),
    S.CHECKPOINT: frozenset({S.DONE}),
    S.DONE: frozenset(),
    S.FAILED: frozenset(),
}
TERMINAL = frozenset({S.DONE, S.FAILED})


class IllegalTransition(RuntimeError):
    pass


def can_transition(src: S, dst: S) -> bool:
    if dst is S.FAILED:
        return src not in TERMINAL
    return dst in TRANSITIONS[src]


class StateMachine:
    def __init__(self, recorder: TraceRecorder) -> None:
        self.rec = recorder
        self.repairs = 0
        self.fallback_used = False
        if recorder.state is not S.NEW:
            raise IllegalTransition(f"a case starts in NEW, recorder is in {recorder.state}")

    @property
    def state(self) -> S:
        assert self.rec.state is not None
        return self.rec.state

    def go(self, dst: S | str, reason: str = "") -> S:
        dst = S(dst)
        if not can_transition(self.state, dst):
            raise IllegalTransition(f"{self.state.value} → {dst.value} is not allowed")
        if dst is S.REPAIR:
            if self.repairs >= MAX_REPAIR_ROUNDS:
                raise IllegalTransition(f"repair budget exhausted ({MAX_REPAIR_ROUNDS} rounds)")
            self.repairs += 1
        if dst is S.FALLBACK_SKELETON:
            if self.fallback_used:
                raise IllegalTransition("the fallback skeleton runs at most once")
            self.fallback_used = True
        self.rec.transition(dst, reason)
        return dst

    @property
    def repairs_left(self) -> int:
        return MAX_REPAIR_ROUNDS - self.repairs
