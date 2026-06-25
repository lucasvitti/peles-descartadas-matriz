#!/usr/bin/env python3
"""
Kombucha photo indexer.

Scans the photos directory every INTERVAL_SECONDS and writes per-photo color
metadata to SQLite. Two color flavors per photo:

  - full-frame avg: average RGB of the entire image (always computed)
  - ROI avg:        average RGB of a quadrilateral region warped to a canonical
                    rectangle (computed when /data/roi.json exists)

The ROI quad is set by the admin tool. Format of roi.json:
  {
    "quad":   [[x,y], [x,y], [x,y], [x,y]],   # TL, TR, BR, BL in source-image px
    "target": {"width": 800, "height": 800},  # canonical view size
    "image_w": 3280, "image_h": 2464,         # for sanity if camera res changes
    "updated_at": "ISO timestamp"
  }

When roi.json appears (or its mtime changes), photos already indexed without an
ROI color get re-processed on the next pass so the gallery catches up.

Also cleans up rows for files that no longer exist on disk (e.g. when photos
are deleted via the admin tool), keeping SQLite in sync with the filesystem.
"""

import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path

import cv2
import numpy as np

PHOTOS_DIR = Path(os.environ.get("PHOTOS_DIR", "/photos"))
DB_PATH    = Path(os.environ.get("DB_PATH", "/data/kombucha.db"))
ROI_PATH   = Path(os.environ.get("ROI_PATH", "/data/roi.json"))
INTERVAL   = int(os.environ.get("INTERVAL_SECONDS", "60"))

# Same pattern as regen-index.sh: prefix_YYYYMMDD_HHMMSS.jpg
FILENAME_RE = re.compile(
    r"^([A-Za-z][A-Za-z0-9-]*)_(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})(\d{2})\.jpg$"
)


# ─── DB ──────────────────────────────────────────────────────────────────────

