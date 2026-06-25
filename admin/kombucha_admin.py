#!/usr/bin/env python3
"""
Local-only admin tool for the kombucha timelapse project.

Run on Lucas's notebook:
    python kombucha_admin.py
Then open http://127.0.0.1:5000

Operations:
- Preview photos in a date range (live count from VPS).
- Download those photos as a single .tar.gz.
- Delete those photos (both VPS and Pi — otherwise rsync re-uploads them).

Uses the existing SSH aliases `vps` and `pi-kombucha` (passwordless, via key auth).
Binds to 127.0.0.1 only — never reachable from the LAN.
"""

import base64
import datetime
import io
import json
import os
import re
import shlex
import subprocess
import sys
import urllib.request
from datetime import date, timedelta
from pathlib import Path

try:
    from flask import Flask, render_template_string, request, jsonify, Response, abort, send_from_directory
except ImportError:
    print("Flask not installed. Run:  pip install flask", file=sys.stderr)
    sys.exit(1)

HERE = Path(__file__).resolve().parent

VPS_HOST       = "vps"
PI_HOST        = "pi-kombucha"
VPS_PHOTOS_DIR = "/var/www/kombucha.lucas.mat.br/photos"
PI_PHOTOS_DIR  = "/home/lucasvitti/timelapse"
REGEN_CMD      = "/usr/local/bin/kombucha-regen-index.sh"
ROI_PATH_VPS   = "/root/kombucha-indexer/data/roi.json"
PUBLIC_PHOTO_URL_BASE = "https://kombucha.lucas.mat.br/photos"

FILENAME_RE = re.compile(r"^kombucha_(\d{4})(\d{2})(\d{2})_\d{6}\.jpg$")

app = Flask(__name__)


def run_ssh(host: str, cmd: str) -> subprocess.CompletedProcess:
    """Run a command on a remote host via SSH alias. Captures output, never raises."""
    return subprocess.run(
        ["ssh", host, cmd],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )


def list_vps_photos() -> list[str]:
    """Return basenames of all kombucha_*.jpg on the VPS."""
    r = run_ssh(VPS_HOST, f"ls -1 {shlex.quote(VPS_PHOTOS_DIR)}/kombucha_*.jpg 2>/dev/null")
    return [os.path.basename(line) for line in r.stdout.splitlines() if line.strip()]


def filename_date(name: str) -> date | None:
    m = FILENAME_RE.match(name)
    if not m:
        return None
    y, mo, d = map(int, m.groups())
    try:
        return date(y, mo, d)
    except ValueError:
        return None


def filter_by_range(names: list[str], start: date, end: date) -> list[str]:
    if end < start:
        start, end = end, start
    result = []
    for n in names:
        d = filename_date(n)
        if d is not None and start <= d <= end:
            result.append(n)
    return sorted(result)


def parse_iso_date(s: str) -> date:
    return date.fromisoformat(s)


# ─── Templates ───────────────────────────────────────────────────────────────

