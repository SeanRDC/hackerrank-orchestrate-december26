"""Bounded repair loop (spec §3.2 VERIFY → REPAIR ≤ 2 → FALLBACK_SKELETON).

``repair_loop`` is transport-agnostic: ``check(out)`` returns soft issues for a candidate synthesis output,
``repair(out, issues, round)`` asks the model to fix only the failing fields (the orchestrator sends the
issue list + the previous answer + the same facts under the static ``repair`` system prompt). After
``MAX_REPAIR_ROUNDS`` failed rounds — or if a repair call itself fails — the caller falls back to the
deterministic skeleton, which is verified once more. Every round is recorded in the trace.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Sequence

from agent.states import StateMachine
from agent.trace import CaseState as S
from agent.trace import TraceRecorder

from .rules import Issue


@dataclass
class RepairOutcome:
    output: Any | None                  # None ⇒ use the skeleton
    issues: list[Issue] = field(default_factory=list)
    rounds: int = 0
    fallback: bool = False
    reason: str = ""


async def repair_loop(initial: Any, check: Callable[[Any], Sequence[Issue]],
                      repair: Callable[[Any, Sequence[Issue], int], Awaitable[Any]], *, sm: StateMachine,
                      recorder: TraceRecorder) -> RepairOutcome:
    """Precondition: the machine is in VERIFY. Leaves it in VERIFY (pass) or FALLBACK_SKELETON (give up)."""
    out = initial
    issues = list(check(out))
    recorder.record_verifier_round([str(i) for i in issues])
    rounds = 0
    while issues:
        if sm.repairs_left == 0:
            sm.go(S.FALLBACK_SKELETON, f"{len(issues)} issue(s) left after {rounds} repair round(s)")
            recorder.record_verifier_round([str(i) for i in issues], ["fallback skeleton"], fallback_skeleton_used=True)
            return RepairOutcome(None, issues, rounds, True, "repairs exhausted")
        sm.go(S.REPAIR, f"round {rounds + 1}: {len(issues)} issue(s)")
        rounds += 1
        try:
            out = await repair(out, issues, rounds)
        except Exception as exc:  # noqa: BLE001 - any repair failure ends in the skeleton
            sm.go(S.FALLBACK_SKELETON, f"repair call failed: {type(exc).__name__}")
            recorder.record_verifier_round([str(i) for i in issues], [f"repair failed: {type(exc).__name__}"],
                                           fallback_skeleton_used=True)
            return RepairOutcome(None, issues, rounds, True, "repair call failed")
        sm.go(S.VERIFY, f"after repair round {rounds}")
        issues = list(check(out))
        recorder.record_verifier_round([str(i) for i in issues], [f"repair round {rounds}"])
    return RepairOutcome(out, [], rounds, False, "passed")
