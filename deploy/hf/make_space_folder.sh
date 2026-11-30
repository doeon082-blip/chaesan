#!/usr/bin/env bash
# 내 컴퓨터에서 실행: 허깅페이스 Space에 올릴 파일을 deploy/hf/out/space/ 한 폴더에 모은다(git에 올라가지 않음).
# 이 폴더 안의 파일과 폴더를 통째로 Space의 Files 화면에 끌어다 놓으면 된다.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
SPACE="$ROOT/deploy/hf/out/space"
rm -rf "$SPACE"
mkdir -p "$SPACE/deploy/hf" "$SPACE/backend"
cp "$ROOT/deploy/hf/Dockerfile" "$SPACE/Dockerfile"
cp "$ROOT/deploy/hf/README.md" "$SPACE/README.md"
cp "$ROOT/deploy/hf/start.py" "$SPACE/deploy/hf/start.py"
cp "$ROOT/deploy/requirements.txt" "$SPACE/deploy/requirements.txt"
cp -R "$ROOT/frontend" "$SPACE/frontend"
rm -rf "$SPACE/frontend/node_modules" "$SPACE/frontend/tests"
cp -R "$ROOT/backend/app" "$SPACE/backend/app"
find "$SPACE" -name "__pycache__" -type d -prune -exec rm -rf {} +
echo "만들었습니다: $SPACE"
ls "$SPACE"
