"""Оценка покерной комбинации из 1..5 разыгранных карт (как в Balatro)."""
from __future__ import annotations
from collections import Counter
from enum import IntEnum

from cards import Card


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
}


def _is_straight(ranks: list[int]) -> bool:
    """5 уникальных подряд идущих рангов, с учётом колеса A-2-3-4-5."""
    if len(ranks) != 5:
        return False
    uniq = sorted(set(ranks))
    if len(uniq) != 5:
        return False
    if uniq[-1] - uniq[0] == 4:
        return True
    # колесо: A(14),2,3,4,5
    return uniq == [2, 3, 4, 5, 14]


def evaluate(played: list[Card]) -> tuple[HandType, list[Card]]:
    """Возвращает (тип комбинации, список карт, которые «скорятся»).

    Скорятся только карты, формирующие комбинацию — как в Balatro:
    пара -> 2 карты, каре -> 4 карты, стрит/флеш/фулл -> все 5.
    """
    if not played:
        return HandType.HIGH_CARD, []

    ranks = [c.rank for c in played]
    counts = Counter(ranks)
    non_wild_suits = {c.suit for c in played if c.enhancement != "wild"}
    # флеш: 5 карт, и все нативные масти совпадают (дикие подходят под любую)
    flush = len(played) == 5 and len(non_wild_suits) <= 1
    straight = _is_straight(ranks)

    # сгруппировать ранги по частоте (по убыванию частоты, затем ранга)
    by_count: dict[int, list[int]] = {}
    for r, c in counts.items():
        by_count.setdefault(c, []).append(r)
    for lst in by_count.values():
        lst.sort(reverse=True)

    def cards_of_ranks(target: set[int]) -> list[Card]:
        return [c for c in played if c.rank in target]

    if straight and flush:
        return HandType.STRAIGHT_FLUSH, list(played)
    if 4 in by_count:
        return HandType.FOUR_KIND, cards_of_ranks({by_count[4][0]})
    if 3 in by_count and 2 in by_count:
        return HandType.FULL_HOUSE, list(played)
    if flush:
        return HandType.FLUSH, list(played)
    if straight:
        return HandType.STRAIGHT, list(played)
    if 3 in by_count:
        return HandType.THREE_KIND, cards_of_ranks({by_count[3][0]})
    if 2 in by_count and len(by_count[2]) >= 2:
        pair_ranks = set(by_count[2][:2])
        return HandType.TWO_PAIR, cards_of_ranks(pair_ranks)
    if 2 in by_count:
        return HandType.PAIR, cards_of_ranks({by_count[2][0]})

    high = max(played, key=lambda c: c.rank)
    return HandType.HIGH_CARD, [high]


def hand_contains(hand_type: HandType, target: HandType) -> bool:
    """Содержит ли сыгранная комбинация подкомбинацию (для Jolly/Sly и т.п.).

    Напр. фулл-хаус содержит и пару, и тройку.
    """
    table = {
        HandType.PAIR: {HandType.PAIR, HandType.TWO_PAIR, HandType.THREE_KIND,
                        HandType.FULL_HOUSE, HandType.FOUR_KIND},
        HandType.TWO_PAIR: {HandType.TWO_PAIR, HandType.FULL_HOUSE},
        HandType.THREE_KIND: {HandType.THREE_KIND, HandType.FULL_HOUSE,
                              HandType.FOUR_KIND},
        HandType.STRAIGHT: {HandType.STRAIGHT, HandType.STRAIGHT_FLUSH},
        HandType.FLUSH: {HandType.FLUSH, HandType.STRAIGHT_FLUSH},
    }
    return hand_type in table.get(target, {target})