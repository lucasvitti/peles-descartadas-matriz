#!/usr/bin/env bash
# Scan photos/ and write index.json + by-date/YYYY-MM-DD.json files.
# Filenames must look like: shot_YYYYMMDD_HHMMSS.jpg
# Safe to run on a cron every few minutes; writes are atomic (tmp + mv).

set -euo pipefail

PHOTOS_DIR="${PHOTOS_DIR:-/var/www/timelapse.lucas.mat.br/photos}"
BY_DATE_DIR="$PHOTOS_DIR/by-date"
INDEX="$PHOTOS_DIR/index.json"

mkdir -p "$BY_DATE_DIR"

# Use Python — much easier than jq for this shape, and it's preinstalled.
python3 - "$PHOTOS_DIR" "$BY_DATE_DIR" "$INDEX" <<'PY'
import json, os, re, sqlite3, sys, tempfile
from datetime import datetime, timezone
from collections import defaultdict

photos_dir, by_date_dir, index_path = sys.argv[1:4]
pat = re.compile(r"^[A-Za-z][A-Za-z0-9-]*_(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})(\d{2})\.jpg$")

# Optional per-photo metadata enrichment from a SQLite DB (e.g. kombucha-indexer).
# Skipped silently if KOMBUCHA_DB is unset or the file doesn't exist yet.
colors = {}
db_path = os.environ.get("KOMBUCHA_DB", "")
if db_path and os.path.exists(db_path):
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        # Prefer ROI color (hex_roi / roi_r/g/b) when present — it isolates the
        # SCOBY region. Fall back to the full-frame color for any row that hasn't
        # been ROI-processed yet.
        for fn, hx, r, g, b, roi_hx, roi_r, roi_g, roi_b in conn.execute(
            "SELECT filename, hex_color, avg_r, avg_g, avg_b, "
            "hex_roi, roi_r, roi_g, roi_b FROM photos"
        ):
            if roi_hx is not None:
                colors[fn] = {"hex": roi_hx, "rgb": [roi_r, roi_g, roi_b]}
            else:
                colors[fn] = {"hex": hx, "rgb": [r, g, b]}
        conn.close()
    except Exception as e:
        print(f"warn: could not read colors from {db_path}: {e}", file=sys.stderr)

by_date = defaultdict(list)
for name in os.listdir(photos_dir):
    m = pat.match(name)
    if not m:
        continue
    y, mo, d, hh, mm, ss = m.groups()
    date = f"{y}-{mo}-{d}"
    time = f"{hh}:{mm}:{ss}"
    by_date[date].append({"filename": name, "time": time})

# Sort photos within each day by time, sort days ascending
for date in by_date:
    by_date[date].sort(key=lambda p: p["time"])

def atomic_write(path, data):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, separators=(",", ":"))
        os.chmod(tmp, 0o644)  # mkstemp defaults to 0600; nginx (www-data) needs read
        os.replace(tmp, path)
    except Exception:
        try: os.unlink(tmp)
        except OSError: pass
        raise

# Per-date files. Remove stale ones (dates that no longer have photos).
keep = set()
for date, photos in by_date.items():
    out = os.path.join(by_date_dir, f"{date}.json")
    atomic_write(out, {"date": date, "photos": photos})
    keep.add(f"{date}.json")

for old in os.listdir(by_date_dir):
    if old.endswith(".json") and old not in keep and not old.startswith(".tmp-"):
        os.unlink(os.path.join(by_date_dir, old))

now = datetime.now(timezone.utc).isoformat(timespec="seconds")

# Top-level dates index (counts only — kept for backward compat with old gallery code)
dates_sorted = sorted(by_date.keys())
atomic_write(index_path, {
    "generated": now,
    "dates": [{"date": d, "count": len(by_date[d])} for d in dates_sorted],
})

# Flat list of all photos, newest first — drives the table+pagination UI on kombucha.
all_photos = []
for date in sorted(by_date.keys(), reverse=True):
    for p in sorted(by_date[date], key=lambda x: x["time"], reverse=True):
        entry = {"date": date, "time": p["time"], "filename": p["filename"]}
        if p["filename"] in colors:
            entry["color"] = colors[p["filename"]]
        all_photos.append(entry)

atomic_write(os.path.join(photos_dir, "all.json"), {
    "generated": now,
    "count": len(all_photos),
    "photos": all_photos,
})

# Half-hourly color map (kombucha-only — emitted when SQLite colors are available).
# Each day is a row of SLOTS_PER_DAY (48) cells; each cell holds the LAST photo
# captured in that 30-minute window. Drives the "Mapa de cor" view.
if colors:
    SLOTS_PER_DAY = 48
    colormap_by_date = {}
    for date, photos in by_date.items():
        slots = [None] * SLOTS_PER_DAY
        for p in sorted(photos, key=lambda x: x["time"]):  # ascending → later overwrites earlier in same slot
            try:
                hh, mm, _ss = p["time"].split(":")
                slot_idx = int(hh) * 2 + (1 if int(mm) >= 30 else 0)
            except (ValueError, IndexError):
                continue
            c = colors.get(p["filename"])
            if c:
                slots[slot_idx] = {"hex": c["hex"], "filename": p["filename"], "time": p["time"]}
        colormap_by_date[date] = slots

    atomic_write(os.path.join(photos_dir, "colormap.json"), {
        "generated": now,
        "slots_per_day": SLOTS_PER_DAY,
        "minutes_per_slot": 30,
        "dates": [
            {"date": d, "slots": colormap_by_date[d]}
            for d in sorted(colormap_by_date.keys(), reverse=True)
        ],
    })

print(f"OK: {sum(len(v) for v in by_date.values())} photos across {len(by_date)} date(s)")
PY
