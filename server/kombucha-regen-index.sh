#!/usr/bin/env bash
# Wrapper around the shared regen-index.sh that points it at the kombucha
# vhost's photos dir and at the indexer's SQLite for color enrichment.
# Install at /usr/local/bin/ and call from cron every 5 min.

KOMBUCHA_DB=/root/kombucha-indexer/data/kombucha.db \
PHOTOS_DIR=/var/www/kombucha.lucas.mat.br/photos \
exec /usr/local/bin/regen-index.sh