INDEX_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Kombucha admin</title>
<link rel="icon" type="image/png" href="/favicon.png">
<style>
  :root { --bg:#0e0f12; --fg:#e8e8ea; --dim:#9aa0a6; --border:#2a2d34;
          --elev:#16181d; --accent:#76e1ff; --danger:#ff6b6b; }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--bg); color: var(--fg);
         font-family: ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
         font-size: 15px; line-height: 1.5; }
  header { padding: 0.8rem 1.5rem; background: var(--elev); border-bottom: 1px solid var(--border);
           display: flex; justify-content: space-between; align-items: center; gap: 1rem; }
  header .left { display: flex; align-items: center; gap: 0.6rem; }
  header .logo { width: 36px; height: 36px; border-radius: 6px; object-fit: contain; display: block; }
  header h1 { margin: 0; font-size: 1.1rem; font-weight: 600; }
  header .warn { font-size: 0.85rem; color: var(--dim); }
  header nav { display: flex; gap: 0.5rem; }
  header nav a { color: var(--dim); text-decoration: none; font-size: 0.9rem;
                 padding: 0.3rem 0.7rem; border: 1px solid var(--border); border-radius: 5px; }
  header nav a.active { color: var(--fg); border-color: var(--accent); }
  header nav a:hover { color: var(--fg); }
  header .right { display: flex; align-items: center; gap: 1rem; }
  main { max-width: 720px; margin: 0 auto; padding: 1.5rem; }
  section { background: var(--elev); border: 1px solid var(--border); border-radius: 8px;
            padding: 1.25rem; margin-bottom: 1.25rem; }
  h2 { margin: 0 0 0.75rem; font-size: 1rem; font-weight: 500; color: var(--dim); }
  label { display: inline-block; min-width: 90px; color: var(--dim); font-size: 0.9rem; }
  input[type=date] { background: var(--bg); color: var(--fg); border: 1px solid var(--border);
                     border-radius: 6px; padding: 0.4rem 0.6rem; font-size: 0.95rem; color-scheme: dark; }
  .row { display: flex; align-items: center; gap: 0.75rem; margin-bottom: 0.5rem; flex-wrap: wrap; }
  button { background: var(--elev); color: var(--fg); border: 1px solid var(--border);
           border-radius: 6px; padding: 0.5rem 1rem; font-size: 0.95rem; cursor: pointer; }
  button:hover { border-color: var(--accent); }
  button.primary { border-color: var(--accent); color: var(--accent); }
  button.danger { border-color: var(--danger); color: var(--danger); }
  button.danger:hover { background: var(--danger); color: var(--bg); }
  button:disabled { opacity: 0.4; cursor: not-allowed; }
  .actions { display: flex; gap: 0.5rem; flex-wrap: wrap; margin-top: 1rem; }
  pre.out { background: var(--bg); border: 1px solid var(--border); border-radius: 6px;
            padding: 0.75rem; font-size: 0.85rem; color: var(--dim);
            max-height: 240px; overflow: auto; margin: 1rem 0 0; white-space: pre-wrap; word-break: break-all; }
  .count { font-size: 1.4rem; font-weight: 600; color: var(--accent); }
  .placeholder { color: var(--dim); font-style: italic; font-size: 0.9rem; }
</style>
</head>
<body>
<header>
  <div class="left">
    <img class="logo" src="/favicon.png" alt="">
    <h1>Kombucha admin</h1>
  </div>
  <div class="right">
    <nav>
      <a href="/" class="active">Operações</a>
      <a href="/geometry">Geometria</a>
    </nav>
    <span class="warn">local · 127.0.0.1 only</span>
  </div>
</header>

<main>
  <section>
    <h2>Date range</h2>
    <div class="row">
      <label for="start">Start</label>
      <input type="date" id="start">
    </div>
    <div class="row">
      <label for="end">End</label>
      <input type="date" id="end">
    </div>
    <div class="actions">
      <button id="preview" class="primary">Preview matching</button>
    </div>
    <pre class="out" id="preview-out">No preview yet.</pre>
  </section>

  <section>
    <h2>Download</h2>
    <p class="placeholder">Streams all matching kombucha_*.jpg from the VPS into a single .tar.gz.</p>
    <div class="actions">
      <button id="download">Download .tar.gz</button>
    </div>
  </section>

  <section>
    <h2>Delete</h2>
    <p class="placeholder">Removes matching photos from <em>both</em> VPS and Pi (else rsync re-uploads them).
       Then triggers the VPS index regen.</p>
    <div class="actions">
      <button id="delete" class="danger">Delete matching</button>
    </div>
    <pre class="out" id="delete-out">—</pre>
  </section>

  <section>
    <h2>Data events <span class="placeholder">(future)</span></h2>
    <p class="placeholder">When sensor data exists (temp, sound, etc.), it'll appear here for download alongside the photos.</p>
  </section>
