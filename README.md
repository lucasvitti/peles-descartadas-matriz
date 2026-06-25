# Peles Descartadas: Matriz

> A computational model trained on a single kombucha. When it is discarded, the model is what remains.

**Live:** https://kombucha.lucas.mat.br/ · See the project page on the live site for the artistic context (PT-BR + EN). This README covers only the technical replication.

The system is a small two-tier stack — a Raspberry Pi captures a SCOBY under a controlled lamp every N minutes, ships the photos to a server, and a containerised indexer extracts per-image color metrics from a perspective-corrected region of interest. The public web page is a static date-picker gallery + color matrix. A local-only admin tool on the operator's laptop defines the ROI and prunes data.

---

## Table of contents

1. [Architecture](#architecture)
2. [Hardware](#hardware)
3. [Software prerequisites](#software-prerequisites)
4. [Repository layout](#repository-layout)
5. [Deploy — Pi side (capture + sync)](#deploy--pi-side-capture--sync)
6. [Deploy — VPS side (storage + indexer + public site)](#deploy--vps-side-storage--indexer--public-site)
7. [Wire Pi → VPS upload](#wire-pi--vps-upload)
8. [Local admin tool](#local-admin-tool)
9. [ArUco markers (optional)](#aruco-markers-optional)
10. [Configuration reference](#configuration-reference)
11. [Day-to-day operations](#day-to-day-operations)
12. [Credits + license](#credits--license)

---

## Architecture

```
   PI (kitchen)                              VPS (Hostinger / any Linux box)
 ┌─────────────────────────┐                ┌──────────────────────────────────┐
 │ camera (Pi Cam v2)      │                │ nginx + Let's Encrypt            │
 │   ↓                     │                │   serves /                       │
 │ timelapse.py (capture)  │                │     site/ (static gallery)       │
 │   → relay ON            │                │   serves /photos/                │
 │   → 2s warmup           │   rsync over   │     uploaded JPEGs + JSON        │
 │   → take JPEG           │   SSH (rrsync  │                                  │
 │   → relay OFF           │   write-only)  │ ┌──────────────────────────────┐ │
 │                         │ ──────────────▶│ │ kombucha-indexer (Docker)    │ │
 │ sync.sh (every 5 min):  │                │ │  scans new JPEGs             │ │
 │   rsync --remove-source-files            │ │  reads roi.json              │ │
 │     (delete after VPS confirms)          │ │  warps to canonical view     │ │
 │                         │                │ │  computes avg RGB (full+ROI) │ │
 └─────────────────────────┘                │ │  → SQLite (kombucha.db)      │ │
                                            │ └──────────────────────────────┘ │
                                            │                                  │
   LAPTOP (operator)                        │ regen-index.sh (cron */5 min):   │
 ┌─────────────────────────┐                │   reads SQLite + photo names     │
 │ kombucha_admin.py       │   SSH (vps     │   writes all.json + colormap.json│
 │  bound to 127.0.0.1     │   alias)       │   page reads these via fetch     │
 │  - browse / delete /    │ ──────────────▶│                                  │
 │    download photos      │                └──────────────────────────────────┘
 │  - draw ROI quad,       │                              ▲
 │    POST to /api/roi     │                              │
 │    → writes roi.json    │                              │ browser
 │      on VPS             │                       (PT-BR default, EN switch)
 └─────────────────────────┘
```

**Key design choices**
- **Outbound-only Pi.** Field device never listens. Pi pulls nothing on a schedule except its own captures; sync is push-only over SSH.
- **VPS is the canonical archive.** Pi deletes locally after a successful rsync; the Pi SD card stays small regardless of how long the project runs.
- **Static public site, dynamic admin.** Public site is just HTML/CSS/JS served by nginx. All "interesting" computation is in the Docker indexer; ROI editing is local-only.
- **Two-flavour color data.** Every photo gets `hex_color` (whole frame) AND `hex_roi` (perspective-warped SCOBY region) — the page prefers ROI, falls back to full for any row that hasn't been ROI-processed yet.
- **Single source of truth per concern.** The `roi.json` file lives in one place (indexer's data dir); the admin tool edits it via SSH; the indexer reads it on every pass. No state in the page.

---

## Hardware

### What you need

| Part | Notes |
|---|---|
| **Raspberry Pi 3 Model B** (or 3B+, 4, 5 with adjustments) | The 3B is the reference. Newer Pis work with minor tweaks. |
| **Pi Camera Module v2** (IMX219, 8 MP) + ribbon cable | The v3 (IMX708) also works. Avoid the v1 (OV5647) — older sensor, weaker low-light. |
| **microSD card, 32 GB, A1/Class 10** | SanDisk / Samsung / Kingston. Avoid cheap counterfeits. |
| **5V / 2.5 A micro-USB PSU** | The official Raspberry Pi PSU is ideal. A 9V Quick Charge brick will fall back to 5V mode but may undervolt — check `vcgencmd get_throttled` returns `0x0`. |
| **JQC-3FF-SD-Z 5V 1-channel relay module** | The Tongling/Keyes "blue board" you find in Arduino starter kits. Switches up to 10A/250VAC. |
| **3× female-to-female Dupont jumper wires** | For the relay's control side (VCC/GND/IN to Pi pins). |
| **AC lamp** (≤10 A, any wattage that fits the kitchen tableau) | The "controlled light" — kept off most of the time, flashed briefly during each capture. |
| **Project box / enclosure** | **MANDATORY** for the relay's mains-side terminals. Live wires must not be touchable. Acrylic, plastic, or metal-with-insulation. |
| **Heatshrink or electrical tape** | For insulating cut AC wire splices. |

### Future hardware (in development, see the live site's "Como acompanhar")

- DS18B20 waterproof temperature probe — temperature
- Electret microphone module — fermentation-bubble acoustics
- 2× carbon-rod electrodes + INA128 instrumentation amp + ADS1115 ADC — bioelectric signal
- Arduino Uno/Nano as remote sensor hub (USB-serial to Pi)

### Wiring diagram (relay control side)

```
Pi 3B GPIO header              Relay module
┌─────────────────┐            ┌──────────────┐
│ Pin 2 (5V)     ─┼────────────┤ VCC          │
│ Pin 6 (GND)    ─┼────────────┤ GND          │
│ Pin 7 (GPIO 4) ─┼────────────┤ IN (S)       │
└─────────────────┘            │              │
                               │ NC  COM  NO  │   ← AC mains side
                               └──┬───┬───┬───┘
                                  │   │   │
                          (empty) │   │   │
                                  │   ├───┤
                          live wire from outlet ──→ COM
                          live wire to lamp ──────→ NO
                          (neutral runs straight through, uncut)
```

### Mains wiring (do this with the lamp UNPLUGGED)

1. Cut the **live (brown)** wire of the lamp's cord.
2. One cut end → **COM** screw terminal.
3. Other cut end → **NO** screw terminal. (**Not NC** — NC closed at rest = lamp always on.)
4. Leave the **neutral (blue)** wire intact.
5. Heatshrink / tape every exposed conductor.
6. Multimeter continuity check before powering anything: COM↔NC beeps (closed at rest), COM↔NO silent (open at rest).
7. Mount the relay inside the project box. The screw-terminal side and the PCB pads underneath the relay chip are at mains potential whenever the lamp is plugged in.

### Polarity caveat

Some clones of the JQC-3FF-SD-Z behave **active-HIGH** despite the chip's datasheet. If your lamp behaviour is inverted (on between captures, briefly off during the capture), flip `relay_active_low` in `pi/config.ini`. Verify empirically.

---

## Software prerequisites

### Pi
- Raspberry Pi OS **Bookworm** (Debian 12), 64-bit recommended
- `python3-picamera2` (apt — *not* pip; the apt build includes the system bindings)
- `gpiozero` (preinstalled on Bookworm)

### VPS
- Any modern Linux distro with:
  - **Docker** + **Docker Compose** v2
  - **nginx**
  - **certbot** (for Let's Encrypt)
- 10 GB free disk per ~6 months of capture (15-min interval, ~1.5 MB/photo)

### Local laptop (operator)
- Python 3.10+ with `pip`
- For the admin tool: `pip install flask`
- For ArUco marker generation: `pip install opencv-python`
- SSH client (Windows: built-in OpenSSH; macOS/Linux: built-in)
- SSH key auth set up to your VPS and your Pi (`~/.ssh/config` aliases recommended — see below)

---

## Repository layout

```
peles-descartadas-matriz/
├── README.md
├── LICENSE
├── .gitignore
│
├── pi/                       # On the Raspberry Pi
│   ├── timelapse.py            Camera capture loop + relay control
│   ├── config.ini.example      Copy to config.ini, edit
│   ├── kombucha_sync.sh        rsync push → VPS, --remove-source-files
│   ├── test_relay.py           Bench test for the relay wiring
│   ├── timelapse.service       systemd: capture loop, enabled at boot
│   ├── timelapse-sync.service  systemd: one-shot sync (triggered by timer)
│   └── timelapse-sync.timer    systemd: fire sync every 5 min
│
├── indexer/                  # Docker container on the VPS
│   ├── Dockerfile              python:3.12-slim + opencv-python-headless
│   ├── docker-compose.yml      Mounts photos:/photos:ro + data:/data
│   └── indexer.py              Scan → warp → avg color → SQLite
│
├── site/                     # Static public web (served by nginx)
│   ├── index.html              3 tabs: O Projeto / Evolução / Mapa de cor
│   ├── app.js                  Vanilla JS, i18n (PT-BR default, EN switch)
│   ├── style.css               Dark theme
│   ├── favicon.png
│   └── logo.png                SCOBY illustration (used as og:image)
│
├── admin/                    # Local Flask app on the operator's laptop
│   ├── kombucha_admin.py       Two pages: Operações + Geometria (ROI editor)
│   ├── favicon_kombucha.png
│   ├── logo_kombucha.png
│   └── launch.bat              Windows convenience launcher
│
├── server/                   # VPS host scripts (not in a container)
│   ├── regen-index.sh          Reads SQLite + photo names → JSON for the page
│   ├── kombucha-regen-index.sh Wrapper with KOMBUCHA_DB + PHOTOS_DIR env
│   ├── kombucha-regen.cron     The /etc/cron.d/ entry (*/5 * * * *)
│   └── nginx-kombucha.conf.example   Sample vhost
│
└── markers/                  # ArUco marker generator
    └── generate_markers.py     Prints printable PNGs for the 4 ROI corners
```

`pi/config.ini` is `.gitignored` — copy `pi/config.ini.example` to `pi/config.ini` on each machine and edit as needed.

---

## Deploy — Pi side (capture + sync)

### 1. Flash the SD card

Use **Raspberry Pi Imager**. During flash, click the gear / "Edit Settings" and set:
- **Hostname** (e.g. `pi-kombucha`)
- **Username** + password
- **Wi-Fi** SSID + password
- **Enable SSH** (Services tab)
- **Locale** + keyboard

Eject, insert into Pi, plug HDMI + power. First boot takes 1–2 min.

### 2. SSH in, install picamera2

```bash
ssh <username>@<hostname>.local       # mDNS; fall back to IP if needed
sudo apt update
sudo apt install -y python3-picamera2
```

### 3. Copy the pi/ folder over

From your laptop:
```bash
scp -r pi/ <username>@<hostname>.local:/home/<username>/timelapse-cam
ssh <username>@<hostname>.local 'cp ~/timelapse-cam/config.ini.example ~/timelapse-cam/config.ini'
```

Edit `~/timelapse-cam/config.ini` if defaults don't fit your setup (see the [config reference](#configuration-reference)).

### 4. Wire and test the relay

Wire the control side per the [diagram](#wiring-diagram-relay-control-side). Then:

```bash
ssh <username>@<hostname>.local 'python3 ~/timelapse-cam/test_relay.py'
```

You should hear 6 clicks (3 on/off cycles) and see the relay's LED follow. If silent → check pin numbering, jumpers seated, USB power. If LED lights but no click → 3.3V is being read; the coil isn't getting 5V (check VCC is on pin 2, not pin 1).

Once verified, wire the AC mains side per the [mains wiring section](#mains-wiring-do-this-with-the-lamp-unplugged) — lamp unplugged for the entire wiring; enclose the result.

### 5. Install systemd units

```bash
ssh <username>@<hostname>.local
sudo cp ~/timelapse-cam/timelapse.service /etc/systemd/system/
sudo cp ~/timelapse-cam/timelapse-sync.service /etc/systemd/system/
sudo cp ~/timelapse-cam/timelapse-sync.timer   /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now timelapse.service
sudo systemctl enable --now timelapse-sync.timer
systemctl list-timers timelapse-sync.timer
```

Capture is now live. Check:
```bash
journalctl -u timelapse.service -f
ls -lh ~/timelapse/
```

---

## Deploy — VPS side (storage + indexer + public site)

### 1. DNS

Add an **A record** for the subdomain you'll use (e.g. `kombucha`) → your VPS's IPv4. Wait for `dig <subdomain>.<your-domain> +short` to return your IP from a few resolvers.

### 2. Web root + dedicated uploader user

```bash
# As root on the VPS
mkdir -p /var/www/<vhost>/photos/by-date
chown -R www-data:www-data /var/www/<vhost>

useradd --create-home --shell /bin/bash --groups www-data kombucha-uploader
chown -R kombucha-uploader:www-data /var/www/<vhost>/photos
chmod -R 2775 /var/www/<vhost>/photos   # setgid → new files inherit www-data group
```

### 3. nginx vhost + TLS

Copy `server/nginx-kombucha.conf.example` to `/etc/nginx/sites-available/<vhost>`, edit the `server_name`, `root`, and log paths, then:

```bash
ln -s /etc/nginx/sites-available/<vhost> /etc/nginx/sites-enabled/
nginx -t && systemctl reload nginx
certbot --nginx -d <your-domain>
```

certbot rewrites the vhost to add HTTPS + an HTTP→HTTPS redirect.

### 4. Deploy the public site

```bash
# From laptop
scp -r site/ root@<vps>:/tmp/site
ssh root@<vps> '
  cp /tmp/site/* /var/www/<vhost>/
  chown www-data:www-data /var/www/<vhost>/*
'
```

### 5. Start the indexer

```bash
mkdir -p /root/kombucha-indexer
# From laptop
scp -r indexer/ root@<vps>:/root/kombucha-indexer/
ssh root@<vps> '
  cd /root/kombucha-indexer
  docker compose up -d --build
'
```

**IMPORTANT:** when iterating on the indexer code later, always **`docker compose up -d --build`** — *not* `restart`. The latter silently reuses the old image and your code changes never ship.

### 6. Install the regen script + cron

```bash
# From laptop
scp server/regen-index.sh root@<vps>:/usr/local/bin/
scp server/kombucha-regen-index.sh root@<vps>:/usr/local/bin/
scp server/kombucha-regen.cron root@<vps>:/etc/cron.d/kombucha-regen-index

ssh root@<vps> '
  chmod +x /usr/local/bin/regen-index.sh /usr/local/bin/kombucha-regen-index.sh
  chmod 644 /etc/cron.d/kombucha-regen-index
  /usr/local/bin/kombucha-regen-index.sh   # initial run
'
```

The page now loads at `https://<your-domain>/` and shows "0 photos" until the Pi syncs.

---

## Wire Pi → VPS upload

The Pi gets a dedicated SSH key whose only privilege is "rsync into the kombucha photos directory" — courtesy of `rrsync`.

### 1. Generate the key on the Pi

```bash
ssh <pi-user>@<hostname>.local "
  ssh-keygen -t ed25519 -N '' -f ~/.ssh/kombucha_id_ed25519 -C 'kombucha@<hostname>'
  cat ~/.ssh/kombucha_id_ed25519.pub
"
```

Copy the public key (one line: `ssh-ed25519 AAAA... kombucha@<hostname>`).

### 2. Install it on the VPS with rrsync restriction

```bash
ssh root@<vps>
SSH_DIR=/home/kombucha-uploader/.ssh
PHOTOS=/var/www/<vhost>/photos
KEY='<paste the public key here>'
RESTRICT="command=\"/usr/bin/rrsync -wo $PHOTOS\",no-pty,no-X11-forwarding,no-agent-forwarding,no-port-forwarding"

mkdir -p $SSH_DIR
chmod 700 $SSH_DIR
echo "$RESTRICT $KEY" > $SSH_DIR/authorized_keys
chmod 600 $SSH_DIR/authorized_keys
chown -R kombucha-uploader:kombucha-uploader $SSH_DIR
```

`rrsync -wo` = "write-only, root locked to that directory." The key cannot SSH into a shell, cannot read anything, cannot write outside the photos dir.

### 3. Verify

```bash
ssh <pi-user>@<hostname>.local '~/timelapse-cam/kombucha_sync.sh && echo OK'
```

First run accepts the VPS host key. After that, every 5 min the systemd timer pushes new photos and the local copies are removed.

---

## Local admin tool

Runs on your laptop, bound to `127.0.0.1` only — never reachable from the LAN. Used to:
- List / delete / download captured photos by date range (both sides — VPS and Pi)
- Draw the ROI quad on the latest photo (the geometry editor)

### Prerequisites on the laptop

Add SSH config aliases at `~/.ssh/config`:

```
Host vps
    HostName <your-vps-ip-or-domain>
    User root            # or whichever account on your VPS
    IdentityFile ~/.ssh/id_ed25519
    ServerAliveInterval 60

Host pi-kombucha
    HostName <pi-ip-or-hostname>.local
    User <pi-username>
    IdentityFile ~/.ssh/id_ed25519
    ServerAliveInterval 60
```

Install Flask:
```bash
pip install flask
```

### Run

```bash
python admin/kombucha_admin.py
# Open http://127.0.0.1:5000
```

Two pages:
- **`/` Operações** — date-range list / delete / .tar.gz download
- **`/geometry` Geometria** — perspective-correction ROI editor (drag the 4 numbered corners, set target W/H, save → writes `/root/kombucha-indexer/data/roi.json` on the VPS via SSH)

When the ROI is saved, the indexer's next 60-second pass detects it, computes warped colors for the new photo, then back-fills `hex_roi` for every previously-indexed photo. Within a few minutes the public page reflects the ROI colors.

---

## ArUco markers (optional)

For automatic ROI detection (so the quad survives camera bumps), generate 4 markers and tape them around the SCOBY.

```bash
pip install opencv-python
python markers/generate_markers.py
```

Output is in `markers/markers/`:
- `marker_0_top-left.png`, `marker_1_top-right.png`, `marker_2_bottom-right.png`, `marker_3_bottom-left.png`
- `sheet.png` — 2×2 printable layout

**Print at 100% scale** (not "fit to page") on matte paper, mount on a rigid backing, place at the corners of a rectangle behind/around the kombucha tank. Indexer-side auto-detection is not yet implemented — the manual quad editor in the admin tool is the current path. ArUco support is the next planned upgrade (the warp pipeline is identical, only the corner source changes).

---

## Configuration reference

### `pi/config.ini`

| Key | Default | Notes |
|---|---|---|
| `interval_minutes` | `15` | Minutes between captures. Decimals allowed (`0.5` = 30s). |
| `output_dir` | `~/timelapse` | Where JPEGs land before sync. `~` is expanded. |
| `filename_prefix` | `kombucha` | Filename = `<prefix>_YYYYMMDD_HHMMSS.jpg`. |
| `enabled` | `true` | `false` = paused (script still runs, just skips captures). |
| `light_enabled` | `true` | If `false`, no relay activity. |
| `relay_gpio_pin` | `4` | BCM number. GPIO 4 = pin 7, idles HIGH at boot. |
| `light_warmup_seconds` | `2.0` | Lamp-on settle time before capture (AE/AWB). |
| `relay_active_low` | `false` | **Test empirically.** Some JQC clones are active-HIGH. |
| `rotate_180` | `false` | 180° rotation via camera ISP, no CPU cost. |

### `indexer/docker-compose.yml`

| Env var | Default | Notes |
|---|---|---|
| `PHOTOS_DIR` | `/photos` | Inside the container; mounted from the VPS's vhost photos dir. |
| `DB_PATH` | `/data/kombucha.db` | SQLite location (mounted from `./data` on VPS host). |
| `ROI_PATH` | `/data/roi.json` | Optional; if absent, full-frame color only. |
| `INTERVAL_SECONDS` | `60` | How often the indexer scans for new photos. |

### `server/kombucha-regen-index.sh`

Wrapper that sets two env vars before invoking `regen-index.sh`:
- `KOMBUCHA_DB` — points at the indexer's SQLite so the regen can read colors
- `PHOTOS_DIR` — the vhost's photos directory

When `KOMBUCHA_DB` is absent (e.g. the other timelapse vhost), the regen falls back to filename-only output (no color enrichment). One regen script, multiple vhosts.

---

## Day-to-day operations

| Want to... | How |
|---|---|
| Change capture interval | Edit `~/timelapse-cam/config.ini` on Pi → next cycle picks up (no restart) |
| Pause captures without stopping the service | Set `enabled = false` in same file |
| Restart capture loop | `sudo systemctl restart timelapse.service` on Pi (needed after `light_enabled`, `relay_*`, or `rotate_180` changes) |
| Check sync state | `journalctl -u kombucha-sync.service -n 20` and `systemctl list-timers` on Pi |
| Force sync now | `~/timelapse-cam/kombucha_sync.sh` on Pi |
| Watch indexer | `docker logs -f kombucha-indexer` on VPS |
| Force a regen | `sudo /usr/local/bin/kombucha-regen-index.sh` on VPS |
| Delete a date range | Launch the admin tool → Operações → date range → Excluir |
| Redraw the ROI | Launch the admin tool → Geometria → drag corners → Salvar |
| Verify ROI is being used | Check `hex_roi` is non-NULL in SQLite, and `color.hex` in `all.json` matches |

---

## Credits + license

**Concept and artistic curation:** Augusto Batista (Guto)
**Engineering and data:** Lucas Vitti — [lucas.mat.br](https://www.lucas.mat.br)

Drawing from the work *Peles Descartadas* (Guto, 2026) and from the [Zoogleia project](https://www.behance.net/gallery/213203297/Zoogleia) as conceptual reference.

Code is GPLv3-licensed (see `LICENSE`). The artistic concept and the SCOBY itself belong to whoever happens to be holding the jar.
