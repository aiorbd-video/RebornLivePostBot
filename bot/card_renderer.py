import io
import os
import re
import textwrap
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont


CARD_W = 1200
CARD_H = 675

FONT_CANDIDATES_BOLD = [
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]

FONT_CANDIDATES_REGULAR = [
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "C:/Windows/Fonts/arial.ttf",
]

FONT_CANDIDATES_MONO = [
    "/usr/share/fonts/truetype/jetbrains-mono/JetBrainsMono-Medium.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
]


def _load_font(candidates: List[str], size: int) -> ImageFont.ImageFont:
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _split_teams(title: str) -> Optional[Tuple[str, str, str]]:
    parts = re.split(r"\s*[—\-|]\s*", title, maxsplit=1)
    main_part = parts[0].strip()
    subtitle = parts[1].strip() if len(parts) > 1 else ""
    vs_split = re.split(r"\s+(?:vs\.?|v)\s+", main_part, flags=re.IGNORECASE)
    if len(vs_split) == 2 and vs_split[0].strip() and vs_split[1].strip():
        return vs_split[0].strip(), vs_split[1].strip(), subtitle
    return None


def _cover_crop(img: Image.Image, target_w: int, target_h: int) -> Image.Image:
    src_w, src_h = img.size
    scale = max(target_w / src_w, target_h / src_h)
    new_w, new_h = int(src_w * scale), int(src_h * scale)
    resized = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
    left = (new_w - target_w) // 2
    top = (new_h - target_h) // 2
    return resized.crop((left, top, left + target_w, top + target_h))


def render_match_card(match: Dict[str, Any], thumb_bytes: Optional[bytes] = None) -> io.BytesIO:
    """Renders a 1200x675 Webview-style broadcast match card PNG in memory."""
    base = Image.new("RGBA", (CARD_W, CARD_H), (15, 23, 42, 255))

    if thumb_bytes:
        try:
            bg = Image.open(io.BytesIO(thumb_bytes)).convert("RGBA")
            bg = _cover_crop(bg, CARD_W, CARD_H)
            base.paste(bg, (0, 0))
        except Exception:
            pass

    # Multi-stop dark gradient scrim for >7:1 text contrast
    scrim = Image.new("RGBA", (CARD_W, CARD_H), (0, 0, 0, 0))
    scrim_draw = ImageDraw.Draw(scrim)
    for y in range(CARD_H):
        t = y / CARD_H
        alpha = int(130 + 115 * (t ** 1.15))
        scrim_draw.line([(0, y), (CARD_W, y)], fill=(10, 15, 28, min(245, alpha)))
    for x in range(CARD_W // 2):
        alpha = int(80 * (1 - x / (CARD_W / 2)))
        scrim_draw.line([(x, 0), (x, CARD_H)], fill=(10, 15, 28, alpha))
    base = Image.alpha_composite(base, scrim)

    draw = ImageDraw.Draw(base)

    # Subtle inner border
    draw.rounded_rectangle(
        [24, 24, CARD_W - 24, CARD_H - 24],
        radius=20,
        outline=(255, 255, 255, 36),
        width=2,
    )

    f_badge = _load_font(FONT_CANDIDATES_BOLD, 22)
    f_kicker = _load_font(FONT_CANDIDATES_BOLD, 26)
    f_hero = _load_font(FONT_CANDIDATES_BOLD, 56)
    f_vs = _load_font(FONT_CANDIDATES_BOLD, 28)
    f_sub = _load_font(FONT_CANDIDATES_REGULAR, 26)
    f_mono = _load_font(FONT_CANDIDATES_MONO, 24)
    f_brand = _load_font(FONT_CANDIDATES_BOLD, 24)

    status = str(match.get("status", "upcoming")).lower()
    if status == "live":
        badge_bg = (220, 38, 38, 255)
        badge_text = "LIVE NOW"
    elif status == "upcoming":
        badge_bg = (217, 119, 6, 255)
        badge_text = "UPCOMING"
    else:
        badge_bg = (71, 85, 105, 255)
        badge_text = "ENDED"

    # Top row: Status pill + Sport + Brand
    draw.rounded_rectangle([60, 58, 228, 102], radius=8, fill=badge_bg)
    draw.text((82, 68), badge_text, font=f_badge, fill=(255, 255, 255, 255))

    category = str(match.get("category", "sports")).upper()
    draw.text((248, 68), category, font=f_badge, fill=(203, 213, 225, 255))

    brand_text = "REBORNLIVE"
    draw.text((CARD_W - 240, 68), brand_text, font=f_brand, fill=(45, 212, 191, 255))

    # Tournament kicker
    tournament = str(match.get("tournament", "Live Sports Broadcast"))
    draw.text((60, 178), tournament, font=f_kicker, fill=(45, 212, 191, 255))

    # Hero Teams or Match Title
    title = str(match.get("title", "Live Match"))
    teams = _split_teams(title)
    if teams:
        team_a, team_b, sub = teams
        draw.text((60, 232), team_a[:26], font=f_hero, fill=(255, 255, 255, 255))
        draw.rounded_rectangle([60, 308, 126, 350], radius=8, fill=(20, 184, 166, 230))
        draw.text((74, 314), "VS", font=f_vs, fill=(255, 255, 255, 255))
        draw.text((144, 306), team_b[:26], font=f_hero, fill=(241, 245, 249, 255))
        if sub:
            draw.text((60, 392), sub[:58], font=f_sub, fill=(203, 213, 225, 255))
    else:
        wrapped = textwrap.wrap(title, width=30)[:2]
        y_pos = 238
        for line in wrapped:
            draw.text((60, y_pos), line, font=f_hero, fill=(255, 255, 255, 255))
            y_pos += 70

    desc = str(match.get("description", "")).strip()
    if desc:
        draw.text((60, 456), desc[:72], font=f_sub, fill=(148, 163, 184, 255))

    # Bottom footer divider + BDT Time + Watch CTA
    draw.line([(60, 540), (CARD_W - 60, 540)], fill=(255, 255, 255, 45), width=2)
    bdt_time = str(match.get("bdt_time", ""))
    draw.text((60, 568), f"BDT: {bdt_time}", font=f_mono, fill=(226, 232, 240, 255))

    cta_label = "WATCH LIVE HD" if status == "live" else "MATCH STREAM"
    draw.rounded_rectangle([CARD_W - 300, 558, CARD_W - 60, 614], radius=10, fill=(15, 118, 110, 255))
    draw.text((CARD_W - 266, 573), cta_label, font=f_badge, fill=(255, 255, 255, 255))

    out = io.BytesIO()
    base.convert("RGB").save(out, format="JPEG", quality=92, optimize=True)
    out.seek(0)
    return out
