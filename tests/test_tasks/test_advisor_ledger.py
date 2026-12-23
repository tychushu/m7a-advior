"""账本状态、权限与跨进程恢复测试。"""
import os
import json
from pathlib import Path
import subprocess
import sys
import sqlite3

import pytest

from tasks.weekly.currency_advisor import AdvisorError
from tasks.weekly.currency_advisor.ledger import Ledger, inspect, _inspect_swap, _inspect_run


def test_lifecycle_and_scope(tmp_path):
    root = tmp_path / "state"
    with Ledger(root, "game/account") as ledger:
        turn = ledger.next_turn()
        assert ledger.next_turn() == turn + 1
        assert ledger.next_epoch() == 1
        assert ledger.next_epoch() == 2
        assert ledger.load_context("match") == {}
        ledger.save_context("match", {"summary": [1, 2]})
        id = ledger.plan("match", "1-1", turn, {"b": 2}, {"gold": 5})
        assert ledger.pending().status == "planned"
        with pytest.raises(AdvisorError):
            ledger.transition(id, "verified")
        ledger.transition(id, "attempted")
        ledger.transition(id, "unknown", reason="no_frame")
        with pytest.raises(AdvisorError):
            ledger.plan("match", "1-1", turn, {}, {})
        with Ledger(root, "other") as other:
            other.plan("m", "s", other.next_turn(), {}, {})
    with Ledger(root, "game/account") as ledger:
        assert ledger.load_context("match") == {"summary": [1, 2]}
        assert ledger.pending().status == "unknown"
        ledger.transition(id, "verified", after={"gold": 3}, reason="confirmed")
        assert ledger.pending() is None
        row, = ledger.history("match", "1-1")
        assert (row.action, row.before, row.after, row.reason) == (
            {"b": 2}, {"gold": 5}, {"gold": 3}, "confirmed")
        assert ledger.next_turn() == turn + 2
    with Ledger(root, "other") as other:
        assert other.pending() is None
        assert other.history("m", "s")[0].status == "rejected"


@pytest.mark.parametrize("status", ["verified", "no_effect", "rejected", "unknown"])
def test_attempt_results(tmp_path, status):
    with Ledger(tmp_path / "state", "a") as ledger:
        id = ledger.plan("m", "s", ledger.next_turn(), {}, {})
        ledger.transition(id, "attempted")
        ledger.transition(id, status)
        if status == "unknown":
            ledger.transition(id, "no_effect")
        assert ledger.pending() is None
        with pytest.raises(AdvisorError):
            ledger.transition(id, "attempted")


def test_inspect_is_read_only(tmp_path):
    root = tmp_path / "state"
    assert inspect(root, "a") == []
    assert not root.exists()
    with Ledger(root, "a") as ledger:
        id = ledger.plan("m", "s", ledger.next_turn(), {}, {})
        before = {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in root.rglob("*")}
        assert inspect(root, "a")[0].id == id
        after = {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in root.rglob("*")}
        assert before == after
    assert inspect(root, "a")[0].status == "planned"


def test_swap_intent_persists_and_is_independent(tmp_path):
    root = tmp_path / "state"
    intent = dict(before={"pieces": []}, match="m", turn=1, incoming="B1",
                  outgoing="F1", spare="B2")
    assert _inspect_swap(root, "a") is None
    assert not root.exists()
    with Ledger(root, "a") as ledger:
        assert ledger.interrupted_swap() is None
        ledger.begin_swap(intent)
        assert ledger.pending() is None
        assert ledger.interrupted_swap() == intent
        with pytest.raises(AdvisorError):
            ledger.begin_swap({"turn": 2})
        assert ledger.interrupted_swap() == intent
        ledger.save_context("m", {"summary": "test"})
        with Ledger(root, "b") as other:
            assert other.interrupted_swap() is None
    assert inspect(root, "a") == []
    assert _inspect_swap(root, "a") == intent
    output = subprocess.check_output([
        sys.executable, "-m", "tasks.weekly.currency_advisor.ledger", "inspect", str(root), "a"
    ], text=True)
    assert json.loads(output) == {"records": [], "interrupted_swap": intent, "run": None}
    with Ledger(root, "a") as ledger:
        assert ledger.interrupted_swap() == intent
        ledger.end_swap()
        ledger.end_swap()
        assert ledger.interrupted_swap() is None
        assert ledger.load_context("m") == {"summary": "test"}
    assert _inspect_swap(root, "a") is None


