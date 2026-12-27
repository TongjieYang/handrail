# Contributing to Handrail

Thanks for helping. Handrail is deliberately small: the control plane is pure Python standard library, so it installs and runs anywhere Python 3.10+ runs.

## Development

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e .
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 -m handrail demo
```

## Ground rules

1. **Safety first.** Every control listed in `docs/security-model.md` must stay fail-closed. A change that makes an uncertain outcome retryable, an approval reusable, or a stale observation executable will be rejected.
2. **No evasion features.** Handrail is for authorized, consented automation. Pull requests that add anti-detection, fingerprint spoofing, CAPTCHA solving, proxy rotation to dodge blocks, or anything that helps bypass a platform's rules will be closed without discussion.
3. **No new runtime dependencies** without a compelling reason; the control plane should stay stdlib-only.
4. **Tests.** New controls or gate rules need a test that shows both the blocked and the allowed path.
5. **Protocol.** Changes to the journal event kinds or the `Executor`/`ActionSource` protocols need a note in `docs/architecture.md` and a compatibility note in the changelog.

## Reporting security issues

See [SECURITY.md](SECURITY.md). Do not open a public issue for an exploitable weakness.
