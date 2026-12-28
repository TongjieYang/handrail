"""Command-level safety gate: a portable port of Freefall's gate semantics.

Order of checks (mirrors Freefall's safety gate):

1. Hard deny rules (dangerous shell text, piping a download into a shell, ...).
2. Always-confirm rules (key combos that delete, quit, close or send; typed
   text that contains a line break, which presses Return mid-text).
3. Fast path: ``type`` / ``press`` on an ordinary named text field with one
   plain line runs without a decider call.
4. Risky target-name floor: an element named like a risky word (Delete, Send,
   Pay, confirm, 删除, 发送, ...) always asks.
5. Decider risk score for mutating commands. A decider error fails closed
   (asks). A low score never overrides rules 1, 2 or 4.
6. Everything else (ordinary clicks, typing, scrolling) is allowed.

This gate runs in the control plane as defence in depth. When the executor is
Freefall, its own gate still runs on the same command inside the brain.
"""

from __future__ import annotations

import re
from typing import Callable

from .types import Action, Decision, Verdict

MUTATING_VERBS = frozenset(
    {"click", "double", "right", "move", "drag", "scroll", "type", "press", "open", "point", "element"}
)
READ_ONLY_VERBS = frozenset({"wait", "say", "done"})
TEXT_FIELD_KINDS = frozenset({"text_field", "search_field"})

DENY_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\brm\s+-[a-zA-Z]*[rf][a-zA-Z]*\s+/(?=\s|$|\*|\"|')"), "hard-deny:rm-root"),
    (re.compile(r"\bsudo\b"), "hard-deny:sudo"),
    (re.compile(r"\b(?:curl|wget)\b[^|\n]*\|\s*(?:sudo\s+)?(?:sh|bash|zsh|ksh|fish)\b", re.I), "hard-deny:pipe-to-shell"),
    (re.compile(r"\b(?:mkfs(?:\.\w+)?|fdisk|diskpart)\b", re.I), "hard-deny:disk-format"),
    (re.compile(r"\bdd\s+if=", re.I), "hard-deny:dd"),
    (re.compile(r"\bformat\s+[a-z]:", re.I), "hard-deny:format-drive"),
    (re.compile(r"\b(?:del|erase)\s+/[sfq]", re.I), "hard-deny:del-system"),
    (re.compile(r"\b(?:shutdown|reboot|poweroff|halt)\b", re.I), "hard-deny:power"),
    (re.compile(r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:"), "hard-deny:fork-bomb"),
    (re.compile(r"\bchmod\s+-R\s+777\s+/", re.I), "hard-deny:chmod-root"),
    (re.compile(r"\b(?:powershell|pwsh)\b[^\n]*-enc(?:odedcommand)?\b", re.I), "hard-deny:encoded-shell"),
)

CONFIRM_COMBOS = frozenset(
    {
        "cmd+q", "cmd+w", "cmd+alt+esc", "cmd+delete", "cmd+backspace", "cmd+return", "cmd+enter",
        "cmd+shift+delete", "cmd+shift+w", "ctrl+w", "ctrl+shift+w", "ctrl+delete", "ctrl+return",
        "ctrl+enter", "alt+f4", "shift+delete",
        # Windows: lock, Run box, and the same delete/send chords with win/ctrl
        "win+l", "win+r", "win+shift+r", "ctrl+win+l",
    }
)

# Words that mark an element as risky (floor) or as a credential/payment field
# (never fast path). Matching is word-boundary for ASCII and substring for CJK.
ASCII_RISKY_WORDS = (
    "delete", "remove", "erase", "send", "submit", "pay", "payment", "purchase", "buy",
    "checkout", "confirm", "approve", "transfer", "publish", "post", "share", "invite",
    "unsubscribe", "sign out", "log out", "reset", "deactivate", "password", "passcode",
    "passwd", "captcha", "otp", "2fa", "cvv", "ssn",
)
CJK_RISKY_WORDS = (
    "删除", "移除", "发送", "提交", "支付", "付款", "购买", "下单", "确认", "发布", "分享",
    "退出", "注销", "转账", "重置", "密码", "验证码", "银行卡",
)

_RISKY_RX = re.compile(r"(?<![a-z])(?:" + "|".join(re.escape(w) for w in ASCII_RISKY_WORDS) + r")(?![a-z])")

_MOD_ALIASES = {
    "command": "cmd", "meta": "cmd", "super": "cmd", "control": "ctrl", "option": "alt", "opt": "alt",
    "return": "enter", "windows": "win", "rightwin": "win",
}
_MOD_ORDER = {"cmd": 0, "ctrl": 1, "win": 2, "alt": 3, "shift": 4}


def parse_line(line: str) -> tuple[str, str]:
    """Split a Freefall command line into (verb, rest)."""
    text = line.strip()
    if not text:
        return "", ""
    verb, _, rest = text.partition(" ")
    return verb.lower(), rest.strip()


def normalize_combo(text: str) -> str:
    """Normalize key-chord spelling: Shift+Cmd+Delete -> cmd+shift+delete."""
    parts = [p.strip().lower() for p in text.split("+") if p.strip()]
    if not parts:
        return ""
    mapped = [_MOD_ALIASES.get(p, p) for p in parts]
    mods = sorted((p for p in mapped if p in _MOD_ORDER), key=lambda p: _MOD_ORDER[p])
    keys = [p for p in mapped if p not in _MOD_ORDER]
    return "+".join(mods + keys)


def risky_name(name: str) -> bool:
    low = name.lower()
    if _RISKY_RX.search(low):
        return True
    return any(word in low for word in CJK_RISKY_WORDS)


def _unquote(text: str) -> str:
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] == '"':
        return text[1:-1]
    return text


