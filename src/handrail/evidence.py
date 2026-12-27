"""Evidence-gated completion: a task succeeds only when every requirement cites
an eligible observation recorded during the run, and no outcome is unresolved."""

from __future__ import annotations

from collections import defaultdict

from .journal import Journal
from .types import Citation, Observation, Plan, StepStatus


def check_completion(
    plan: Plan,
    citations: list[Citation],
    observations: dict[str, Observation],
    journal: Journal,
) -> tuple[bool, list[str]]:
    problems: list[str] = []
    requirement_ids = {req.id for step in plan.steps for req in step.requirements}

    by_requirement: dict[str, list[Citation]] = defaultdict(list)
    for citation in citations:
        if citation.requirement_id not in requirement_ids:
            problems.append(f"citation for unknown requirement {citation.requirement_id}")
            continue
        if citation.observation_id not in observations:
            problems.append(
                f"requirement {citation.requirement_id} cites an observation not recorded in this run: {citation.observation_id}"
            )
            continue
        by_requirement[citation.requirement_id].append(citation)

    for step in plan.steps:
        if step.status != StepStatus.SUCCEEDED.value:
            problems.append(f"step {step.id} is {step.status}, not succeeded")
        for requirement in step.requirements:
            if not by_requirement.get(requirement.id):
                problems.append(f"requirement {requirement.id} has no eligible citation")

    for intent in journal.unresolved():
        problems.append(f"action intent #{intent['seq']} has an unresolved outcome")

    return (not problems), problems
