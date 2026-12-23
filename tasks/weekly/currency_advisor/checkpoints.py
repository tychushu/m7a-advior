"""整局断点格式和归档事务。只处理本地进度，不加载游戏或顾问。"""

from dataclasses import asdict, dataclass
import json
import re

from . import AdvisorError


@dataclass
class Progress:
    series: str
    match: str
    mode: str
    kind: str
    phase: str = "ready"
    stage: str = ""
    shop: str = ""
    outcome: bool | None = None
    score: int | None = None
    completed: int = 0
    last_node: str = ""
    confirmation: int | None = None


def parse_run(data):
    try:
        state = Progress(**data)
    except TypeError:
        raise AdvisorError("整局断点格式无效，请核对账本") from None
    if (state.phase not in ("ready", "starting", "playing", "settling", "scoring", "complete")
            or state.kind not in ("resume", "single", "loop", "weekly")
            or state.mode not in ("normal", "overclock")
            or not all(isinstance(v, str) and v.strip() for v in (state.series, state.match))
            or not isinstance(state.stage, str) or (state.stage and not re.fullmatch(r"[1-3]-[1-9][0-9]?", state.stage))
            or state.phase != "complete" and (state.phase in ("settling", "scoring")) != (state.outcome is not None)
            or state.outcome is not None and type(state.outcome) is not bool):
        raise AdvisorError("整局断点无效，请先核对现场")
    return state


def _has(db, table):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()


def _current(db):
    row = db.execute("SELECT data FROM run_state WHERE singleton=1").fetchone() if _has(db, "run_state") else None
    return parse_run(json.loads(row[0])) if row else None


def _pending(db):
    rows = db.execute("SELECT id, status FROM records WHERE status IN ('planned','attempted','unknown') ORDER BY id")
    return [dict(row) for row in rows]


def _swap(db):
    return bool(_has(db, "swap_intent") and db.execute("SELECT 1 FROM swap_intent").fetchone())


def archived(db, identity):
    if not _has(db, "run_archives"):
        return False
    return bool(db.execute("""SELECT 1 FROM run_archives
        WHERE restored_at IS NULL AND (series=? OR match=?)""", (identity, identity)).fetchone())


def status(db):
    result = dict(run=None, pending=[], interrupted_swap=False, archives=[])
    if db is None:
        return result
    db.execute("BEGIN")
    state = _current(db)
    if state:
        result["run"] = asdict(state)
    if _has(db, "records"):
        result["pending"] = _pending(db)
    result["interrupted_swap"] = _swap(db)
    if _has(db, "run_archives"):
        result["archives"] = [dict(row) for row in db.execute(
            "SELECT id, series, match, phase, stage, archived_at, restored_at FROM run_archives ORDER BY id DESC")]
    return result


def change(db, command, *, series, match, archive_id=None):
    """调用者持有账号写锁与 BEGIN IMMEDIATE，所有前置检查都在同一事务内。"""
    if _pending(db) or _swap(db):
        raise AdvisorError("存在未决交易或未完成换人，禁止归档和恢复，请先对账")
    current = _current(db)
    if command == "archive":
        if archive_id is not None or not current or (current.series, current.match) != (series, match):
            raise AdvisorError("归档标识与当前断点不符，请重新查询 series 和 match")
        db.execute("""CREATE TABLE IF NOT EXISTS run_archives (
            id INTEGER PRIMARY KEY AUTOINCREMENT, series TEXT NOT NULL, match TEXT NOT NULL,
            phase TEXT NOT NULL, stage TEXT NOT NULL, data TEXT NOT NULL,
            archived_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, restored_at TEXT)""")
        cursor = db.execute("""INSERT INTO run_archives(series,match,phase,stage,data)
            SELECT ?,?,?,?,data FROM run_state WHERE singleton=1""", (series, match, current.phase, current.stage))
        archive_id = cursor.lastrowid
        db.execute("DELETE FROM run_state WHERE singleton=1")
    elif command == "restore":
        if current:
            raise AdvisorError("当前已有断点，不能覆盖，请先核对和归档")
        if type(archive_id) is not int or not 0 < archive_id < 2**63 or not _has(db, "run_archives"):
            raise AdvisorError("无效的归档编号")
        row = db.execute("""SELECT data FROM run_archives WHERE id=? AND series=? AND match=?
                            AND restored_at IS NULL""", (archive_id, series, match)).fetchone()
        if not row:
            raise AdvisorError("归档不存在、已恢复或标识不符")
        state = parse_run(json.loads(row[0]))
        if (state.series, state.match) != (series, match):
            raise AdvisorError("归档内容与标识不符")
        db.execute("INSERT INTO run_state VALUES (1, ?)", (row[0],))
        db.execute("UPDATE run_archives SET restored_at=CURRENT_TIMESTAMP WHERE id=?", (archive_id,))
    else:
        raise AdvisorError("未知断点操作")
    if _has(db, "roster_cache"):
        db.execute("DELETE FROM roster_cache WHERE match=?", (match,))
    return dict(command=command, archive_id=archive_id, status="ok")
