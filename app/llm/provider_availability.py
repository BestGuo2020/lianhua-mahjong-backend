"""Keep quota-paused models hidden until an upstream probe succeeds."""

import hashlib
import json
import re
from dataclasses import dataclass
from threading import Lock
from time import monotonic
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.llm.config import LlmProvider, LlmServerConfig

QUOTA_RETRY_AFTER_S = 5 * 60


@dataclass
class _QuotaPause:
    probe_after: float
    probing: bool = False


_paused: dict[tuple[str, bytes, str], _QuotaPause] = {}
_lock = Lock()
_QUOTA_CODES = re.compile(r'\b(insufficient_quota|billing_hard_limit_reached|insufficient_balance)\b', re.I)
_RATE_LIMIT = re.compile(
    r'rate.?limit|per (?:minute|second)|tokens? per|requests? per|\b(?:TPM|RPM|RPS)\b|速率|每分钟|每秒', re.I)
_EXHAUSTED = re.compile(
    r'\b(?:free\s+)?quota\s+(?:is\s+)?exhausted\b|'
    r'\binsufficient (?:account )?(?:balance|credits)\b|\bcredit balance is too low\b|'
    r'(?:免费)?额度(?:已)?(?:耗尽|用完)|余额不足', re.I)


def is_quota_exhausted(status: int, body: str) -> bool:
    if status not in (402, 403, 429):
        return False
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        payload = body
    error = payload.get('error', payload) if isinstance(payload, dict) else payload
    if isinstance(error, dict):
        codes = ' '.join(str(error.get(field, '')) for field in ('code', 'type'))
        if _QUOTA_CODES.search(codes):
            return True
        error = error.get('message', '')
    return isinstance(error, str) and not _RATE_LIMIT.search(error) and bool(_EXHAUSTED.search(error))


def _key(provider: 'LlmProvider | LlmServerConfig') -> tuple[str, bytes, str]:
    return (provider.base_url.strip().rstrip('/'),
            hashlib.sha256(provider.api_key.strip().encode()).digest(), provider.model.strip())


def quota_paused(provider: 'LlmProvider | LlmServerConfig') -> bool:
    key = _key(provider)
    with _lock:
        return key in _paused


def pause_quota(provider: 'LlmProvider | LlmServerConfig') -> None:
    key = _key(provider)
    with _lock:
        current = _paused.get(key)
        _paused[key] = _QuotaPause(monotonic() + QUOTA_RETRY_AFTER_S,
                                   probing=current.probing if current else False)


def _due_pause(key: tuple[str, bytes, str]) -> _QuotaPause | None:
    pause = _paused.get(key)
    if pause and not pause.probing and pause.probe_after <= monotonic():
        return pause
    return None


def quota_probe_due(provider: 'LlmProvider') -> bool:
    key = _key(provider)
    with _lock:
        return _due_pause(key) is not None


def begin_quota_probe(provider: 'LlmProvider') -> _QuotaPause | None:
    key = _key(provider)
    with _lock:
        pause = _due_pause(key)
        if pause:
            pause.probing = True
        return pause


def finish_quota_probe(provider: 'LlmProvider', probe: _QuotaPause, *, recovered: bool) -> None:
    key = _key(provider)
    with _lock:
        current = _paused[key]
        # A quota failure from an older in-flight game request can arrive during the probe.
        if current is probe and recovered:
            del _paused[key]
        else:
            current.probing = False
            current.probe_after = monotonic() + QUOTA_RETRY_AFTER_S
