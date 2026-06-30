"""Спектральные карты — мощные расходники с побочками. Как и таро,
применяются сразу к случайным картам/джокерам колоды игрока.
Появляются из Спектрального пака."""
from __future__ import annotations
import random
from dataclasses import dataclass
from typing import Callable

from cards import Card, Suit, RANKS, EDITIONS


@dataclass
class Spectral:
    id: str
    name: str
    cost: int
    desc: str
    apply: Callable   # (run, rng) -> str


def _rand_card(rng, ranks=None, enhanced=True) -> Card:
    rank = rng.choice(ranks or list(RANKS.keys()))
    suit = rng.choice(list(Suit))
    enh = rng.choice(["bonus", "mult", "steel", "glass", "gold", "wild"]) if enhanced else ""
    return Card(rank, suit, enh)


def _destroy_random(run, rng, n):
    for _ in range(min(n, len(run.deck))):
        run.deck.pop(rng.randrange(len(run.deck)))


def _seal_random(seal):
    def f(run, rng):
        from cards import SEALS
        pool = [c for c in run.deck if not c.seal] or run.deck
        c = rng.choice(pool); c.seal = seal
        return f"{SEALS[seal][1]} {SEALS[seal][0]} наложена на {c}."
    return f


def _familiar(run, rng):
    _destroy_random(run, rng, 1)
    faces = [11, 12, 13]
    for _ in range(3):
        run.deck.append(_rand_card(rng, ranks=faces))
    return "Уничтожена 1 карта, добавлено 3 фигурные с улучшениями."

def _grim(run, rng):
    _destroy_random(run, rng, 1)
    for _ in range(2):
        run.deck.append(_rand_card(rng, ranks=[14]))
    return "Уничтожена 1 карта, добавлено 2 туза с улучшениями."

def _incantation(run, rng):
    _destroy_random(run, rng, 1)
    for _ in range(4):
        run.deck.append(_rand_card(rng, ranks=[2,3,4,5,6,7,8,9,10]))
    return "Уничтожена 1 карта, добавлено 4 числовые с улучшениями."

def _sigil(run, rng):
    suit = rng.choice(list(Suit))
    for c in run.deck:
        c.suit = suit
    return f"Вся колода → масть {suit.symbol}."

def _ouija(run, rng):
    rank = rng.choice(list(RANKS.keys()))
    for c in run.deck:
        c.rank = rank
    run.hand_size_delta -= 1
    return f"Вся колода → ранг {RANKS[rank][0]}. Размер руки −1."

def _immolate(run, rng):
    _destroy_random(run, rng, 5)
    run.money += 20
    return "Уничтожено 5 карт, +$20."

def _cryptid(run, rng):
    import dataclasses
    if not run.deck:
        return "Колода пуста."
    c = rng.choice(run.deck)
    for _ in range(2):
        run.deck.append(dataclasses.replace(c))
    return f"Создано 2 копии {c}."

def _wraith(run, rng):
    from jokers import ALL_JOKERS
    pool = [j for j in ALL_JOKERS if j.rarity == "rare" and j.id not in run.owned_joker_ids()]
    run.money = 0
    if pool and len(run.jokers) < run.joker_slots():
        j = rng.choice(pool); run.add_joker(j.id)
        return f"Создан редкий джокер 🃏 {j.name}. Деньги → $0."
    return "Деньги → $0 (нет места/пула для джокера)."

def _the_soul(run, rng):
    from jokers import ALL_JOKERS
    leg = [j for j in ALL_JOKERS if j.rarity == "legendary" and j.id not in run.owned_joker_ids()]
    pool = leg or [j for j in ALL_JOKERS if j.rarity == "rare" and j.id not in run.owned_joker_ids()]
    if pool and len(run.jokers) < run.joker_slots():
        j = rng.choice(pool); run.add_joker(j.id)
        return f"☄️ Душа создала легендарного джокера 🃏 {j.name}!"
    return "Нет места/пула для джокера."

def _ectoplasm(run, rng):
    if not run.jokers:
        return "Нет джокеров."
    j = rng.choice(run.jokers); j.edition = "negative"
    run.hand_size_delta -= 1
    return f"🟪 Негатив наложен на 🃏 {j.name}. Размер руки −1."

def _ankh(run, rng):
    import dataclasses
    if not run.jokers:
        return "Нет джокеров."
    j = rng.choice(run.jokers)
    copy = dataclasses.replace(j); copy.state = {}
    run.jokers[:] = [j, copy]
    return f"☥ Копия 🃏 {j.name} создана, остальные джокеры уничтожены."

def _hex(run, rng):
    if not run.jokers:
        return "Нет джокеров."
    j = rng.choice(run.jokers); j.edition = "poly"
    run.jokers[:] = [j]
    return f"🌀 Полихром на 🃏 {j.name}, остальные джокеры уничтожены."

def _black_hole(run, rng):
    from poker import HandType
    for ht in HandType:
        run.hand_levels[ht] = run.hand_levels.get(ht, 1) + 1
    return "🕳 Все комбинации повышены на 1 уровень!"


ALL_SPECTRALS: list[Spectral] = [
    Spectral("familiar", "Дух", 4, "Уничтожить 1 карту, добавить 3 фигурные с улучшениями.", _familiar),
    Spectral("grim", "Грим", 4, "Уничтожить 1 карту, добавить 2 туза с улучшениями.", _grim),
    Spectral("incantation", "Заклинание", 4, "Уничтожить 1 карту, добавить 4 числовые с улучшениями.", _incantation),
    Spectral("talisman", "Талисман", 4, "Золотая печать на случайную карту.", _seal_random("gold")),
    Spectral("deja_vu", "Дежавю", 4, "Красная печать на случайную карту.", _seal_random("red")),
    Spectral("trance", "Транс", 4, "Синяя печать на случайную карту.", _seal_random("blue")),
    Spectral("medium", "Медиум", 4, "Фиолетовая печать на случайную карту.", _seal_random("purple")),
    Spectral("sigil", "Печать (Sigil)", 5, "Вся колода → одна случайная масть.", _sigil),
    Spectral("ouija", "Уиджа", 5, "Вся колода → один ранг, размер руки −1.", _ouija),
    Spectral("immolate", "Жертвоприношение", 5, "Уничтожить 5 карт, +$20.", _immolate),
    Spectral("cryptid", "Криптид", 5, "Создать 2 копии случайной карты.", _cryptid),
    Spectral("wraith", "Призрак", 5, "Создать редкого джокера, деньги → $0.", _wraith),
    Spectral("ectoplasm", "Эктоплазма", 5, "Негатив случайному джокеру, размер руки −1.", _ectoplasm),
    Spectral("ankh", "Анкх", 6, "Копия случайного джокера, остальные уничтожены.", _ankh),
    Spectral("hex", "Гекс", 6, "Полихром случайному джокеру, остальные уничтожены.", _hex),
    Spectral("the_soul", "Душа", 7, "Создать редкого джокера.", _the_soul),
    Spectral("black_hole", "Чёрная дыра", 6, "+1 уровень ВСЕМ комбинациям.", _black_hole),
]

SPECTRALS_BY_ID = {s.id: s for s in ALL_SPECTRALS}


def use_spectral(spec: Spectral, run, rng) -> str:
    return spec.apply(run, rng)
