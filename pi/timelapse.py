#!/usr/bin/env python3
import configparser
import signal
import sys
import time
from datetime import datetime
from pathlib import Path

from picamera2 import Picamera2
from libcamera import Transform
from gpiozero import OutputDevice

CONFIG_PATH = Path(__file__).resolve().parent / "config.ini"
DEFAULTS = {
    "interval_minutes": "5",
    "output_dir": str(Path.home() / "timelapse"),
    "filename_prefix": "shot",
    "enabled": "true",
    "light_enabled": "false",
    "relay_gpio_pin": "4",
    "light_warmup_seconds": "2.0",
    "relay_active_low": "true",
    "rotate_180": "false",
}

_running = True


def _stop(signum, frame):
    global _running
    _running = False


def read_config():
    cp = configparser.ConfigParser()
    cp.read_dict({"timelapse": DEFAULTS})
    if CONFIG_PATH.exists():
        cp.read(CONFIG_PATH)
    s = cp["timelapse"]
    return {
        "interval_minutes": float(s["interval_minutes"]),
        "output_dir": Path(s["output_dir"]).expanduser(),
        "filename_prefix": s["filename_prefix"],
        "enabled": s.getboolean("enabled"),
        "light_enabled": s.getboolean("light_enabled"),
        "relay_gpio_pin": int(s["relay_gpio_pin"]),
        "light_warmup_seconds": float(s["light_warmup_seconds"]),
        "relay_active_low": s.getboolean("relay_active_low"),
        "rotate_180": s.getboolean("rotate_180"),
    }


def take_photo(cam, cfg):
    cfg["output_dir"].mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = cfg["output_dir"] / f"{cfg['filename_prefix']}_{ts}.jpg"
    cam.capture_file(str(path))
    print(f"[{ts}] saved {path}", flush=True)


def interruptible_sleep(seconds):
    # Sleep in 1s slices so SIGTERM from systemd stops us promptly.
    slept = 0.0
    while _running and slept < seconds:
        time.sleep(min(1.0, seconds - slept))
        slept += 1.0


def main():
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    # Read config before configuring the camera so we can apply rotation up front.
    # rotate_180 is set once at startup (camera config can't be changed mid-stream);
    # toggling it at runtime requires a service restart.
    initial_cfg = read_config()

    transform = (
        Transform(hflip=1, vflip=1) if initial_cfg["rotate_180"] else Transform()
    )

    cam = Picamera2()
    cam.configure(cam.create_still_configuration(transform=transform))
    cam.start()
    time.sleep(2)  # let AE/AWB settle before the first shot
    relay = None
    if initial_cfg["light_enabled"]:
        relay = OutputDevice(
            initial_cfg["relay_gpio_pin"],
            active_high=not initial_cfg["relay_active_low"],
            initial_value=False,
        )
        print(
            f"relay on GPIO {initial_cfg['relay_gpio_pin']} "
            f"(active_low={initial_cfg['relay_active_low']})",
            flush=True,
        )

    try:
        while _running:
            cfg = read_config()
            if cfg["enabled"]:
                try:
                    if relay is not None:
                        relay.on()
                        time.sleep(cfg["light_warmup_seconds"])
                    take_photo(cam, cfg)
                except Exception as e:
                    print(f"capture failed: {e}", file=sys.stderr, flush=True)
                finally:
                    # Always cut the light, even if capture threw — don't strand the lamp on.
                    if relay is not None:
                        relay.off()
            else:
                print("paused (enabled=false)", flush=True)

            interruptible_sleep(max(1.0, cfg["interval_minutes"] * 60.0))
    finally:
        cam.stop()
        if relay is not None:
            relay.off()
            relay.close()
        print("stopped cleanly", flush=True)


if __name__ == "__main__":
    main()
