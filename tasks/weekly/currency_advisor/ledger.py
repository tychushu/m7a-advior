"""按游戏实例与账号隔离的本地交易账本。"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import asdict
from functools import wraps
import hashlib
import json
import os
from pathlib import Path
import stat
import sqlite3

from . import AdvisorError, checkpoints
from .ports import Record


def _safe_errors(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (OSError, sqlite3.Error, ValueError, TypeError) as exc:
            raise AdvisorError("交易账本无法安全访问") from exc
    return wrapped


def _scope_path(directory: Path, scope: str) -> Path:
    if not isinstance(scope, str) or not scope:
        raise AdvisorError("交易账本缺少账号标识")
    return Path(os.path.abspath(directory)) / hashlib.sha256(scope.encode()).hexdigest()


def _check_path(path: Path) -> None:
    for part in (path, *path.parents):
        try:
            info = part.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode):
            raise AdvisorError("交易账本路径不能包含符号链接")


def _private(path: Path, *, directory: bool) -> None:
    info = path.lstat()
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if not expected(info.st_mode) or (not directory and info.st_nlink != 1):
        raise AdvisorError("交易账本路径类型不安全")
    if hasattr(os, "getuid") and (info.st_uid != os.getuid() or info.st_mode & 0o077):
        raise AdvisorError("交易账本权限不安全")


def _file(path: Path) -> int:
    _check_path(path)
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o600)
    try:
        _private(path, directory=False)
        opened = os.fstat(fd)
        actual = path.lstat()
        if (opened.st_dev, opened.st_ino) != (actual.st_dev, actual.st_ino):
            raise AdvisorError("交易账本文件已变化")
        return fd
    except BaseException:
        os.close(fd)
        raise


def _lock(fd: int) -> None:
    try:
        if os.name == "nt":
            import msvcrt
            if os.fstat(fd).st_size == 0:
                os.write(fd, b"\0")
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        raise AdvisorError("该账号的交易账本正在使用") from exc


def _record(row: sqlite3.Row) -> Record:
    return Record(row["id"], row["match"], row["stage"], row["turn"],
                  json.loads(row["action"]), json.loads(row["before_state"]),
                  row["status"], json.loads(row["after_state"]) if row["after_state"] is not None else None,
                  row["reason"])


def _json(value: dict) -> str:
    if not isinstance(value, dict):
        raise AdvisorError("交易账本数据必须为对象")
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


class Ledger:
    """用 with 打开；进程退出或崩溃时操作系统释放账号写锁。"""

    def __init__(self, directory: Path, scope: str, *, maintenance=False):
        self.maintenance = maintenance
        self.path = _scope_path(directory, scope)
        self._fd = None
        self._db = None

    @_safe_errors
    def __enter__(self):
        if self._fd is not None:
            raise AdvisorError("交易账本已打开")
        _check_path(self.path)
        if self.maintenance:
            _private(self.path / "ledger.sqlite3", directory=False)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        _private(self.path.parent, directory=True)
        self.path.mkdir(mode=0o700, exist_ok=True)
        _private(self.path, directory=True)
        try:
            self._fd = _file(self.path / "writer.lock")
            _lock(self._fd)
            db_path = self.path / "ledger.sqlite3"
            fd = _file(db_path)
            os.close(fd)
            self._db = sqlite3.connect(db_path, timeout=5, isolation_level=None)
            self._db.row_factory = sqlite3.Row
            if self.maintenance:
                # 管理命令不能像游戏重启那样自动处置 planned。
                return self
            with self._transaction() as db:
                db.execute("CREATE TABLE IF NOT EXISTS counters (name TEXT PRIMARY KEY, value INTEGER NOT NULL)")
                db.execute("CREATE TABLE IF NOT EXISTS roster_cache (match TEXT PRIMARY KEY, data TEXT NOT NULL)")
                db.execute("CREATE TABLE IF NOT EXISTS contexts (match TEXT PRIMARY KEY, data TEXT NOT NULL)")
                db.execute("CREATE TABLE IF NOT EXISTS run_state (singleton INTEGER PRIMARY KEY CHECK(singleton=1), data TEXT NOT NULL)")
                db.execute("CREATE TABLE IF NOT EXISTS swap_intent (singleton INTEGER PRIMARY KEY CHECK(singleton=1), data TEXT NOT NULL)")
                db.execute("""CREATE TABLE IF NOT EXISTS records (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, match TEXT NOT NULL, stage TEXT NOT NULL,
                    turn INTEGER NOT NULL, action TEXT NOT NULL, before_state TEXT NOT NULL,
                    status TEXT NOT NULL, after_state TEXT, reason TEXT NOT NULL DEFAULT '')""")
                db.execute("UPDATE records SET status='rejected', reason='restart' WHERE status='planned'")
            return self
        except BaseException:
            self.close()
            raise

    def __exit__(self, *exc):
        self.close()

    def close(self):
        try:
            if self._db is not None:
                self._db.close()
        finally:
            self._db = None
            if self._fd is not None:
                os.close(self._fd)
                self._fd = None

    @contextmanager
    def _transaction(self):
        if self._db is None:
            raise AdvisorError("交易账本尚未打开")
        self._db.execute("BEGIN IMMEDIATE")
        try:
            yield self._db
            self._db.execute("COMMIT")
        except BaseException:
            self._db.execute("ROLLBACK")
            raise

    @_safe_errors
    def next_turn(self) -> int:
        return self._next_counter("turn")

    @_safe_errors
    def count_flow(self, match: str, event: str) -> None:
        """流程事件独立计数，不能创建虚拟交易或消耗顾问回合号。"""
        self._next_counter(f"flow:{event}:{match}")

    @_safe_errors
    def next_epoch(self) -> int:
        """人工接管或暂停时使此前控制请求失效。"""
        return self._next_counter("control_epoch")

    def _next_counter(self, name: str) -> int:
        with self._transaction() as db:
            db.execute("INSERT OR IGNORE INTO counters VALUES (?, 0)", (name,))
            db.execute("UPDATE counters SET value=value+1 WHERE name=?", (name,))
            return db.execute("SELECT value FROM counters WHERE name=?", (name,)).fetchone()[0]

    @_safe_errors
    def load_scan(self, match: str) -> dict:
        row = self._db.execute("SELECT data FROM roster_cache WHERE match=?", (match,)).fetchone()
        return json.loads(row[0]) if row else {}

    @_safe_errors
    def save_scan(self, match: str, data: dict) -> None:
        with self._transaction() as db:
            db.execute("INSERT OR REPLACE INTO roster_cache VALUES (?, ?)", (match, _json(data)))

    @_safe_errors
    def load_context(self, match: str) -> dict:
        if self._db is None:
            raise AdvisorError("交易账本尚未打开")
        row = self._db.execute("SELECT data FROM contexts WHERE match=?", (match,)).fetchone()
        return json.loads(row[0]) if row else {}

    @_safe_errors
    def save_context(self, match: str, data: dict) -> None:
        if not isinstance(match, str):
            raise AdvisorError("局内状态标识无效")
        encoded = _json(data)
        with self._transaction() as db:
            db.execute("INSERT OR REPLACE INTO contexts VALUES (?, ?)", (match, encoded))

    @_safe_errors
    def is_archived(self, series):
        return checkpoints.archived(self._db, series)

    @_safe_errors
    def change_checkpoint(self, command, **args):
        with self._transaction() as db:
            return checkpoints.change(db, command, **args)

    @_safe_errors
    def load_run(self) -> dict | None:
        """读取当前账号唯一的整局断点。"""
        if self._db is None:
            raise AdvisorError("交易账本尚未打开")
        row = self._db.execute("SELECT data FROM run_state WHERE singleton=1").fetchone()
        return json.loads(row[0]) if row else None

    @_safe_errors
    def save_run(self, data: dict) -> None:
        """原子替换当前账号的整局断点。"""
        encoded = _json(data)
        with self._transaction() as db:
            db.execute("INSERT OR REPLACE INTO run_state VALUES (1, ?)", (encoded,))

    @_safe_errors
    def interrupted_swap(self) -> dict | None:
        if self._db is None:
            raise AdvisorError("交易账本尚未打开")
        row = self._db.execute("SELECT data FROM swap_intent WHERE singleton=1").fetchone()
        return json.loads(row[0]) if row else None

    @_safe_errors
    def begin_swap(self, data: dict) -> None:
        encoded = _json(data)
        with self._transaction() as db:
            if db.execute("SELECT 1 FROM swap_intent WHERE singleton=1").fetchone():
                raise AdvisorError("存在尚未处理的换人事务")
            db.execute("INSERT INTO swap_intent VALUES (1, ?)", (encoded,))

    @_safe_errors
    def end_swap(self) -> None:
        with self._transaction() as db:
            db.execute("DELETE FROM swap_intent WHERE singleton=1")

    @_safe_errors
    def pending(self) -> Record | None:
        if self._db is None:
            raise AdvisorError("交易账本尚未打开")
        row = self._db.execute("""SELECT * FROM records WHERE status IN ('attempted','unknown','planned')
            ORDER BY CASE WHEN status='planned' THEN 1 ELSE 0 END, id LIMIT 1""").fetchone()
        return _record(row) if row else None

    @_safe_errors
    def plan(self, match: str, stage: str, turn: int, action: dict, before: dict) -> int:
        if not isinstance(match, str) or not isinstance(stage, str) or type(turn) is not int or turn < 0:
            raise AdvisorError("交易计划标识无效")
        action_json, before_json = _json(action), _json(before)
        with self._transaction() as db:
            if db.execute("SELECT 1 FROM records WHERE status IN ('attempted','unknown','planned') LIMIT 1").fetchone():
                raise AdvisorError("存在尚未处理的交易")
            cursor = db.execute("""INSERT INTO records(match,stage,turn,action,before_state,status)
                VALUES (?,?,?,?,?,'planned')""", (match, stage, turn, action_json, before_json))
            return cursor.lastrowid

    @_safe_errors
    def transition(self, id: int, status: str, *, after: dict | None = None, reason: str = '') -> None:
        allowed = {"planned": {"attempted", "rejected"},
                   "attempted": {"verified", "no_effect", "unknown", "rejected", "partial"},
                   "unknown": {"verified", "no_effect", "partial"}}
        if type(id) is not int or not isinstance(reason, str):
            raise AdvisorError("交易状态参数无效")
        after_json = _json(after) if after is not None else None
        with self._transaction() as db:
            row = db.execute("SELECT status FROM records WHERE id=?", (id,)).fetchone()
            if row is None or status not in allowed.get(row[0], set()):
                raise AdvisorError("交易状态转换无效")
            db.execute("UPDATE records SET status=?,after_state=?,reason=? WHERE id=?",
                       (status, after_json, reason, id))

    @_safe_errors
    def history(self, match: str, stage: str, *, all_stages: bool = False) -> list[Record]:
        if self._db is None:
            raise AdvisorError("交易账本尚未打开")
        if all_stages:
            return [_record(row) for row in self._db.execute(
                "SELECT * FROM records WHERE match=? ORDER BY id", (match,))]
        return [_record(row) for row in self._db.execute(
            "SELECT * FROM records WHERE match=? AND stage=? ORDER BY id", (match, stage))]


@contextmanager
def _read_only(directory: Path, scope: str):
    """只读打开已有账本，不创建目录、锁或数据库。"""
    path = _scope_path(directory, scope)
    _check_path(path)
    db_path = path / "ledger.sqlite3"
    _check_path(db_path)
    if not db_path.exists():
        yield None
        return
    _private(path.parent, directory=True)
    _private(path, directory=True)
    _private(db_path, directory=False)
    db = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)
    try:
        db.row_factory = sqlite3.Row
        yield db
    finally:
        db.close()


@_safe_errors
def inspect(directory: Path, scope: str) -> list[Record]:
    with _read_only(directory, scope) as db:
        if db is None:
            return []
        return [_record(row) for row in db.execute("SELECT * FROM records ORDER BY id")]


@_safe_errors
def _inspect_swap(directory: Path, scope: str) -> dict | None:
    with _read_only(directory, scope) as db:
        if db is None or not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='swap_intent'"
        ).fetchone():
            return None
        row = db.execute("SELECT data FROM swap_intent WHERE singleton=1").fetchone()
        return json.loads(row[0]) if row else None


@_safe_errors
def _inspect_run(directory: Path, scope: str) -> dict | None:
    with _read_only(directory, scope) as db:
        if db is None or not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='run_state'"
        ).fetchone():
            return None
        row = db.execute("SELECT data FROM run_state WHERE singleton=1").fetchone()
        return json.loads(row[0]) if row else None


@_safe_errors
def status(directory: Path, scope: str):
    with _read_only(directory, scope) as db:
        return checkpoints.status(db)


def main():
    parser = argparse.ArgumentParser(description="只读查看交易，查询、归档或恢复本地整局断点", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("inspect", "status", "archive", "restore"):
        cmd = commands.add_parser(command, allow_abbrev=False)
        cmd.add_argument("directory", type=Path)
        cmd.add_argument("scope")
        if command in ("archive", "restore"):
            cmd.add_argument("--series", required=True)
            cmd.add_argument("--match", required=True)
        if command == "restore":
            cmd.add_argument("--id", type=int, required=True)
    args = parser.parse_args()
    try:
        if args.command == "inspect":
            result = {"records": [asdict(record) for record in inspect(args.directory, args.scope)],
                      "interrupted_swap": _inspect_swap(args.directory, args.scope),
                      "run": _inspect_run(args.directory, args.scope)}
        elif args.command == "status":
            result = status(args.directory, args.scope)
        else:
            with Ledger(args.directory, args.scope, maintenance=True) as journal:
                result = journal.change_checkpoint(args.command, series=args.series, match=args.match,
                                                   archive_id=getattr(args, "id", None))
    except AdvisorError as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
