"""Проверка движка: оценка комбинаций, скоринг, джокеры, модификаторы, PvP."""
import sys, random

from cards import Card, Suit
from poker import evaluate, HandType, HAND_NAMES_RU
from scoring import score_hand, hand_value
from jokers import JOKERS_BY_ID
from modifiers import PVP_MODIFIERS, NONE
from state import Match, PlayerRun

C = lambda r, s: Card(r, s)
H, D, Cl, S = Suit.HEARTS, Suit.DIAMONDS, Suit.CLUBS, Suit.SPADES

def check(name, got, exp):
    ok = got == exp
    print(f"  [{'OK ' if ok else 'FAIL'}] {name}: got={got} exp={exp}")
    assert ok, name

print("== Оценка комбинаций ==")
check("пара", evaluate([C(5,H),C(5,D),C(9,S)])[0], HandType.PAIR)
check("две пары", evaluate([C(5,H),C(5,D),C(9,S),C(9,C if False else Cl)])[0], HandType.TWO_PAIR)
check("тройка", evaluate([C(7,H),C(7,D),C(7,S)])[0], HandType.THREE_KIND)
check("стрит", evaluate([C(5,H),C(6,D),C(7,S),C(8,Cl),C(9,H)])[0], HandType.STRAIGHT)
check("колесо A2345", evaluate([C(14,H),C(2,D),C(3,S),C(4,Cl),C(5,H)])[0], HandType.STRAIGHT)
check("флеш", evaluate([C(2,H),C(6,H),C(7,H),C(10,H),C(13,H)])[0], HandType.FLUSH)
check("фулл-хаус", evaluate([C(8,H),C(8,D),C(8,S),C(3,Cl),C(3,H)])[0], HandType.FULL_HOUSE)
check("каре", evaluate([C(9,H),C(9,D),C(9,S),C(9,Cl),C(2,H)])[0], HandType.FOUR_KIND)
check("стрит-флеш", evaluate([C(5,H),C(6,H),C(7,H),C(8,H),C(9,H)])[0], HandType.STRAIGHT_FLUSH)
check("старшая карта", evaluate([C(2,H),C(7,D),C(13,S)])[0], HandType.HIGH_CARD)
# скорящиеся карты пары = 2 шт
_, sc = evaluate([C(5,H),C(5,D),C(9,S)])
check("скорятся 2 карты пары", len(sc), 2)

print("\n== Базовый скоринг (без джокеров) ==")
run = PlayerRun(1, "T")
# пара пятёрок: база 10чип/2mult + чипы карт (5+5)=10 -> (10+10)*2=40
r = score_hand([C(5,H),C(5,D)], run)
check("пара 5-5 = 40", r.total, 40)
# флеш (не стрит): база 35/4 + чипы (2+3+4+5+7)=21 -> (35+21)*4=224
r = score_hand([C(2,H),C(3,H),C(4,H),C(5,H),C(7,H)], run)
check("флеш = 224", r.total, 224)

print("\n== Уровни комбинаций (планеты) ==")
run2 = PlayerRun(2, "T")
run2.level_up("mercury")  # пара -> уровень 2: +15чип/+1mult => база 25/3
r = score_hand([C(5,H),C(5,D)], run2)
check("пара ур.2 = (25+10)*3=105", r.total, 105)

print("\n== Джокеры ==")
run3 = PlayerRun(3, "T"); run3.add_joker("joker")  # +4 mult
r = score_hand([C(5,H),C(5,D)], run3)
check("пара + Джокер(+4mult) = (20)*(2+4)=120", r.total, 120)

run4 = PlayerRun(4, "T"); run4.add_joker("duo")  # x2 mult если пара
r = score_hand([C(5,H),C(5,D)], run4)
check("пара + Дуэт(x2) = 20*(2*2)=80", r.total, 80)

# порядок: сначала +mult, потом xmult
run5 = PlayerRun(5, "T"); run5.add_joker("joker"); run5.add_joker("duo")
r = score_hand([C(5,H),C(5,D)], run5)
check("пара +4 затем x2 = 20*((2+4)*2)=240", r.total, 240)

run6 = PlayerRun(6, "T"); run6.add_joker("scary")  # +30 чип за фигуру
r = score_hand([C(13,H),C(13,D)], run6)  # пара королей: чипы (10+10)+база10=30, +60 = 90; *2=180
check("пара K + Страшная рожа = 180", r.total, 180)

print("\n== Модификаторы ==")
run7 = PlayerRun(7, "T")
club_mod = next(m for m in PVP_MODIFIERS if m.id == "club")
# трефовая пара дебаффнута -> 0 чипов карт, но комбинация ещё пара: (10+0)*2=20
r = score_hand([C(5,Cl),C(5,Cl if False else Cl)], run7, club_mod)
# обе трефы -> дебафф
r = score_hand([C(5,Cl),C(5,S)], run7, club_mod)  # одна трефа дебаффнута
check("пара с дебаффом трефы (одна треф) = (10+5)*2=30", r.total, 30)
flint = next(m for m in PVP_MODIFIERS if m.id == "flint")
r = score_hand([C(5,H),C(5,D)], run7, flint)  # база пополам:5чип/1mult => (5+10)*1=15
check("пара при Кремне = 15", r.total, 15)

print("\n== PvP-резолв: худший теряет жизнь ==")
m = Match(chat_id=-1, host_id=1, rng=random.Random(42))
for uid in (1,2,3):
    m.add_player(uid, f"P{uid}")
m.start_ante(); m.open_pvp()
m.pvp_scores = {1: 500, 2: 100, 3: 300}
res = m.resolve_pvp()
check("худший = P2", res["losers"][0].user_id, 2)
check("у P2 осталось 2 жизни", m.players[2].lives, 2)
check("у P1 3 жизни", m.players[1].lives, 3)
check("анте выросло до 2", m.ante, 2)

print("\n== PvP: победа последнего выжившего ==")
m2 = Match(chat_id=-1, host_id=1, rng=random.Random(1))
for uid in (1,2):
    m2.add_player(uid, f"P{uid}")
m2.players[2].lives = 1
m2.start_ante(); m2.open_pvp()
m2.pvp_scores = {1: 1000, 2: 50}
res = m2.resolve_pvp()
check("игра завершена", res["finished"], True)
check("победитель P1", res["winner"].user_id, 1)

print("\nВСЕ ТЕСТЫ ПРОЙДЕНЫ ✅")