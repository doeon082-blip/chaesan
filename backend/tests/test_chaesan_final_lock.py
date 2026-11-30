"""시험용 문항 실행 잠금: 한 번만 돌아가고 두 번째는 멈춘다(시험 문항 파일은 열지 않는다)."""

from __future__ import annotations

from pathlib import Path

import pytest

from eval.run_eval import FinalAlreadyRun, acquire_final_lock


def test_lock_is_created_once_with_commit_and_time(tmp_path: Path) -> None:
    lock = tmp_path / "data" / "eval_final.lock"
    acquire_final_lock(lock, commit="abc123")
    text = lock.read_text(encoding="utf-8")
    assert "commit=abc123" in text and "started=" in text
    with pytest.raises(FinalAlreadyRun, match="이미 실행"):
        acquire_final_lock(lock, commit="def456")
    assert "commit=abc123" in lock.read_text(encoding="utf-8")  # 처음 기록이 지켜진다
