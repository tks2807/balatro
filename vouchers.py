"""Ваучеры — постоянные апгрейды на весь забег. Покупаются в магазине
(по одному за визит), апгрейды требуют базовый ваучер. Эффекты читаются
системами магазина/раунда/экономики через функции-хелперы."""
from __future__ import annotations
from dataclasses import dataclass


@dataclass
class Voucher:
    id: str
    name: str
    cost: int
    desc: str
    requires: str = ""   # id базового ваучера или ""


ALL_VOUCHERS: list[Voucher] = [
    Voucher("overstock", "Затоварка", 10, "+1 слот в магазине."),
    Voucher("overstock_plus", "Затоварка+", 10, "Ещё +1 слот в магазине.", "overstock"),
    Voucher("clearance", "Распродажа", 10, "Все товары магазина −25%."),
    Voucher("liquidation", "Ликвидация", 10, "Все товары магазина −50%.", "clearance"),
    Voucher("reroll_surplus", "Избыток реролла", 10, "Реролл дешевле на $2."),
    Voucher("reroll_glut", "Перебор реролла", 10, "Реролл дешевле ещё на $2.", "reroll_surplus"),
    Voucher("grabber", "Хваталка", 10, "+1 рука за раунд."),
    Voucher("nacho_tong", "Щипцы", 10, "Ещё +1 рука за раунд.", "grabber"),
    Voucher("wasteful", "Расточитель", 10, "+1 сброс за раунд."),
    Voucher("recyclomancy", "Утилизатор", 10, "Ещё +1 сброс за раунд.", "wasteful"),
    Voucher("paint_brush", "Кисть", 10, "+1 к размеру руки."),
    Voucher("palette", "Палитра", 10, "Ещё +1 к размеру руки.", "paint_brush"),
    Voucher("seed_money", "Зерно денег", 10, "Потолок процентов +$2 (до $7)."),
    Voucher("money_tree", "Денежное дерево", 10, "Потолок процентов ещё +$3 (до $10).", "seed_money"),
    Voucher("antimatter", "Антиматерия", 12, "+1 слот джокера."),
    Voucher("hone", "Заточка", 10, "Эдишены вдвое чаще в магазине."),
    Voucher("glow_up", "Сияние", 10, "Эдишены ещё чаще в магазине.", "hone"),
    Voucher("tarot_merchant", "Торговец таро", 10, "Таро чаще появляются в магазине."),
    Voucher("planet_merchant", "Торговец планетами", 10, "Планеты чаще появляются в магазине."),
]

VOUCHERS_BY_ID = {v.id: v for v in ALL_VOUCHERS}


def available(vouchers: set) -> list[Voucher]:
    """Какие ваучеры можно купить сейчас (не куплены, предусловие выполнено)."""
    out = []
    for v in ALL_VOUCHERS:
        if v.id in vouchers:
            continue
        if v.requires and v.requires not in vouchers:
            continue
        out.append(v)
    return out


# --- хелперы эффектов ---
def shop_slots(vouchers: set) -> int:
    return 3 + (1 if "overstock" in vouchers else 0) + (1 if "overstock_plus" in vouchers else 0)

def shop_discount(vouchers: set) -> float:
    if "liquidation" in vouchers:
        return 0.5
    if "clearance" in vouchers:
        return 0.75
    return 1.0

def reroll_discount(vouchers: set) -> int:
    return (2 if "reroll_surplus" in vouchers else 0) + (2 if "reroll_glut" in vouchers else 0)

def extra_hands(vouchers: set) -> int:
    return (1 if "grabber" in vouchers else 0) + (1 if "nacho_tong" in vouchers else 0)

def extra_discards(vouchers: set) -> int:
    return (1 if "wasteful" in vouchers else 0) + (1 if "recyclomancy" in vouchers else 0)

def extra_hand_size(vouchers: set) -> int:
    return (1 if "paint_brush" in vouchers else 0) + (1 if "palette" in vouchers else 0)

def interest_cap(vouchers: set) -> int:
    return 5 + (2 if "seed_money" in vouchers else 0) + (3 if "money_tree" in vouchers else 0)

def extra_joker_slots(vouchers: set) -> int:
    return 1 if "antimatter" in vouchers else 0

def edition_chance(vouchers: set) -> float:
    base = 0.18
    if "glow_up" in vouchers:
        return min(0.9, base * 4)
    if "hone" in vouchers:
        return min(0.9, base * 2)
    return base
