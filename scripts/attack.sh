#!/bin/sh
# Offline regression suite. No external target or arbitrary URL argument.
set -eu
cd "$(dirname "$0")/.."
docker compose run --build --rm -T review python -m pytest -m review -v -rP -p no:cacheprovider
