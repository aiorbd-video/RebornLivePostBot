from functools import lru_cache
import gc
import io
import os
import re
import textwrap
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont


CARD_W = 1200
CARD_H = 675
MAX_SOURCE_PIXELS = 4096 * 4096

FONT_CANDIDATES_BOLD = (
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
)

FONT_CANDIDATES_REGULAR = (
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "C:/Windows/Fonts/arial.ttf",
)

FONT_CANDIDATES_MONO = (
    "/usr/share/fonts/truetype/jetbrains-mono/JetBrainsMono-Medium.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
)


@lru_cache(maxsize=16)
def _load_font(candidates: Tuple[str, ...], size: int) -> ImageFont.ImageFont:
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


@lru_cache(maxsize=1)
def _get_scrim_overlay() -> Image.Image:
    """Builds and caches a 1200x675 dark gradient scrim once using fast 1px strips (low CPU & RAM)."""
    strip_v = Image.new("RGBA", (1, CARD_H))
    px_v = strip_v.load()
    for y in range(CARD_H):
        t = y / CARD_H
        alpha = min(245, int(130 + 115 * (t ** 1.15)))
        px_v[0, y] = (10, 15, 28, alpha)
    scrim = strip_v.resize((CARD_W, CARD_H), Image.Resampling.BILINEAR)
    strip_v.close()

    strip_h = Image.new("RGBA", (CARD_W, 1))
    px_h = strip_h.load()
    half_w = CARD_W // 2
    for x in range(half_w):
        alpha = int(80 * (1 - x / half_w))
        px_h[x, 0] = (10, 15, 28, alpha)
    for x in range(half_w, CARD_W):
        px_h[x, 0] = (10, 15, 28, 0)
    scrim_h = strip_h.resize((CARD_W, CARD_H), Image.Resampling.BILINEAR)
    strip_h.close()

    combined = Image.alpha_composite(scrim, scrim_h)
    scrim.close()
    scrim_h.close()
    return combined


def _split_teams(title: str) -> Optional[Tuple[str, str, str]]:
    parts = re.split(r"\s*[—\-|]\s*", title, maxsplit=1)
    main_part = parts[0].strip()
    subtitle = parts[1].strip() if len(parts) > 1 else ""
    vs_split = re.split(r"\s+(?:vs\.?|v)\s+", main_part, flags=re.IGNORECASE)
    if len(vs_split) == 2 and vs_split[0].strip() and vs_split[1].strip():
        return vs_split[0].strip(), vs_split[1].strip(), subtitle
    return None


def _cover_crop_low_ram(raw_bytes: bytes, target_w: int, target_h: int) -> Optional[Image.Image]:
    """Decodes and downsamples source image aggressively to avoid large RGBA spikes in VPS RAM."""
    with Image.open(io.BytesIO(raw_bytes)) as src:
        if src.width * src.height > MAX_SOURCE_PIXELS:
            src.thumbnail((target_w * 2, target_h * 2), Image.Resampling.BILINEAR)
        elif src.format == "JPEG":
            try:
                src.draft("RGB", (target_w, target_h))
            except Exception:
                pass

        rgb = src.convert("RGBA")
        src_w, src_h = rgb.size
        scale = max(target_w / src_w, target_h / src_h)
        new_w, new_h = max(target_w, int(src_w * scale)), max(target_h, int(src_h * scale))
        resized = rgb.resize((new_w, new_h), Image.Resampling.BILINEAR)
        rgb.close()
        left = (new_w - target_w) // 2
        top = (new_h - target_h) // 2
        cropped = resized.crop((left, top, left + target_w, top + target_h))
        resized.close()
        return cropped


def render_match_card(match: Dict[str, Any], thumb_bytes: Optional[bytes] = None) -> io.BytesIO:
    """Renders a 1200x675 Webview-style broadcast match card JPEG in memory with strict RAM cleanup."""
    base: Optional[Image.Image] = None
    composited: Optional[Image.Image] = None
    final_rgb: Optional[Image.Image] = None
    try:
        base = Image.new("RGBA", (CARD_W, CARD_H), (15, 23, 42, 255))

        if thumb_bytes:
            try:
                bg = _cover_crop_low_ram(thumb_bytes, CARD_W, CARD_H)
                if bg is not None:
                    base.paste(bg, (0, 0))
                    bg.close()
            except Exception:
                pass

        composited = Image.alpha_composite(base, _get_scrim_overlay())
        base.close()
        base = None

        draw = ImageDraw.Draw(composited)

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

        draw.text((CARD_W - 240, 68), "REBORNLIVE", font=f_brand, fill=(45, 212, 191, 255))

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
        final_rgb = composited.convert("RGB")
        composited.close()
        composited = None
        final_rgb.save(out, format="JPEG", quality=86, optimize=True)
        out.seek(0)
        return out
    finally:
        for obj in (base, composited, final_rgb):
            if obj is not None:
                try:
                    obj.close()
                except Exception:
                    pass


def render_match_card_bytes(match: Dict[str, Any], thumb_bytes: Optional[bytes] = None) -> bytes:
    """Renders once to compressed JPEG bytes and immediately releases PIL buffers."""
    buf = render_match_card(match, thumb_bytes)
    try:
        return buf.getvalue()
    finally:
        buf.close()
        gc.collect()