def test_run_persists_and_is_scoped(tmp_path):
    root = tmp_path / "state"
    run = {"match": "one", "phase": "battle", "facts": {"results": [1, None, {"胜利": True}]}}
    assert _inspect_run(root, "a") is None
    assert not root.exists()
    with Ledger(root, "a") as ledger:
        assert ledger.load_run() is None
        ledger.save_run(run)
        with pytest.raises(AdvisorError):
            ledger.save_run({"invalid": float("nan")})
        with pytest.raises(AdvisorError):
            ledger.save_run([])
        assert ledger.load_run() == run
        with Ledger(root, "b") as other:
            assert other.load_run() is None
            other.save_run({"match": "other"})
    with Ledger(root, "a") as ledger:
        assert ledger.load_run() == run
        ledger.save_run({"match": "two"})
    assert _inspect_run(root, "a") == {"match": "two"}
    assert _inspect_run(root, "b") == {"match": "other"}


def test_run_inspection_is_read_only_with_legacy_database(tmp_path):
    root = tmp_path / "state"
    with Ledger(root, "a") as ledger:
        db_path = ledger.path / "ledger.sqlite3"
        ledger.save_run({"phase": "result"})
    before = {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in root.rglob("*")}
    output = subprocess.check_output([
        sys.executable, "-m", "tasks.weekly.currency_advisor.ledger", "inspect", str(root), "a"
    ], text=True)
    assert json.loads(output)["run"] == {"phase": "result"}
    assert before == {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in root.rglob("*")}
    with sqlite3.connect(db_path) as db:
        db.execute("DROP TABLE run_state")
    before = {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in root.rglob("*")}
    assert _inspect_run(root, "a") is None
    assert inspect(root, "a") == []
    assert before == {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in root.rglob("*")}
    with sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True) as db:
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='run_state'").fetchone()
    with Ledger(root, "a") as ledger:
        assert ledger.load_run() is None
        ledger.save_run({"phase": "new"})


@pytest.mark.skipif(os.name == "nt", reason="POSIX 权限")
def test_permissions_and_symlinks(tmp_path):
    root = tmp_path / "state"
    with Ledger(root, "a") as ledger:
        path = ledger.path
        assert root.stat().st_mode & 0o077 == 0
        assert path.stat().st_mode & 0o077 == 0
        assert (path / "ledger.sqlite3").stat().st_mode & 0o077 == 0
        assert (path / "writer.lock").stat().st_mode & 0o077 == 0
    (path / "ledger.sqlite3").chmod(0o644)
    with pytest.raises(AdvisorError):
        inspect(root, "a")
    with pytest.raises(AdvisorError):
        with Ledger(root, "a"):
            pass
    link = tmp_path / "link"
    link.symlink_to(root, target_is_directory=True)
    with pytest.raises(AdvisorError):
        with Ledger(link, "b"):
            pass
    (path / "ledger.sqlite3").unlink()
    (path / "ledger.sqlite3").symlink_to(tmp_path / "other")
    with pytest.raises(AdvisorError):
        inspect(root, "a")
    with pytest.raises(AdvisorError):
        with Ledger(root, "a"):
            pass


