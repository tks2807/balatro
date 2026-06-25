"""Джокеры. Каждый — эффект, применяемый в момент скоринга через хук.

Порядок применения: сначала аддитивные (order=0), затем умножающие (order=10),
что повторяет логику Balatro «слева направо: +mult раньше xmult».
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Callable

from cards import Suit, EVEN_RANKS, ODD_RANKS
from poker import HandType, hand_contains


@dataclass
class ScoreContext:
    hand_type: HandType
    scoring_cards: list      # карты, которые скорятся (без дебаффнутых)
    played_cards: list
    chips: float
    mult: float
    run: "object"            # PlayerRun — для кол-ва джокеров, денег, дискардов
    discards_left: int = 0
    money_earned: int = 0    # деньги от джокеров (Самоцвет и т.п.)
    rng: "object" = None     # для случайных эффектов (Опечатка)
    held: list = None        # карты, оставшиеся в руке (для Доски и т.п.)


@dataclass
class Joker:
    id: str
    name: str
    cost: int
    desc: str
    apply: Callable[[ScoreContext], None]
    order: int = 0
    rarity: str = "common"
    edition: str = ""        # foil | holo | poly | "" (даёт доп. эффект при скоринге)
    eor: Callable = None     # эффект в конце раунда: (run) -> сколько денег добавить


def _count_suit(ctx, suit):
    return sum(1 for c in ctx.scoring_cards if c.suit == suit)


# --- определения эффектов ---
def _flat_mult(n):
    def f(ctx): ctx.mult += n
    return f

def _flat_chips(n):
    def f(ctx): ctx.chips += n
    return f

def _suit_mult(suit, per):
    def f(ctx): ctx.mult += per * _count_suit(ctx, suit)
    return f

def _cond_mult(target, n):
    def f(ctx):
        if hand_contains(ctx.hand_type, target):
            ctx.mult += n
    return f

def _cond_chips(target, n):
    def f(ctx):
        if hand_contains(ctx.hand_type, target):
            ctx.chips += n
    return f

def _half_joker(ctx):
    if len(ctx.played_cards) <= 3:
        ctx.mult += 20

def _even_steven(ctx):
    ctx.mult += 4 * sum(1 for c in ctx.scoring_cards if c.rank in EVEN_RANKS)

def _odd_todd(ctx):
    ctx.chips += 31 * sum(1 for c in ctx.scoring_cards if c.rank in ODD_RANKS)

def _scary_face(ctx):
    ctx.chips += 30 * sum(1 for c in ctx.scoring_cards if c.is_face)

def _abstract(ctx):
    ctx.mult += 3 * len(ctx.run.jokers)

def _banner(ctx):
    ctx.chips += 30 * ctx.discards_left

def _bull(ctx):
    ctx.chips += 2 * max(0, ctx.run.money)

def _duo(ctx):
    if hand_contains(ctx.hand_type, HandType.PAIR):
        ctx.mult *= 2


def _suit_chips(suit, per):
    def f(ctx): ctx.chips += per * _count_suit(ctx, suit)
    return f

def _flat_xmult(n):
    def f(ctx): ctx.mult *= n
    return f

def _xcond(target, n):
    def f(ctx):
        if hand_contains(ctx.hand_type, target):
            ctx.mult *= n
    return f

_FIB = {14, 2, 3, 5, 8}
def _fibonacci(ctx):
    ctx.mult += 8 * sum(1 for c in ctx.scoring_cards if c.rank in _FIB)

def _scholar(ctx):
    n = sum(1 for c in ctx.scoring_cards if c.rank == 14)
    ctx.chips += 20 * n; ctx.mult += 4 * n

def _walkie(ctx):
    n = sum(1 for c in ctx.scoring_cards if c.rank in (10, 4))
    ctx.chips += 10 * n; ctx.mult += 4 * n

def _smiley(ctx):
    ctx.mult += 5 * sum(1 for c in ctx.scoring_cards if c.is_face)

def _rough_gem(ctx):
    ctx.money_earned += sum(1 for c in ctx.scoring_cards if c.suit == Suit.DIAMONDS)

def _misprint(ctx):
    r = ctx.rng.randint(0, 23) if ctx.rng else 12
    ctx.mult += r

def _square(ctx):
    if len(ctx.played_cards) == 4:
        ctx.chips += 20

def _photograph(ctx):
    if any(c.is_face for c in ctx.scoring_cards):
        ctx.mult *= 2

def _steel_joker(ctx):
    steel = sum(1 for c in getattr(ctx.run, "deck", []) if c.enhancement == "steel")
    if steel:
        ctx.mult *= (1 + 0.2 * steel)


# --- вторая волна расширения ---
def _flower_pot(ctx):
    suits = set(); wild = 0
    for c in ctx.scoring_cards:
        if c.is_wild: wild += 1
        else: suits.add(c.suit)
    if len(suits) + wild >= 4:
        ctx.mult *= 3

def _seeing_double(ctx):
    suits = {c.suit for c in ctx.scoring_cards}
    if Suit.CLUBS in suits and len(suits) >= 2:
        ctx.mult *= 2

def _stencil(ctx):
    empty = max(1, 5 - len(ctx.run.jokers))
    ctx.mult *= empty

def _swashbuckler(ctx):
    ctx.mult += sum(max(1, j.cost // 2) for j in ctx.run.jokers)

def _bootstraps(ctx):
    ctx.mult += 2 * (max(0, ctx.run.money) // 5)

def _blackboard(ctx):
    held = ctx.held or []
    if all(c.suit in (Suit.SPADES, Suit.CLUBS) or c.is_wild for c in held):
        ctx.mult *= 3

def _golden_eor(run):
    return 4

def _cloud9_eor(run):
    return sum(1 for c in getattr(run, "deck", []) if c.rank == 9)


ALL_JOKERS: list[Joker] = [
    Joker("joker", "Джокер", 2, "+4 mult.", _flat_mult(4)),
    Joker("greedy", "Жадный джокер", 5, "+3 mult за каждую сыгранную бубну.",
          _suit_mult(Suit.DIAMONDS, 3)),
    Joker("lusty", "Похотливый джокер", 5, "+3 mult за каждую сыгранную черву.",
          _suit_mult(Suit.HEARTS, 3)),
    Joker("wrathful", "Гневный джокер", 5, "+3 mult за каждую сыгранную пику.",
          _suit_mult(Suit.SPADES, 3)),
    Joker("gluttonous", "Прожорливый джокер", 5, "+3 mult за каждую сыгранную трефу.",
          _suit_mult(Suit.CLUBS, 3)),
    Joker("jolly", "Весёлый джокер", 3, "+8 mult, если есть пара.",
          _cond_mult(HandType.PAIR, 8)),
    Joker("zany", "Чудной джокер", 4, "+12 mult, если есть тройка.",
          _cond_mult(HandType.THREE_KIND, 12)),
    Joker("mad", "Безумный джокер", 4, "+10 mult, если есть две пары.",
          _cond_mult(HandType.TWO_PAIR, 10)),
    Joker("crazy", "Бешеный джокер", 4, "+12 mult, если есть стрит.",
          _cond_mult(HandType.STRAIGHT, 12)),
    Joker("droll", "Шутовской джокер", 4, "+10 mult, если есть флеш.",
          _cond_mult(HandType.FLUSH, 10)),
    Joker("sly", "Хитрый джокер", 3, "+50 чипов, если есть пара.",
          _cond_chips(HandType.PAIR, 50)),
    Joker("half", "Полуджокер", 5, "+20 mult, если сыграно ≤3 карт.", _half_joker),
    Joker("even", "Чёт Стивен", 4, "+4 mult за каждую чётную карту (10,8,6,4,2).",
          _even_steven),
    Joker("odd", "Нечёт Тодд", 4, "+31 чип за каждую нечётную карту (A,9,7,5,3).",
          _odd_todd),
    Joker("scary", "Страшная рожа", 4, "+30 чипов за каждую фигурную карту.",
          _scary_face),
    Joker("abstract", "Абстрактный джокер", 4, "+3 mult за каждого твоего джокера.",
          _abstract),
    Joker("banner", "Знамя", 5, "+30 чипов за каждый оставшийся сброс.", _banner),
    Joker("bull", "Бык", 6, "+2 чипа за каждый твой $1.", _bull),
    Joker("duo", "Дуэт", 8, "x2 mult, если есть пара.", _duo, order=10, rarity="rare"),

    # --- расширение ---
    Joker("fibonacci", "Фибоначчи", 8, "+8 mult за каждый сыгранный A, 2, 3, 5 или 8.",
          _fibonacci, rarity="uncommon"),
    Joker("scholar", "Учёный", 4, "Каждый сыгранный туз: +20 чип и +4 mult.", _scholar),
    Joker("walkie", "Рация", 4, "Каждая сыгранная 10 или 4: +10 чип и +4 mult.", _walkie),
    Joker("smiley", "Улыбка", 4, "+5 mult за каждую сыгранную фигурную карту.", _smiley),
    Joker("onyx", "Оникс", 5, "+7 mult за каждую сыгранную трефу.",
          _suit_mult(Suit.CLUBS, 7), rarity="uncommon"),
    Joker("arrowhead", "Наконечник", 5, "+50 чипов за каждую сыгранную пику.",
          _suit_chips(Suit.SPADES, 50), rarity="uncommon"),
    Joker("rough_gem", "Самоцвет", 6, "+$1 за каждую сыгранную бубну.",
          _rough_gem, rarity="uncommon"),
    Joker("misprint", "Опечатка", 4, "+случайный 0..23 mult.", _misprint),
    Joker("square", "Квадрат", 4, "+20 чипов, если сыграно ровно 4 карты.", _square),
    Joker("photograph", "Фотография", 5, "x2 mult, если есть фигурная карта.",
          _photograph, order=10, rarity="uncommon"),
    Joker("steel_joker", "Стальной джокер", 7,
          "+0.2 к xmult за каждую стальную карту в колоде.",
          _steel_joker, order=10, rarity="uncommon"),
    Joker("trio", "Трио", 8, "x3 mult, если есть тройка.",
          _xcond(HandType.THREE_KIND, 3), order=10, rarity="rare"),
    Joker("order", "Орден", 8, "x3 mult, если есть стрит.",
          _xcond(HandType.STRAIGHT, 3), order=10, rarity="rare"),
    Joker("tribe", "Племя", 8, "x2 mult, если есть флеш.",
          _xcond(HandType.FLUSH, 2), order=10, rarity="rare"),
    Joker("family", "Семья", 8, "x4 mult, если есть каре.",
          _xcond(HandType.FOUR_KIND, 4), order=10, rarity="rare"),
    Joker("cavendish", "Кавендиш", 9, "x3 mult.", _flat_xmult(3), order=10, rarity="rare"),

    # --- вторая волна ---
    Joker("wily", "Коварный", 4, "+100 чипов, если есть тройка.",
          _cond_chips(HandType.THREE_KIND, 100)),
    Joker("clever", "Смышлёный", 4, "+80 чипов, если есть две пары.",
          _cond_chips(HandType.TWO_PAIR, 80)),
    Joker("devious", "Хитрющий", 4, "+100 чипов, если есть стрит.",
          _cond_chips(HandType.STRAIGHT, 100)),
    Joker("crafty", "Ремесленник", 4, "+80 чипов, если есть флеш.",
          _cond_chips(HandType.FLUSH, 80)),
    Joker("gros_michel", "Грос-Мишель", 5, "+15 mult.", _flat_mult(15)),
    Joker("flower_pot", "Горшок цветов", 6,
          "x3 mult, если в комбинации все 4 масти.", _flower_pot,
          order=10, rarity="uncommon"),
    Joker("seeing_double", "Двоение", 6,
          "x2 mult, если сыграны трефа и карта другой масти.", _seeing_double,
          order=10, rarity="uncommon"),
    Joker("stencil", "Трафарет", 8,
          "x1 mult за каждый пустой слот джокера.", _stencil,
          order=10, rarity="uncommon"),
    Joker("swashbuckler", "Удалец", 4,
          "+mult равен суммарной цене продажи твоих джокеров.", _swashbuckler),
    Joker("bootstraps", "Шнурки", 6, "+2 mult за каждые твои $5.", _bootstraps),
    Joker("blackboard", "Доска", 6,
          "x3 mult, если все карты в руке — пики/трефы.", _blackboard,
          order=10, rarity="uncommon"),
    Joker("golden", "Золотой джокер", 6, "+$4 в конце каждого раунда.",
          _flat_mult(0), eor=_golden_eor),
    Joker("cloud9", "Облако 9", 7, "+$1 за каждую девятку в колоде (конец раунда).",
          _flat_mult(0), eor=_cloud9_eor, rarity="uncommon"),
]

JOKERS_BY_ID = {j.id: j for j in ALL_JOKERS}