</main>

<script>
const $ = id => document.getElementById(id);

// Default dates: today on both
const todayISO = new Date().toISOString().slice(0,10);
$('start').value = todayISO;
$('end').value   = todayISO;

function dates() {
  return { start: $('start').value, end: $('end').value };
}

async function preview() {
  $('preview-out').textContent = 'Loading…';
  try {
    const r = await fetch('/api/list', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(dates())
    });
    const data = await r.json();
    const sample = data.files.slice(0, 10).join('\\n');
    const more = data.files.length > 10 ? `\\n... (${data.files.length - 10} more)` : '';
    $('preview-out').innerHTML = `<span class="count">${data.count}</span> photos in range\\n\\n${sample}${more}`;
  } catch (e) {
    $('preview-out').textContent = 'Error: ' + e.message;
  }
}

async function doDelete() {
  if (!confirm('Delete matching photos from VPS AND Pi? This cannot be undone.')) return;
  $('delete-out').textContent = 'Deleting…';
  try {
    const r = await fetch('/api/delete', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(dates())
    });
    const data = await r.json();
    $('delete-out').textContent =
      `Deleted ${data.deleted} files.\\nVPS errors: ${data.vps_stderr || '(none)'}\\nPi errors: ${data.pi_stderr || '(none)'}`;
  } catch (e) {
    $('delete-out').textContent = 'Error: ' + e.message;
  }
}

function doDownload() {
  const { start, end } = dates();
  // Open as a download — browser handles the streaming response.
  window.location = `/api/download?start=${start}&end=${end}`;
}

