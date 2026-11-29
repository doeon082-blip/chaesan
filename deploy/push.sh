#!/usr/bin/env bash
# 내 컴퓨터에서 실행하는 배포 스크립트: 코드와 데이터를 오라클 서버로 올리고 설치 스크립트를 실행한다.
# 실행: bash deploy/push.sh   (먼저 deploy/oracle.env를 채우고, 서버에 ssh로 접속되는지 확인한다)
# 올라가는 것: backend/app, 필요한 설정 파일, 데이터베이스(backend/data/chaesan.sqlite)와 데이터 카드, frontend, deploy.
# 올라가지 않는 것: 원본 CSV(backend/data/raw), 사용 기록, 시험, 개발 도구. backend/.env는 서버의 /etc/chaesan/chaesan.env로만 올라간다(소유자만 읽기).
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(dirname "$HERE")"
ENV_FILE="$HERE/oracle.env"

[ -f "$ENV_FILE" ] || { echo "deploy/oracle.env가 없습니다. oracle.env.example을 복사해 채워 주세요." >&2; exit 1; }
set -a
# shellcheck disable=SC1090
. "$ENV_FILE"
set +a

for v in ORACLE_HOST ORACLE_USER ORACLE_SSH_KEY; do
  [ -n "${!v:-}" ] || { echo "oracle.env의 $v 값이 비어 있습니다." >&2; exit 1; }
done
KEY="${ORACLE_SSH_KEY/#\~/$HOME}"
[ -f "$KEY" ] || { echo "ORACLE_SSH_KEY 경로에 파일이 없습니다: $KEY" >&2; exit 1; }
[ -f "$ROOT/backend/data/chaesan.sqlite" ] || { echo "backend/data/chaesan.sqlite가 없습니다(적재를 먼저 하세요)." >&2; exit 1; }
[ -f "$ROOT/backend/.env" ] || { echo "backend/.env가 없습니다." >&2; exit 1; }

REMOTE_DIR="${REMOTE_DIR:-/opt/chaesan}"
SSH=(ssh -i "$KEY" -p "${ORACLE_SSH_PORT:-22}" -o StrictHostKeyChecking=accept-new "$ORACLE_USER@$ORACLE_HOST")
RSYNC_SSH="ssh -i $KEY -p ${ORACLE_SSH_PORT:-22} -o StrictHostKeyChecking=accept-new"

echo "1/4 올릴 폴더 만들기"
"${SSH[@]}" "sudo mkdir -p $REMOTE_DIR /etc/chaesan && sudo chown -R $ORACLE_USER $REMOTE_DIR"

echo "2/4 코드와 데이터 올리기"
rsync -az --delete -e "$RSYNC_SSH" \
  --exclude '__pycache__' --exclude '.venv' --exclude 'data/raw' --exclude 'data/logs' --exclude 'data/eval_*' \
  --exclude 'data/demand*.jsonl' --exclude 'data/usage.sqlite' --exclude 'tests' --exclude 'eval' --exclude '.env*' --exclude '.git' \
  "$ROOT/backend/" "$ORACLE_USER@$ORACLE_HOST:$REMOTE_DIR/backend/"
rsync -az --delete -e "$RSYNC_SSH" --exclude 'tests' --exclude 'node_modules' "$ROOT/frontend/" "$ORACLE_USER@$ORACLE_HOST:$REMOTE_DIR/frontend/"
rsync -az --delete -e "$RSYNC_SSH" --exclude 'oracle.env' "$HERE/" "$ORACLE_USER@$ORACLE_HOST:$REMOTE_DIR/deploy/"
rsync -az -e "$RSYNC_SSH" "$ROOT/LICENSE" "$ORACLE_USER@$ORACLE_HOST:$REMOTE_DIR/LICENSE"

echo "3/4 비밀값 파일 올리기(서버의 /etc/chaesan/chaesan.env, 소유자만 읽기)"
rsync -az -e "$RSYNC_SSH" "$ROOT/backend/.env" "$ORACLE_USER@$ORACLE_HOST:/tmp/chaesan.env.upload"
"${SSH[@]}" "sudo install -m 600 -o root -g root /tmp/chaesan.env.upload /etc/chaesan/chaesan.env && rm -f /tmp/chaesan.env.upload"

echo "4/4 서버에서 설치와 재시작"
"${SSH[@]}" "sudo REMOTE_DIR=$REMOTE_DIR DOMAIN='${DOMAIN:-}' bash $REMOTE_DIR/deploy/server-setup.sh"
echo "끝. 브라우저에서 ${DOMAIN:+https://$DOMAIN}${DOMAIN:-http://$ORACLE_HOST} 를 열어 확인하세요."
