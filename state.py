"""Состояние игрока (run) и матча (лобби, анте, разрешение PvP)."""
from __future__ import annotations
import random
from dataclasses import dataclass, field
from enum import Enum, auto

from cards import Deck, Card
from jokers import Joker, JOKERS_BY_ID
from poker import HandType
from scoring import PLANETS
from shop import Shop
from modifiers import Modifier, NONE

START_LIVES = 3
HAND_SIZE = 8
HANDS_PER_ROUND = 4
DISCARDS_PER_ROUND = 3
START_MONEY = 4

# пороги блайндов по анте (PvE). Малый = база, большой = 1.5×базы
def _base_chips(ante: int) -> int:
    return int(300 * (1.6 ** (ante - 1)))

def pve_threshold(ante: int, blind: str = "small") -> int:
    base = _base_chips(ante)
    return base if blind == "small" else int(base * 1.5)


BLIND_NAMES = {"small": "🔸 Малый блайнд", "big": "🔶 Большой блайнд"}


class Phase(Enum):
    LOBBY = auto()
    PVE = auto()        # соло-блайнды в ЛС (малый, затем большой)
    SHOP = auto()
    PVP_OPEN = auto()   # ждём, пока игроки нажмут «присоединиться» и сыграют
    RESOLVED = auto()
    FINISHED = auto()


@dataclass
class PlayerRun:
    """Постоянное состояние игрока на весь матч."""
    user_id: int
    name: str
    lives: int = START_LIVES
    money: int = START_MONEY
    jokers: list[Joker] = field(default_factory=list)
    hand_levels: dict[HandType, int] = field(default_factory=dict)
    eliminated: bool = False
    deck: list[Card] = field(default_factory=list)   # ПОСТОЯННАЯ колода (улучшения живут тут)
    hand_size_delta: int = 0   # постоянное изменение размера руки (Уиджа, Эктоплазма)
    tarots: list[str] = field(default_factory=list)  # инвентарь таро (id), макс 2
    vouchers: set = field(default_factory=set)       # купленные ваучеры (id)
    planets_used: int = 0       # для Созвездия
    tarots_used: int = 0        # для Гадалки
    cards_sold: int = 0         # для Костра
    rerolls_run: int = 0        # для Карты вспышки
    cards_discarded: int = 0    # для Йорика
    hand_type_plays: dict = field(default_factory=dict)  # сколько раз сыграна каждая рука

    def __post_init__(self):
        if not self.deck:
            from cards import fresh_deck
            self.deck = fresh_deck()

    def owned_joker_ids(self) -> set[str]:
        return {j.id for j in self.jokers}

    def joker_slots(self) -> int:
        from vouchers import extra_joker_slots
        base = 5 + extra_joker_slots(self.vouchers)
        base += sum(1 for j in self.jokers if j.edition == "negative")
        return base

    def add_joker(self, jid: str, edition: str = "") -> bool:
        showman = any(j.id == "showman" for j in self.jokers)
        if jid in self.owned_joker_ids() and not showman:
            return False
        if len(self.jokers) >= self.joker_slots() and edition != "negative":
            return False
        import dataclasses
        j = dataclasses.replace(JOKERS_BY_ID[jid])  # КОПИЯ, чтобы эдишн был личным
        j.edition = edition
        j.state = {}                                # свежее состояние растущего джокера
        self.jokers.append(j)
        return True

    def add_tarot(self, tid: str) -> bool:
        if len(self.tarots) >= 2:
            return False
        self.tarots.append(tid)
        return True

    def level_up(self, planet_id: str):
        _, ht = PLANETS[planet_id]
        self.hand_levels[ht] = self.hand_levels.get(ht, 1) + 1
        self.planets_used += 1


