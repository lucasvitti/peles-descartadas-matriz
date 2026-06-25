#!/usr/bin/env python3
"""
Generate 4 ArUco markers for the kombucha rig.

Outputs:
- markers/marker_<id>_<label>.png : one PNG per corner, square, with built-in
  quiet-zone border. Print at 100% scale to get a physical size matching
  MARKER_PX / printer_dpi (600 px at 300 dpi = 2 in = 5.08 cm).
- markers/sheet.png : 2x2 grid of all four markers on one printable image,
  labeled by corner.

Corner convention (camera POV, looking at the SCOBY jar):
  id 0 = top-left   id 1 = top-right
  id 3 = bottom-left  id 2 = bottom-right

The detection code (in the indexer container) uses these IDs to know which
detected marker is which corner of the rectangle.

Usage:
    pip install opencv-python
    python generate_markers.py
"""

from pathlib import Path

import cv2
import numpy as np


# 4x4 bits, up to 50 distinct IDs — comfortably more than the 4 we use.
DICTIONARY = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)

# Each marker is rendered this many pixels per side. At 300 dpi this prints
# at MARKER_PX / 300 inches; 600 px → 2 in → ~5 cm.
MARKER_PX = 600

# id → human label (camera POV looking at the jar)
CORNERS = {
    0: "top-left",
    1: "top-right",
    2: "bottom-right",
    3: "bottom-left",
}

OUT = Path(__file__).resolve().parent / "markers"


def render_marker(marker_id: int) -> np.ndarray:
    return cv2.aruco.generateImageMarker(DICTIONARY, marker_id, MARKER_PX)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)

    individual = {}
    for marker_id, label in CORNERS.items():
        img = render_marker(marker_id)
        path = OUT / f"marker_{marker_id}_{label}.png"
        cv2.imwrite(str(path), img)
        individual[marker_id] = img
        print(f"  wrote {path.name}  (id={marker_id}, {label})")

    # Composite sheet: 2x2 grid with white padding + corner labels.
    pad = 60
    label_h = 60
    cell = MARKER_PX + pad * 2 + label_h
    sheet = np.full((cell * 2, cell * 2, 3), 255, dtype=np.uint8)

    layout = [
        (0, 0, 0),  # id 0  -> top-left of the sheet
        (1, 0, 1),  # id 1  -> top-right of the sheet
        (3, 1, 0),  # id 3  -> bottom-left
        (2, 1, 1),  # id 2  -> bottom-right
    ]
    font = cv2.FONT_HERSHEY_SIMPLEX

    for marker_id, row, col in layout:
        m = cv2.cvtColor(individual[marker_id], cv2.COLOR_GRAY2BGR)
        y0 = row * cell + pad
        x0 = col * cell + pad
        sheet[y0 : y0 + MARKER_PX, x0 : x0 + MARKER_PX] = m
        text = f"id {marker_id} — {CORNERS[marker_id]}"
        cv2.putText(
            sheet,
            text,
            (x0, y0 + MARKER_PX + 45),
            font,
            0.9,
            (0, 0, 0),
            2,
            cv2.LINE_AA,
        )

    sheet_path = OUT / "sheet.png"
    cv2.imwrite(str(sheet_path), sheet)
    print(f"  wrote {sheet_path.name}  (printable 2x2 grid with labels)")

    print(f"\nAll files in: {OUT}")
    print("Print 'sheet.png' at 100% scale (no fit-to-page) to keep markers ~5 cm each.")


if __name__ == "__main__":
    main()