$('preview').addEventListener('click', preview);
$('delete').addEventListener('click', doDelete);
$('download').addEventListener('click', doDownload);
</script>
</body>
</html>
"""


# ─── Geometry editor template ────────────────────────────────────────────────

GEOMETRY_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Kombucha admin — Geometry</title>
<link rel="icon" type="image/png" href="/favicon.png">
<style>
  :root { --bg:#0e0f12; --fg:#e8e8ea; --dim:#9aa0a6; --border:#2a2d34;
          --elev:#16181d; --accent:#76e1ff; --danger:#ff6b6b;
          --handle-1:#76e1ff; --handle-2:#7dffa9; --handle-3:#ffd76b; --handle-4:#ff97c5; }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--bg); color: var(--fg);
         font-family: ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
         font-size: 15px; line-height: 1.5; }
  header { padding: 0.8rem 1.5rem; background: var(--elev); border-bottom: 1px solid var(--border);
           display: flex; justify-content: space-between; align-items: center; gap: 1rem; }
  header .left { display: flex; align-items: center; gap: 0.6rem; }
  header .logo { width: 36px; height: 36px; border-radius: 6px; object-fit: contain; display: block; }
  header h1 { margin: 0; font-size: 1.1rem; font-weight: 600; }
  header .warn { font-size: 0.85rem; color: var(--dim); }
  header nav { display: flex; gap: 0.5rem; }
  header nav a { color: var(--dim); text-decoration: none; font-size: 0.9rem;
                 padding: 0.3rem 0.7rem; border: 1px solid var(--border); border-radius: 5px; }
  header nav a.active { color: var(--fg); border-color: var(--accent); }
  header nav a:hover { color: var(--fg); }
  header .right { display: flex; align-items: center; gap: 1rem; }
  main { max-width: 1120px; margin: 0 auto; padding: 1.5rem; }
  section { background: var(--elev); border: 1px solid var(--border); border-radius: 8px;
            padding: 1.25rem; margin-bottom: 1.25rem; }
  h2 { margin: 0 0 0.75rem; font-size: 1rem; font-weight: 500; color: var(--dim); }
  .canvas-wrap { background: #000; border: 1px solid var(--border); border-radius: 6px;
                 overflow: hidden; display: inline-block; max-width: 100%; }
  canvas { display: block; cursor: crosshair; max-width: 100%; height: auto; touch-action: none; }
  .photo-status { display: flex; justify-content: space-between; align-items: center; gap: 1rem;
                  font-size: 0.85rem; color: var(--dim); margin-bottom: 0.75rem; }
  .help { font-size: 0.85rem; color: var(--dim); margin-top: 0.75rem; }
  .legend { display: flex; gap: 0.75rem; flex-wrap: wrap; margin-top: 0.5rem; font-size: 0.8rem; }
  .legend span { display: flex; align-items: center; gap: 0.3rem; }
  .legend i { width: 10px; height: 10px; border-radius: 50%; display: inline-block; }
  label { display: inline-block; min-width: 90px; color: var(--dim); font-size: 0.9rem; }
  input[type=number] { background: var(--bg); color: var(--fg); border: 1px solid var(--border);
                       border-radius: 6px; padding: 0.4rem 0.6rem; font-size: 0.95rem;
                       width: 90px; color-scheme: dark; }
  .row { display: flex; align-items: center; gap: 0.75rem; margin-bottom: 0.5rem; flex-wrap: wrap; }
  button { background: var(--elev); color: var(--fg); border: 1px solid var(--border);
           border-radius: 6px; padding: 0.5rem 1rem; font-size: 0.95rem; cursor: pointer;
           font-family: inherit; }
  button:hover { border-color: var(--accent); }
  button.primary { border-color: var(--accent); color: var(--accent); }
  button.danger { border-color: var(--danger); color: var(--danger); }
  button.danger:hover { background: var(--danger); color: var(--bg); }
  button.ghost { color: var(--dim); }
  .actions { display: flex; gap: 0.5rem; flex-wrap: wrap; }
  pre.out { background: var(--bg); border: 1px solid var(--border); border-radius: 6px;
            padding: 0.75rem; font-size: 0.85rem; color: var(--dim);
            max-height: 200px; overflow: auto; margin: 1rem 0 0; white-space: pre-wrap; word-break: break-all; }
</style>
</head>
<body>
<header>
  <div class="left">
    <img class="logo" src="/favicon.png" alt="">
    <h1>Kombucha admin</h1>
  </div>
  <div class="right">
    <nav>
      <a href="/">Operações</a>
      <a href="/geometry" class="active">Geometria</a>
    </nav>
    <span class="warn">local · 127.0.0.1 only</span>
  </div>
</header>

<main>
  <section>
    <h2>Foto de referência</h2>
    <div class="photo-status">
      <span id="photo-info">carregando…</span>
      <button id="refresh">↻ Atualizar foto</button>
    </div>
    <div class="canvas-wrap">
      <canvas id="editor" width="800" height="600"></canvas>
    </div>
    <p class="help">
      Arraste os quatro cantos da SCOBY na ordem: <b>1</b> topo-esquerda · <b>2</b> topo-direita · <b>3</b> base-direita · <b>4</b> base-esquerda.
    </p>
    <div class="legend">
      <span><i style="background:var(--handle-1)"></i> 1 · TL</span>
      <span><i style="background:var(--handle-2)"></i> 2 · TR</span>
      <span><i style="background:var(--handle-3)"></i> 3 · BR</span>
      <span><i style="background:var(--handle-4)"></i> 4 · BL</span>
    </div>
  </section>

  <section>
    <h2>Tamanho da seleção</h2>
    <div class="row">
      <label for="src-w">Largura (px)</label>
      <input type="text" id="src-w" readonly value="—">
      <label for="src-h">Altura (px)</label>
      <input type="text" id="src-h" readonly value="—">
      <span id="src-ratio" class="placeholder"></span>
    </div>
    <p class="help">Média dos lados opostos do polígono — reflete o tamanho real da região selecionada na imagem original. Atualiza enquanto você arrasta os cantos.</p>
  </section>

  <section>
    <h2>Tamanho de saída</h2>
    <div class="row">
      <label for="target-w">Largura (px)</label>
      <input type="number" id="target-w" value="800" min="50" max="3000">
      <label for="target-h">Altura (px)</label>
      <input type="number" id="target-h" value="800" min="50" max="3000">
      <button id="use-src" type="button">↓ Usar tamanho da seleção</button>
    </div>
    <p class="help">Resolução da imagem "canônica" após o warp. Próxima da proporção real da SCOBY dá leituras de cor mais coerentes.</p>
  </section>

  <section>
    <div class="actions">
      <button id="save" class="primary">Salvar ROI</button>
      <button id="reset" class="danger">Remover ROI</button>
      <button id="defaults" class="ghost">Restaurar padrões</button>
    </div>
    <pre class="out" id="status">—</pre>
  </section>
</main>

<script>
const $ = id => document.getElementById(id);
const canvas = $('editor');
const ctx = canvas.getContext('2d');
const HANDLE_R = 14;        // canvas-px hit radius

let img = null;             // current Image
let imgW = 0, imgH = 0;     // natural image size
let scale = 1;              // canvas px per image px
let quad = null;            // [[x,y]x4] in image coords
let dragging = -1;          // index of dragged corner, -1 = none
let currentPhoto = '';

function defaultQuad() {
  const mx = imgW * 0.20, my = imgH * 0.20;
  return [
    [mx,        my       ],   // TL
    [imgW - mx, my       ],   // TR
    [imgW - mx, imgH - my],   // BR
    [mx,        imgH - my],   // BL
  ];
}

function fitCanvasToImage() {
  // Scale image to a reasonable display width; preserve aspect ratio.
  const maxW = Math.min(1060, window.innerWidth - 60);
  scale = Math.min(1, maxW / imgW);
  canvas.width  = Math.round(imgW * scale);
  canvas.height = Math.round(imgH * scale);
}

function imgToCanvas(p)  { return [p[0] * scale, p[1] * scale]; }
function canvasToImg(x,y){ return [x / scale,    y / scale];    }

function dist(a, b) {
  const dx = a[0] - b[0], dy = a[1] - b[1];
  return Math.sqrt(dx * dx + dy * dy);
}

// Average of opposite sides — gives a faithful "average width / height" for
// trapezoidal quads. Bounding-box would lie when the quad is rotated.
function quadSize() {
  if (!quad) return null;
  const top    = dist(quad[0], quad[1]);
  const bottom = dist(quad[3], quad[2]);
  const left   = dist(quad[0], quad[3]);
  const right  = dist(quad[1], quad[2]);
  return { w: Math.round((top + bottom) / 2), h: Math.round((left + right) / 2) };
}

function updateSize() {
  const s = quadSize();
  if (!s) {
    $('src-w').value = '—'; $('src-h').value = '—'; $('src-ratio').textContent = '';
    return;
  }
  $('src-w').value = s.w;
  $('src-h').value = s.h;
  const r = s.h ? (s.w / s.h) : 0;
  $('src-ratio').textContent = `proporção ${r.toFixed(2)} : 1`;
}

function draw() {
  if (!img) return;
  ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
  if (!quad) return;

  // Quad polygon
  ctx.beginPath();
  quad.forEach((p, i) => {
    const [x, y] = imgToCanvas(p);
    if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  });
  ctx.closePath();
  ctx.strokeStyle = 'rgba(118, 225, 255, 0.85)';
  ctx.lineWidth = 2;
  ctx.fillStyle = 'rgba(118, 225, 255, 0.10)';
  ctx.fill();
  ctx.stroke();

  // Corner handles
  const colors = [
    getComputedStyle(document.documentElement).getPropertyValue('--handle-1').trim(),
    getComputedStyle(document.documentElement).getPropertyValue('--handle-2').trim(),
    getComputedStyle(document.documentElement).getPropertyValue('--handle-3').trim(),
    getComputedStyle(document.documentElement).getPropertyValue('--handle-4').trim(),
  ];
  quad.forEach((p, i) => {
    const [x, y] = imgToCanvas(p);
    ctx.beginPath();
    ctx.arc(x, y, HANDLE_R, 0, Math.PI * 2);
    ctx.fillStyle = colors[i];
    ctx.fill();
    ctx.strokeStyle = '#000';
    ctx.lineWidth = 2;
    ctx.stroke();
    ctx.fillStyle = '#000';
    ctx.font = 'bold 13px ui-sans-serif, sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(String(i + 1), x, y + 1);
  });
  updateSize();
}

function findHandle(x, y) {
  if (!quad) return -1;
  let best = -1, bestD = HANDLE_R * HANDLE_R;
  quad.forEach((p, i) => {
    const [cx, cy] = imgToCanvas(p);
    const dx = x - cx, dy = y - cy;
    const d = dx * dx + dy * dy;
    if (d < bestD) { bestD = d; best = i; }
  });
  return best;
}

function getCanvasPos(e) {
  const rect = canvas.getBoundingClientRect();
  const px = (e.touches ? e.touches[0].clientX : e.clientX) - rect.left;
  const py = (e.touches ? e.touches[0].clientY : e.clientY) - rect.top;
  return [px * canvas.width / rect.width, py * canvas.height / rect.height];
}

canvas.addEventListener('mousedown', e => {
  const [x, y] = getCanvasPos(e);
  dragging = findHandle(x, y);
  if (dragging !== -1) canvas.style.cursor = 'grabbing';
});
canvas.addEventListener('mousemove', e => {
  const [x, y] = getCanvasPos(e);
  if (dragging === -1) {
    canvas.style.cursor = findHandle(x, y) !== -1 ? 'grab' : 'crosshair';
    return;
  }
  // Clamp to image bounds
  const [ix, iy] = canvasToImg(x, y);
  quad[dragging] = [
    Math.max(0, Math.min(imgW, Math.round(ix))),
    Math.max(0, Math.min(imgH, Math.round(iy))),
  ];
  draw();
});
canvas.addEventListener('mouseup',   () => { dragging = -1; canvas.style.cursor = 'crosshair'; });
canvas.addEventListener('mouseleave',() => { dragging = -1; canvas.style.cursor = 'crosshair'; });

async function loadPhoto() {
  $('photo-info').textContent = 'carregando…';
  const r = await fetch('/api/latest_photo');
  if (!r.ok) { $('photo-info').textContent = 'sem fotos'; return; }
  const data = await r.json();
  currentPhoto = data.filename;
  const im = new Image();
  im.onload = () => {
    img  = im;
    imgW = im.naturalWidth;
    imgH = im.naturalHeight;
    fitCanvasToImage();
    if (!quad) quad = defaultQuad();
    draw();
    $('photo-info').textContent = `${currentPhoto} · ${imgW}×${imgH}`;
  };
  im.src = data.url + '?cb=' + Date.now();
}

async function loadRoi() {
  const r = await fetch('/api/roi');
  if (!r.ok) return;
  const data = await r.json();
  if (data && Array.isArray(data.quad) && data.quad.length === 4) {
    quad = data.quad.map(p => [p[0], p[1]]);
    if (data.target) {
      $('target-w').value = data.target.width;
      $('target-h').value = data.target.height;
    }
    if (img) draw();
  }
}

async function saveRoi() {
  if (!quad) { $('status').textContent = 'desenhe os 4 cantos antes'; return; }
  const body = {
    quad: quad,
    target: { width: parseInt($('target-w').value, 10), height: parseInt($('target-h').value, 10) },
    image_w: imgW, image_h: imgH,
  };
  $('status').textContent = 'salvando…';
  const r = await fetch('/api/roi', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const out = await r.json();
  $('status').textContent = r.ok
    ? `Salvo. updated_at=${out.saved.updated_at}\n\n${JSON.stringify(out.saved, null, 2)}`
    : `Erro: ${out.error || r.status}`;
}

async function resetRoi() {
  if (!confirm('Remover o ROI atual? O indexador volta a usar a foto inteira.')) return;
  const r = await fetch('/api/roi', { method: 'DELETE' });
  const out = await r.json();
  $('status').textContent = r.ok ? 'ROI removido.' : `Erro: ${out.error || r.status}`;
}

function restoreDefaults() {
  if (!imgW) return;
  quad = defaultQuad();
  $('target-w').value = 800;
  $('target-h').value = 800;
  draw();
  $('status').textContent = 'padrões restaurados (não salvos ainda)';
}

$('refresh').addEventListener('click', loadPhoto);
$('save').addEventListener('click', saveRoi);
$('reset').addEventListener('click', resetRoi);
$('defaults').addEventListener('click', restoreDefaults);
$('use-src').addEventListener('click', () => {
  const s = quadSize();
  if (!s) return;
  $('target-w').value = s.w;
  $('target-h').value = s.h;
});

(async () => {
  await loadPhoto();
  await loadRoi();
})();
</script>
</body>
</html>
"""


