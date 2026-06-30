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
    HandType.FIVE_KIND: (120, 12),
    HandType.FLUSH_HOUSE: (140, 14),
    HandType.FLUSH_FIVE: (160, 16),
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
    HandType.FIVE_KIND: (35, 3),
    HandType.FLUSH_HOUSE: (40, 4),
    HandType.FLUSH_FIVE: (50, 3),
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
    "planetx": ("Планета X", HandType.FIVE_KIND),
    "ceres": ("Церера", HandType.FLUSH_HOUSE),
    "eris": ("Эрида", HandType.FLUSH_FIVE),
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


def build_rules(run):
    from poker import Rules
    ids = {j.id for j in run.jokers}
    return Rules(
        four_fingers="four_fingers" in ids,
        shortcut="shortcut" in ids,
        smeared="smeared" in ids,
        pareidolia="pareidolia" in ids,
        splash="splash" in ids,
    )


def _retrigger_count(card, run, rules, is_final) -> int:
    from poker import is_face
    n = 1 if card.seal == "red" else 0
    for j in run.jokers:
        if j.id == "hack" and not card.is_stone and card.rank in (2, 3, 4, 5):
            n += 1
        elif j.id == "sock_buskin" and is_face(card, rules):
            n += 1
        elif j.id == "seltzer":
            n += 1
        elif j.id == "dusk" and is_final:
            n += 1
    return n


def score_hand(played: list[Card], run, modifier: Modifier = NONE,
               discards_left: int = 0, held: list[Card] | None = None,
               rng=None, is_final: bool = False, round_hand_types=None) -> ScoreResult:
    import random as _r
    from poker import is_face as _is_face
    rng = rng or _r.Random()
    rules = build_rules(run)
    if any(j.id == "chicot" for j in run.jokers):
        modifier = NONE
    prob_mult = 2 if any(j.id == "oops" for j in run.jokers) else 1
    hand_type, scoring = evaluate(played, rules)

    # Splash: скорятся все сыгранные карты
    if rules.splash:
        scoring = list(played)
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

    ctx = ScoreContext(
        hand_type=hand_type, scoring_cards=active, played_cards=played,
        chips=chips, mult=mult, run=run, discards_left=discards_left, rng=rng,
        held=held or [],
    )
    ctx.rules = rules
    ctx.prob_mult = prob_mult
    ctx.is_final = is_final
    ctx.round_hand_types = round_hand_types or set()
    shattered = []
    has_mime = any(j.id == "mime" for j in run.jokers)

    # --- скоринг карт с учётом ретриггеров ---
    for c in active:
        times = 1 + _retrigger_count(c, run, rules, is_final)
        tag = f" (×{times})" if times > 1 else ""
        for t in range(times):
            if c.is_stone:
                ctx.chips += 50
                if t == 0: breakdown.append(f"  🪨 {c}: +50 чип{tag}")
            else:
                ctx.chips += c.chips
            if c.enhancement == "bonus":
                ctx.chips += 30
                if t == 0: breakdown.append(f"  🔵 {c}: +30 чип{tag}")
            elif c.enhancement == "mult":
                ctx.mult += 4
                if t == 0: breakdown.append(f"  🔴 {c}: +4 mult{tag}")
            elif c.enhancement == "glass":
                ctx.mult *= 2
                if t == 0: breakdown.append(f"  🔷 {c}: ×2 mult{tag}")
                if rng.random() < 0.25 * prob_mult and c not in shattered:
                    shattered.append(c)
            elif c.enhancement == "lucky":
                if rng.random() < 0.2 * prob_mult:
                    ctx.mult += 20; breakdown.append(f"  🍀 {c}: +20 mult!")
                if rng.random() < prob_mult/15:
                    ctx.money_earned += 20; breakdown.append(f"  🍀 {c}: +$20!")
            if c.edition == "foil":
                ctx.chips += 50
            elif c.edition == "holo":
                ctx.mult += 10
            elif c.edition == "poly":
                ctx.mult *= 1.5
            if c.seal == "gold":
                ctx.money_earned += 3
                if t == 0: breakdown.append(f"  🟨 {c}: +$3{tag}")

    # --- карты, оставшиеся в руке: сталь ×1.5 (ретриггер Mime/красной печатью) ---
    for c in (held or []):
        if c.enhancement == "steel" and not modifier.is_debuffed(c):
            reps = 1 + (1 if has_mime else 0) + (1 if c.seal == "red" else 0)
            for _ in range(reps):
                ctx.mult *= 1.5
            breakdown.append(f"  🔩 {c} в руке: ×1.5 mult" +
                             (f" (×{reps})" if reps > 1 else ""))

    card_gain = int(ctx.chips - base_chips)
    if card_gain:
        breakdown.insert(1, f"Карты: +{card_gain} чип")

    # джокеры применяются СЛЕВА НАПРАВО, в порядке списка (как в Balatro)
    for idx, joker in enumerate(run.jokers):
        bc, bm = ctx.chips, ctx.mult
        # копирующие джокеры: применяют способность соседа
        eff_joker = joker
        if joker.id == "blueprint" and idx + 1 < len(run.jokers):
            eff_joker = run.jokers[idx + 1]
        elif joker.id == "brainstorm" and run.jokers:
            eff_joker = run.jokers[0]
        ctx.current_joker = eff_joker
        eff_joker.apply(ctx)
        # издание самого джокера (копия использует своё издание-носитель)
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
            if (eff_joker.order >= 10 or joker.edition == "poly") and bm:
                parts.append(f"×{ctx.mult / bm:g} mult")
            else:
                parts.append(f"+{ctx.mult - bm:g} mult")
        if parts:
            tag = f" {EDITIONS[joker.edition][1]}" if joker.edition else ""
            label = joker.name + (f" (копия: {eff_joker.name})" if eff_joker is not joker else "")
            breakdown.append(f"🃏 {label}{tag}: " + ", ".join(parts))

    total = math.floor(ctx.chips * ctx.mult)
    res = ScoreResult(total, hand_type, ctx.chips, ctx.mult, active, breakdown)
    res.money_earned = ctx.money_earned
    res.shattered = shattered
    return res
