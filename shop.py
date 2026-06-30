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


RARITY_WEIGHTS = {"common": 70, "uncommon": 25, "rare": 5, "legendary": 0}


def pick_joker(pool, rng, allow_legendary=False):
    cand = [j for j in pool if allow_legendary or j.rarity != "legendary"]
    if not cand:
        return None
    weights = [max(0, RARITY_WEIGHTS.get(j.rarity, 10)) for j in cand]
    if sum(weights) == 0:
        return rng.choice(cand)
    return rng.choices(cand, weights=weights)[0]


def _joker_item(j: Joker, rng, ed_chance=EDITION_CHANCE) -> ShopItem:
    edition = ""
    cost = j.cost
    if rng.random() < ed_chance:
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


def _voucher_item(v) -> ShopItem:
    return ShopItem("voucher", v.id, f"🎟 {v.name}", v.cost, v.desc)


def _random_item(rng, pool, taken, vouchers):
    """Случайный товар с учётом смещений ваучеров (Торговец таро/планетами)."""
    import vouchers as V
    ed = V.edition_chance(vouchers)
    w_joker, w_tarot, w_planet, w_pack = 30, 20, 20, 25
    if "tarot_merchant" in vouchers: w_tarot *= 2
    if "planet_merchant" in vouchers: w_planet *= 2
    rest = [j for j in pool if j.id not in taken]
    kinds, weights = [], []
    if rest: kinds.append("joker"); weights.append(w_joker)
    kinds += ["tarot", "planet", "pack"]; weights += [w_tarot, w_planet, w_pack]
    kind = rng.choices(kinds, weights=weights)[0]
    if kind == "joker":
        jj = pick_joker(rest, rng)
        return _joker_item(jj, rng, ed) if jj else _tarot_item(rng.choice(ALL_TAROTS))
    if kind == "tarot":
        return _tarot_item(rng.choice(ALL_TAROTS))
    if kind == "planet":
        return _planet_item(rng.choice(list(PLANETS.keys())))
    return _pack_item(rng.choice(list(PACK_TYPES.keys())))


def generate_shop(rng, owned_joker_ids: set[str], vouchers=None) -> Shop:
    import vouchers as V
    vset = vouchers or set()
    pool = [j for j in ALL_JOKERS if j.id not in owned_joker_ids]
    n_slots = V.shop_slots(vset)
    ed = V.edition_chance(vset)
    items: list[ShopItem] = []
    j0 = pick_joker(pool, rng)
    if j0:
        items.append(_joker_item(j0, rng, ed))
    while len(items) < n_slots:
        taken = {i.ref for i in items}
        items.append(_random_item(rng, pool, taken, vset))
    # товар-ваучер (один доступный, с шансом ~50%)
    avail = V.available(vset)
    if avail and rng.random() < 0.5:
        items.append(_voucher_item(rng.choice(avail)))
    # скидка ваучерами
    disc = V.shop_discount(vset)
    if disc != 1.0:
        import math
        for it in items:
            if it.kind != "voucher":
                it.cost = max(1, math.ceil(it.cost * disc))
    sh = Shop(items=items)
    sh.reroll_cost = max(0, REROLL_BASE - V.reroll_discount(vset))
    return sh


def reroll(shop: Shop, rng, owned_joker_ids: set[str], vouchers=None) -> Shop:
    import vouchers as V
    vset = vouchers or set()
    new = generate_shop(rng, owned_joker_ids, vset)
    new.rerolls_done = shop.rerolls_done + 1
    new.reroll_cost = max(0, REROLL_BASE + new.rerolls_done - V.reroll_discount(vset))
    return new


# ───────────────────────── бустер-паки ─────────────────────────
from dataclasses import dataclass as _dc

# тип -> (название, кол-во вариантов, цена, что внутри)
PACK_TYPES = {
    "arcana":    ("🃏 Аркана-пак", 3, 4, "tarot"),
    "celestial": ("🪐 Небесный пак", 3, 4, "planet"),
    "buffoon":   ("🎭 Шутовской пак", 2, 5, "joker"),
    "standard":  ("🎴 Стандартный пак", 3, 4, "card"),
    "spectral":  ("👻 Спектральный пак", 2, 6, "spectral"),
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
    seal: str = ""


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
        seen = set()
        for _ in range(n):
            j = pick_joker([x for x in pool if x.id not in seen], rng)
            if not j:
                break
            seen.add(j.id)
            ed = rng.choice(["", "", "", "foil", "holo", "poly"])
            label = j.name + (f" {EDITIONS[ed][1]}" if ed else "")
            opts.append(PackOption("joker", j.id, f"🃏 {label} — {j.desc}", edition=ed))
    elif content == "card":
        from cards import RANKS, Suit, ENHANCEMENTS, SEALS
        for _ in range(n):
            rank = rng.choice(list(RANKS.keys()))
            suit = rng.choice(list(Suit))
            enh = rng.choice(["", "", "bonus", "mult", "steel", "glass",
                              "gold", "wild", "stone", "lucky"])
            seal = rng.choice(["", "", "", "", "red", "gold", "blue", "purple"])
            etxt = f" ({ENHANCEMENTS[enh][0]})" if enh else ""
            stxt = f" +{SEALS[seal][0]}" if seal else ""
            opts.append(PackOption("card", "", f"🎴 {RANKS[rank][0]}{suit.symbol}{etxt}{stxt}",
                                   rank=rank, suit_key=suit.key, enhancement=enh, seal=seal))
    elif content == "spectral":
        from spectrals import ALL_SPECTRALS
        for s in rng.sample(ALL_SPECTRALS, min(n, len(ALL_SPECTRALS))):
            opts.append(PackOption("spectral", s.id, f"👻 {s.name} — {s.desc}"))
    return opts