# ─── Routes ──────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template_string(INDEX_HTML)


@app.route("/geometry")
def geometry():
    return render_template_string(GEOMETRY_HTML)


@app.route("/api/latest_photo")
def api_latest_photo():
    r = run_ssh(
        VPS_HOST,
        f"ls -t {shlex.quote(VPS_PHOTOS_DIR)}/kombucha_*.jpg 2>/dev/null | head -1",
    )
    line = r.stdout.strip()
    if not line:
        return jsonify({"error": "no photos on VPS"}), 404
    filename = os.path.basename(line)
    return jsonify({"filename": filename, "url": f"/api/photo/{filename}"})


@app.route("/api/photo/<path:filename>")
def api_photo(filename):
    # Sanitize: only kombucha_YYYYMMDD_HHMMSS.jpg passes
    if not re.match(r"^kombucha_\d{8}_\d{6}\.jpg$", filename):
        abort(400, "bad filename")
    url = f"{PUBLIC_PHOTO_URL_BASE}/{filename}"
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            data = r.read()
    except Exception as e:
        abort(502, f"fetch failed: {e}")
    return Response(data, mimetype="image/jpeg",
                    headers={"Cache-Control": "no-store"})


@app.route("/api/roi", methods=["GET"])
def api_get_roi():
    r = run_ssh(VPS_HOST, f"cat {shlex.quote(ROI_PATH_VPS)} 2>/dev/null")
    body = r.stdout.strip()
    if not body:
        return jsonify(None)
    try:
        return jsonify(json.loads(body))
    except json.JSONDecodeError:
        return jsonify({"error": "roi.json on VPS is not valid JSON"}), 500


