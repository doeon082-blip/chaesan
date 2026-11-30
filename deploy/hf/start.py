"""허깅페이스 Space 시작 스크립트(표준 라이브러리만 사용).

1) 비공개 데이터셋에서 데이터 묶음(data.zip: chaesan.sqlite와 cards/ 폴더)을 내려받아 backend/data/에 푼다.
   데이터셋 주소는 환경변수 HF_DATA_REPO(예: 아이디/chaesan-data), 접근 토큰은 Space 비밀값 HF_TOKEN.
2) uvicorn으로 앱을 연다(포트 7860).
토큰과 주소는 출력하지 않는다.
"""

from __future__ import annotations

import os
import sys
import urllib.request
import zipfile
from pathlib import Path

DATA_DIR = Path("/app/backend/data")


def download(repo: str, token: str) -> Path:
    url = f"https://huggingface.co/datasets/{repo}/resolve/main/data.zip"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})  # noqa: S310 (고정된 https 주소)
    target = Path("/tmp/data.zip")  # noqa: S108
    with urllib.request.urlopen(req, timeout=120) as resp, target.open("wb") as out:  # noqa: S310
        while chunk := resp.read(1 << 20):
            out.write(chunk)
    return target


def main() -> None:
    if not (DATA_DIR / "chaesan.sqlite").exists():
        repo, token = os.environ.get("HF_DATA_REPO", ""), os.environ.get("HF_TOKEN", "")
        if not repo or not token:
            sys.exit("HF_DATA_REPO와 HF_TOKEN(Space 비밀값)이 필요합니다.")
        archive = download(repo, token)
        with zipfile.ZipFile(archive) as z:
            for name in z.namelist():  # 경로 탈출 방지: 데이터 폴더 밖으로 나가는 이름은 거부
                if name.startswith(("/", "..")) or ".." in Path(name).parts:
                    sys.exit("데이터 묶음에 허용되지 않는 경로가 있습니다.")
            z.extractall(DATA_DIR)  # noqa: S202 (위에서 경로를 검사함)
    os.chdir("/app/backend")
    os.execvp(  # noqa: S606
        "python",
        ["python", "-m", "uvicorn", "app.chaesan.local.app:app", "--host", "0.0.0.0", "--port", os.environ.get("PORT", "7860"), "--no-proxy-headers"],
    )


if __name__ == "__main__":
    main()
