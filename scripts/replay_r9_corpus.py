"""离线回放 R9 系列真实故障截图，验证感知可靠性与负样本零误判。

用法：
    /Volumes/MX5002T/data/venvs/sr-venv/bin/python scripts/replay_r9_corpus.py
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import sys
import time

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from module.ocr import ocr  # noqa: E402
from tasks.weekly import currency_wars_ui as ui  # noqa: E402
from tasks.weekly.currency_advisor import adapter, edge_events, preparation  # noqa: E402
from tasks.weekly.currency_advisor.adapter import EdgeBackend, EdgeReader  # noqa: E402
from tasks.weekly.currency_advisor.edge_perception import Frame  # noqa: E402
from tasks.weekly.currency_advisor.observation import ShopSlotState  # noqa: E402
from tasks.weekly.currency_advisor.protocol import Op  # noqa: E402
from tasks.weekly.currency_advisor.receipt_reader import read_partial_frame, verify_scoped_shop_receipt  # noqa: E402
from tasks.weekly.currency_advisor.snapshot import Card, Snapshot  # noqa: E402
from types import SimpleNamespace  # noqa: E402

SHOTS = ROOT / "userdata/logs/screenshots"


def _load_frame(filename: str) -> Frame:
    im = Image.open(SHOTS / filename).convert("RGB")
    fr = Frame.from_ocr(im, ocr.recognize_multi_lines(np.asarray(im)) or ())
    fr.a820 = True
    return fr


def main() -> int:
    results: list[tuple[str, bool, str]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        results.append((name, ok, detail))
        tag = "PASS" if ok else "FAIL"
        print(f"[{tag}] {name}" + (f" — {detail}" if detail else ""))

    # 1. R9l tx329: F1 3★ + 3 items (warm champagne border with "0" stack badge)
    fr_r9l = _load_frame("error_2026-12-26_02-48-27_246877.png")
    f1 = next(s for s in fr_r9l.slots() if s.zone == "front" and s.index == 0)
    s_f1, g_f1 = fr_r9l.card_stars(f1, separate_glow=True), fr_r9l.card_equipment(f1)
    check("R9l_tx329_F1_3star_3gear", (s_f1, g_f1) == (3, 3), f"stars={s_f1}, gear={g_f1}")

    # 2. R9m 2-3 supply choice handback
    fr_r9m = _load_frame("error_2026-12-26_03-44-28_474650.png")
    st_r9m = adapter.read_visible(fr_r9m)
    out_r9m = preparation.switch_panel(
        lambda: fr_r9m,
        lambda *_: None,
        SimpleNamespace(page=ui.Page.BOARD, stage="2-3", gold=61),
        shop=True,
        allow_encounter=True,
    )
    check(
        "R9m_2-3_supply_choice_handback",
        not fr_r9m.preparation_banner and out_r9m is fr_r9m and st_r9m.choice_kind == "补给阶段",
        f"page={st_r9m.page}, kind={st_r9m.choice_kind}",
    )

    # 3. R9o tx369: b 3 with downscaled col 2 price OCR glitch (full AND fault-injected partial)
    before_369 = {
        "page": "SHOP",
        "stage": "2-5",
        "gold": 31,
        "level": 8,
        "exp": [9, 72],
        "shop": [
            {"column": 2, "name": "乱破", "cost": 3, "stars": 1},
            {"column": 3, "name": "符玄", "cost": 3, "stars": 1},
            {"column": 4, "name": "符玄", "cost": 3, "stars": 1},
            {"column": 5, "name": "知更鸟", "cost": 2, "stars": 1},
        ],
        "sold_out": [1],
        "empty": ["B8", "B9"],
    }
    fr_r9o = _load_frame("error_2026-12-26_04-37-41_439988.png")
    obs_369 = read_partial_frame(fr_r9o, Op("b", 3), before_369)
    ver_369 = adapter.economic_receipt(Op("b", 3), before_369, obs_369.snapshot)
    check("R9o_tx369_full_consensus", ver_369 == "verified" and obs_369.snapshot.gold == 28, f"outcome={ver_369}")

    # Fault injection: col 2 forced unknown (still occupied, not empty)
    bad_slots_369 = tuple(
        ShopSlotState(2, "unknown", None, "injected_ocr_fault") if s.column == 2 else s
        for s in obs_369.shop_slots
    )
    inj_369 = replace(obs_369, shop_slots=bad_slots_369, unknown_fields=obs_369.unknown_fields | {"shop_col:2"})
    scoped_369 = verify_scoped_shop_receipt(Op("b", 3), before_369, inj_369)
    check("R9o_tx369_partial_col2_unknown", scoped_369 == "verified", f"outcome={scoped_369}")

    # Negative: wrong gold must be unknown
    tampered_gold = replace(obs_369, snapshot=replace(obs_369.snapshot, gold=29))
    check(
        "NEG_R9o_tx369_wrong_gold",
        verify_scoped_shop_receipt(Op("b", 3), before_369, replace(inj_369, snapshot=tampered_gold.snapshot)) == "unknown",
    )
    # Negative: target col 3 unknown must be unknown
    bad_target_369 = tuple(
        ShopSlotState(3, "unknown", None, "injected_target_fault") if s.column == 3 else s
        for s in obs_369.shop_slots
    )
    check(
        "NEG_R9o_tx369_target_unknown",
        verify_scoped_shop_receipt(
            Op("b", 3),
            before_369,
            replace(obs_369, shop_slots=bad_target_369, unknown_fields=obs_369.unknown_fields | {"shop_col:3"}),
        ) == "unknown",
    )

    # 4. R9q tx386: b 2 buying 银狼LV.999 triggering LV.2 HACK overlay + 确认更换 gated
    before_386 = {
        "page": "SHOP",
        "stage": "2-6",
        "gold": 21,
        "level": 8,
        "exp": [15, 72],
        "shop": [
            {"column": 1, "name": "知更鸟", "cost": 2, "stars": 1},
            {"column": 2, "name": "银狼LV.999", "cost": 3, "stars": 1},
        ],
    }
    fr_r9q = _load_frame("error_2026-12-26_05-32-23_232778.png")
    obs_386 = read_partial_frame(fr_r9q, Op("b", 2), before_386)
    ver_386 = adapter.economic_receipt(Op("b", 2), before_386, obs_386.snapshot)
    check(
        "R9q_tx386_buy_into_hack",
        ver_386 == "verified" and edge_events._confirm(fr_r9q) is None,
        f"outcome={ver_386}, confirm_gated={edge_events._confirm(fr_r9q) is None}",
    )
    check("NEG_R9q_tx386_wrong_col", adapter.economic_receipt(Op("b", 1), before_386, obs_386.snapshot) == "unknown")

    # 5. R9r tx401: rf landing on 阿哈·简易武装箱 (price 6)
    before_401 = {
        "page": "SHOP",
        "stage": "2-7",
        "gold": 43,
        "refresh_cost": 2,
        "free_refreshes": 0,
        "shop": [
            {"column": 1, "name": "大黑塔", "cost": 2, "stars": 1},
            {"column": 2, "name": "镜流", "cost": 3, "stars": 1},
            {"column": 3, "name": "知更鸟", "cost": 2, "stars": 1},
            {"column": 4, "name": "乱破", "cost": 3, "stars": 1},
            {"column": 5, "name": "刻律德菈", "cost": 1, "stars": 1},
        ],
        "sold_out": [],
    }
    fr_r9r = _load_frame("error_2026-12-26_06-08-53_902830.png")
    obs_401 = read_partial_frame(fr_r9r, Op("rf", (7,)), before_401)
    ver_401 = adapter.economic_receipt(Op("rf", (7,)), before_401, obs_401.snapshot)
    check("R9r_tx401_rf_aha_crate", ver_401 == "verified" and obs_401.snapshot.gold == 41, f"outcome={ver_401}")
    # Fault injection: col 5 unknown during rf still verifies via 4 changed cards + gold delta
    bad_slots_401 = tuple(
        ShopSlotState(5, "unknown", None, "injected_crate_fault") if s.column == 5 else s
        for s in obs_401.shop_slots
    )
    inj_401 = replace(obs_401, shop_slots=bad_slots_401, unknown_fields=obs_401.unknown_fields | {"shop_col:5"})
    check(
        "R9r_tx401_partial_rf_col5_unknown",
        verify_scoped_shop_receipt(Op("rf", (7,)), before_401, inj_401) == "verified",
    )
    check(
        "NEG_R9r_tx401_wrong_gold",
        verify_scoped_shop_receipt(
            Op("rf", (7,)),
            before_401,
            replace(inj_401, snapshot=replace(inj_401.snapshot, gold=43)),
        ) == "unknown",
    )

    # 6. R9s tx404: b 5 buying 阿哈·简易武装箱 (in-place col 5 replacement 知更鸟 2 + bench crate B4)
    before_404 = {
        "page": "SHOP",
        "stage": "2-7",
        "gold": 42,
        "level": 8,
        "exp": [20, 72],
        "shop": [
            {"column": 1, "name": "万敌", "cost": 2, "stars": 1},
            {"column": 2, "name": "花火", "cost": 2, "stars": 1},
            {"column": 3, "name": "真珠", "cost": 1, "stars": 1},
            {"column": 5, "name": "阿哈·简易武装箱", "cost": 6, "stars": 1},
        ],
        "sold_out": [4],
        "empty": ["B4", "B8", "B9"],
    }
    fr_r9s = _load_frame("error_2026-12-26_06-25-12_837539.png")
    obs_404 = read_partial_frame(fr_r9s, Op("b", 5), before_404)
    ver_404 = adapter.economic_receipt(Op("b", 5), before_404, obs_404.snapshot)
    check(
        "R9s_tx404_buy_aha_crate_inplace",
        ver_404 == "verified" and obs_404.snapshot.gold == 36 and set(obs_404.snapshot.empty) == {"B8", "B9"},
        f"outcome={ver_404}, gold={obs_404.snapshot.gold}, empty={obs_404.snapshot.empty}",
    )
    check(
        "NEG_R9s_tx404_no_bench_change",
        adapter.economic_receipt(
            Op("b", 5),
            before_404,
            replace(obs_404.snapshot, empty=("B4", "B8", "B9")),
        ) == "unknown",
    )
    check(
        "NEG_R9s_tx404_wrong_gold",
        adapter.economic_receipt(
            Op("b", 5),
            before_404,
            replace(obs_404.snapshot, gold=37),
        ) == "unknown",
    )

    # 7. R9t tx416 & tx417 (3-1 BOARD): popup_absent on same-column craft drag
    from tasks.weekly.currency_advisor import edge_items
    from tasks.weekly.currency_advisor.planner import History, validate
    from tasks.weekly.currency_advisor.protocol import Advice
    from tasks.weekly.currency_advisor import InvalidPlan

    for label, fn in (
        ("R9t_tx416_popup_absent", "error_2026-12-26_07-23-33_166096.png"),
        ("R9t_tx417_popup_absent", "error_2026-12-26_07-26-48_751161.png"),
    ):
        fr_t = _load_frame(fn)
        inv_t = edge_items.inventory(fr_t)
        pts_t = sorted(edge_items._points(fr_t, ["光能电池", "折叠小刀"]))
        check(
            label,
            fr_t.page == ui.Page.BOARD
            and fr_t.inventory_craft_prompt is None
            and pts_t == [(1844, 248), (1844, 325)]
            and inv_t[0][1] == "折叠小刀"
            and inv_t[1][1] == "光能电池",
            f"page={fr_t.page.name}, pts={pts_t}",
        )

    # 8. Historical tx164 (3-1 INVENTORY_CRAFT): popup visible with 连击星徽 (recipe_mismatch if expecting 战场进化手册)
    fr_164 = _load_frame("error_2026-12-25_03-36-45_377076.png")
    p_164 = fr_164.inventory_craft_prompt
    check(
        "R9_tx164_craft_popup_readable",
        fr_164.page == ui.Page.INVENTORY_CRAFT
        and p_164 is not None
        and p_164[2].name == "连击星徽"
        and set(p_164[2].ingredients) == {"折叠小刀", "蓝钻"},
        f"prompt={p_164[2] if p_164 else None}",
    )

    # 9. Cross-process History suppression on temp copy of real v4-live-02 ledger (if present)
    import shutil
    import tempfile
    from tasks.weekly.currency_advisor.ledger import Ledger
    from tasks.weekly.currency_advisor.snapshot import Piece as _Piece

    real_db = ROOT / "userdata/currency_advisor/0d6e4079e36703ebd37c00722f5891d28b0e2811dc114b129215123adcce3605/ledger.sqlite3"
    if real_db.exists():
        with tempfile.TemporaryDirectory() as tmp:
            import hashlib
            scope = "v4-live-02-ro-copy"
            scoped_root = Path(tmp).resolve()
            scoped_dir = scoped_root / hashlib.sha256(scope.encode()).hexdigest()
            scoped_dir.mkdir(mode=0o700, parents=True)
            shutil.copy2(real_db, scoped_dir / "ledger.sqlite3")
            (scoped_dir / "ledger.sqlite3").chmod(0o600)
            with Ledger(scoped_root, scope) as db_copy:
                recs_31 = db_copy.history("v4-live-02/72b1b231f25e4d3ea8ae21cb8f80cbb5", "3-1")
                hist_31 = History.read(recs_31)
                snap_31 = Snapshot(
                    "3-1", 32, 35, 8, (35, 72), (8, 8), (), None, None,
                    pieces=(_Piece("F2", "银狼LV.999", 1, 2, "FR"), _Piece("R2", "砂金", 1, 0, "R")),
                    inventory=("折叠小刀", "光能电池", "未知成品", "未知成品", "未知成品", "冶金炉"),
                    tools=(("冶金炉", 3),),
                    recipes=(("光能电池", "折叠小刀", "战场进化手册"),),
                    bag_space=7, page="BOARD", allowed=("craft", "eq", "fight"),
                )
                blocked_f2 = hist_31.blocked_craft(snap_31, ("光能电池", "折叠小刀")) is not None
                blocked_r2 = False
                try:
                    validate(Advice(0, 0, (Op("craft", ("光能电池", "折叠小刀", "R2")),)), snap_31, hist_31)
                except InvalidPlan:
                    blocked_r2 = True
                changed_bag = replace(snap_31, inventory=("光能电池", "折叠小刀", "未知成品", "未知成品", "未知成品", "冶金炉"))
                cleared = hist_31.blocked_craft(changed_bag, ("光能电池", "折叠小刀")) is None
                check(
                    "R9t_real_ledger_3-1_suppression",
                    db_copy.pending() is None and blocked_f2 and blocked_r2 and cleared,
                    f"pending={db_copy.pending()}, blocked_f2={blocked_f2}, blocked_r2={blocked_r2}, cleared={cleared}",
                )

    # 10. R9x & tx568 real screenshots (skip gracefully if absent)
    def _has_shot(filename: str) -> bool:
        return (SHOTS / filename).exists()

    if _has_shot("error_2026-12-26_21-23-50_331721.png"):
        fr_465 = _load_frame("error_2026-12-26_21-23-50_331721.png")
        st_465 = adapter.read_visible(fr_465)
        check(
            "R9x_tx465_shop_hp_none_and_march7th",
            st_465.page == "SHOP" and st_465.hp is None
            and any(c.name == "三月七" for c in st_465.shop or ()),
            f"hp={st_465.hp}, shop={[(c.column, c.name) for c in st_465.shop or ()]}",
        )

    if _has_shot("error_2026-12-26_22-24-41_734430.png"):
        fr_f4 = _load_frame("error_2026-12-26_22-24-41_734430.png")
        f4_slot = next(s for s in fr_f4.slots() if s.zone == "front" and s.index == 3)
        g_f4 = fr_f4.card_equipment(f4_slot)
        check("R9x_sobel_dual_equipment_F4_2", g_f4 == 2, f"gear={g_f4}")

    if _has_shot("error_2026-12-26_22-30-23_842903.png"):
        fr_510 = _load_frame("error_2026-12-26_22-30-23_842903.png")
        inv_510 = [name for _, name in edge_items.inventory(fr_510)]
        check("R9x_tx510_ant_satellite_recognized", "反卫星狙击枪" in inv_510, f"inv={inv_510}")

    if _has_shot("error_2026-12-27_00-21-39_655861.png") and real_db.exists():
        import json as _json
        import sqlite3 as _sqlite3
        from tasks.weekly.currency_advisor import edge_board as _eb
        from tasks.weekly.currency_advisor.executor import _equipment_elsewhere

        con_ro = _sqlite3.connect(real_db.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            row_568 = con_ro.execute("SELECT before_state FROM records WHERE id=568").fetchone()
        finally:
            con_ro.close()
        if row_568 is not None:
            before_568 = _json.loads(row_568[0])
            fr_568 = _load_frame("error_2026-12-27_00-21-39_655861.png")
            r_568 = _eb.Roster()
            r_568.restore(before_568)
            obs_568 = read_partial_frame(fr_568, Op("eq", ("红钻", "F1")), before_568, roster=r_568)
            other_568 = _equipment_elsewhere(Op("eq", ("红钻", "F1")), before_568, obs_568.snapshot)
            neg_568 = _equipment_elsewhere(
                Op("eq", ("红钻", "F1")), before_568, replace(obs_568.snapshot, gold=17)
            )
            check(
                "tx568_eq_elsewhere_detects_F3_and_rejects_bad_gold",
                other_568 == "F3" and neg_568 == "",
                f"other={other_568!r}, neg={neg_568!r}",
            )

    if _has_shot("error_2026-12-27_06-31-56_357279.png"):
        from tasks.weekly.currency_advisor import edge_choices as _ec

        fr_sup = _load_frame("error_2026-12-27_06-31-56_357279.png")
        st_sup = _ec.read_choice(fr_sup)
        check(
            "R11_1-5_supply_yaoguang_reread",
            st_sup.stage == "1-5"
            and st_sup.choice_kind == "补给阶段"
            and len(st_sup.choices) == 5
            and st_sup.choices[0] == "爻光 / 以太钻头"
            and "pick" in st_sup.allowed,
            f"stage={st_sup.stage}, choices={st_sup.choices}",
        )

    if _has_shot("error_2026-12-27_07-00-52_079785.png"):
        fr_bf = _load_frame("error_2026-12-27_07-00-52_079785.png")
        st_bf = adapter.read_visible(fr_bf)
        check(
            "R11_1-6_bench_full_xp_cost_and_stable",
            fr_bf.page == ui.Page.BENCH_FULL
            and fr_bf.stage == "1-6"
            and fr_bf.gold == 15
            and fr_bf.level == 5
            and fr_bf.experience == (2, 20)
            and fr_bf.experience_cost == 4
            and st_bf.xp_cost == 4
            and "xp" in st_bf.allowed,
            f"page={fr_bf.page.name}, xp_cost={st_bf.xp_cost}, allowed={st_bf.allowed}",
        )
        check(
            "R11_1-6_board_traits_normalized",
            "幻月游戏" in fr_bf.board_traits or "星间旅人" in fr_bf.board_traits,
            f"traits={fr_bf.board_traits}",
        )

    # 11. Per-poll latency benchmark: 3-frame EdgeReader vs 1-frame ReceiptReader
    reader_3x = EdgeReader(lambda: _load_frame("error_2026-12-26_04-37-41_439988.png"))
    backend_1x = EdgeBackend(None, lambda: _load_frame("error_2026-12-26_04-37-41_439988.png"))
    t0 = time.perf_counter()
    reader_3x()
    ms_3x = (time.perf_counter() - t0) * 1000
    t1 = time.perf_counter()
    backend_1x.read_receipt(Op("b", 3), before_369)
    ms_1x = (time.perf_counter() - t1) * 1000
    print(f"\n[BENCH] EdgeReader (3-frame): {ms_3x:.1f} ms vs ReceiptReader (1-frame): {ms_1x:.1f} ms ({ms_3x / ms_1x:.2f}x faster)")

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print(f"\nSummary: {passed}/{total} passed")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
