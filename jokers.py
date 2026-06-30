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
    rules: "object" = None   # Rules (Pareidolia и т.п.)
    current_joker: "object" = None  # джокер, чей apply сейчас выполняется
    prob_mult: int = 1              # множитель шансов (Упс! Все шестёрки)
    is_final: bool = False   # последняя рука раунда
    round_hand_types: set = None    # типы рук, уже сыгранные в этом раунде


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
    state: dict = field(default_factory=dict)  # состояние растущих джокеров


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

def _faces(ctx):
    from poker import is_face
    return sum(1 for c in ctx.scoring_cards if is_face(c, ctx.rules))

def _scary_face(ctx):
    ctx.chips += 30 * _faces(ctx)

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
    ctx.mult += 5 * _faces(ctx)

def _rough_gem(ctx):
    ctx.money_earned += sum(1 for c in ctx.scoring_cards if c.suit == Suit.DIAMONDS)

def _misprint(ctx):
    r = ctx.rng.randint(0, 23) if ctx.rng else 12
    ctx.mult += r

def _square(ctx):
    if len(ctx.played_cards) == 4:
        ctx.chips += 20

def _photograph(ctx):
    from poker import is_face
    if any(is_face(c, ctx.rules) for c in ctx.scoring_cards):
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


# --- Фаза 1: правила/ретриггер (эффект в движке, apply пустой) ---
def _noop(ctx):
    pass

# растущие (читают/пишут ctx.current_joker.state) ---
def _ride_bus(ctx):
    from poker import is_face
    st = ctx.current_joker.state
    if any(is_face(c, ctx.rules) for c in ctx.scoring_cards):
        st["m"] = 0
    else:
        st["m"] = st.get("m", 0) + 1
    ctx.mult += st["m"]

def _green_joker(ctx):
    st = ctx.current_joker.state
    st["m"] = st.get("m", 0) + 1
    ctx.mult += st["m"]

def _obelisk(ctx):
    st = ctx.current_joker.state
    st["x"] = st.get("x", 0.0) + 0.2
    ctx.mult *= (1 + st["x"])

def _ice_cream(ctx):
    st = ctx.current_joker.state
    val = st.get("c", 100)
    ctx.chips += val
    st["c"] = max(0, val - 5)

def _lucky_cat(ctx):
    st = ctx.current_joker.state
    triggered = any(c.enhancement == "lucky" for c in ctx.scoring_cards)
    if triggered:
        st["x"] = st.get("x", 0.0) + 0.25
    if st.get("x"):
        ctx.mult *= (1 + st["x"])

# экономические/вероятностные ---
def _business(ctx):
    from poker import is_face
    p = 0.5 * getattr(ctx, "prob_mult", 1)
    for c in ctx.scoring_cards:
        if is_face(c, ctx.rules) and ctx.rng and ctx.rng.random() < p:
            ctx.money_earned += 2

