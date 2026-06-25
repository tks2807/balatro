"""Магазин: 3 слота под джокеры/планеты/таро, реролл, цены, эдишены."""
from __future__ import annotations
from dataclasses import dataclass, field

from jokers import ALL_JOKERS, Joker
from scoring import PLANETS
from tarots import ALL_TAROTS, Tarot
from cards import EDITIONS

REROLL_BASE = 3
EDITION_CHANCE = 0.18   # шанс, что джокер в магазине будет с эдишеном


@dataclass
class ShopItem:
    kind: str          # "joker" | "planet" | "tarot"
    ref: str           # id
    name: str
    cost: int
    desc: str
    edition: str = ""  # для джокеров: foil/holo/poly


@dataclass
class Shop:
    items: list[ShopItem]
    reroll_cost: int = REROLL_BASE
    rerolls_done: int = 0


def _joker_item(j: Joker, rng) -> ShopItem:
    edition = ""
    cost = j.cost
    if rng.random() < EDITION_CHANCE:
        edition = rng.choice(["foil", "holo", "poly"])
        cost += {"foil": 2, "holo": 3, "poly": 4}[edition]
    name = j.name + (f" {EDITIONS[edition][1]}" if edition else "")
    desc = j.desc + (f"  +Издание «{EDITIONS[edition][0]}»" if edition else "")
    return ShopItem("joker", j.id, name, cost, desc, edition)


def _planet_item(pid: str) -> ShopItem:
    name, ht = PLANETS[pid]
    from poker import HAND_NAMES_RU
    return ShopItem("planet", pid, f"🪐 {name}", 3,
                    f"Качает «{HAND_NAMES_RU[ht]}»: +1 уровень комбинации.")


def _tarot_item(t: Tarot) -> ShopItem:
    return ShopItem("tarot", t.id, f"🔮 {t.name}", t.cost, t.desc)


def generate_shop(rng, owned_joker_ids: set[str]) -> Shop:
    pool = [j for j in ALL_JOKERS if j.id not in owned_joker_ids]
    items: list[ShopItem] = []
    # слот 1: джокер (если есть)
    if pool:
        items.append(_joker_item(rng.choice(pool), rng))
    # слот 2: планета или таро
    if rng.random() < 0.5:
        items.append(_planet_item(rng.choice(list(PLANETS.keys()))))
    else:
        items.append(_tarot_item(rng.choice(ALL_TAROTS)))
    # слот 3: случайно джокер / планета / таро / бустер-пак
    roll = rng.random()
    rest = [j for j in pool if j.id not in {i.ref for i in items}]
    if roll < 0.3 and rest:
        items.append(_joker_item(rng.choice(rest), rng))
    elif roll < 0.5:
        items.append(_tarot_item(rng.choice(ALL_TAROTS)))
    elif roll < 0.75:
        items.append(_pack_item(rng.choice(list(PACK_TYPES.keys()))))
    else:
        items.append(_planet_item(rng.choice(list(PLANETS.keys()))))
    return Shop(items=items)


def reroll(shop: Shop, rng, owned_joker_ids: set[str]) -> Shop:
    new = generate_shop(rng, owned_joker_ids)
    new.rerolls_done = shop.rerolls_done + 1
    new.reroll_cost = REROLL_BASE + new.rerolls_done
    return new


# ───────────────────────── бустер-паки ─────────────────────────
from dataclasses import dataclass as _dc

# тип -> (название, кол-во вариантов, цена, что внутри)
PACK_TYPES = {
    "arcana":    ("🃏 Аркана-пак", 3, 4, "tarot"),
    "celestial": ("🪐 Небесный пак", 3, 4, "planet"),
    "buffoon":   ("🎭 Шутовской пак", 2, 5, "joker"),
    "standard":  ("🎴 Стандартный пак", 3, 4, "card"),
}


@_dc
class PackOption:
    kind: str          # tarot | planet | joker | card
    ref: str           # id / planet_id / joker_id / "" для карты
    name: str
    edition: str = ""
    # для карты:
    rank: int = 0
    suit_key: str = ""
    enhancement: str = ""


def _pack_item(ptype: str) -> ShopItem:
    name, n, cost, _ = PACK_TYPES[ptype]
    return ShopItem("pack", ptype, name, cost, f"Открой и выбери 1 из {n}.")


def generate_pack_options(ptype: str, rng, owned_joker_ids: set[str]) -> list[PackOption]:
    _, n, _, content = PACK_TYPES[ptype]
    opts: list[PackOption] = []
    if content == "tarot":
        for t in rng.sample(ALL_TAROTS, min(n, len(ALL_TAROTS))):
            opts.append(PackOption("tarot", t.id, f"🔮 {t.name} — {t.desc}"))
    elif content == "planet":
        from poker import HAND_NAMES_RU
        keys = rng.sample(list(PLANETS.keys()), min(n, len(PLANETS)))
        for k in keys:
            pname, ht = PLANETS[k]
            opts.append(PackOption("planet", k, f"🪐 {pname} — качает «{HAND_NAMES_RU[ht]}»"))
    elif content == "joker":
        pool = [j for j in ALL_JOKERS if j.id not in owned_joker_ids]
        for j in rng.sample(pool, min(n, len(pool))) if pool else []:
            ed = rng.choice(["", "", "", "foil", "holo", "poly"])
            label = j.name + (f" {EDITIONS[ed][1]}" if ed else "")
            opts.append(PackOption("joker", j.id, f"🃏 {label} — {j.desc}", edition=ed))
    elif content == "card":
        from cards import RANKS, Suit, ENHANCEMENTS
        for _ in range(n):
            rank = rng.choice(list(RANKS.keys()))
            suit = rng.choice(list(Suit))
            enh = rng.choice(["", "", "bonus", "mult", "steel", "glass", "gold", "wild"])
            etxt = f" ({ENHANCEMENTS[enh][0]})" if enh else ""
            opts.append(PackOption("card", "", f"🎴 {RANKS[rank][0]}{suit.symbol}{etxt}",
                                   rank=rank, suit_key=suit.key, enhancement=enh))
    return opts