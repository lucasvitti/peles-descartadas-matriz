#!/usr/bin/env bash
# Push new kombucha photos from pi-kombucha to the VPS.
# Uses a dedicated SSH key restricted via rrsync -wo, confined to
# /var/www/kombucha.lucas.mat.br/photos on the VPS.
# Idempotent + incremental: --update sends only files newer than the remote copy.

set -euo pipefail

SRC=/home/lucasvitti/timelapse/
DEST=kombucha-uploader@31.97.95.136:./
KEY=/home/lucasvitti/.ssh/kombucha_id_ed25519

SSH_OPTS="-i $KEY -o StrictHostKeyChecking=accept-new -o BatchMode=yes -o ConnectTimeout=15"

# Send only kombucha_*.jpg (filename prefix is 'kombucha' in config.ini); ignore anything else.
# --remove-source-files: after the VPS confirms a successful copy, delete the local file.
# The VPS is the canonical archive; the Pi only holds "captured since last successful sync."
# A failed transfer leaves the file in place to retry next cycle.
rsync -a --partial --update --remove-source-files \
  -e "ssh $SSH_OPTS" \
  --include='kombucha_*.jpg' \
  --exclude='*' \
  "$SRC" "$DEST"