def _to_the_moon_eor(run):
    # доп. проценты: ещё +1 за каждые $5 (усиливает экономику)
    return min(5, max(0, run.money) // 5)


# --- финальная партия ---
def _satellite_eor(run):
    return run.planets_used

def _gift_eor(run):
    return 1

def _egg_eor(run):
    return 2


# ═══════════ большой контентный блок ═══════════
def _held(ctx):
    return [c for c in (ctx.held or []) if not c.is_stone]

def _baron(ctx):
    k = sum(1 for c in _held(ctx) if c.rank == 13)
    if k:
        ctx.mult *= (1.5 ** k)

def _shoot_moon(ctx):
    ctx.mult += 13 * sum(1 for c in _held(ctx) if c.rank == 12)

def _raised_fist(ctx):
    h = _held(ctx)
    if h:
        ctx.mult += 2 * min(c.rank if c.rank != 14 else 11 for c in h)

def _reserved_parking(ctx):
    from poker import is_face
    for c in _held(ctx):
        if is_face(c, ctx.rules) and ctx.rng and ctx.rng.random() < 0.5:
            ctx.money_earned += 1

def _blue_joker(ctx):
    ctx.chips += 2 * len(getattr(ctx.run, "deck", []))

def _stone_joker_cnt(ctx):
    ctx.chips += 25 * sum(1 for c in ctx.run.deck if c.enhancement == "stone")

def _erosion(ctx):
    ctx.mult += 4 * max(0, 52 - len(ctx.run.deck))

def _hologram(ctx):
    ctx.mult *= (1 + 0.25 * max(0, len(ctx.run.deck) - 52))

def _driver(ctx):
    if sum(1 for c in ctx.run.deck if c.enhancement) >= 16:
        ctx.mult *= 3

def _supernova(ctx):
    ctx.mult += ctx.run.hand_type_plays.get(ctx.hand_type, 0) + 1

def _card_sharp(ctx):
    if ctx.hand_type in (ctx.round_hand_types or set()):
        ctx.mult *= 3

def _runner(ctx):
    from poker import hand_contains, HandType
    st = ctx.current_joker.state
    if hand_contains(ctx.hand_type, HandType.STRAIGHT):
        st["c"] = st.get("c", 0) + 15
    ctx.chips += st.get("c", 0)

def _wee(ctx):
    st = ctx.current_joker.state
    st["c"] = st.get("c", 0) + 8 * sum(1 for c in ctx.scoring_cards if c.rank == 2)
    ctx.chips += st.get("c", 0)

def _spare_trousers(ctx):
    from poker import hand_contains, HandType
    st = ctx.current_joker.state
    if hand_contains(ctx.hand_type, HandType.TWO_PAIR):
        st["m"] = st.get("m", 0) + 2
    ctx.mult += st.get("m", 0)

def _vampire(ctx):
    st = ctx.current_joker.state
    for c in ctx.scoring_cards:
        if c.enhancement and c.enhancement != "wild":
            st["x"] = st.get("x", 0.0) + 0.1
            c.enhancement = ""
    if st.get("x"):
        ctx.mult *= (1 + st["x"])

def _loyalty(ctx):
    st = ctx.current_joker.state
    st["n"] = st.get("n", 0) + 1
    if st["n"] % 6 == 0:
        ctx.mult *= 4

def _campfire(ctx):
    ctx.mult *= (1 + 0.5 * ctx.run.cards_sold)

def _constellation(ctx):
    if ctx.run.planets_used:
        ctx.mult *= (1 + 0.1 * ctx.run.planets_used)

def _fortune_teller(ctx):
    ctx.mult += ctx.run.tarots_used

def _flash_card(ctx):
    ctx.mult += 2 * ctx.run.rerolls_run

def _acrobat(ctx):
    if ctx.is_final:
        ctx.mult *= 3

def _bloodstone(ctx):
    for c in ctx.scoring_cards:
        if c.suit == Suit.HEARTS and ctx.rng and ctx.rng.random() < 0.5:
            ctx.mult *= 1.5

def _baseball(ctx):
    u = sum(1 for j in ctx.run.jokers if j.rarity == "uncommon")
    if u:
        ctx.mult *= (1.5 ** u)

def _mystic_summit(ctx):
    if ctx.discards_left == 0:
        ctx.mult += 15

def _golden_ticket(ctx):
    ctx.money_earned += 4 * sum(1 for c in ctx.scoring_cards if c.enhancement == "gold")

def _midas(ctx):
    from poker import is_face
    for c in ctx.scoring_cards:
        if is_face(c, ctx.rules):
            c.enhancement = "gold"

def _stuntman(ctx):
    ctx.chips += 250

def _yorick(ctx):
    ctx.mult *= (1 + ctx.run.cards_discarded // 23)

def _triboulet(ctx):
    for c in ctx.scoring_cards:
        if c.rank in (12, 13):
            ctx.mult *= 2

def _canio(ctx):
    from poker import is_face
    st = ctx.current_joker.state
    st["x"] = st.get("x", 0.0) + 0.5 * sum(1 for c in ctx.scoring_cards if is_face(c, ctx.rules))
    if st.get("x"):
        ctx.mult *= (1 + st["x"])

def _idol(ctx):  # A♠ даёт x2 (приближение The Idol «карта раунда»)
    for c in ctx.scoring_cards:
        if c.rank == 14 and c.suit == Suit.SPADES:
            ctx.mult *= 2

def _ancient(ctx):  # x1.5 за каждую пику (приближение «масти раунда»)
    n = sum(1 for c in ctx.scoring_cards if c.suit == Suit.SPADES)
    if n:
        ctx.mult *= (1.5 ** n)

def _rocket_eor(run):
    return 1

def _credit(ctx):  # пассивный: разрешает долг (обрабатывается экономикой бота)
    pass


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

    # --- Фаза 1: гибкие правила ---
    Joker("four_fingers", "Четыре пальца", 7,
          "Флеши и стриты можно собирать из 4 карт.", _noop, rarity="uncommon"),
    Joker("shortcut", "Кратчайший путь", 7,
          "Стриты можно собирать с разрывами в 1 ранг.", _noop, rarity="uncommon"),
    Joker("smeared", "Размазанный джокер", 7,
          "Червы=бубны, пики=трефы для флешей.", _noop, rarity="uncommon"),
    Joker("pareidolia", "Парейдолия", 7,
          "Все карты считаются фигурными.", _noop, rarity="uncommon"),

    # --- Фаза 1: ретриггер ---
    Joker("hack", "Взлом", 6, "Ретриггер сыгранных 2, 3, 4 и 5.", _noop, rarity="uncommon"),
    Joker("sock_buskin", "Носок и Котурн", 6,
          "Ретриггер сыгранных фигурных карт.", _noop, rarity="uncommon"),
    Joker("dusk", "Сумерки", 5,
          "Ретриггер всех карт в последней руке раунда.", _noop, rarity="uncommon"),
    Joker("seltzer", "Зельтер", 6,
          "Ретриггер всех сыгранных карт.", _noop, rarity="rare"),
    Joker("mime", "Мим", 5,
          "Ретриггер способностей карт, оставшихся в руке.", _noop, rarity="uncommon"),

    # --- Фаза 1: копирующие ---
    Joker("blueprint", "Чертёж", 10,
          "Копирует способность джокера справа.", _noop, order=0, rarity="rare"),
    Joker("brainstorm", "Мозговой штурм", 10,
          "Копирует способность самого левого джокера.", _noop, order=0, rarity="rare"),

    # --- Фаза 1: растущие ---
    Joker("ride_bus", "Заяц в автобусе", 6,
          "+1 mult за каждую руку подряд без фигурных карт.", _ride_bus, rarity="common"),
    Joker("green_joker", "Зелёный джокер", 4,
          "+1 mult за каждую сыгранную руку.", _green_joker, rarity="common"),
    Joker("obelisk", "Обелиск", 8,
          "+0.2 к xmult за каждую сыгранную руку.", _obelisk, order=10, rarity="rare"),
    Joker("ice_cream", "Мороженое", 5,
          "+100 чипов, тает на 5 каждую руку.", _ice_cream, rarity="common"),
    Joker("lucky_cat", "Удачливый кот", 6,
          "+0.25 к xmult за каждую сработавшую удачу.", _lucky_cat,
          order=10, rarity="uncommon"),

    # --- Фаза 1: экономика/вероятность ---
    Joker("business", "Визитка", 4,
          "Фигурные карты дают 1/2 шанс +$2.", _business),
    Joker("to_the_moon", "На Луну", 5,
          "Удвоенные проценты с денег в конце раунда.", _flat_mult(0),
          eor=_to_the_moon_eor, rarity="uncommon"),

    # ═══════ большой контентный блок ═══════
    # карты в руке
    Joker("baron", "Барон", 8, "Каждый король в руке: ×1.5 mult.", _baron, order=10, rarity="rare"),
    Joker("shoot_moon", "Достать луну", 5, "+13 mult за каждую даму в руке.", _shoot_moon),
    Joker("raised_fist", "Кулак", 5, "+2× ранга младшей карты в руке к mult.", _raised_fist),
    Joker("reserved_parking", "Парковка", 4, "Фигурные в руке: 1/2 шанс +$1.", _reserved_parking),
    # чтение колоды
    Joker("blue_joker", "Синий джокер", 5, "+2 чипа за каждую карту в колоде.", _blue_joker, rarity="uncommon"),
    Joker("stone_joker", "Каменный джокер", 6, "+25 чипов за каждый камень в колоде.", _stone_joker_cnt, rarity="uncommon"),
    Joker("erosion", "Эрозия", 6, "+4 mult за каждую карту меньше 52 в колоде.", _erosion, rarity="uncommon"),
    Joker("hologram", "Голограмма", 8, "+0.25 к xmult за каждую карту сверх 52.", _hologram, order=10, rarity="rare"),
    Joker("drivers_license", "Права", 7, "×3 mult, если 16+ улучшенных карт в колоде.", _driver, order=10, rarity="rare"),
    # растущие/счётчики
    Joker("supernova", "Сверхновая", 5, "+mult равен числу розыгрышей этой руки.", _supernova),
    Joker("card_sharp", "Шулер", 6, "×3 mult, если эта рука уже игралась в раунде.", _card_sharp, order=10, rarity="uncommon"),
    Joker("runner", "Бегун", 5, "+15 чипов навсегда за каждый сыгранный стрит.", _runner),
    Joker("wee", "Малыш", 5, "+8 чипов навсегда за каждую сыгранную 2.", _wee, rarity="uncommon"),
    Joker("spare_trousers", "Штаны", 5, "+2 mult навсегда за каждые сыгранные две пары.", _spare_trousers, rarity="uncommon"),
    Joker("vampire", "Вампир", 7, "+0.1 к xmult за улучшённую карту (снимает улучшение).", _vampire, order=10, rarity="rare"),
    Joker("loyalty", "Карта лояльности", 5, "×4 mult каждую 6-ю руку.", _loyalty, order=10, rarity="uncommon"),
    Joker("campfire", "Костёр", 8, "+0.5 к xmult за каждую проданную карту.", _campfire, order=10, rarity="rare"),
    Joker("constellation", "Созвездие", 7, "+0.1 к xmult за каждую использованную планету.", _constellation, order=10, rarity="uncommon"),
    Joker("fortune_teller", "Гадалка", 5, "+1 mult за каждое использованное таро.", _fortune_teller, rarity="uncommon"),
    Joker("flash_card", "Карта вспышки", 4, "+2 mult за каждый реролл в забеге.", _flash_card, rarity="uncommon"),
    Joker("acrobat", "Акробат", 6, "×3 mult в последней руке раунда.", _acrobat, order=10, rarity="uncommon"),
    Joker("ancient", "Древний джокер", 8, "×1.5 mult за каждую пику.", _ancient, order=10, rarity="rare"),
    Joker("idol", "Идол", 6, "×2 mult, если сыгран туз пик.", _idol, order=10, rarity="uncommon"),
    # вероятностные / условные
    Joker("bloodstone", "Кровавый камень", 7, "Червы: 1/2 шанс ×1.5 mult каждая.", _bloodstone, order=10, rarity="uncommon"),
    Joker("baseball", "Бейсбольная карта", 8, "×1.5 mult за каждого необычного джокера.", _baseball, order=10, rarity="rare"),
    Joker("mystic_summit", "Вершина", 4, "+15 mult, если сбросов не осталось.", _mystic_summit),
    # экономика
    Joker("golden_ticket", "Золотой билет", 5, "Золотые карты приносят +$4.", _golden_ticket, rarity="uncommon"),
    Joker("midas", "Маска Мидаса", 7, "Сыгранные фигурные становятся золотыми.", _midas, rarity="uncommon"),
    Joker("rocket", "Ракета", 6, "+$1 в конце раунда.", _flat_mult(0), eor=_rocket_eor, rarity="uncommon"),
    Joker("credit_card", "Кредитка", 1, "Позволяет уходить в долг до −$20.", _credit),
    Joker("stuntman", "Каскадёр", 7, "+250 чипов, размер руки −2.", _stuntman, rarity="rare"),
    # параметры раунда (обрабатываются при создании раунда)
    Joker("juggler", "Жонглёр", 4, "+1 к размеру руки.", _flat_mult(0)),
    Joker("drunkard", "Пьяница", 4, "+1 сброс за раунд.", _flat_mult(0)),
    Joker("troubadour", "Трубадур", 6, "+2 к размеру руки, −1 рука за раунд.", _flat_mult(0), rarity="uncommon"),
    Joker("merry_andy", "Весельчак", 7, "+1 сброс, размер руки −1.", _flat_mult(0), rarity="uncommon"),
    Joker("splash", "Всплеск", 4, "Все сыгранные карты приносят чипы.", _flat_mult(0)),

    # ═══════ легендарные ═══════
    Joker("canio", "Канио", 20, "+0.5 к xmult за каждую сыгранную фигурную (растёт).", _canio, order=10, rarity="legendary"),
    Joker("triboulet", "Трибуле", 20, "Каждый сыгранный король/дама: ×2 mult.", _triboulet, order=10, rarity="legendary"),
    Joker("yorick", "Йорик", 20, "×2 mult за каждые 23 сброшенные карты.", _yorick, order=10, rarity="legendary"),
    Joker("chicot", "Шико", 20, "Отключает модификатор босса в PvP-раунде.", _flat_mult(0), rarity="legendary"),
    Joker("perkeo", "Перкео", 20, "x1.5 mult (легендарная сила).", _flat_xmult(1.5), order=10, rarity="legendary"),

    # --- экономические/служебные (хуки в боте) ---
    Joker("satellite", "Спутник", 6, "+$1 за каждую использованную планету (конец раунда).",
          _flat_mult(0), eor=_satellite_eor, rarity="uncommon"),
    Joker("gift_card", "Подарочная карта", 6, "+$1 в конце каждого раунда.",
          _flat_mult(0), eor=_gift_eor),
    Joker("egg", "Яйцо", 4, "+$2 в конце каждого раунда.", _flat_mult(0), eor=_egg_eor),
    Joker("faceless", "Безликий", 4,
          "+$5, если сброшено 3+ фигурные карты за раз.", _flat_mult(0)),
    Joker("mr_bones", "Мистер Кости", 5,
          "Спасает от смерти один раз, если набрано ≥25% порога.", _flat_mult(0), rarity="uncommon"),
    Joker("showman", "Шоумен", 6,
          "Разрешает повторы джокеров и карт в магазине.", _flat_mult(0), rarity="uncommon"),
    Joker("oops", "Упс! Все шестёрки", 4,
          "Удваивает шансы всех вероятностей (удача, стекло, $).", _flat_mult(0), rarity="uncommon"),
]

JOKERS_BY_ID = {j.id: j for j in ALL_JOKERS}
