#!/usr/bin/env bash
# 서버 안에서 실행하는 설치 스크립트(deploy/push.sh가 파일을 올린 뒤 ssh로 실행한다). 여러 번 실행해도 안전하게 만들었다.
# 하는 일: 전용 사용자와 폴더 만들기, 파이썬 환경과 의존성 설치, systemd 서비스 등록과 재시작.
# 하지 않는 일: Caddy 설치(공식 안내에 따라 사용자가 한 번 설치), 방화벽 포트 열기(오라클 콘솔의 보안 목록에서 사용자가 연다).
set -euo pipefail

REMOTE_DIR="${REMOTE_DIR:-/opt/chaesan}"

if [ "$(id -u)" -ne 0 ]; then
  echo "root 권한이 필요합니다: sudo bash server-setup.sh" >&2
  exit 1
fi

id chaesan >/dev/null 2>&1 || useradd --system --home "$REMOTE_DIR" --shell /usr/sbin/nologin chaesan
mkdir -p "$REMOTE_DIR/backend/data" /etc/chaesan

# 파이썬 3.12 이상이 필요하다(우분투 24.04는 기본 포함)
PY="$(command -v python3.12 || command -v python3)"
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)' || { echo "파이썬 3.12 이상이 필요합니다" >&2; exit 1; }
"$PY" -m venv "$REMOTE_DIR/backend/.venv" || { echo "python3-venv 패키지가 필요합니다: sudo apt install python3-venv" >&2; exit 1; }
"$REMOTE_DIR/backend/.venv/bin/pip" install --quiet --upgrade pip
"$REMOTE_DIR/backend/.venv/bin/pip" install --quiet -r "$REMOTE_DIR/deploy/requirements.txt"

# 비밀값 파일은 소유자(root)만 읽는다
if [ -f /etc/chaesan/chaesan.env ]; then chmod 600 /etc/chaesan/chaesan.env; fi

chown -R chaesan:chaesan "$REMOTE_DIR/backend/data"
install -m 644 "$REMOTE_DIR/deploy/chaesan.service" /etc/systemd/system/chaesan.service
systemctl daemon-reload
systemctl enable chaesan >/dev/null
systemctl restart chaesan

# Caddy가 설치돼 있으면 설정도 적용한다
if command -v caddy >/dev/null 2>&1; then
  install -m 644 "$REMOTE_DIR/deploy/Caddyfile" /etc/caddy/Caddyfile
  if [ -n "${DOMAIN:-}" ]; then
    mkdir -p /etc/systemd/system/caddy.service.d
    printf '[Service]\nEnvironment=DOMAIN=%s\n' "$DOMAIN" > /etc/systemd/system/caddy.service.d/domain.conf
    systemctl daemon-reload
  fi
  systemctl restart caddy
else
  echo "Caddy가 설치돼 있지 않습니다. 설치 후 이 스크립트를 다시 실행하세요(deploy/README.md 참고)."
fi

sleep 2
systemctl --no-pager --lines=0 status chaesan | head -n 5 || true
curl -fsS http://127.0.0.1:8100/api/health && echo " 채산 서버 정상"
