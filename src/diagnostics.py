"""Bounded local event history. Never records prompts, credentials or responses."""
import contextvars
import functools
import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import time
from datetime import datetime, timezone
import uuid

_logger = None
_session = None
_request = contextvars.ContextVar('diagnostic_request', default=None)


class QuietHandler(RotatingFileHandler):
    def handleError(self, record):
        pass  # Diagnostics must never interrupt playback or expose event contents.


def configure(directory=None, *, max_bytes=2 * 1024 * 1024, backups=5):
    global _logger, _session
    close()
    try:
        directory = Path(directory) if directory is not None else Path(__file__).resolve().parents[1] / 'data'
        directory.mkdir(parents=True, exist_ok=True)
        handler = QuietHandler(directory / 'dj_events.jsonl', maxBytes=max_bytes,
                               backupCount=backups, encoding='utf-8')
        handler.setFormatter(logging.Formatter('%(message)s'))
        _logger = logging.Logger('dj_events', level=logging.INFO)
        _logger.propagate = False
        _logger.addHandler(handler)
        _session = uuid.uuid4().hex
        emit('session_started')
    except OSError:
        close()


def close():
    global _logger
    if _logger is not None:
        for handler in _logger.handlers:
            handler.close()
    _logger = None


def emit(event, **fields):
    if _logger is None:
        return
    try:
        fields = {k: v[:512] if isinstance(v, str) else v for k, v in fields.items()}
        _logger.info(json.dumps(dict(time=datetime.now(timezone.utc).isoformat(),
                                    session=_session, event=event, **fields), ensure_ascii=False))
    except Exception:
        pass


def response_cost(response):
    state = _request.get()
    if state is not None:
        from ai_costs import estimate
        amount = estimate(response) if isinstance(response, dict) else None
        state['unknown_cost'] |= amount is None
        if amount is not None:
            state['cost_usd'] += amount / 1_000_000_000


def attempt(number):
    state = _request.get()
    if state is not None:
        state['attempts'] = number


def model_request(function):
    @functools.wraps(function)
    def wrapped(*args, **kwargs):
        state = dict(request_id=uuid.uuid4().hex, stage=kwargs.get('stage', 'Musikauswahl'),
                     attempts=0, cost_usd=0.0, unknown_cost=False)
        token = _request.set(state)
        started = time.monotonic()
        emit('ai_started', request_id=state['request_id'], stage=state['stage'])
        outcome, error = 'success', None
        try:
            return function(*args, **kwargs)
        except Exception as exc:
            outcome, error = 'error', type(exc).__name__
            raise
        finally:
            emit('ai_finished', **state, outcome=outcome, error=error,
                 duration_seconds=round(time.monotonic() - started, 3))
            _request.reset(token)
    return wrapped
