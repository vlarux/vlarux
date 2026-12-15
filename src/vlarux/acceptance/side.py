"""Additional evidence when image up corresponds to lifting off a stationary surface."""

from math import dist
from statistics import median

from .tracking import Frame, Transport, transfers


def assess_side(points: list[Frame], periods: list[tuple[int, int]], fps: float) -> list[Transport]:
    events = transfers(points, periods, fps)
    for i, event in enumerate(events):
        until = min(
            event.end + round(0.34 * fps),
            events[i + 1].start if i + 1 < len(events) else points[-1].frame + 1,
        )
        before = [
            p
            for p in points
            if event.start - 0.4 * fps <= p.frame <= event.start + 0.05 * fps and p.target
        ]
        if len(before) < 2:
            continue
        floor = median(p.target[1] for p in before if p.target)
        unit = max(4.0, median(p.size for p in before))
        near = 0
        lift = None
        for j, p in enumerate(points):
            if not event.start <= p.frame < event.end:
                continue
            if p.target is None or p.jaw is None or dist(p.target, p.jaw) > 1.45 * unit:
                near = 0
                continue
            near += 1
            if near < 2 or floor - p.target[1] < 0.6 * unit:
                continue
            if lift is None:
                lift = p.frame
            # Falling in the image alone is also consistent with an intentional lowering.
            # Require the hand to diverge while the target descends quickly and stays apart.
            previous = p
            rapid = False
            for k in range(j + 1, len(points) - 1):
                q = points[k]
                r = points[k + 1]
                if (
                    q.frame >= until
                    or q.frame - p.frame > 0.23 * fps
                    or q.target is None
                    or q.jaw is None
                    or previous.jaw is None
                    or previous.target is None
                    or dist(previous.jaw, q.jaw) > 1.5 * unit
                ):
                    break
                rapid |= (q.target[1] - previous.target[1]) * fps > 6 * unit * (
                    q.frame - previous.frame
                )
                previous = q
                if r.target is None or r.jaw is None or r.frame >= until:
                    continue
                down = q.target[1] - p.target[1]
                if (
                    rapid
                    and down > 0.6 * unit
                    and down - (q.jaw[1] - p.jaw[1]) > 0.65 * unit
                    and dist(q.target, q.jaw) > 1.35 * unit
                    and dist(r.target, r.jaw) > 1.35 * unit
                    and abs(q.target[0] - p.target[0]) < 1.7 * unit
                    and dist(q.jaw, p.jaw) < 3 * unit
                    and r.target[1] >= q.target[1] - 0.3 * unit
                ):
                    event.state = "fall"
                    event.focus = q.frame
                    event.followed_at = lift
                    event.reason = (
                        "descent_before_open"
                        if q.frame < event.end - 0.12 * fps
                        else "descent_near_open"
                    )
                    break
            if event.state == "fall":
                break
        if lift is None and event.state in ("carried", "separated"):
            event.state = "unknown"
            event.reason = "no_visible_lift"
            event.followed_at = None
    return events
