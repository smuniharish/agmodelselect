"""Rank deployments by outcomes the application reported after running them."""

import asyncio
from datetime import UTC, datetime, timedelta

from agmodelselect import (
    AGModelSelect,
    FeedbackHistoryRequest,
    HistoricalFeedback,
    LLMProfile,
    ModelRegistrationRequest,
    ModelSelectionRequest,
    OutcomeReportRequest,
    SelectionRecordRequest,
)


async def main() -> None:
    runtime = AGModelSelect()  # Uses an in-memory Feedback Manager by default.
    for model_id in ("drafter", "reviewer"):
        runtime.register(
            ModelRegistrationRequest(
                profile=LLMProfile(model_id=model_id, name=model_id.title()), model=model_id
            )
        )

    decision = runtime.select(ModelSelectionRequest(task="summarize"))
    assert decision.selected is not None
    record = await runtime.record_selection(SelectionRecordRequest(result=decision))

    # The application runs the models itself, then reports what happened.
    now = datetime.now(UTC)
    for minutes in range(3):
        observed_at = now - timedelta(minutes=minutes)
        await runtime.report_outcome(
            OutcomeReportRequest(
                key=decision.selected.evaluation.key,
                task="summarize",
                outcome="failure",
                observed_at=observed_at,
                selection_id=record.selection_id,
            )
        )
        await runtime.report_outcome(
            OutcomeReportRequest(
                key=decision.alternatives[0].evaluation.key,
                task="summarize",
                outcome="success",
                quality=0.9,
                observed_at=observed_at,
            )
        )

    history = await runtime.load_history(FeedbackHistoryRequest(task="summarize"))
    informed = runtime.select(
        ModelSelectionRequest(task="summarize", history=HistoricalFeedback(history=history))
    )
    assert informed.selected is not None
    print(decision.selected.model, "->", informed.selected.model, informed.feedback_influenced)


if __name__ == "__main__":
    asyncio.run(main())
