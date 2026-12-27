# Security Policy

## What Handrail is

Handrail is a small control plane that enforces five controls around a computer-use agent: separation of authority, observation-bound actions, reconciliation instead of replay, exact-call approvals, and evidence-gated completion. See `docs/security-model.md`.

## Design commitments

- Fail closed: unknown, malformed or errored input asks a human; it never silently proceeds.
- Approvals are exact-call, single-use, and expire when the observation or the action changes.
- An action with an uncertain outcome is never replayed automatically.
- Completion needs evidence recorded during the same run.
- Executor subprocesses are started without model keys or tokens from the environment.

## Reporting a vulnerability

Please do not open a public issue. Open a private security advisory on the repository (GitHub → Security → Report a vulnerability) with:

- a description of the issue and the affected file/function;
- a minimal reproduction (a failing test is ideal);
- whether you believe it can be triggered by a malicious model proposal, a malicious executor, or only by a local attacker.

We aim to acknowledge within 72 hours.

## Out of scope

- Weaknesses in Freefall, NVIDIA NOCA, DeepSeek models, or third-party executors: report them upstream.
- Requesting or demonstrating bypasses of platform anti-abuse systems: not a Handrail concern, not accepted.