@app.route("/api/roi", methods=["POST"])
def api_post_roi():
    body = request.get_json(force=True)
    quad = body.get("quad")
    target = body.get("target") or {}
    if not (isinstance(quad, list) and len(quad) == 4
            and all(isinstance(p, list) and len(p) == 2
                    and all(isinstance(v, (int, float)) for v in p) for p in quad)):
        return jsonify({"error": "invalid quad — need 4 [x,y] pairs"}), 400
    if not ("width" in target and "height" in target):
        return jsonify({"error": "invalid target — need width and height"}), 400

    body["updated_at"] = datetime.datetime.utcnow().isoformat(timespec="seconds") + "Z"
    payload = json.dumps(body, indent=2)
    # base64 to dodge quoting hell over SSH
    b64 = base64.b64encode(payload.encode()).decode()
    cmd = (
        f"mkdir -p $(dirname {shlex.quote(ROI_PATH_VPS)}) && "
        f"echo {b64} | base64 -d > {shlex.quote(ROI_PATH_VPS)}"
    )
    r = run_ssh(VPS_HOST, cmd)
    if r.returncode != 0:
        return jsonify({"error": (r.stderr or r.stdout).strip()}), 500
    return jsonify({"ok": True, "saved": body})


@app.route("/api/roi", methods=["DELETE"])
def api_delete_roi():
    r = run_ssh(VPS_HOST, f"rm -f {shlex.quote(ROI_PATH_VPS)}")
    if r.returncode != 0:
        return jsonify({"error": (r.stderr or r.stdout).strip()}), 500
    return jsonify({"ok": True})