def init_db() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.execute("""
        CREATE TABLE IF NOT EXISTS photos (
            filename     TEXT PRIMARY KEY,
            capture_ts   TEXT,
            avg_r        INTEGER NOT NULL,
            avg_g        INTEGER NOT NULL,
            avg_b        INTEGER NOT NULL,
            hex_color    TEXT NOT NULL,
            indexed_at   TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_capture_ts ON photos(capture_ts)")
    # Idempotent column adds — older DBs grow these columns on first run.
    for col, decl in [
        ("roi_r",   "INTEGER"),
        ("roi_g",   "INTEGER"),
        ("roi_b",   "INTEGER"),
        ("hex_roi", "TEXT"),
    ]:
        try:
            conn.execute(f"ALTER TABLE photos ADD COLUMN {col} {decl}")
        except sqlite3.OperationalError:
            pass  # column already exists
    conn.commit()
    return conn


# ─── ROI loading + validation ────────────────────────────────────────────────

def load_roi() -> dict | None:
    """Return validated ROI dict or None if file missing / malformed."""
    if not ROI_PATH.exists():
        return None
    try:
        with open(ROI_PATH) as f:
            roi = json.load(f)
        quad = roi.get("quad")
        target = roi.get("target") or {}
        if not (isinstance(quad, list) and len(quad) == 4
                and all(isinstance(p, list) and len(p) == 2 for p in quad)):
            print(f"warn: roi.json quad shape invalid", file=sys.stderr, flush=True)
            return None
        if not ("width" in target and "height" in target):
            print(f"warn: roi.json target missing width/height", file=sys.stderr, flush=True)
            return None
        return roi
    except Exception as e:
        print(f"warn: could not parse {ROI_PATH}: {e}", file=sys.stderr, flush=True)
        return None


# ─── Color computation ───────────────────────────────────────────────────────

def avg_rgb_bgr(img_bgr: np.ndarray) -> tuple[int, int, int]:
    """Average RGB of a BGR image (cv2 native). Returns (r, g, b)."""
    mean = img_bgr.mean(axis=(0, 1))  # [B, G, R]
    return int(mean[2]), int(mean[1]), int(mean[0])


def warp_to_roi(img_bgr: np.ndarray, roi: dict) -> np.ndarray:
    """Perspective-warp the image to the ROI quad's canonical rectangle."""
    src = np.array(roi["quad"], dtype=np.float32)
    tw, th = int(roi["target"]["width"]), int(roi["target"]["height"])
    dst = np.array([[0, 0], [tw, 0], [tw, th], [0, th]], dtype=np.float32)
    H = cv2.getPerspectiveTransform(src, dst)
    return cv2.warpPerspective(img_bgr, H, (tw, th))


def to_hex(r: int, g: int, b: int) -> str:
    return f"#{r:02X}{g:02X}{b:02X}"


# ─── Indexing ────────────────────────────────────────────────────────────────

def parse_capture_ts(filename: str) -> str | None:
    m = FILENAME_RE.match(filename)
    if not m:
        return None
    _prefix, y, mo, d, hh, mm, ss = m.groups()
    return f"{y}-{mo}-{d}T{hh}:{mm}:{ss}"


def index_one(conn: sqlite3.Connection, filename: str, roi: dict | None) -> None:
    path = PHOTOS_DIR / filename
    img = cv2.imread(str(path))
    if img is None:
        raise RuntimeError("cv2.imread returned None")

    # Downsample for the full-frame mean — preserves color, ~50× faster than full-res.
    h, w = img.shape[:2]
    if max(h, w) > 200:
        s = 200.0 / max(h, w)
        img_small = cv2.resize(img, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
    else:
        img_small = img
    r, g, b = avg_rgb_bgr(img_small)
    hex_color = to_hex(r, g, b)

    roi_r = roi_g = roi_b = roi_hex = None
    if roi is not None:
        try:
            warped = warp_to_roi(img, roi)  # use full-res for quad precision
            roi_r, roi_g, roi_b = avg_rgb_bgr(warped)
            roi_hex = to_hex(roi_r, roi_g, roi_b)
        except Exception as e:
            print(f"warn: ROI warp failed for {filename}: {e}", file=sys.stderr, flush=True)

    conn.execute(
        """INSERT INTO photos
           (filename, capture_ts, avg_r, avg_g, avg_b, hex_color,
            roi_r, roi_g, roi_b, hex_roi)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (filename, parse_capture_ts(filename),
         r, g, b, hex_color,
         roi_r, roi_g, roi_b, roi_hex),
    )
    conn.commit()
    suffix = f"  roi={roi_hex}" if roi_hex else ""
    print(f"indexed {filename}: full={hex_color}{suffix}", flush=True)


def reprocess_roi(conn: sqlite3.Connection, filename: str, roi: dict) -> bool:
    """For a photo already in the DB, compute (or refresh) its ROI color."""
    path = PHOTOS_DIR / filename
    img = cv2.imread(str(path))
    if img is None:
        return False
    try:
        warped = warp_to_roi(img, roi)
    except Exception as e:
        print(f"warn: reprocess warp failed for {filename}: {e}", file=sys.stderr, flush=True)
        return False
    r, g, b = avg_rgb_bgr(warped)
    hex_color = to_hex(r, g, b)
    conn.execute(
        "UPDATE photos SET roi_r=?, roi_g=?, roi_b=?, hex_roi=? WHERE filename=?",
        (r, g, b, hex_color, filename),
    )
    conn.commit()
    print(f"re-roi'd {filename}: {hex_color}", flush=True)
    return True


def cleanup_missing(conn: sqlite3.Connection) -> int:
    indexed = [row[0] for row in conn.execute("SELECT filename FROM photos")]
    existing = set(os.listdir(PHOTOS_DIR))
    gone = [f for f in indexed if f not in existing]
    if gone:
        conn.executemany("DELETE FROM photos WHERE filename = ?", [(f,) for f in gone])
        conn.commit()
        print(f"cleaned {len(gone)} missing rows", flush=True)
    return len(gone)


def pass_once(conn: sqlite3.Connection, roi: dict | None) -> tuple[int, int, int]:
    indexed = set(row[0] for row in conn.execute("SELECT filename FROM photos"))
    added = 0
    reprocessed = 0

    for f in sorted(os.listdir(PHOTOS_DIR)):
        if not f.lower().endswith(".jpg") or not FILENAME_RE.match(f):
            continue
        if f in indexed:
            # Already indexed. If ROI exists but this photo has no ROI color yet,
            # back-fill it so old photos pick up the ROI without a full re-index.
            if roi is not None:
                row = conn.execute(
                    "SELECT roi_r FROM photos WHERE filename = ?", (f,)
                ).fetchone()
                if row and row[0] is None:
                    try:
                        if reprocess_roi(conn, f, roi):
                            reprocessed += 1
                    except Exception as e:
                        print(f"error reprocessing {f}: {e}", file=sys.stderr, flush=True)
            continue
        try:
            index_one(conn, f, roi)
            added += 1
        except Exception as e:
            print(f"error indexing {f}: {e}", file=sys.stderr, flush=True)

    cleaned = cleanup_missing(conn)
    return added, cleaned, reprocessed


def main() -> None:
    print(
        f"kombucha-indexer starting "
        f"(photos={PHOTOS_DIR}, db={DB_PATH}, roi={ROI_PATH}, interval={INTERVAL}s)",
        flush=True,
    )
    conn = init_db()
    last_roi_state = None  # to log ROI changes
    while True:
        roi = load_roi()
        # Log when ROI presence flips
        state = "present" if roi else "absent"
        if state != last_roi_state:
            print(f"roi.json: {state}", flush=True)
            last_roi_state = state

        added, cleaned, reprocessed = pass_once(conn, roi)
        if added or cleaned or reprocessed:
            print(
                f"--- pass: +{added}  -{cleaned}  re-roi={reprocessed} ---",
                flush=True,
            )
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