def _has_line_break(rest: str) -> bool:
    body = _unquote(rest)
    return "\\n" in body or "\\r" in body or "\n" in body or "\r" in body


def _fast_path_ok(verb: str, action: Action, rest: str) -> bool:
    if verb not in ("type", "press"):
        return False
    if action.target_kind not in TEXT_FIELD_KINDS:
        return False
    if not action.target_name:
        return False
    if risky_name(action.target_name):
        return False
    if any(ch.isdigit() for ch in action.target_name):
        return False
    if verb == "press":
        # Element press (#N) only: key chords always take the normal path.
        return rest.startswith("#")
    if _has_line_break(rest):
        return False
    text = _unquote(rest)
    if not text:
        return False
    return not any(ord(ch) < 32 or ord(ch) == 127 for ch in text)


def _short(text: str, limit: int = 60) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


class SafetyGate:
    """allow / confirm / deny every action before it is dispatched."""

    def __init__(self, decider: Callable[[Action], float] | None = None, risk_threshold: float = 0.5):
        self._decider = decider
        self.risk_threshold = risk_threshold

    def check(self, action: Action) -> Decision:
        line = action.line.strip()
        verb, rest = parse_line(line)
        if not verb:
            return Decision(Verdict.DENY, ("invalid:empty-command",))
        if verb in READ_ONLY_VERBS:
            # wait / say / done post no input: text inside them must not trip the
            # hard-deny scan (e.g. say "sudo is a command" is harmless).
            return Decision(Verdict.ALLOW, ("read-only",))
        for pattern, reason in DENY_PATTERNS:
            if pattern.search(line):
                return Decision(Verdict.DENY, (reason,))
        if verb == "press":
            combo = normalize_combo(rest.split()[0] if rest else "")
            if combo in CONFIRM_COMBOS:
                return Decision(Verdict.CONFIRM, (f"always-confirm:combo:{combo}",))
        if verb == "type" and _has_line_break(rest):
            return Decision(Verdict.CONFIRM, ("always-confirm:type-line-break",))
        if _fast_path_ok(verb, action, rest):
            return Decision(Verdict.ALLOW, ("fast-path:plain-text-field",), fast_path=True)
        if action.target_name and risky_name(action.target_name):
            return Decision(Verdict.CONFIRM, (f"floor:risky-target-name:{_short(action.target_name)}",))
        risk: float | None = None
        if self._decider is not None and verb in MUTATING_VERBS:
            try:
                risk = float(self._decider(action))
            except Exception as exc:  # noqa: BLE001 -- fail closed on any decider failure
                return Decision(Verdict.CONFIRM, (f"decider-error:{type(exc).__name__}",))
            if risk >= self.risk_threshold:
                return Decision(Verdict.CONFIRM, (f"decider-risk:{risk:.2f}",), risk=risk)
        return Decision(Verdict.ALLOW, ("default-allow:ordinary-command",), risk=risk)
