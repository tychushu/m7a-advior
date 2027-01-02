"""只读当前帧。不打开详情、不切换商店、不传递截图或整屏 OCR。"""

from dataclasses import asdict, dataclass, field
import json
from typing import TYPE_CHECKING

from . import AdvisorError, UnstableFrame
from .perception import normalize_name

if TYPE_CHECKING:
    from ..currency_wars_ui import Frame


@dataclass(frozen=True)
class Card:
    column: int
    name: str
    cost: int
    stars: int


@dataclass(frozen=True)
class Piece:
    slot: str
    name: str
    stars: int
    gear: int | None
    roles: str = ""
    sale: int | None = None
    equipment: tuple[str, ...] = ()
    cost: int | None = None
    portrait: str = ""  # 仅本地对账使用的特征摘要


@dataclass(frozen=True)
class Snapshot:
    stage: str | None
    gold: int | None
    hp: int | None
    level: int | None
    exp: tuple[int, int] | None
    capacity: tuple[int, int] | None
    occupied: tuple[tuple[str, int, int | None, int | None], ...] | None
    shop: tuple[Card, ...] | None
    refresh_cost: int | None
    # 只有感知端能确认的事实才能授权动作。空格 F/R/B 分别指前台、后台、备席。
    pieces: tuple[Piece, ...] = ()
    empty: tuple[str, ...] = ()
    inventory: tuple[str, ...] = ()
    bag_space: int | None = None
    recipes: tuple[tuple[str, str, str], ...] = ()
    traits: tuple[str, ...] = ()
    xp_cost: int | None = None
    free_refreshes: int | None = None
    choices: tuple[str, ...] = ()
    rerolls: tuple[str, ...] = ()
    page: str = ""
    shop_version: str = ""
    allowed: tuple[str, ...] = ("b",)
    sold_out: tuple[int, ...] = ()
    tools: tuple[tuple[str, int], ...] = ()
    tool_details: tuple[tuple[str, str], ...] = ()
    choice_kind: str = ""
    choice_counts: tuple[tuple[str, int], ...] = ()
    combat: bool = False
    enemy_affixes: tuple[str, ...] = ()
    halo_target: str = ""
    move_refused: bool = False
    investment_results: tuple[str, ...] = ()
    uncollected_columns: tuple[int, ...] = ()
    bench_marks: tuple[tuple[str, str], ...] = field(default=(), compare=False)  # 仅溢出回执使用
    # 只供恢复日志定位整排核对失败的卡位，不参与盘面比较、账本或顾问协议。
    rail_issue: tuple[str, str] | None = field(default=None, compare=False, repr=False)

    # 明确显示免费按钮、未显示可核实次数。与“次数未知且无按钮证据”分开。
    free_label: bool = False

    def public_facts(self) -> dict:
        facts = self.facts()
        # 商品版本由原始列、名称、星级和价格拼成，只在本地防止重复购买。
        facts.pop("shop_version")
        facts.pop("bench_marks", None)
        facts.pop("investment_results", None)
        for unit in facts["pieces"]:
            unit.pop("portrait", None)
        if self.pieces:
            # 具名角色已经含有位置、星级和装备数。仍保留未能辨认的占用。
            known = {u.slot for u in self.pieces}
            zones = {"front": "F", "back": "R", "bench": "B"}
            facts["occupied"] = [row for row in facts["occupied"] or ()
                                 if zones.get(row[0], "") + str(row[1]) not in known]
        # 零金币、免费报价和已售空的商店都是有效观测。差量由 Session 补齐清除标记。
        return {key: value for key, value in facts.items()
                if key == "allowed" or (value is not None and value is not False and value != ""
                                        and (value != [] or key == "shop"))}

    def facts(self) -> dict:
        """与 SQLite JSON 读回的结构一致，空值也保留以表达字段删除。"""
        fields = asdict(self)
        fields.pop("rail_issue")
        if not self.free_label:
            fields.pop("free_label")
        if not self.uncollected_columns:
            fields.pop("uncollected_columns")
        if not self.investment_results:
            fields.pop("investment_results")
        if not self.enemy_affixes:
            fields.pop("enemy_affixes")
        if not self.bench_marks:
            fields.pop("bench_marks")
        return json.loads(json.dumps(fields, ensure_ascii=False, allow_nan=False))

    @classmethod
    def from_frame(cls, frame: "Frame", *, allow_empty_shop=False) -> "Snapshot":
        from ..currency_wars_ui import Page, INVESTMENT_CHOICES

        if frame.page in (Page.CHOICE, Page.HALO):
            rerolls = ()
            if frame.page == Page.HALO:
                titles = [frame.halo_title(index) for index in range(2)]
                quote = frame.halo_refresh_status()
                if quote and quote[0] == 0 and quote[1]:
                    rerolls = ("left", "right", "all") if quote[1] >= 2 else ("left", "right")
            elif frame.choice in ("投资环境", *INVESTMENT_CHOICES):
                titles = frame.investment_titles()
                if all(titles):
                    names = [title + ("（未解锁图鉴）" if i in frame.uncollected_investment_columns else "")
                             for i, title in enumerate(titles)]
                    titles = [" + ".join(names[i] for i in group) for group in frame.investment_groups]
            else:
                titles = [label.text for label in sorted(frame.item_cards(), key=lambda item: item.point[0])]
            if not titles or not all(titles):
                raise AdvisorError("未确认完整选项，已跳过决策")
            return cls(frame.stage, frame.halo_gold if frame.page == Page.HALO else frame.gold,
                       frame.squad_health, None, None, None, None, None, None,
                       choices=tuple(titles), rerolls=rerolls, page=frame.page.name,
                       allowed=("pick", "reroll") if rerolls else ("pick",))
        if frame.page not in (Page.BOARD, Page.SHOP):
            raise UnstableFrame("请在货币战争备战棋盘或商店界面运行只读分析")
        shop = None
        occupied = None
        if frame.page == Page.SHOP or frame.shop_open:
            if frame.shop_auto_refreshing:
                raise UnstableFrame("商店正在自动刷新，请等待画面稳定")
            shop = tuple(Card(o.column + 1, normalize_name(o.name), o.cost, o.stars)
                         for o in sorted(frame.offers, key=lambda o: o.column))
            if (not shop and not allow_empty_shop) or len({c.column for c in shop}) != len(shop) or any(
                    not 1 <= c.column <= 5 for c in shop):
                raise UnstableFrame("未能确认商店商品列，请等待画面稳定")
        else:
            slots = frame.slots()
            if slots:
                occupied = tuple((s.zone, s.index + 1, frame.card_stars(s), frame.card_equipment(s))
                                 for s in slots if s.occupied and not s.blocked)
        if frame.gold is None:
            raise UnstableFrame("未能确认金币余额，已跳过只读分析")
        marked = getattr(frame, "uncollected_shop_columns", ()) if shop else ()
        hp = None if frame.page == Page.SHOP or frame.shop_open else frame.squad_health
        return cls(frame.stage, frame.gold, hp, frame.level, frame.experience,
                   frame.capacity, occupied, shop, frame.shop_refresh_price if shop is not None else None,
                   uncollected_columns=tuple(c.column for c in shop or () if c.column in marked),
                   enemy_affixes=getattr(frame, "enemy_affixes", ()))

    def same_positions(self, before: "Frame", after: "Frame") -> bool:
        # 商店只比较可见商品和经济数据。棋盘还要排除同星级、同装备数的换位。
        if not self.occupied:
            return True
        return all(after.slot_portrait_matches(s.point, before.slot_mark(s.point))
                   for s in before.slots() if s.occupied and not s.blocked)
