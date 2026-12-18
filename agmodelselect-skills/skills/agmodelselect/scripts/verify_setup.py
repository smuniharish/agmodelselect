"""Check that agmodelselect is installed and behaves correctly in this environment.

Runs offline and changes nothing. Prints one PASS, FAIL, or INFO line per check:

    python scripts/verify_setup.py         # environment and behavior checks
    python scripts/verify_setup.py --json  # one JSON object on stdout

Exit codes: 0 every check passed, 1 a check failed.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import platform
import re
import sys
from importlib import metadata

REQUIRED = {
    "agxai": ((2, 0, 2), (3,)),
    "feedback-manager": ((0, 4, 0), (0, 5)),
    "pydantic": ((2, 14, 4), (3,)),
    "resourcera": ((0, 5, 1), (0, 6)),
    "sufficiency-engine": ((2, 0, 1), (3,)),
}
OPTIONAL = ("langchain-core", "agno", "openai")

failures: list[str] = []
results: list[dict[str, str]] = []
as_json = False


def emit(status: str, message: str) -> None:
    results.append({"status": status, "message": message})
    if not as_json:
        print(f"{status}  {message}")


def report(passed: bool, message: str) -> bool:
    emit("PASS" if passed else "FAIL", message)
    if not passed:
        failures.append(message)
    return passed


def installed(distribution: str) -> str | None:
    try:
        return metadata.version(distribution)
    except metadata.PackageNotFoundError:
        return None


def release(version: str) -> tuple[int, ...]:
    """The numeric release of a version string: "0.1.0.dev0" -> (0, 1, 0)."""
    numbers = []
    for part in version.split(".")[:3]:
        digits = re.match(r"\d+", part)
        numbers.append(int(digits.group()) if digits else 0)
    return tuple(numbers)


def dotted(version: tuple[int, ...]) -> str:
    return ".".join(map(str, version))


def check_environment() -> bool:
    report(
        (3, 12) <= sys.version_info[:2] < (3, 15),
        f"Python {platform.python_version()} (3.12 to 3.14 required)",
    )
    version = installed("agmodelselect")
    if version is None:
        return report(False, "agmodelselect is not installed: pip install agmodelselect")
    report(release(version)[:2] == (0, 1), f"agmodelselect {version} (0.1.x expected)")
    for distribution, (lowest, below) in REQUIRED.items():
        found = installed(distribution)
        report(
            found is not None and lowest <= release(found) < below,
            f"{distribution} {found or 'is not installed'} "
            f"(>={dotted(lowest)},<{dotted(below)} required)",
        )
    extras = {name: installed(name) for name in OPTIONAL}
    present = [f"{name} {found}" for name, found in extras.items() if found]
    absent = [name for name, found in extras.items() if not found]
    emit(
        "INFO",
        f"optional integrations: {', '.join(present) or 'none'}"
        + (f" (not installed: {', '.join(absent)})" if absent else ""),
    )
    return not failures


def check_behavior() -> None:
    from pydantic import ValidationError

    from agmodelselect import (
        Category,
        EvaluationMetric,
        EvidenceSource,
        ExecutionOptions,
        FallbackPolicy,
        HardConstraints,
        LanguageInput,
        LanguageOutput,
        Metric,
        ModelDescriptor,
        ModelExecutionRequest,
        ModelKey,
        ModelRegistrationRequest,
        ModelRequirements,
        ModelRuntime,
        ModelSelectionRequest,
        RejectionCode,
        RetryableModelError,
        SelectionPolicy,
        Strategy,
    )

    calls: list[str] = []

    class Echo:
        def __init__(self, name: str, *, transient: bool = False) -> None:
            self.name = name
            self.transient = transient

        def generate(self, request: LanguageInput) -> LanguageOutput:
            calls.append(self.name)
            if self.transient:
                raise RetryableModelError
            return LanguageOutput(text=f"{self.name}: {request.prompt}")

    def descriptor(name: str, *metrics: tuple[Metric, float]) -> ModelDescriptor:
        return ModelDescriptor(
            key=ModelKey(id=name),
            name=name,
            category=Category.LANGUAGE,
            metrics=tuple(
                EvaluationMetric(metric=metric, value=value, source=EvidenceSource.DECLARED)
                for metric, value in metrics
            ),
        )

    runtime = ModelRuntime()
    models = {
        "primary": Echo("primary", transient=True),
        "backup": Echo("backup"),
        "costly": Echo("costly"),
    }
    evidence = {
        "primary": ((Metric.COST, 0.001), (Metric.QUALITY, 0.9)),
        "backup": ((Metric.COST, 0.001), (Metric.QUALITY, 0.6)),
        "costly": ((Metric.COST, 0.05), (Metric.QUALITY, 0.99)),
    }
    for name, model in models.items():
        runtime.register(
            ModelRegistrationRequest(descriptor=descriptor(name, *evidence[name]), model=model)
        )
    runtime.register(ModelRegistrationRequest(descriptor=descriptor("catalog-only")))

    request = ModelSelectionRequest(
        requirements=ModelRequirements(constraints=HardConstraints(max_cost=0.01)),
        policy=SelectionPolicy(strategy=Strategy.QUALITY),
        fallback=FallbackPolicy(max_alternatives=1),
    )
    decision = runtime.select(request)
    selected = decision.selected.evaluation.model.descriptor.key.id if decision.selected else None
    report(selected == "primary", f"selection picks the best eligible model ({selected})")
    reasons = {
        row.model.descriptor.key.id: {reason.code for reason in row.rejections}
        for row in decision.rejected
    }
    report(
        reasons.get("costly") == {RejectionCode.METRIC_LIMIT}
        and reasons.get("catalog-only") == {RejectionCode.UNKNOWN_METRIC},
        "hard limits reject violating and unknown metrics with structured reasons",
    )
    report(not calls, "selection does not execute any model")
    again = runtime.select(request)
    report(
        again.model_dump(exclude={"plan"}) == decision.model_dump(exclude={"plan"}),
        "selection is deterministic for the same registry and request",
    )

    plan = decision.plan
    if not report(plan is not None, "selection returns an execution plan with an alternative"):
        return
    assert plan is not None
    primary_only = runtime.execute(
        ModelExecutionRequest(plan=plan, input=LanguageInput(prompt="hi"))
    )
    report(
        primary_only.error is not None and len(primary_only.metadata.attempts) == 1,
        "without explicit authorization only the primary is attempted",
    )
    result = asyncio.run(
        runtime.aexecute(
            ModelExecutionRequest(
                plan=plan,
                input=LanguageInput(prompt="hi"),
                options=ExecutionOptions(idempotent=True, allow_fallback=True, timeout=10),
            )
        )
    )
    report(
        isinstance(result.output, LanguageOutput)
        and result.output.text == "backup: hi"
        and result.metadata.used_fallback,
        "authorized idempotent fallback executes the planned alternative",
    )

    try:
        ModelDescriptor(
            key=ModelKey(id="leaky"),
            name="leaky",
            category=Category.LANGUAGE,
            metadata={"api_key": "x"},
        )
    except ValidationError:
        report(True, "credential fields are rejected in descriptor metadata")
    else:
        report(False, "credential fields are rejected in descriptor metadata")


def main() -> int:
    global as_json
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", action="store_true", help="print one JSON object")
    as_json = parser.parse_args().json

    if check_environment():
        try:
            check_behavior()
        except Exception as exc:
            report(False, f"behavior check raised {type(exc).__name__}: {exc}")
    summary = "All checks passed." if not failures else f"{len(failures)} check(s) failed."
    if as_json:
        print(json.dumps({"ok": not failures, "summary": summary, "checks": results}))
    else:
        print(summary)
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
