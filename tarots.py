"""Карты Таро — расходники. Применяются СРАЗУ при покупке к случайным
подходящим картам постоянной колоды игрока (улучшение остаётся навсегда),
либо к ресурсам (деньги/уровни/джокеры).

use_tarot(tarot, run, rng, ...) сам подбирает цели и возвращает текст-итог.
"""
from __future__ import annotations
import random
from dataclasses import dataclass
from typing import Callable

from cards import Card, Suit, EDITIONS
from poker import HandType, HAND_NAMES_RU


@dataclass
class Tarot:
    id: str
    name: str
    cost: int
    desc: str
    n_targets: int            # сколько карт колоды затрагивает (0 — ресурсный)
    apply: Callable           # (run, targets:list[Card], rng) -> str
    target_filter: str = "any"  # "any" | "no_enh" | f"not_suit:<suit.key>"


# --- эффекты на карты (мутируют переданные ссылки из колоды) ---
def _enh(key: str):
    def f(run, targets, rng):
        for c in targets:
            c.enhancement = key
        from cards import ENHANCEMENTS
        return f"{ENHANCEMENTS[key][1]} «{ENHANCEMENTS[key][0]}» наложено на {len(targets)} карт: " \
               + ", ".join(str(c) for c in targets)
    return f


def _edition_random(run, targets, rng):
    ed = rng.choice(["foil", "holo", "poly"])
    targets[0].edition = ed
    return f"{targets[0]} получает издание «{EDITIONS[ed][0]}»."


def _suit(suit: Suit, name: str):
    def f(run, targets, rng):
        for c in targets:
            c.suit = suit
        return f"{len(targets)} карт(ы) превращены в {name} {suit.symbol}."
    return f


def _strength(run, targets, rng):
    for c in targets:
        c.rank = 2 if c.rank >= 14 else c.rank + 1
    return f"Ранг {len(targets)} карт(ы) повышен на 1: " + ", ".join(str(c) for c in targets)


def _death(run, targets, rng):
    a, b = targets[0], targets[1]
    a.rank, a.suit, a.enhancement, a.edition = b.rank, b.suit, b.enhancement, b.edition
    return f"Карта превращена в копию {b}."


# --- ресурсные эффекты ---
def _hermit(run, targets, rng):
    gain = min(20, run.money)
    run.money += gain
    return f"Деньги удвоены: +${gain} (всего ${run.money})."


def _emperor(run, targets, rng):
    hts = list(HAND_NAMES_RU.keys())
    picks = rng.sample(hts, k=2)
    for ht in picks:
        run.hand_levels[ht] = run.hand_levels.get(ht, 1) + 1
    return "Повышен уровень: " + ", ".join(HAND_NAMES_RU[h] for h in picks)


def _judgement(run, targets, rng):
    from jokers import ALL_JOKERS
    pool = [j for j in ALL_JOKERS if j.id not in run.owned_joker_ids()]
    if len(run.jokers) >= run.joker_slots() or not pool:
        return "Нет места для нового джокера."
    j = rng.choice(pool)
    run.add_joker(j.id)
    return f"Создан джокер: 🃏 {j.name}!"


def _hanged(run, targets, rng):
    for c in targets:
        if c in run.deck:
            run.deck.remove(c)
    return f"Уничтожено карт из колоды: {len(targets)}. В колоде {len(run.deck)}."


def _wheel(run, targets, rng):
    # издание случайному джокеру (1/4 шанс впустую, как в Balatro ~)
    if not run.jokers:
        return "Нет джокеров для издания."
    if rng.random() < 0.25:
        return "Колесо Фортуны: не выпало издание."
    j = rng.choice(run.jokers)
    ed = rng.choice(["foil", "holo", "poly"])
    j.edition = ed
    return f"🃏 {j.name} получает издание «{EDITIONS[ed][0]}»!"


ALL_TAROTS: list[Tarot] = [
    Tarot("hierophant", "Иерофант", 3, "2 карты → Бонусные (+30 чип).", 2, _enh("bonus"), "no_enh"),
    Tarot("empress", "Императрица", 3, "2 карты → Mult (+4 mult).", 2, _enh("mult"), "no_enh"),
    Tarot("chariot", "Колесница", 3, "1 карта → Стальная (×1.5 в руке).", 1, _enh("steel"), "no_enh"),
    Tarot("devil", "Дьявол", 3, "1 карта → Золотая (+$3 в руке).", 1, _enh("gold"), "no_enh"),
    Tarot("lovers", "Влюблённые", 3, "1 карта → Дикая (любая масть).", 1, _enh("wild"), "no_enh"),
    Tarot("tower", "Башня", 3, "1 карта → Стеклянная (×2 mult).", 1, _enh("glass"), "no_enh"),
    Tarot("aura", "Аура", 4, "1 карта → случайное издание.", 1, _edition_random, "any"),
    Tarot("strength", "Сила", 3, "2 карты: ранг +1.", 2, _strength, "any"),
    Tarot("sun", "Солнце", 3, "3 карты → червы ♥.", 3, _suit(Suit.HEARTS, "червы"), "not_suit:hearts"),
    Tarot("moon", "Луна", 3, "3 карты → трефы ♣.", 3, _suit(Suit.CLUBS, "трефы"), "not_suit:clubs"),
    Tarot("star", "Звезда", 3, "3 карты → бубны ♦.", 3, _suit(Suit.DIAMONDS, "бубны"), "not_suit:diamonds"),
    Tarot("world", "Мир", 3, "3 карты → пики ♠.", 3, _suit(Suit.SPADES, "пики"), "not_suit:spades"),
    Tarot("death", "Смерть", 3, "Одна карта становится копией другой.", 2, _death, "any"),
    Tarot("hanged", "Повешенный", 3, "Уничтожить 2 карты из колоды.", 2, _hanged, "any"),
    Tarot("hermit", "Отшельник", 4, "Удвоить деньги (макс +$20).", 0, _hermit),
    Tarot("emperor", "Император", 3, "+1 уровень 2 случайным комбинациям.", 0, _emperor),
    Tarot("judgement", "Суд", 5, "Создать случайного джокера.", 0, _judgement),
    Tarot("wheel", "Колесо Фортуны", 4, "Издание случайному джокеру (¾ шанс).", 0, _wheel),
]

TAROTS_BY_ID = {t.id: t for t in ALL_TAROTS}


def _eligible(deck: list[Card], filt: str) -> list[Card]:
    if filt == "no_enh":
        elig = [c for c in deck if not c.enhancement]
    elif filt.startswith("not_suit:"):
        key = filt.split(":", 1)[1]
        elig = [c for c in deck if c.suit.key != key]
    else:
        elig = list(deck)
    return elig or list(deck)   # если фильтр пуст — берём любые


def use_tarot(tarot: Tarot, run, rng) -> str:
    """Подбирает случайные цели в колоде игрока и применяет таро."""
    run.tarots_used += 1
    targets = []
    if tarot.n_targets > 0:
        pool = _eligible(run.deck, tarot.target_filter)
        k = min(tarot.n_targets, len(pool))
        targets = rng.sample(pool, k) if k > 0 else []
        if len(targets) < tarot.n_targets and tarot.id == "death":
            return "Недостаточно карт для Смерти."
    return tarot.apply(run, targets, rng)