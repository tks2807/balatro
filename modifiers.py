"""Модификаторы боссов. В PvP-раунде один общий модификатор для всех."""
from __future__ import annotations
from dataclasses import dataclass

from cards import Card, Suit


@dataclass(frozen=True)
class Modifier:
    id: str
    name: str
    desc: str
    debuffed_suit: Suit | None = None   # карты этой масти не приносят чипов/эффектов
    hand_size_delta: int = 0            # изменение размера руки (The Manacle: -1)
    max_hands_override: int | None = None  # The Needle: только 1 рука
    min_play_cards: int = 1             # The Psychic: ровно 5 карт
    base_scale: float = 1.0             # The Flint: 0.5 (база чипов и mult пополам)
    discard_random: int = 0             # The Hook: сбросить N случайных после руки

    def is_debuffed(self, card: Card) -> bool:
        return self.debuffed_suit is not None and card.suit == self.debuffed_suit


NONE = Modifier("none", "Без модификатора", "Чистый раунд, без ограничений.")

# Пул для PvP. Все — «constraint»-типа, симметричны для всех игроков.
PVP_MODIFIERS: list[Modifier] = [
    Modifier("club", "🌑 Дубина", "Трефы дебаффнуты — не приносят чипов.",
             debuffed_suit=Suit.CLUBS),
    Modifier("goad", "🗡 Шип", "Пики дебаффнуты — не приносят чипов.",
             debuffed_suit=Suit.SPADES),
    Modifier("window", "🪟 Окно", "Бубны дебаффнуты — не приносят чипов.",
             debuffed_suit=Suit.DIAMONDS),
    Modifier("head", "💀 Голова", "Червы дебаффнуты — не приносят чипов.",
             debuffed_suit=Suit.HEARTS),
    Modifier("manacle", "⛓ Оковы", "Размер руки −1 карта.",
             hand_size_delta=-1),
    Modifier("needle", "🪡 Игла", "Только одна рука на весь раунд.",
             max_hands_override=1),
    Modifier("psychic", "🔮 Псайкер", "Нужно разыгрывать ровно 5 карт.",
             min_play_cards=5),
    Modifier("flint", "🔥 Кремень", "Базовые чипы и mult комбинации вдвое меньше.",
             base_scale=0.5),
    Modifier("hook", "🪝 Крюк", "После каждой руки сбрасываются 2 случайные карты.",
             discard_random=2),
]


def pick_pvp_modifier(ante: int, rng) -> Modifier:
    """Детерминированно-случайный выбор модификатора на раунд."""
    return rng.choice(PVP_MODIFIERS)
