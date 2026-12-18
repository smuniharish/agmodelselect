"""Customer-support assistant that picks its LLM with hard-coded if/else routing."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Ticket:
    text: str
    priority: str  # "low" or "high"


class SmallModel:
    """Cheap, fast model. About $0.0004 per call, p50 latency 350 ms, offline eval 0.71."""

    def generate(self, prompt: str) -> str:
        return f"[small] {prompt[:40]}"


class LargeModel:
    """Strong, expensive model. About $0.012 per call, p50 latency 2100 ms, offline eval 0.92."""

    def generate(self, prompt: str) -> str:
        return f"[large] {prompt[:40]}"


SMALL = SmallModel()
LARGE = LargeModel()
BUDGET_PER_CALL_USD = 0.02


def answer(ticket: Ticket) -> str:
    """Route high-priority tickets to the large model, everything else to the small one."""
    if ticket.priority == "high":
        try:
            return LARGE.generate(ticket.text)
        except ConnectionError:
            return SMALL.generate(ticket.text)
    return SMALL.generate(ticket.text)


if __name__ == "__main__":
    print(answer(Ticket(text="My invoice is wrong", priority="high")))