@dataclass
class RoundState:
    """Состояние одного активного раунда (PvE или PvP) для игрока."""
    deck: Deck
    modifier: Modifier
    hand: list[Card] = field(default_factory=list)
    selected: set[int] = field(default_factory=set)   # индексы в hand
    hands_left: int = HANDS_PER_ROUND
    discards_left: int = DISCARDS_PER_ROUND
    score: int = 0
    target: int = 0            # 0 для PvP (нет порога)
    is_pvp: bool = False
    done: bool = False
    won: bool = False          # для PvE: побит ли порог
    control_chat_id: int = 0   # привязка к сообщению-контроллеру в Telegram
    control_msg_id: int = 0
    blind: str = ""            # "small" | "big" (для подписи PvE-раунда)
    to_destroy: list = field(default_factory=list)  # стеклянные карты на уничтожение
    extra_hand_delta: int = 0  # постоянный сдвиг размера руки игрока (спектральные)
    hand_types_played: set = field(default_factory=set)  # типы рук, сыгранные в раунде

    def hand_size(self) -> int:
        return max(1, HAND_SIZE + self.modifier.hand_size_delta + self.extra_hand_delta)

    def max_hands(self) -> int:
        if self.modifier.max_hands_override is not None:
            return self.modifier.max_hands_override
        return HANDS_PER_ROUND

    def deal(self):
        need = self.hand_size() - len(self.hand)
        if need > 0:
            self.hand.extend(self.deck.draw(need))

    def selected_cards(self) -> list[Card]:
        return [self.hand[i] for i in sorted(self.selected)]

    def remove_selected(self):
        self.hand = [c for i, c in enumerate(self.hand) if i not in self.selected]
        self.selected.clear()

    def drop_random(self, n: int, rng) -> list:
        dropped = []
        for _ in range(min(n, len(self.hand))):
            dropped.append(self.hand.pop(rng.randrange(len(self.hand))))
        return dropped


def joker_round_mods(run) -> tuple[int, int, int]:
    """Доп. (руки, сбросы, размер_руки) от джокеров, влияющих на раунд."""
    ids = [j.id for j in run.jokers]
    dh = dd = dz = 0
    for jid in ids:
        if jid == "juggler": dz += 1
        elif jid == "drunkard": dd += 1
        elif jid == "troubadour": dz += 2; dh -= 1
        elif jid == "merry_andy": dd += 1; dz -= 1
        elif jid == "stuntman": dz -= 2
        elif jid == "turtle_bean": dz += run.jokers[ids.index("turtle_bean")].state.get("z", 5)
    return dh, dd, dz


def new_round(modifier: Modifier, is_pvp: bool, target: int, seed: int | None,
              deck_cards: list[Card] | None = None, extra_hand_delta: int = 0,
              extra_hands: int = 0, extra_discards: int = 0) -> RoundState:
    rs = RoundState(deck=Deck(cards=deck_cards, seed=seed), modifier=modifier,
                    is_pvp=is_pvp, target=target, extra_hand_delta=extra_hand_delta)
    rs.hands_left = rs.max_hands() + extra_hands
    rs.discards_left = DISCARDS_PER_ROUND + extra_discards
    rs.deal()
    return rs


