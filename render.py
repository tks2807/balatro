"""Рендер карт и таблицы результатов PvP через Pillow.
Тёмно-фэнтезийная палитра. Без внешних шрифтов (fallback на дефолтный)."""
from __future__ import annotations
import io
from PIL import Image, ImageDraw, ImageFont

from cards import Card, Suit

# палитра
BG = (18, 14, 22)
CARD_BG = (236, 230, 220)
CARD_EDGE = (40, 30, 45)
RED = (170, 40, 50)
BLACK = (30, 26, 32)
GOLD = (200, 165, 90)
TEXT = (225, 218, 230)
DIM = (130, 120, 140)
DEBUFF = (90, 80, 95)

CW, CH = 90, 130   # размер карты
PAD = 14


def _font(size: int):
    # ищем шрифт с символами мастей ♠♥♦♣ на всех ОС (Windows/Mac/Linux)
    candidates = [
        r"C:\Windows\Fonts\arialbd.ttf",
        r"C:\Windows\Fonts\arial.ttf",
        r"C:\Windows\Fonts\seguisym.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/Library/Fonts/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "DejaVuSans-Bold.ttf",
        "arial.ttf",
    ]
    for path in candidates:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _suit_color(suit: Suit) -> tuple:
    return RED if suit in (Suit.HEARTS, Suit.DIAMONDS) else BLACK


def _draw_card(d: ImageDraw.ImageDraw, x: int, y: int, card: Card,
               debuffed: bool = False):
    bg = DEBUFF if debuffed else CARD_BG
    d.rounded_rectangle([x, y, x + CW, y + CH], radius=10, fill=bg,
                        outline=CARD_EDGE, width=3)
    col = (60, 55, 65) if debuffed else _suit_color(card.suit)
    f_rank = _font(26)
    f_suit = _font(40)
    d.text((x + 8, y + 6), card.name, font=f_rank, fill=col)
    sym = card.suit.symbol
    bbox = d.textbbox((0, 0), sym, font=f_suit)
    sw = bbox[2] - bbox[0]
    d.text((x + (CW - sw) // 2, y + CH // 2 - 28), sym, font=f_suit, fill=col)
    if debuffed:
        d.line([x + 6, y + 6, x + CW - 6, y + CH - 6], fill=(150, 40, 40), width=4)
    # полоса с улучшением/эдишеном внизу карты
    from cards import ENHANCEMENTS, EDITIONS
    tag = ""
    band = None
    if card.enhancement:
        nm = ENHANCEMENTS[card.enhancement][0]
        tag = nm
        band = {"steel": (110, 110, 120), "gold": (190, 160, 60),
                "glass": (90, 150, 180), "bonus": (70, 110, 180),
                "mult": (180, 70, 70), "wild": (150, 90, 170)}.get(
                    card.enhancement, (90, 80, 95))
    if card.edition:
        tag = (tag + "·" if tag else "") + EDITIONS[card.edition][0]
        band = band or (150, 120, 60)
    if getattr(card, "seal", ""):
        from cards import SEALS
        tag = (tag + "·" if tag else "") + SEALS[card.seal][0].split()[0]
        band = band or (120, 70, 130)
    if tag and not debuffed:
        d.rectangle([x, y + CH - 22, x + CW, y + CH], fill=band)
        f_tag = _font(13)
        bb = d.textbbox((0, 0), tag, font=f_tag)
        tw = bb[2] - bb[0]
        d.text((x + (CW - tw) // 2, y + CH - 20), tag, font=f_tag, fill=(245, 240, 235))


def render_hand(cards: list[Card], title: str = "",
                debuffed_suit: Suit | None = None) -> bytes:
    n = max(1, len(cards))
    W = PAD * 2 + n * CW + (n - 1) * 10
    th = 40 if title else 0
    H = PAD * 2 + CH + th
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    if title:
        d.text((PAD, 8), title, font=_font(24), fill=GOLD)
    x = PAD
    for c in cards:
        deb = debuffed_suit is not None and c.suit == debuffed_suit
        _draw_card(d, x, PAD + th, c, debuffed=deb)
        x += CW + 10
    return _to_png(img)


def render_pvp_results(rows: list[dict], ante: int, modifier_name: str) -> bytes:
    """rows: [{name, score, lives, lost, eliminated}], отсортировано по очкам убыв."""
    W = 720
    row_h = 64
    head_h = 110
    H = head_h + row_h * len(rows) + PAD
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.text((PAD, 14), f"⚔️ PvP-РАУНД · Анте {ante}", font=_font(30), fill=GOLD)
    d.text((PAD, 56), f"Модификатор: {modifier_name}", font=_font(20), fill=DIM)
    d.line([PAD, head_h - 8, W - PAD, head_h - 8], fill=(60, 50, 65), width=2)

    medals = ["🥇", "🥈", "🥉"]
    y = head_h
    for i, r in enumerate(rows):
        bar = (34, 24, 30) if r.get("lost") else (24, 22, 30)
        d.rounded_rectangle([PAD, y, W - PAD, y + row_h - 8], radius=8, fill=bar)
        place = medals[i] if i < 3 else f"{i+1}."
        d.text((PAD + 12, y + 14), place, font=_font(26), fill=TEXT)
        name = r["name"]
        if r.get("eliminated"):
            name += "  ☠️ выбыл"
        elif r.get("lost"):
            name += "  −1 ❤️"
        d.text((PAD + 70, y + 16), name, font=_font(24),
               fill=(220, 130, 130) if r.get("lost") else TEXT)
        hearts = "❤️" * max(0, r["lives"]) + "🖤" * max(0, 3 - r["lives"])
        d.text((W - 330, y + 16), hearts, font=_font(22), fill=TEXT)
        sc = f"{r['score']:,}".replace(",", " ")
        d.text((W - 150, y + 16), sc, font=_font(24), fill=GOLD)
        y += row_h
    return _to_png(img)


def _to_png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
