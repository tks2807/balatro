"""Конвейер скоринга: база комбинации (с учётом уровня) -> чипы/mult карт ->
   джокеры -> модификатор. Финал = floor(chips * mult)."""
from __future__ import annotations
import math
from dataclasses import dataclass

from cards import Card, EDITIONS
from poker import HandType, evaluate, HAND_NAMES_RU
from jokers import ScoreContext
from modifiers import Modifier, NONE

# база уровня 1: (chips, mult)
HAND_BASE: dict[HandType, tuple[int, int]] = {
    HandType.HIGH_CARD: (5, 1),
    HandType.PAIR: (10, 2),
    HandType.TWO_PAIR: (20, 2),
    HandType.THREE_KIND: (30, 3),
    HandType.STRAIGHT: (30, 4),
    HandType.FLUSH: (35, 4),
    HandType.FULL_HOUSE: (40, 4),
    HandType.FOUR_KIND: (60, 7),
    HandType.STRAIGHT_FLUSH: (100, 8),
}

# прибавка за каждый уровень выше 1-го (планеты качают уровень)
HAND_LEVEL_INC: dict[HandType, tuple[int, int]] = {
    HandType.HIGH_CARD: (10, 1),
    HandType.PAIR: (15, 1),
    HandType.TWO_PAIR: (20, 1),
    HandType.THREE_KIND: (20, 2),
    HandType.STRAIGHT: (30, 3),
    HandType.FLUSH: (15, 2),
    HandType.FULL_HOUSE: (25, 2),
    HandType.FOUR_KIND: (30, 3),
    HandType.STRAIGHT_FLUSH: (40, 4),
}

# планеты: id -> (имя, какую комбинацию качает)
PLANETS = {
    "pluto": ("Плутон", HandType.HIGH_CARD),
    "mercury": ("Меркурий", HandType.PAIR),
    "uranus": ("Уран", HandType.TWO_PAIR),
    "venus": ("Венера", HandType.THREE_KIND),
    "saturn": ("Сатурн", HandType.STRAIGHT),
    "jupiter": ("Юпитер", HandType.FLUSH),
    "earth": ("Земля", HandType.FULL_HOUSE),
    "mars": ("Марс", HandType.FOUR_KIND),
    "neptune": ("Нептун", HandType.STRAIGHT_FLUSH),
}


def hand_value(hand_type: HandType, level: int) -> tuple[int, int]:
    base_c, base_m = HAND_BASE[hand_type]
    inc_c, inc_m = HAND_LEVEL_INC[hand_type]
    return base_c + inc_c * (level - 1), base_m + inc_m * (level - 1)


@dataclass
class ScoreResult:
    total: int
    hand_type: HandType
    chips: float
    mult: float
    scoring_cards: list
    breakdown: list = None
    money_earned: int = 0
    shattered: list = None

    @property
    def hand_name(self) -> str:
        return HAND_NAMES_RU[self.hand_type]


def score_hand(played: list[Card], run, modifier: Modifier = NONE,
               discards_left: int = 0, held: list[Card] | None = None,
               rng=None) -> ScoreResult:
    import random as _r
    rng = rng or _r.Random()
    hand_type, scoring = evaluate(played)

    # дебаффнутые карты всё ещё формируют комбинацию, но не дают чипов/эффектов
    active = [c for c in scoring if not modifier.is_debuffed(c)]

    level = run.hand_levels.get(hand_type, 1)
    base_chips, base_mult = hand_value(hand_type, level)
    if modifier.base_scale != 1.0:
        base_chips = math.floor(base_chips * modifier.base_scale)
        base_mult = max(1, math.floor(base_mult * modifier.base_scale))

    chips = float(base_chips)
    mult = float(base_mult)
    breakdown = [f"База ({HAND_NAMES_RU[hand_type]}, ур.{level}): "
                 f"{base_chips} чип × {base_mult} mult"]

    # --- скоринг карт: чипы карты + улучшение + издание ---
    base_card_chips = sum(c.chips for c in active)
    chips += base_card_chips
    if base_card_chips:
        breakdown.append(f"Карты: +{base_card_chips} чип")
    shattered = []
    for c in active:
        if c.enhancement == "bonus":
            chips += 30; breakdown.append(f"  🔵 {c}: +30 чип")
        elif c.enhancement == "mult":
            mult += 4; breakdown.append(f"  🔴 {c}: +4 mult")
        elif c.enhancement == "glass":
            mult *= 2; breakdown.append(f"  🔷 {c}: ×2 mult")
            if rng.random() < 0.25:
                shattered.append(c)
        if c.edition == "foil":
            chips += 50; breakdown.append(f"  ✦ {c}: +50 чип")
        elif c.edition == "holo":
            mult += 10; breakdown.append(f"  ✧ {c}: +10 mult")
        elif c.edition == "poly":
            mult *= 1.5; breakdown.append(f"  🌀 {c}: ×1.5 mult")

    # --- стальные карты, оставшиеся в руке (не сыграны): ×1.5 mult каждая ---
    for c in (held or []):
        if c.enhancement == "steel" and not modifier.is_debuffed(c):
            mult *= 1.5; breakdown.append(f"  🔩 {c} в руке: ×1.5 mult")

    ctx = ScoreContext(
        hand_type=hand_type, scoring_cards=active, played_cards=played,
        chips=chips, mult=mult, run=run, discards_left=discards_left, rng=rng,
        held=held or [],
    )

    # джокеры применяются СЛЕВА НАПРАВО, в порядке списка (как в Balatro)
    for joker in run.jokers:
        bc, bm = ctx.chips, ctx.mult
        joker.apply(ctx)
        # издание самого джокера
        if joker.edition == "foil":
            ctx.chips += 50
        elif joker.edition == "holo":
            ctx.mult += 10
        elif joker.edition == "poly":
            ctx.mult *= 1.5
        parts = []
        if ctx.chips != bc:
            parts.append(f"+{int(ctx.chips - bc)} чип")
        if ctx.mult != bm:
            if (joker.order >= 10 or joker.edition == "poly") and bm:
                parts.append(f"×{ctx.mult / bm:g} mult")
            else:
                parts.append(f"+{ctx.mult - bm:g} mult")
        if parts:
            tag = f" {EDITIONS[joker.edition][1]}" if joker.edition else ""
            breakdown.append(f"🃏 {joker.name}{tag}: " + ", ".join(parts))
        if ctx.money_earned:
            pass  # деньги собираются в ctx, применяются ботом

    total = math.floor(ctx.chips * ctx.mult)
    res = ScoreResult(total, hand_type, ctx.chips, ctx.mult, active, breakdown)
    res.money_earned = ctx.money_earned
    res.shattered = shattered
    return res