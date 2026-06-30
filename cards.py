"""Базовые сущности: масть, ранг, карта (с улучшениями/эдишенами), колода."""
from __future__ import annotations
import random
from dataclasses import dataclass, replace
from enum import Enum


class Suit(Enum):
    HEARTS = ("hearts", "♥", "Ч")
    DIAMONDS = ("diamonds", "♦", "Б")
    CLUBS = ("clubs", "♣", "Тр")
    SPADES = ("spades", "♠", "П")

    def __init__(self, key: str, symbol: str, ru: str):
        self.key = key
        self.symbol = symbol
        self.ru = ru


RANKS = {
    2: ("2", 2, 2), 3: ("3", 3, 3), 4: ("4", 4, 4), 5: ("5", 5, 5),
    6: ("6", 6, 6), 7: ("7", 7, 7), 8: ("8", 8, 8), 9: ("9", 9, 9),
    10: ("10", 10, 10), 11: ("J", 11, 10), 12: ("Q", 12, 10),
    13: ("K", 13, 10), 14: ("A", 14, 11),
}

FACE_RANKS = {11, 12, 13}
EVEN_RANKS = {2, 4, 6, 8, 10}
ODD_RANKS = {14, 3, 5, 7, 9}

# улучшения карт (одно на карту)
ENHANCEMENTS = {
    "bonus": ("Бонус", "🔵", "+30 чипов при розыгрыше"),
    "mult":  ("Мульт", "🔴", "+4 mult при розыгрыше"),
    "steel": ("Сталь", "🔩", "x1.5 mult, пока карта в руке"),
    "glass": ("Стекло", "🔷", "x2 mult, но 1/4 шанс разбиться"),
    "gold":  ("Золото", "🟡", "+$3, если в руке в конце раунда"),
    "wild":  ("Дикая", "🌈", "считается любой мастью"),
    "stone": ("Камень", "🪨", "+50 чипов, без ранга и масти, всегда считается"),
    "lucky": ("Удача", "🍀", "1/5: +20 mult; 1/15: +$20"),
}

# эдишены (на картах и джокерах)
EDITIONS = {
    "foil":  ("Фольга", "✦", "+50 чипов"),
    "holo":  ("Голограмма", "✧", "+10 mult"),
    "poly":  ("Полихром", "🌀", "x1.5 mult"),
    "negative": ("Негатив", "🟪", "+1 слот джокера (только для джокеров)"),
}

# печати на картах
SEALS = {
    "red":    ("Красная печать", "🟥", "ретриггер этой карты"),
    "gold":   ("Золотая печать", "🟨", "+$3 при розыгрыше"),
    "blue":   ("Синяя печать", "🟦", "планета, если карта в руке в конце раунда"),
    "purple": ("Фиолетовая печать", "🟪", "таро при сбросе этой карты"),
}


@dataclass(eq=False)
class Card:
    rank: int
    suit: Suit
    enhancement: str = ""
    edition: str = ""
    seal: str = ""

    @property
    def name(self) -> str:
        return RANKS[self.rank][0]

    @property
    def chips(self) -> int:
        return RANKS[self.rank][2]

    @property
    def is_face(self) -> bool:
        return self.rank in FACE_RANKS

    @property
    def is_wild(self) -> bool:
        return self.enhancement == "wild"

    @property
    def is_stone(self) -> bool:
        return self.enhancement == "stone"

    def mark(self) -> str:
        m = ""
        if self.enhancement:
            m += ENHANCEMENTS[self.enhancement][1]
        if self.edition:
            m += EDITIONS[self.edition][1]
        if self.seal:
            m += SEALS[self.seal][1]
        return m

    def __str__(self) -> str:
        return f"{self.name}{self.suit.symbol}{self.mark()}"


def standard_deck() -> list[Card]:
    return [Card(r, s) for s in Suit for r in RANKS]


class Deck:
    """Колода. Можно передать конкретные карты (постоянная колода игрока)."""

    def __init__(self, cards=None, seed=None):
        self.rng = random.Random(seed)
        self.draw_pile = list(cards) if cards is not None else standard_deck()
        self.rng.shuffle(self.draw_pile)

    def draw(self, n: int):
        out = self.draw_pile[:n]
        self.draw_pile = self.draw_pile[n:]
        return out

    def remaining(self) -> int:
        return len(self.draw_pile)


def fresh_deck() -> list:
    return standard_deck()
