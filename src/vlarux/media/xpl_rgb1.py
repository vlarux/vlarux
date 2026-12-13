from __future__ import annotations

"""XPolicyLab `XPL-RGB1` JPEG COM marker detector (verified commit a286899b).

Exact 12-byte JPEG COM segment: `FF FE 00 0A 58 50 4C 2D 52 47 42 31`.
Fixed-width HDF5 byte buffers must strip trailing NUL bytes (`rstrip(b"\\0")`) before scanning.
- Marker present -> standard conforming RGB JPEG (PIL/browser needs NO swap; cv2 needs BGR2RGB).
- Marker absent  -> legacy BGR-reversed JPEG (PIL/browser MUST swap R<->B; cv2 returns RGB).
"""

XPL_RGB1_PAYLOAD = b"XPL-RGB1"
XPL_RGB1_SEGMENT = b"\xff\xfe\x00\x0a" + XPL_RGB1_PAYLOAD
_STANDALONE_MARKERS = frozenset({0x01, 0xD8, 0xD9, 0xD0, 0xD1, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7})


def has_xpl_rgb1_marker(jpeg_bytes: bytes | bytearray | memoryview) -> bool:
    """Scan JPEG header segments up to SOS (`FF DA`) for the exact 12-byte `XPL-RGB1` COM marker."""
    buf = bytes(jpeg_bytes).rstrip(b"\x00")
    n = len(buf)
    if n < 4 or buf[0] != 0xFF or buf[1] != 0xD8:
        return False

    pos = 2
    while pos + 1 < n:
        # Skip optional 0xFF padding bytes
        while pos < n and buf[pos] != 0xFF:
            pos += 1
        while pos < n and buf[pos] == 0xFF:
            pos += 1
        if pos >= n:
            return False

        marker = buf[pos]
        pos += 1

        if marker == 0xDA:  # Start of Scan (SOS) — header ended
            return False
        if marker in _STANDALONE_MARKERS:
            continue
        if pos + 2 > n:
            return False

        seg_len = (buf[pos] << 8) | buf[pos + 1]
        if seg_len < 2 or pos + seg_len > n:
            return False

        if marker == 0xFE and seg_len == 10 and buf[pos + 2 : pos + 10] == XPL_RGB1_PAYLOAD:
            return True
        pos += seg_len

    return False
