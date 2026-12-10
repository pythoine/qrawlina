#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
find "$ROOT" -print | sed "s#^$ROOT#.#" | sort
