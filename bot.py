"""Телеграм-бот: Balatro-PvP для групповых чатов.

Поток:
  /newgame (группа) -> лобби -> старт ->
  каждому в ЛС соло-блайнд (PvE) -> магазин ->
  в группе кнопка «PvP-раунд: присоединиться» -> игрок жмёт -> играет в ЛС ->
  когда все живые сдали очки -> худший теряет 1 жизнь, картинка в группу ->
  следующее анте или победа последнего выжившего.

Запуск:  BOT_TOKEN=xxx python3 bot.py
"""
from __future__ import annotations
import os
import asyncio
import random
import logging
from io import BytesIO

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup, InputFile,
)
from telegram.error import TimedOut, NetworkError, RetryAfter
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler, ContextTypes,
)

from state import (
    Match, Phase, PlayerRun, RoundState, new_round, pve_threshold,
    HANDS_PER_ROUND, DISCARDS_PER_ROUND,
)
from modifiers import NONE
from scoring import score_hand, PLANETS
from shop import generate_shop, reroll, Shop
from jokers import JOKERS_BY_ID
from poker import HAND_NAMES_RU
from render import render_hand, render_pvp_results

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("balatro")

# реестры (в памяти; для продакшна вынести в БД/redis)
MATCHES: dict[int, Match] = {}        # chat_id -> Match
USER_MATCH: dict[int, int] = {}       # user_id -> chat_id

MAX_SELECT = 5


# ───────────────────────── вспомогательное ─────────────────────────
def match_of(uid: int) -> Match | None:
    cid = USER_MATCH.get(uid)
    return MATCHES.get(cid) if cid is not None else None


def lives_str(n: int) -> str:
    return "❤️" * max(0, n) + "🖤" * max(0, 3 - n)


def joker_label(j) -> str:
    from cards import EDITIONS
    return j.name + (f" {EDITIONS[j.edition][1]}" if j.edition else "")


def levels_str(run: PlayerRun) -> str:
    """Текущие прокачанные уровни комбинаций (>1)."""
    ups = [(HAND_NAMES_RU[ht], lvl) for ht, lvl in run.hand_levels.items() if lvl > 1]
    if not ups:
        return ""
    ups.sort(key=lambda x: -x[1])
    return "📈 Уровни: " + ", ".join(f"{n} ур.{l}" for n, l in ups)


def round_text(rs: RoundState, run: PlayerRun) -> str:
    if rs.is_pvp:
        head = "⚔️ PvP-РАУНД"
    else:
        from state import BLIND_NAMES
        head = "🎯 " + BLIND_NAMES.get(rs.blind, "Соло-блайнд")
    lines = [f"<b>{head}</b>"]
    if rs.is_pvp and rs.modifier is not NONE:
        lines.append(f"🩸 <i>{rs.modifier.name}</i> — {rs.modifier.desc}")
    if rs.target:
        lines.append(f"Счёт: <b>{rs.score}</b> / нужно <b>{rs.target}</b>")
    else:
        lines.append(f"Накоплено очков: <b>{rs.score}</b>")
    lines.append(f"🎴 Рук: {rs.hands_left}   🗑 Сбросов: {rs.discards_left}")
    if run.jokers:
        lines.append("🃏 " + " | ".join(joker_label(j) for j in run.jokers))
    lv = levels_str(run)
    if lv:
        lines.append(lv)
    sel = len(rs.selected)
    lines.append(f"\nВыбрано: {sel}/5. Тапай карты, затем «Разыграть» или «Сбросить».")
    return "\n".join(lines)


def round_keyboard(rs: RoundState) -> InlineKeyboardMarkup:
    rows, row = [], []
    for i, c in enumerate(rs.hand):
        mark = "✅" if i in rs.selected else "▫️"
        row.append(InlineKeyboardButton(f"{mark}{c}", callback_data=f"t:{i}"))
        if len(row) == 4:
            rows.append(row); row = []
    if row:
        rows.append(row)
    rows.append([
        InlineKeyboardButton("🎴 Разыграть", callback_data="play"),
        InlineKeyboardButton("🗑 Сбросить", callback_data="disc"),
    ])
    return InlineKeyboardMarkup(rows)


