"""Оценка покерной комбинации из 1..5 разыгранных карт (как в Balatro),
с поддержкой правил-джокеров (Four Fingers / Shortcut / Smeared / Pareidolia),
секретных рук и каменных карт."""
from __future__ import annotations
from collections import Counter
from dataclasses import dataclass
from enum import IntEnum

from cards import Card, Suit, FACE_RANKS


class HandType(IntEnum):
    HIGH_CARD = 1
    PAIR = 2
    TWO_PAIR = 3
    THREE_KIND = 4
    STRAIGHT = 5
    FLUSH = 6
    FULL_HOUSE = 7
    FOUR_KIND = 8
    STRAIGHT_FLUSH = 9
    FIVE_KIND = 10
    FLUSH_HOUSE = 11
    FLUSH_FIVE = 12


HAND_NAMES_RU = {
    HandType.HIGH_CARD: "Старшая карта",
    HandType.PAIR: "Пара",
    HandType.TWO_PAIR: "Две пары",
    HandType.THREE_KIND: "Тройка",
    HandType.STRAIGHT: "Стрит",
    HandType.FLUSH: "Флеш",
    HandType.FULL_HOUSE: "Фулл-хаус",
    HandType.FOUR_KIND: "Каре",
    HandType.STRAIGHT_FLUSH: "Стрит-флеш",
    HandType.FIVE_KIND: "Пять одного",
    HandType.FLUSH_HOUSE: "Флеш-хаус",
    HandType.FLUSH_FIVE: "Флеш-пятёрка",
}


@dataclass
class Rules:
    """Правила оценки, выставляемые джокерами."""
    four_fingers: bool = False   # флеш/стрит из 4 карт
    shortcut: bool = False       # стрит с разрывами в 1 ранг
    smeared: bool = False        # червы=бубны, пики=трефы для флеша
    pareidolia: bool = False     # все карты считаются фигурными
    splash: bool = False         # все сыгранные карты скорятся


DEFAULT_RULES = Rules()


def is_face(card: Card, rules: Rules = DEFAULT_RULES) -> bool:
    if rules.pareidolia and not card.is_stone:
        return True
    return card.rank in FACE_RANKS and not card.is_stone


def _suit_group(c: Card, rules: Rules):
    if rules.smeared:
        return "r" if c.suit in (Suit.HEARTS, Suit.DIAMONDS) else "b"
    return c.suit


def _is_flush(core: list[Card], rules: Rules) -> bool:
    need = 4 if rules.four_fingers else 5
    if len(core) < need:
        return False
    wild = sum(1 for c in core if c.is_wild)
    groups = Counter(_suit_group(c, rules) for c in core if not c.is_wild)
    best = max(groups.values()) if groups else 0
    return best + wild >= need


def _is_straight(ranks: list[int], rules: Rules) -> bool:
    need = 4 if rules.four_fingers else 5
    if len(ranks) not in ((4, 5) if rules.four_fingers else (5,)):
        return False
    uniq = sorted(set(ranks))
    if len(uniq) != len(ranks):
        return False
    maxgap = 2 if rules.shortcut else 1

    def consecutive(seq):
        return all(1 <= seq[i + 1] - seq[i] <= maxgap for i in range(len(seq) - 1))

    if len(uniq) >= need and consecutive(uniq):
        return True
    if 14 in uniq:  # туз снизу (A-2-3-4-5)
        low = sorted(1 if r == 14 else r for r in uniq)
        if consecutive(low):
            return True
    return False


def evaluate(played: list[Card], rules: Rules = DEFAULT_RULES) -> tuple[HandType, list[Card]]:
    """(тип комбинации, карты, которые скорятся). Камни скорятся всегда."""
    if not played:
        return HandType.HIGH_CARD, []

    stones = [c for c in played if c.is_stone]
    core = [c for c in played if not c.is_stone]

    if not core:  # сыграны только камни
        return HandType.HIGH_CARD, list(stones)

    ranks = [c.rank for c in core]
    counts = Counter(ranks)
    flush = _is_flush(core, rules)
    straight = _is_straight(ranks, rules)

    by_count: dict[int, list[int]] = {}
    for r, c in counts.items():
        by_count.setdefault(c, []).append(r)
    for lst in by_count.values():
        lst.sort(reverse=True)

    def of(target: set[int]) -> list[Card]:
        return [c for c in core if c.rank in target] + stones

    all_cards = list(core) + stones

    # секретные руки (выше обычных)
    if 5 in by_count and flush:
        return HandType.FLUSH_FIVE, all_cards
    if 3 in by_count and 2 in by_count and flush:
        return HandType.FLUSH_HOUSE, all_cards
    if 5 in by_count:
        return HandType.FIVE_KIND, all_cards
    if straight and flush:
        return HandType.STRAIGHT_FLUSH, all_cards
    if 4 in by_count:
        return HandType.FOUR_KIND, of({by_count[4][0]})
    if 3 in by_count and 2 in by_count:
        return HandType.FULL_HOUSE, all_cards
    if flush:
        return HandType.FLUSH, all_cards
    if straight:
        return HandType.STRAIGHT, all_cards
    if 3 in by_count:
        return HandType.THREE_KIND, of({by_count[3][0]})
    if 2 in by_count and len(by_count[2]) >= 2:
        return HandType.TWO_PAIR, of(set(by_count[2][:2]))
    if 2 in by_count:
        return HandType.PAIR, of({by_count[2][0]})

    high = max(core, key=lambda c: c.rank)
    return HandType.HIGH_CARD, [high] + stones


def hand_contains(hand_type: HandType, target: HandType) -> bool:
    table = {
        HandType.PAIR: {HandType.PAIR, HandType.TWO_PAIR, HandType.THREE_KIND,
                        HandType.FULL_HOUSE, HandType.FOUR_KIND, HandType.FIVE_KIND,
                        HandType.FLUSH_HOUSE, HandType.FLUSH_FIVE},
        HandType.TWO_PAIR: {HandType.TWO_PAIR, HandType.FULL_HOUSE,
                            HandType.FLUSH_HOUSE},
        HandType.THREE_KIND: {HandType.THREE_KIND, HandType.FULL_HOUSE,
                              HandType.FOUR_KIND, HandType.FIVE_KIND,
                              HandType.FLUSH_HOUSE, HandType.FLUSH_FIVE},
        HandType.STRAIGHT: {HandType.STRAIGHT, HandType.STRAIGHT_FLUSH},
        HandType.FLUSH: {HandType.FLUSH, HandType.STRAIGHT_FLUSH,
                         HandType.FLUSH_HOUSE, HandType.FLUSH_FIVE},
    }
    return hand_type in table.get(target, {target})
