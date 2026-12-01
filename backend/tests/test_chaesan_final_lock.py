"""시험용 문항 실행 잠금: 한 번만 돌아가고 두 번째는 멈춘다(시험 문항 파일은 열지 않는다)."""

from __future__ import annotations

from pathlib import Path

import pytest

from eval.run_eval import FinalAlreadyRun, acquire_final_lock


def test_lock_is_created_once_with_commit_and_time(tmp_path: Path) -> None:
    lock = tmp_path / "data" / "eval_final.lock"
    acquire_final_lock(lock, commit="a" * 40)
    text = lock.read_text(encoding="utf-8")
    assert f"commit={'a' * 40}" in text and "started=" in text
    with pytest.raises(FinalAlreadyRun, match="이미 실행"):
        acquire_final_lock(lock, commit="b" * 40)
    assert f"commit={'a' * 40}" in lock.read_text(encoding="utf-8")  # 처음 기록이 지켜진다


def test_lock_refuses_an_unknown_commit(tmp_path: Path) -> None:
    lock = tmp_path / "eval_final.lock"
    with pytest.raises(FinalAlreadyRun, match="커밋 번호"):
        acquire_final_lock(lock, commit="HEAD")  # 번호를 못 구한 채로 시험을 시작하지 않는다
    assert not lock.exists()


def test_lock_tag_gives_each_model_its_own_single_run(tmp_path: Path) -> None:
    """모델별 재평가: 태그가 다른 잠금은 서로 독립이고, 같은 태그는 두 번 실행되지 않는다."""
    commit = "a" * 40
    local = tmp_path / "eval_final.lock"
    cloud = tmp_path / "eval_final_workers_ai.lock"
    acquire_final_lock(local, commit)
    acquire_final_lock(cloud, commit)  # 다른 모델의 잠금이라 막히지 않는다
    assert "commit=" + commit in cloud.read_text(encoding="utf-8")
    with pytest.raises(FinalAlreadyRun):
        acquire_final_lock(cloud, commit)


def test_select_questions_filters_by_set_and_keeps_everything_without_a_filter() -> None:
    from eval.run_eval import select_questions

    qs = [{"id": 1, "set": "A"}, {"id": 2, "set": "C"}, {"id": 3}]
    assert [q["id"] for q in select_questions(qs, "C")] == [2]
    assert [q["id"] for q in select_questions(qs, None)] == [1, 2, 3]
