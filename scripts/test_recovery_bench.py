"""Protocol guards. No network, real labels or downloaded media needed."""

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
from scripts import recovery_bench as rb


def test_contact_loss_requires_a_sustained_close() -> None:
    q = np.repeat([2.0, 1.0, 0.0], [20, 24, 11])
    u = np.repeat([2.0, 0.0], [20, 35])
    assert rb.contact_spans(q, u, 1) == [(20, 44)]
    assert rb.evidence(q, u, 1, {})[:5] == [1, 3.21, 0.0, 3.21, 44]
    q[44:] = 2
    u[44:] = 2
    assert rb.evidence(q, u, 1, {})[:5] == [1, 0.0, 0.0, 0.0, None]
    assert rb.evidence(q, u, 1, {25: 6.0, 43: 32.0})[:5] == [1, 0.0, 0.5, 0.5, 25]
    assert rb.evidence(q, u, 1, {48: 11.0})[4] is None
    assert rb.contact_spans(q[:25], u[:25], 1) == []


def test_nearest_ties_duration_and_pairing() -> None:
    assert rb.tie_limits({1: 20, 2: 20, 3: 20, 4: 21, 5: 22}, {2, 3, 4}, 3) == (1, 2)
    assert rb.paired({1, 3}, {1, 3}) == {"gain": 0, "lost": 0, "adjusted_p": 1.0}
    assert rb.paired(set(range(6)), set())["adjusted_p"] == 0.03125
    records = {
        k: {"source": v, "frames": str(length), "combined": "3"}
        for k, v, length in [(7, "b", 20), (8, "a", 20), (9, "c", 21)]
    }
    assert rb.rank(records, "combined") == [9, 8, 7]


def test_motion_rejects_blank_view() -> None:
    image = np.zeros((480, 640), dtype=np.uint8)
    assert rb.relative(image, image) is None


def test_lock_before_reading_labels(tmp_path: Path) -> None:
    scores = tmp_path / "scores.csv"
    scores.write_text("id,source" + chr(10) + "0,unseen", encoding="utf8")
    data = {
        "revision": rb.REV,
        "protocol": rb.source_hash(rb.PROTOCOL),
        "code": rb.source_hash(Path(rb.__file__)),
        "scores": hashlib.sha256(b"other").hexdigest(),
    }
    (tmp_path / "lock.json").write_text(json.dumps(data), encoding="utf8")
    with pytest.raises(ValueError, match="Changed after scoring: scores"):
        rb.compare(tmp_path, tmp_path)
