"""Shared, local Standard-mix preference; independent of playback lifecycle."""
import json
from pathlib import Path
from json_store import write_json_atomic

PATH = Path(__file__).resolve().parents[1] / 'data' / 'mix_settings.json'
DEFAULT = 1


def get_level(path=None):
    try:
        value = json.loads(Path(path or PATH).read_text(encoding='utf-8')).get('discovery_level')
        return value if type(value) is int and value in (0, 1, 2) else DEFAULT
    except (OSError, ValueError, AttributeError):
        return DEFAULT


def set_level(value, path=None):
    if type(value) is not int or value not in (0, 1, 2):
        raise ValueError('Choose Familiar, Balanced or Adventurous.')
    target = Path(path or PATH)
    target.parent.mkdir(parents=True, exist_ok=True)
    write_json_atomic(target, dict(version=1, discovery_level=value))


def block_kinds(available, history, level=DEFAULT):
    """Target a discovery attempt every 5/3/2 blocks, including local replacements."""
    period = (5, 3, 2)[level]
    kinds = list(available)
    window = history[-(period - 1):]
    attempted = any(b['kind'] == 'discovery' or b.get('discovery_attempted', False) for b in window)
    if len(window) == period - 1 and not attempted:
        return ['discovery'] if 'discovery' in available else kinds
    if history:
        kinds = [kind for kind in kinds if kind != 'discovery'] or kinds
        if len(kinds) > 1:
            kinds = [kind for kind in kinds if kind != history[-1]['kind']]
    return kinds