@dataclass
class Match:
    chat_id: int
    host_id: int
    rng: random.Random
    players: dict[int, PlayerRun] = field(default_factory=dict)
    ante: int = 1
    phase: Phase = Phase.LOBBY
    pvp_modifier: Modifier = NONE
    pvp_joined: set[int] = field(default_factory=set)
    pvp_scores: dict[int, int] = field(default_factory=dict)
    # активные раунды игроков (PvE/PvP) и магазины
    rounds: dict[int, RoundState] = field(default_factory=dict)
    shops: dict[int, Shop] = field(default_factory=dict)
    pve_done: set[int] = field(default_factory=set)
    stage: dict[int, str] = field(default_factory=dict)  # uid -> "small"|"big"|"pvp"
    pvp_announced: bool = False
    pending_pack: dict = field(default_factory=dict)  # uid -> list[PackOption]

    # --- лобби ---
    def add_player(self, uid: int, name: str) -> bool:
        if self.phase != Phase.LOBBY or uid in self.players:
            return False
        self.players[uid] = PlayerRun(uid, name)
        return True

    def alive(self) -> list[PlayerRun]:
        return [p for p in self.players.values() if not p.eliminated]

    # --- анте ---
    def start_ante(self):
        self.phase = Phase.PVE
        self.pve_done.clear()
        self.pvp_joined.clear()
        self.pvp_scores.clear()
        self.rounds.clear()
        self.pvp_announced = False
        for p in self.alive():
            self.stage[p.user_id] = "small"
            self.rounds[p.user_id] = self._pve_round("small", p.user_id)

    def _pve_round(self, blind: str, uid: int) -> RoundState:
        from vouchers import extra_hands, extra_discards, extra_hand_size
        p = self.players[uid]
        jh, jd, jz = joker_round_mods(p)
        rs = new_round(NONE, is_pvp=False,
                       target=pve_threshold(self.ante, blind),
                       seed=self.rng.randint(0, 1_000_000),
                       deck_cards=p.deck,
                       extra_hand_delta=p.hand_size_delta + extra_hand_size(p.vouchers) + jz,
                       extra_hands=extra_hands(p.vouchers) + jh,
                       extra_discards=extra_discards(p.vouchers) + jd)
        rs.blind = blind
        return rs

    def advance_stage(self, uid: int) -> str:
        """small -> big -> pvp. Возвращает новый этап."""
        cur = self.stage.get(uid, "small")
        nxt = {"small": "big", "big": "pvp"}.get(cur, "pvp")
        self.stage[uid] = nxt
        if nxt == "big":
            self.rounds[uid] = self._pve_round("big", uid)
        elif nxt == "pvp":
            self.pve_done.add(uid)
        return nxt

    def reset_for_next_ante(self):
        """Сброс PvP-трекинга перед следующим анте (анте уже увеличен в resolve)."""
        self.pvp_joined.clear()
        self.pvp_scores.clear()
        self.pve_done.clear()
        self.pvp_announced = False

    def begin_player_ante(self, uid: int) -> RoundState:
        """Начать малый блайнд нового анте лично для игрока (свой темп)."""
        self.phase = Phase.PVE
        self.stage[uid] = "small"
        self.rounds[uid] = self._pve_round("small", uid)
        return self.rounds[uid]

    def open_pvp(self):
        self.phase = Phase.PVP_OPEN
        self.pvp_modifier = self._roll_pvp_modifier()

    def _roll_pvp_modifier(self) -> Modifier:
        from modifiers import pick_pvp_modifier
        return pick_pvp_modifier(self.ante, self.rng)

    def join_pvp(self, uid: int) -> RoundState | None:
        if uid not in self.players or self.players[uid].eliminated:
            return None
        if uid in self.pvp_joined:
            return self.rounds.get(uid)
        self.pvp_joined.add(uid)
        from vouchers import extra_hands, extra_discards, extra_hand_size
        p = self.players[uid]
        jh, jd, jz = joker_round_mods(p)
        rs = new_round(self.pvp_modifier, is_pvp=True, target=0,
                       seed=self.rng.randint(0, 1_000_000),
                       deck_cards=p.deck,
                       extra_hand_delta=p.hand_size_delta + extra_hand_size(p.vouchers) + jz,
                       extra_hands=extra_hands(p.vouchers) + jh,
                       extra_discards=extra_discards(p.vouchers) + jd)
        self.rounds[uid] = rs
        return rs

    def submit_pvp(self, uid: int, score: int):
        self.pvp_scores[uid] = score

    def all_pvp_submitted(self) -> bool:
        return all(p.user_id in self.pvp_scores for p in self.alive())

    def resolve_pvp(self) -> dict:
        """Худший по очкам теряет 1 жизнь. Возвращает сводку."""
        alive = self.alive()
        # игроки, не сдавшие очки (не присоединились / таймаут) = 0 очков
        for p in alive:
            self.pvp_scores.setdefault(p.user_id, 0)
        ranked = sorted(alive, key=lambda p: self.pvp_scores[p.user_id])
        worst_score = self.pvp_scores[ranked[0].user_id]
        losers = [p for p in alive if self.pvp_scores[p.user_id] == worst_score]

        for p in losers:
            p.lives -= 1
            if p.lives <= 0:
                p.eliminated = True

        self.phase = Phase.RESOLVED
        winner = None
        if len(self.alive()) <= 1:
            self.phase = Phase.FINISHED
            winner = self.alive()[0] if self.alive() else None
        else:
            self.ante += 1
        return {
            "ranked": ranked,
            "scores": dict(self.pvp_scores),
            "losers": losers,
            "winner": winner,
            "finished": self.phase == Phase.FINISHED,
        }