def test_process_lock_and_crash_recovery(tmp_path):
    root = tmp_path / "state"
    program = """
import os, sys
from pathlib import Path
from tasks.weekly.currency_advisor.ledger import Ledger
ledger = Ledger(Path(sys.argv[1]), "a")
ledger.__enter__()
id = ledger.plan("m", "s", ledger.next_turn(), {}, {})
ledger.transition(id, "attempted")
print("ready", flush=True)
sys.stdin.readline()
os._exit(7)
"""
    proc = subprocess.Popen([sys.executable, "-c", program, str(root)],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert proc.stdout.readline().strip() == "ready"
        with pytest.raises(AdvisorError):
            with Ledger(root, "a"):
                pass
        assert inspect(root, "a")[0].status == "attempted"
        proc.communicate("stop\n", timeout=10)
        assert proc.returncode == 7
        with Ledger(root, "a") as ledger:
            assert ledger.pending().status == "attempted"
            with pytest.raises(AdvisorError):
                ledger.plan("m", "s", 2, {}, {})
            ledger.transition(ledger.pending().id, "unknown")
            ledger.transition(ledger.pending().id, "no_effect")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def _live():
    from dataclasses import asdict
    from tasks.weekly.currency_advisor.match import Progress
    return asdict(Progress("run", "run/child", "normal", "single", phase="playing", stage="1-1"))


def test_r4_archive_atomic_roundtrip_preserves_records_and_context(tmp_path):
    from tasks.weekly.currency_advisor.ledger import status
    from tasks.weekly.currency_advisor.match import active_run

    root = tmp_path / "state"
    assert status(root, "a")["run"] is None and not root.exists()
    ids = dict(series="run", match="run/child")
    with Ledger(root, "a") as db:
        db.save_run(_live())
        db.save_context("run/child", {"goal": {"ms": 8}})
        db.save_scan("run/child", {"stage": "1-1"})
        tx = db.plan("run/child", "1-1", db.next_turn(), {"pick": 2}, {"secret": "not in status"})
        db.transition(tx, "attempted")
        db.transition(tx, "verified")
        with pytest.raises(AdvisorError):
            db.change_checkpoint("archive", series="run", match="not-this-one")
        assert db.load_run() == _live()
        archive_id = db.change_checkpoint("archive", **ids)["archive_id"]
        assert db.load_run() is None and db.load_scan("run/child") == {}
        assert active_run(db, "new") is None
        for name in ("run", "run/child"):
            with pytest.raises(AdvisorError, match="归档"):
                active_run(db, name)
        with pytest.raises(AdvisorError, match="正在使用"):
            with Ledger(root, "a", maintenance=True):
                pass
    summary = status(root, "a")
    assert summary["run"] is None and summary["archives"][0]["id"] == archive_id
    assert "secret" not in str(summary) and not status(root, "b")["archives"]
    with Ledger(root, "a", maintenance=True) as db:
        db.save_run(dict(_live(), series="new", match="new/child"))
        with pytest.raises(AdvisorError, match="不能覆盖"):
            db.change_checkpoint("restore", archive_id=archive_id, **ids)
        assert db.load_run()["match"] == "new/child"
        db.change_checkpoint("archive", series="new", match="new/child")
        with pytest.raises(AdvisorError):
            db.change_checkpoint("restore", archive_id=archive_id + 1, **ids)
        db.change_checkpoint("restore", archive_id=archive_id, **ids)
        assert db.load_run() == _live()
        assert db.history("run/child", "1-1")[0].status == "verified"
        assert db.load_context("run/child") == {"goal": {"ms": 8}}
        db.change_checkpoint("archive", **ids)
        with pytest.raises(AdvisorError):
            db.change_checkpoint("restore", archive_id=archive_id, **ids)


@pytest.mark.parametrize("blocker", ["planned", "attempted", "unknown", "swap"])
@pytest.mark.parametrize("command", ["archive", "restore"])
def test_checkpoint_admin_never_clears_pending_or_swap(tmp_path, blocker, command):
    from tasks.weekly.currency_advisor.ledger import status
    root = tmp_path / "state"
    ids = dict(series="run", match="run/child")
    with Ledger(root, "a") as db:
        db.save_run(_live())
        if command == "restore":
            ids["archive_id"] = db.change_checkpoint("archive", **ids)["archive_id"]
        if blocker == "swap":
            db.begin_swap({"match": "run/child"})
        else:
            tx = db.plan("run/child", "1-1", 1, {"s": 1}, {})
            if blocker != "planned":
                db.transition(tx, "attempted")
            if blocker == "unknown":
                db.transition(tx, "unknown")
    before = status(root, "a")
    with Ledger(root, "a", maintenance=True) as db, pytest.raises(AdvisorError, match="未决"):
        db.change_checkpoint(command, **ids)
    assert status(root, "a") == before


def test_checkpoint_archive_rollback_on_storage_failure(tmp_path):
    from tasks.weekly.currency_advisor.ledger import status

    root = tmp_path / "state"
    with Ledger(root, "a") as db:
        db.save_run(_live())
        db._db.execute("CREATE TRIGGER stop BEFORE DELETE ON run_state BEGIN SELECT RAISE(ABORT,'test'); END")
        with pytest.raises(AdvisorError):
            db.change_checkpoint("archive", series="run", match="run/child")
    result = status(root, "a")
    assert not result["archives"] and result["run"] == _live()
