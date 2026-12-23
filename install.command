#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
./install.sh
read -r -p "Press Enter to close..."