@app.route("/favicon.png")
def favicon():
    return send_from_directory(HERE, "favicon_kombucha.png", mimetype="image/png")


@app.route("/logo.png")
def logo():
    return send_from_directory(HERE, "logo_kombucha.png", mimetype="image/png")


@app.route("/api/list", methods=["POST"])
def api_list():
    body = request.get_json(force=True)
    try:
        start = parse_iso_date(body["start"])
        end   = parse_iso_date(body["end"])
    except Exception:
        return jsonify({"error": "bad date"}), 400

    all_files = list_vps_photos()
    matching  = filter_by_range(all_files, start, end)
    return jsonify({"count": len(matching), "files": matching})


@app.route("/api/delete", methods=["POST"])
def api_delete():
    body = request.get_json(force=True)
    try:
        start = parse_iso_date(body["start"])
        end   = parse_iso_date(body["end"])
    except Exception:
        return jsonify({"error": "bad date"}), 400

    all_files = list_vps_photos()
    matching  = filter_by_range(all_files, start, end)
    if not matching:
        return jsonify({"deleted": 0, "vps_stderr": "", "pi_stderr": ""})

    quoted = " ".join(shlex.quote(f"{VPS_PHOTOS_DIR}/{n}") for n in matching)
    pi_quoted = " ".join(shlex.quote(f"{PI_PHOTOS_DIR}/{n}") for n in matching)

    r_vps = run_ssh(VPS_HOST, f"rm -f -- {quoted}")
    r_pi  = run_ssh(PI_HOST,  f"rm -f -- {pi_quoted}")
    # Refresh the public index so the page stops listing what's gone.
    run_ssh(VPS_HOST, REGEN_CMD)

    return jsonify({
        "deleted": len(matching),
        "vps_stderr": r_vps.stderr.strip(),
        "pi_stderr":  r_pi.stderr.strip(),
    })