def sell_value(j) -> int:
    v = max(1, j.cost // 2)
    if j.edition:
        v += 1
    return v


def shop_text(run: PlayerRun, shop: Shop) -> str:
    lines = [f"<b>🛒 Магазин</b>   💰 ${run.money}",
             f"❤️ {lives_str(run.lives)}", ""]
    for i, it in enumerate(shop.items):
        lines.append(f"<b>{i+1}.</b> {it.name} — <b>${it.cost}</b>\n    <i>{it.desc}</i>")
    lines.append("")
    if run.jokers:
        lines.append(f"🃏 <b>Твои джокеры</b> ({len(run.jokers)}/{run.joker_slots()}, слева направо — порядок подсчёта):")
        for i, j in enumerate(run.jokers):
            lines.append(f"  <b>{i+1}.</b> {joker_label(j)} — <i>{j.desc}</i>")
    else:
        lines.append("🃏 Джокеров пока нет.")
    lv = levels_str(run)
    if lv:
        lines.append(lv)
    if run.vouchers:
        from vouchers import VOUCHERS_BY_ID
        names = [VOUCHERS_BY_ID[v].name for v in run.vouchers if v in VOUCHERS_BY_ID]
        lines.append("🎟 Ваучеры: " + ", ".join(names))
    return "\n".join(lines)


def shop_keyboard(run: PlayerRun, shop: Shop) -> InlineKeyboardMarkup:
    rows = []
    for i, it in enumerate(shop.items):
        afford = _can_afford(run, it.cost)
        label = f"Купить {i+1} (${it.cost})" if afford else f"🔒 {it.name}"
        rows.append([InlineKeyboardButton(label, callback_data=f"buy:{i}")])
    # управление джокерами: продать и (для не-первого) сдвинуть влево
    for i, j in enumerate(run.jokers):
        row = [InlineKeyboardButton(
            f"💸 Продать {i+1} (+${sell_value(j)})", callback_data=f"sell:{i}")]
        if i > 0:
            row.append(InlineKeyboardButton("◀", callback_data=f"mvL:{i}"))
        rows.append(row)
    rows.append([
        InlineKeyboardButton(f"🎲 Реролл (${shop.reroll_cost})", callback_data="reroll"),
        InlineKeyboardButton("➡️ Дальше", callback_data="leave"),
    ])
    return InlineKeyboardMarkup(rows)


# ───────────────────────── команды ─────────────────────────
async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_html(
        "🃏 <b>BALATRO-PvP</b>\n\n"
        "Покерный движок-билдер для групповых чатов.\n"
        "• Соло-блайнды и магазин — здесь, в ЛС.\n"
        "• PvP-раунд — в группе: худший по очкам теряет жизнь.\n"
        "• 3 жизни, последний выживший побеждает.\n\n"
        "В <b>групповом чате</b> напиши /newgame, чтобы создать матч.\n"
        "Команда /jokers — посмотреть своих джокеров и что они делают.\n"
        "Важно: каждый участник должен один раз нажать /start здесь, "
        "иначе бот не сможет писать ему в ЛС."
    )


async def cmd_jokers(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Показывает твоих джокеров и что они делают (в ЛС)."""
    uid = update.effective_user.id
    m = match_of(uid)
    if not m or uid not in m.players:
        return await update.message.reply_text("Ты не в активном матче.")
    run = m.players[uid]
    if not run.jokers:
        return await update.message.reply_text("У тебя пока нет джокеров.")
    lines = ["🃏 <b>Твои джокеры</b> (порядок = очередность подсчёта):"]
    for i, j in enumerate(run.jokers):
        lines.append(f"<b>{i+1}.</b> {joker_label(j)}\n    <i>{j.desc}</i>")
    lv = levels_str(run)
    if lv:
        lines.append("\n" + lv)
    await update.message.reply_html("\n".join(lines))


async def cmd_newgame(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    if chat.type not in ("group", "supergroup"):
        await update.message.reply_text("Эту команду нужно вызывать в групповом чате.")
        return
    if chat.id in MATCHES and MATCHES[chat.id].phase != Phase.FINISHED:
        await update.message.reply_text("Матч в этом чате уже идёт.")
        return
    host = update.effective_user
    m = Match(chat_id=chat.id, host_id=host.id, rng=random.Random())
    MATCHES[chat.id] = m
    m.add_player(host.id, host.first_name)
    USER_MATCH[host.id] = chat.id
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("✋ Присоединиться", callback_data="join")],
        [InlineKeyboardButton("▶️ Начать (хост)", callback_data="begin")],
    ])
    await update.message.reply_html(
        f"🃏 <b>Новый матч BALATRO-PvP</b>\n\nХост: {host.first_name}\n"
        f"Игроки: {host.first_name}\n\n"
        "Жмите «Присоединиться». Не забудьте нажать /start в ЛС бота!",
        reply_markup=kb,
    )


# ───────────────────────── колбэки ─────────────────────────
async def on_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    data = q.data
    uid = q.from_user.id

    if data == "join":
        return await cb_join(q, ctx)
    if data == "begin":
        return await cb_begin(q, ctx)
    if data == "pvpjoin":
        return await cb_pvpjoin(q, ctx)
    if data.startswith("t:"):
        return await cb_toggle(q, ctx, int(data[2:]))
    if data == "play":
        return await cb_play(q, ctx)
    if data == "disc":
        return await cb_discard(q, ctx)
    if data.startswith("buy:"):
        return await cb_buy(q, ctx, int(data[4:]))
    if data.startswith("pick:"):
        return await cb_pick(q, ctx, int(data[5:]))
    if data == "reroll":
        return await cb_reroll(q, ctx)
    if data.startswith("mvL:"):
        return await cb_move_joker(q, ctx, int(data[4:]))
    if data.startswith("sell:"):
        return await cb_sell_joker(q, ctx, int(data[5:]))
    if data == "leave":
        return await cb_leave_shop(q, ctx)
    await q.answer()


async def cb_join(q, ctx):
    m = MATCHES.get(q.message.chat.id)
    if not m or m.phase != Phase.LOBBY:
        return await q.answer("Лобби уже закрыто.", show_alert=True)
    u = q.from_user
    if m.add_player(u.id, u.first_name):
        USER_MATCH[u.id] = m.chat_id
        names = ", ".join(p.name for p in m.players.values())
        await q.answer("Ты в игре!")
        await q.edit_message_text(
            f"🃏 <b>Матч BALATRO-PvP</b>\n\nИгроки: {names}\n\n"
            "Жмите «Присоединиться». Не забудьте /start в ЛС бота!",
            parse_mode="HTML", reply_markup=q.message.reply_markup)
    else:
        await q.answer("Ты уже в игре.")


async def cb_begin(q, ctx):
    m = MATCHES.get(q.message.chat.id)
    if not m or m.phase != Phase.LOBBY:
        return await q.answer()
    if q.from_user.id != m.host_id:
        return await q.answer("Только хост может начать.", show_alert=True)
    if len(m.players) < 2:
        return await q.answer("Нужно минимум 2 игрока.", show_alert=True)
    m.start_ante()
    await q.edit_message_text(
        f"🃏 Матч начался! Анте {m.ante}.\n"
        "Каждому отправлен соло-блайнд в ЛС. Играйте в личке с ботом.")
    # раздаём PvE-раунды в ЛС
    failed = []
    for p in m.alive():
        ok = await send_round(ctx, p.user_id, m)
        if not ok:
            failed.append(p.name)
    if failed:
        await ctx.bot.send_message(
            m.chat_id,
            "⚠️ Не смог написать в ЛС: " + ", ".join(failed) +
            ". Им нужно нажать /start в личке бота.")


async def send_round(ctx, uid: int, m: Match) -> bool:
    """Отправляет игроку сообщение-контроллер активного раунда в ЛС."""
    rs = m.rounds.get(uid)
    run = m.players[uid]
    if not rs:
        return False
    try:
        msg = await ctx.bot.send_message(
            uid, round_text(rs, run), parse_mode="HTML",
            reply_markup=round_keyboard(rs))
        # картинка руки
        await safe_photo(ctx, uid, render_hand(
            rs.hand, "Твоя рука",
            rs.modifier.debuffed_suit if rs.is_pvp else None))
        rs.control_chat_id = uid
        rs.control_msg_id = msg.message_id
        return True
    except Exception as e:
        log.warning("send_round to %s failed: %s", uid, e)
        return False


async def cb_toggle(q, ctx, idx: int):
    m = match_of(q.from_user.id)
    if not m:
        return await q.answer()
    rs = m.rounds.get(q.from_user.id)
    if not rs or idx >= len(rs.hand):
        return await q.answer()
    if idx in rs.selected:
        rs.selected.discard(idx)
    elif len(rs.selected) < MAX_SELECT:
        rs.selected.add(idx)
    else:
        return await q.answer("Максимум 5 карт.")
    run = m.players[q.from_user.id]
    await q.edit_message_text(round_text(rs, run), parse_mode="HTML",
                             reply_markup=round_keyboard(rs))


async def cb_play(q, ctx):
    uid = q.from_user.id
    m = match_of(uid)
    if not m:
        return await q.answer()
    rs = m.rounds.get(uid)
    run = m.players[uid]
    if not rs or rs.done:
        return await q.answer()
    n = len(rs.selected)
    if n == 0:
        return await q.answer("Выбери карты.")
    if n < rs.modifier.min_play_cards:
        return await q.answer(f"Нужно ровно {rs.modifier.min_play_cards} карт.")
    cards = rs.selected_cards()
    held = [c for i, c in enumerate(rs.hand) if i not in rs.selected]
    result = score_hand(cards, run, rs.modifier, rs.discards_left,
                        held=held, rng=m.rng, is_final=(rs.hands_left == 1),
                        round_hand_types=set(rs.hand_types_played))
    rs.hand_types_played.add(result.hand_type)
    run.hand_type_plays[result.hand_type] = run.hand_type_plays.get(result.hand_type, 0) + 1
    rs.score += result.total
    if result.money_earned:
        run.money += result.money_earned
    if result.shattered:
        rs.to_destroy.extend(result.shattered)
    rs.remove_selected()
    dropped = []
    if rs.modifier.discard_random and not any(j.id == "chicot" for j in run.jokers):
        dropped = rs.drop_random(rs.modifier.discard_random, m.rng)
    rs.hands_left -= 1
    await q.answer(f"{result.hand_name}: +{result.total}")
    # «замороженная» картинка сыгранной руки + полная разбивка подсчёта
    cap_lines = [f"<b>{result.hand_name}</b>"]
    cap_lines += result.breakdown or []
    cap_lines.append(f"= <b>{int(result.chips)} × {result.mult:g} = {result.total}</b>")
    if result.money_earned:
        cap_lines.append(f"💰 +${result.money_earned}")
    if result.shattered:
        cap_lines.append("🔷 Разбилось: " + ", ".join(str(c) for c in result.shattered))
    if dropped:
        cap_lines.append("🪝 Крюк сбросил: " + ", ".join(str(c) for c in dropped))
    cap = "\n".join(cap_lines)
    await safe_photo(ctx, uid, render_hand(cards, result.hand_name), caption=cap)
    await _after_action(q, ctx, m, rs, run)


async def cb_discard(q, ctx):
    uid = q.from_user.id
    m = match_of(uid)
    if not m:
        return await q.answer()
    rs = m.rounds.get(uid)
    run = m.players[uid]
    if not rs or rs.done:
        return await q.answer()
    if rs.discards_left <= 0:
        return await q.answer("Сбросов не осталось.")
    if not rs.selected:
        return await q.answer("Выбери карты для сброса.")
    purple = [c for c in rs.selected_cards() if c.seal == "purple"]
    if any(j.id == "faceless" for j in run.jokers):
        from poker import is_face as _isf
        from scoring import build_rules as _br
        if sum(1 for c in rs.selected_cards() if _isf(c, _br(run))) >= 3:
            run.money += 5
            await ctx.bot.send_message(uid, "🃏 Безликий: сброшено 3+ фигурные → +$5")
    run.cards_discarded += len(rs.selected)
    rs.remove_selected()
    rs.discards_left -= 1
    rs.deal()
    await q.answer("Сброшено.")
    if purple:
        from tarots import ALL_TAROTS, use_tarot
        notes = []
        for _ in purple:
            t = m.rng.choice(ALL_TAROTS)
            notes.append("🟪→🔮 " + use_tarot(t, run, m.rng))
        await ctx.bot.send_message(uid, "\n".join(notes))
    await q.edit_message_text(round_text(rs, run), parse_mode="HTML",
                             reply_markup=round_keyboard(rs))
    await safe_photo(ctx, uid, render_hand(
        rs.hand, "Новая рука",
        rs.modifier.debuffed_suit if rs.is_pvp else None))


async def _after_action(q, ctx, m: Match, rs: RoundState, run: PlayerRun):
    """После розыгрыша руки: проверяем конец раунда / продолжаем."""
    uid = run.user_id
    # PvE: побит порог?
    if not rs.is_pvp and rs.target and rs.score >= rs.target:
        rs.done = True; rs.won = True
        return await finish_pve(q, ctx, m, run, won=True)
    # руки кончились?
    if rs.hands_left <= 0:
        rs.done = True
        if rs.is_pvp:
            return await finish_pvp(q, ctx, m, run)
        return await finish_pve(q, ctx, m, run, won=rs.score >= rs.target)
    # продолжаем — обновляем контроллер
    rs.deal()
    await ctx.bot.edit_message_text(
        chat_id=uid, message_id=rs.control_msg_id,
        text=round_text(rs, run), parse_mode="HTML",
        reply_markup=round_keyboard(rs))
    await safe_photo(ctx, uid, render_hand(
        rs.hand, "Рука",
        rs.modifier.debuffed_suit if rs.is_pvp else None))


# ───────────────────────── завершение PvE ─────────────────────────
async def _round_end_effects(ctx, m: Match, run: PlayerRun):
    """Золотые карты в руке -> деньги; стеклянные из to_destroy -> вон из колоды."""
    uid = run.user_id
    rs = m.rounds.get(uid)
    if not rs:
        return
    notes = []
    gold = sum(1 for c in rs.hand if c.enhancement == "gold")
    if gold:
        run.money += 3 * gold
        notes.append(f"🟡 Золотые карты в руке: +${3 * gold}")
    blue = [c for c in rs.hand if c.seal == "blue"]
    if blue:
        from scoring import PLANETS
        for _ in blue:
            pid = m.rng.choice(list(PLANETS.keys()))
            run.level_up(pid)
        notes.append(f"🟦 Синяя печать: +{len(blue)} уровень(я) комбинаций.")
    for c in rs.to_destroy:
        if c in run.deck:
            run.deck.remove(c)
    if rs.to_destroy:
        notes.append(f"🔷 Разбитых карт убрано из колоды: {len(rs.to_destroy)}")
    # экономические джокеры (Золотой, Облако 9 и т.п.)
    for j in run.jokers:
        if j.eor:
            gain = j.eor(run)
            if gain:
                run.money += gain
                notes.append(f"🃏 {j.name}: +${gain}")
    if notes:
        await ctx.bot.send_message(uid, "\n".join(notes))


async def finish_pve(q, ctx, m: Match, run: PlayerRun, won: bool):
    uid = run.user_id
    await _round_end_effects(ctx, m, run)
    from state import BLIND_NAMES
    blind_name = BLIND_NAMES.get(m.rounds[uid].blind, "Блайнд")
    if won:
        # награда: база + проценты с денег (1 за каждые $5, макс 5)
        from vouchers import interest_cap
        cap = interest_cap(run.vouchers)
        reward = 4 + min(cap, run.money // 5)
        run.money += reward
        await ctx.bot.send_message(
            uid, f"✅ {blind_name} побит! +${reward} (всего ${run.money}).")
    else:
        rs = m.rounds.get(uid)
        bones = next((j for j in run.jokers if j.id == "mr_bones"), None)
        if bones and rs and rs.target and rs.score >= rs.target * 0.25:
            run.jokers.remove(bones)
            await ctx.bot.send_message(
                uid, f"💀 Мистер Кости спас тебя от смерти (и исчез)! {blind_name} зачтён.")
        else:
            run.lives -= 1
            await ctx.bot.send_message(
                uid, f"❌ {blind_name} не побит. −1 жизнь. {lives_str(run.lives)}")
            if run.lives <= 0:
                run.eliminated = True
                await ctx.bot.send_message(uid, "☠️ Ты выбыл из матча.")
                await ctx.bot.send_message(
                    m.chat_id, f"☠️ {run.name} выбыл, не пройдя {blind_name.lower()}.")
                return await check_pve_eliminations(ctx, m)
    # магазин
    m.shops[uid] = generate_shop(m.rng, run.owned_joker_ids(), run.vouchers)
    await ctx.bot.send_message(uid, shop_text(run, m.shops[uid]),
                               parse_mode="HTML",
                               reply_markup=shop_keyboard(run, m.shops[uid]))


async def check_pve_eliminations(ctx, m: Match):
    """Если после PvE остался один живой — победа."""
    if len(m.alive()) <= 1:
        m.phase = Phase.FINISHED
        w = m.alive()[0] if m.alive() else None
        if w:
            await ctx.bot.send_message(
                m.chat_id, f"🏆 Победитель: <b>{w.name}</b>!", parse_mode="HTML")


# ───────────────────────── магазин ─────────────────────────
def _debt_limit(run) -> int:
    return 20 if any(j.id == "credit_card" for j in run.jokers) else 0


def _can_afford(run, cost: int) -> bool:
    return run.money - cost >= -_debt_limit(run)


async def cb_buy(q, ctx, slot: int):
    uid = q.from_user.id
    m = match_of(uid)
    if not m:
        return await q.answer()
    run = m.players[uid]; shop = m.shops.get(uid)
    if not shop or slot >= len(shop.items):
        return await q.answer()
    it = shop.items[slot]
    if not _can_afford(run, it.cost):
        return await q.answer("Недостаточно денег.")
    # бустер-пак: списываем деньги и открываем выбор
    if it.kind == "pack":
        from shop import generate_pack_options
        run.money -= it.cost
        shop.items.pop(slot)
        opts = generate_pack_options(it.ref, m.rng, run.owned_joker_ids())
        m.pending_pack[uid] = opts
        await q.answer(f"Открыт {it.name}")
        return await q.edit_message_text(
            pack_text(it.name, opts, run), parse_mode="HTML",
            reply_markup=pack_keyboard(opts))
    tarot_result = None
    if it.kind == "joker":
        if not run.add_joker(it.ref, edition=it.edition):
            return await q.answer(f"Уже есть этот джокер или слот занят (макс {run.joker_slots()}).")
    elif it.kind == "planet":
        run.level_up(it.ref)
    elif it.kind == "tarot":
        from tarots import TAROTS_BY_ID, use_tarot
        tarot_result = use_tarot(TAROTS_BY_ID[it.ref], run, m.rng)
    elif it.kind == "voucher":
        run.vouchers.add(it.ref)
        tarot_result = f"🎟 Ваучер активирован: {it.name}"
    run.money -= it.cost
    shop.items.pop(slot)
    await q.answer(f"Куплено: {it.name}")
    if tarot_result:
        await ctx.bot.send_message(uid, f"🔮 {tarot_result}")
    await q.edit_message_text(shop_text(run, shop), parse_mode="HTML",
                             reply_markup=shop_keyboard(run, shop))


def pack_text(pack_name: str, opts, run: PlayerRun) -> str:
    lines = [f"<b>{pack_name}</b> — 💰 ${run.money}", "Выбери одну:"]
    for i, o in enumerate(opts):
        lines.append(f"  <b>{i+1}.</b> {o.name}")
    return "\n".join(lines)


def pack_keyboard(opts) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(f"Взять {i+1}", callback_data=f"pick:{i}")]
            for i in range(len(opts))]
    rows.append([InlineKeyboardButton("Пропустить", callback_data="pick:-1")])
    return InlineKeyboardMarkup(rows)


async def cb_pick(q, ctx, idx: int):
    """Выбор карты из открытого бустер-пака."""
    uid = q.from_user.id
    m = match_of(uid)
    if not m:
        return await q.answer()
    run = m.players[uid]
    opts = m.pending_pack.get(uid)
    if not opts:
        return await q.answer()
    msg = "Пак пропущен."
    if idx >= 0 and idx < len(opts):
        o = opts[idx]
        if o.kind == "tarot":
            from tarots import TAROTS_BY_ID, use_tarot
            msg = "🔮 " + use_tarot(TAROTS_BY_ID[o.ref], run, m.rng)
        elif o.kind == "spectral":
            from spectrals import SPECTRALS_BY_ID, use_spectral
            msg = "👻 " + use_spectral(SPECTRALS_BY_ID[o.ref], run, m.rng)
        elif o.kind == "planet":
            run.level_up(o.ref)
            msg = f"🪐 Уровень комбинации повышен."
        elif o.kind == "joker":
            if run.add_joker(o.ref, edition=o.edition):
                msg = f"🃏 Получен джокер: {o.name}"
            else:
                msg = f"Нет места для джокера (макс {run.joker_slots()}) — карта пропала."
        elif o.kind == "card":
            from cards import Card, Suit
            suit = next(s for s in Suit if s.key == o.suit_key)
            run.deck.append(Card(o.rank, suit, o.enhancement, seal=o.seal))
            msg = f"🎴 В колоду добавлена карта (теперь {len(run.deck)})."
    m.pending_pack.pop(uid, None)
    await q.answer("Выбрано")
    shop = m.shops.get(uid)
    await q.edit_message_text(
        msg + "\n\n" + shop_text(run, shop), parse_mode="HTML",
        reply_markup=shop_keyboard(run, shop))


async def cb_reroll(q, ctx):
    uid = q.from_user.id
    m = match_of(uid)
    if not m:
        return await q.answer()
    run = m.players[uid]; shop = m.shops.get(uid)
    if not _can_afford(run, shop.reroll_cost):
        return await q.answer("Недостаточно денег на реролл.")
    run.money -= shop.reroll_cost
    run.rerolls_run += 1
    m.shops[uid] = reroll(shop, m.rng, run.owned_joker_ids(), run.vouchers)
    await q.answer("Реролл!")
    await q.edit_message_text(shop_text(run, m.shops[uid]), parse_mode="HTML",
                             reply_markup=shop_keyboard(run, m.shops[uid]))


async def cb_sell_joker(q, ctx, idx: int):
    """Продаёт джокера: возвращает половину цены и освобождает слот."""
    uid = q.from_user.id
    m = match_of(uid)
    if not m:
        return await q.answer()
    run = m.players[uid]
    if not (0 <= idx < len(run.jokers)):
        return await q.answer()
    j = run.jokers.pop(idx)
    gain = sell_value(j)
    run.money += gain
    run.cards_sold += 1
    await q.answer(f"Продан {j.name} (+${gain})")
    shop = m.shops.get(uid)
    await q.edit_message_text(shop_text(run, shop), parse_mode="HTML",
                             reply_markup=shop_keyboard(run, shop))


async def cb_move_joker(q, ctx, idx: int):
    """Сдвигает джокера на позицию idx на одну влево (меняет порядок подсчёта)."""
    uid = q.from_user.id
    m = match_of(uid)
    if not m:
        return await q.answer()
    run = m.players[uid]
    if 0 < idx < len(run.jokers):
        run.jokers[idx - 1], run.jokers[idx] = run.jokers[idx], run.jokers[idx - 1]
        await q.answer("Порядок изменён.")
        shop = m.shops.get(uid)
        await q.edit_message_text(shop_text(run, shop), parse_mode="HTML",
                                 reply_markup=shop_keyboard(run, shop))
    else:
        await q.answer()


async def cb_leave_shop(q, ctx):
    uid = q.from_user.id
    m = match_of(uid)
    if not m:
        return await q.answer()
    # магазин ПОСЛЕ PvP -> начинаем следующее анте лично для игрока
    if m.stage.get(uid) == "postshop":
        m.begin_player_ante(uid)
        await q.edit_message_text(
            f"➡️ Анте {m.ante}. 🔸 Малый блайнд отправлен в ЛС — играй!")
        await send_round(ctx, uid, m)
        return
    nxt = m.advance_stage(uid)
    if nxt == "big":
        await q.edit_message_text(
            "🔸 Малый блайнд пройден. Дальше — 🔶 Большой блайнд (играй в ЛС).")
        await send_round(ctx, uid, m)
        return
    # nxt == "pvp": оба блайнда пройдены
    await q.edit_message_text(
        "🔶 Большой блайнд пройден! Иди в группу и жми "
        "«PvP-раунд: присоединиться», когда будешь готов к битве. ⚔️")
    if not m.pvp_announced:
        if m.phase == Phase.PVE:
            m.open_pvp()
        m.pvp_announced = True
        await announce_pvp(ctx, m)


async def cmd_force(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Хост форсит разрешение PvP: не сдавшие очки получают 0 и рискуют жизнью."""
    chat = update.effective_chat
    m = MATCHES.get(chat.id)
    if not m or m.phase != Phase.PVP_OPEN:
        return await update.message.reply_text("Сейчас нечего форсить.")
    if update.effective_user.id != m.host_id:
        return await update.message.reply_text("Только хост может форсить раунд.")
    await update.message.reply_text("⏱ Форс-резолв PvP. Кто не сдал — 0 очков.")
    await resolve_pvp(ctx, m)


async def cmd_pvp(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Хост вручную открывает/перевыкладывает кнопку PvP-раунда в группе."""
    chat = update.effective_chat
    m = MATCHES.get(chat.id)
    if not m:
        return await update.message.reply_text("В этом чате нет активного матча.")
    if update.effective_user.id != m.host_id:
        return await update.message.reply_text("Только хост может открыть PvP-раунд.")
    if m.phase not in (Phase.PVE, Phase.PVP_OPEN):
        return await update.message.reply_text(
            "Сейчас PvP-раунд открыть нельзя (идёт другая фаза).")
    if m.phase == Phase.PVE:
        m.open_pvp()
    m.pvp_announced = True
    await announce_pvp(ctx, m)


async def announce_pvp(ctx, m: Match):
    kb = InlineKeyboardMarkup([[InlineKeyboardButton(
        "⚔️ PvP-раунд: присоединиться", callback_data="pvpjoin")]])
    try:
        await ctx.bot.send_message(
            m.chat_id,
            f"⚔️ <b>PvP-РАУНД · Анте {m.ante}</b>\n"
            f"🩸 Модификатор: <b>{m.pvp_modifier.name}</b>\n"
            f"<i>{m.pvp_modifier.desc}</i>\n\n"
            "Каждый жмёт кнопку и играет свой раунд в ЛС в своём темпе.\n"
            "Когда все сдадут очки — худший теряет 1 жизнь.",
            parse_mode="HTML", reply_markup=kb)
    except Exception as e:
        log.exception("announce_pvp: не удалось отправить в группу: %s", e)


# ───────────────────────── PvP ─────────────────────────
async def cb_pvpjoin(q, ctx):
    uid = q.from_user.id
    m = MATCHES.get(q.message.chat.id)
    if not m or m.phase != Phase.PVP_OPEN:
        return await q.answer("PvP-раунд сейчас недоступен.", show_alert=True)
    run = m.players.get(uid)
    if not run or run.eliminated:
        return await q.answer("Ты не в матче или выбыл.", show_alert=True)
    if uid in m.pvp_scores:
        return await q.answer("Ты уже сыграл этот раунд.", show_alert=True)
    if uid in m.pvp_joined and m.rounds.get(uid) and not m.rounds[uid].done:
        return await q.answer("Ты уже в раунде — играй в ЛС.", show_alert=True)
    rs = m.join_pvp(uid)
    if not rs:
        return await q.answer()
    await q.answer("Раунд отправлен тебе в ЛС.")
    ok = await send_round(ctx, uid, m)
    if not ok:
        await q.answer("Нажми /start в ЛС бота!", show_alert=True)


async def finish_pvp(q, ctx, m: Match, run: PlayerRun):
    uid = run.user_id
    await _round_end_effects(ctx, m, run)
    m.submit_pvp(uid, m.rounds[uid].score)
    await ctx.bot.send_message(
        uid, f"⚔️ Твой результат раунда: <b>{m.rounds[uid].score}</b> очков. "
        "Ждём остальных…", parse_mode="HTML")
    submitted = len(m.pvp_scores)
    total = len(m.alive())
    await ctx.bot.send_message(
        m.chat_id, f"✔️ {run.name} сдал очки ({submitted}/{total}).")
    if m.all_pvp_submitted():
        await resolve_pvp(ctx, m)


async def resolve_pvp(ctx, m: Match):
    played_ante = m.ante  # анте, который только что отыграли (до инкремента)
    res = m.resolve_pvp()
    ranked = sorted(m.players.values(),
                    key=lambda p: res["scores"].get(p.user_id, 0), reverse=True)
    loser_ids = {p.user_id for p in res["losers"]}
    rows = []
    for p in ranked:
        if p.user_id not in res["scores"] and p.eliminated:
            continue
        rows.append({
            "name": p.name,
            "score": res["scores"].get(p.user_id, 0),
            "lives": p.lives,
            "lost": p.user_id in loser_ids,
            "eliminated": p.eliminated,
        })
    img = render_pvp_results(rows, played_ante, m.pvp_modifier.name)
    losers_txt = ", ".join(p.name for p in res["losers"])
    cap = f"⚔️ Итоги PvP. Худший(е): <b>{losers_txt}</b> −1 ❤️"
    await safe_photo(ctx, m.chat_id, img, caption=cap)
    if res["finished"]:
        w = res["winner"]
        await ctx.bot.send_message(
            m.chat_id,
            f"🏆 <b>ПОБЕДА!</b> Последний выживший — <b>{w.name}</b>!"
            if w else "Матч окончен.", parse_mode="HTML")
        return
    # --- деньги за места + магазин после PvP ---
    m.reset_for_next_ante()
    survivors = [p for p in ranked if not p.eliminated]
    place_money = [8, 6, 5]
    summary = ["💰 <b>Награды за PvP-раунд:</b>"]
    for rank, p in enumerate(survivors):
        base = place_money[rank] if rank < len(place_money) else 4
        from vouchers import interest_cap
        interest = min(interest_cap(p.vouchers), max(0, p.money) // 5)
        reward = base + interest
        p.money += reward
        summary.append(f"  {rank+1}. {p.name}: +${reward} (всего ${p.money})")
    await ctx.bot.send_message(m.chat_id, "\n".join(summary), parse_mode="HTML")

    # каждому живому — магазин (этап postshop), затем он сам начнёт новое анте
    for p in survivors:
        m.stage[p.user_id] = "postshop"
        m.shops[p.user_id] = generate_shop(m.rng, p.owned_joker_ids(), p.vouchers)
        try:
            await ctx.bot.send_message(
                p.user_id, f"🛒 Магазин после PvP (впереди Анте {m.ante}).")
            await ctx.bot.send_message(
                p.user_id, shop_text(p, m.shops[p.user_id]), parse_mode="HTML",
                reply_markup=shop_keyboard(p, m.shops[p.user_id]))
        except Exception as e:
            log.warning("post-pvp shop to %s failed: %s", p.user_id, e)
    await ctx.bot.send_message(
        m.chat_id, f"➡️ Магазин открыт в ЛС. Дальше — Анте {m.ante}.")


# ───────────────────────── утилиты ─────────────────────────
def _png(data: bytes) -> InputFile:
    bio = BytesIO(data); bio.name = "card.png"
    return InputFile(bio)


async def safe_photo(ctx, chat_id, data: bytes, caption=None):
    """Отправка фото с ретраем на сетевые тайм-ауты."""
    for attempt in range(3):
        try:
            return await ctx.bot.send_photo(
                chat_id, photo=_png(data), caption=caption,
                parse_mode="HTML" if caption else None)
        except RetryAfter as e:
            await asyncio.sleep(getattr(e, "retry_after", 2) + 0.5)
        except (TimedOut, NetworkError) as e:
            log.warning("send_photo тайм-аут (попытка %d): %s", attempt + 1, e)
            await asyncio.sleep(1.5)
    log.error("Не удалось отправить фото в %s после 3 попыток", chat_id)
    return None


async def on_error(update, ctx):
    """Глобальный обработчик: сетевые тайм-ауты гасим тихо, остальное логируем."""
    err = ctx.error
    if isinstance(err, (TimedOut, NetworkError, RetryAfter)):
        log.warning("Сетевая ошибка, пропускаю: %s", err)
        return
    log.exception("Ошибка в обработчике: %s", err)


def main():
    token = os.environ.get("BOT_TOKEN")
    if not token:
        raise SystemExit("Задай переменную окружения BOT_TOKEN")
    # Python 3.14: run_polling() больше не создаёт event loop сам — создаём вручную
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        asyncio.set_event_loop(asyncio.new_event_loop())
    # увеличенные тайм-ауты: загрузка картинок карт бывает медленной
    app = (Application.builder().token(token)
           .connect_timeout(30).read_timeout(30).write_timeout(30)
           .pool_timeout(30).get_updates_read_timeout(40).build())
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("newgame", cmd_newgame))
    app.add_handler(CommandHandler("force", cmd_force))
    app.add_handler(CommandHandler("pvp", cmd_pvp))
    app.add_handler(CommandHandler("jokers", cmd_jokers))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_error_handler(on_error)
    log.info("Бот запущен.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()