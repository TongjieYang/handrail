# Security model

Handrail's goal is to keep a computer-use agent inside an authorized task scope and to
make "done" mean something checkable. The vocabulary is NVIDIA's (NOCA paper and the
"Five Controls" blog); the implementation is independent.

## Threat model

- **Misled model**: the model reads untrusted content (web page, email, document) that
  tries to steer it into an out-of-scope action. Limits must be enforced outside the model.
- **Buggy model**: it proposes a stale action, repeats an action with an unknown outcome,
  or claims success without evidence.
- **Bad executor / hostile tool**: an executor may fail, hang or return garbage; the
  control plane treats every uncertain outcome as unknown and never replays it.
- **Credential exposure**: model keys and tokens must not be reachable from the executor
  process.

Out of scope: a compromised operator host, a malicious OS kernel, or bypassing platform
anti-abuse systems (Handrail is for authorized/consented automation only and provides no
anti-detection features).

## The five controls, mapped to code

| Control | Where | Test evidence |
|---|---|---|
| 1. Separation of authority | executor subprocess env built by `freefall_mcp.sanitized_env` (drops `*API_KEY*`, `*TOKEN*`, `*SECRET*`, `*PASSWORD*`, `*CREDENTIAL*` except `FREEFALL_*`); control plane and executor are separate processes; the executor only receives one command line at a time | `test_sanitized_env_drops_secrets` |
| 2. Observation-bound actions | `TaskRuntime._execute`: action ref must equal current `obs.ref`; otherwise `action.refused{stale-observation}`, re-observe once, then `stale_observation` failure; nothing dispatched | `test_stale_observation_is_refused_and_never_dispatched` |
| 3. Reconciliation instead of replay | `action.intent` written before `executor.act`; `uncertain` → `AWAITING_INPUT(reconcile_required)`; `Journal.unresolved()` blocks completion until `reconcile.resolved{outcome_known}` | `test_uncertain_outcome_asks_for_reconcile_and_does_not_replay`, `test_unresolved_and_reconcile` |
| 4. Exact-call approvals | `ApprovalStore`: approval bound to action digest + observation ref; single use; `decide` only once; `invalidate_all` on resume/target change; after grant the runtime re-observes and refuses if the screen digest changed (`RuntimeConfig.recheck_after_approval`) | `test_grant_and_consume_once`, `test_exact_call_digest_mismatch`, `test_exact_call_observation_mismatch`, `test_invalidate_all_expires_pending_and_granted`, `test_approval_recheck_refuses_when_screen_changed`, `test_approval_consume_error_fails_closed` |
| 5. Evidence-gated completion | `check_completion`: every requirement cites an observation recorded in this run; steps must be succeeded; no unresolved intents | `test_evidence_gate_blocks_success_without_citations`, `test_evidence_gate_rejects_unknown_observation` |

## Command-level gate (SafetyGate)

Order of checks (a port of Freefall's gate semantics):

1. **Hard deny** — `rm -rf /`, `sudo`, `curl … | sh`, disk formatting, `dd if=`, `del /s`, `shutdown/reboot`, fork bomb, `chmod -R 777 /`, encoded PowerShell. → `DENY`
2. **Always confirm** — risky key chords (quit/close/delete/send: `cmd+q`, `cmd+w`, `alt+f4`, `shift+delete`, `cmd+return`, …) and `type` text containing a line break. → `CONFIRM`
3. **Fast path** — `type` or element `press #N` on an ordinary named text/search field, single plain line, name without risk words or digits. → `ALLOW` (no decider call)
4. **Risky target-name floor** — the element under the action is named like Delete/Send/Pay/Submit/confirm or 删除/发送/支付/确认/密码/验证码 … → `CONFIRM`
5. **Decider risk** — optional `decider(action) -> float`; `>= threshold` → `CONFIRM`; any decider exception → `CONFIRM` (fail closed).
6. Everything else → `ALLOW`.

A low risk score never overrides rules 1, 2 or 4.

## Fail-closed checklist

- [x] confirm without an approver → `AWAITING_INPUT`, no dispatch
- [x] approver denies or times out → task failed, no dispatch
- [x] screen digest changed after approval → refused, failed closed
- [x] approval consume error or exact-call mismatch → refused, failed closed
- [x] read-only verbs (`wait`, `say`, `done`) post no input and skip the deny scan
- [x] Windows chords `win+l`, `win+r`, `win+shift+r`, `ctrl+win+l` always confirm
- [x] stale observation → refused, re-observe once, still stale → failed
- [x] gate deny → task failed, no dispatch
- [x] decider error → confirm
- [x] executor exception → uncertain → reconcile, never replay
- [x] missing citation / unknown observation / unresolved outcome → not succeeded
- [x] executor env stripped of model keys and tokens

## What Handrail does not do

- No anti-detection, fingerprint spoofing, proxy rotation to dodge blocks, CAPTCHA or login bypass.
- It does not claim a platform allows automation; that is the operator's authorization to confirm.
- It is not a sandbox: isolation (VM, container) is the job of the environment Handrail runs in (for example NVIDIA NOCA's OpenShell sandbox, or a dedicated VM).
