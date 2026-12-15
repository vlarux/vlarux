"""Single inspection cue. This is a navigation aid, never a retry verdict."""

from .adaptive import Features


def focus(features: Features, *, vision: bool = True) -> int | None:
    candidates = [a for a in features.attempts if a.empty_seconds > 0]
    if not candidates:
        return None
    if vision:
        event = max(candidates, key=lambda a: min(2.0, a.empty_seconds) * (1 + a.return_score))
    else:
        event = max(candidates, key=lambda a: a.empty_seconds)
    return (event.start + event.end) // 2
