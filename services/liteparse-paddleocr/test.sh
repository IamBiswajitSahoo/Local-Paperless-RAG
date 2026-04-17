#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${1:-http://localhost:8829}"

for img in images/*; do
  echo "=== $(basename "$img") ==="
  curl -s -X POST "$BASE_URL/ocr" -F "file=@$img" | python3 -m json.tool
  echo
done
