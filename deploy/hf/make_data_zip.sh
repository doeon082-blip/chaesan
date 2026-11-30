#!/usr/bin/env bash
# 내 컴퓨터에서 실행: 서비스에 필요한 데이터(DB와 카드)를 data.zip 하나로 묶는다. 결과는 deploy/hf/out/data.zip (git에 올라가지 않음)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
OUT="$ROOT/deploy/hf/out"
mkdir -p "$OUT"
rm -f "$OUT/data.zip"
cd "$ROOT/backend/data"
zip -rq "$OUT/data.zip" chaesan.sqlite cards
ls -la "$OUT/data.zip"