@app.route("/api/download")
def api_download():
    start_s = request.args.get("start", "")
    end_s   = request.args.get("end", "")
    try:
        start = parse_iso_date(start_s)
        end   = parse_iso_date(end_s)
    except Exception:
        abort(400, "bad date")

    all_files = list_vps_photos()
    matching  = filter_by_range(all_files, start, end)
    if not matching:
        return Response("no matching files\n", status=404, mimetype="text/plain")

    file_args = " ".join(shlex.quote(n) for n in matching)
    cmd = f"cd {shlex.quote(VPS_PHOTOS_DIR)} && tar -czf - -- {file_args}"
    proc = subprocess.Popen(
        ["ssh", VPS_HOST, cmd],
        stdout=subprocess.PIPE,
    )

    def stream():
        try:
            while True:
                chunk = proc.stdout.read(64 * 1024)
                if not chunk:
                    break
                yield chunk
        finally:
            proc.stdout.close()
            proc.wait()

    filename = f"kombucha_{start_s}_to_{end_s}.tar.gz"
    return Response(
        stream(),
        mimetype="application/gzip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


if __name__ == "__main__":
    # 127.0.0.1 only — never bind 0.0.0.0 (would expose to LAN).
    app.run(host="127.0.0.1", port=5000, debug=False)
