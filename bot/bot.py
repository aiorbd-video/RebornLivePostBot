import asyncio
import gc
import html
import io
import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import feedparser
import httpx
import pytz
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from telegram import (
    BotCommand,
    BotCommandScopeChat,
    BotCommandScopeDefault,
    ChatMember,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    MenuButtonCommands,
    ReplyKeyboardMarkup,
    Update,
)
from telegram.constants import ChatAction, ParseMode
from telegram.error import BadRequest, Forbidden, TelegramError
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    ChatMemberHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

try:
    from card_renderer import render_match_card_bytes
    CARD_RENDERER_AVAILABLE = True
except Exception as card_import_exc:
    render_match_card_bytes = None  # type: ignore[assignment]
    CARD_RENDERER_AVAILABLE = False
    logging.getLogger("rebornlive_bot").warning("card_renderer unavailable (fallback mode): %s", card_import_exc)

load_dotenv()

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("rebornlive_bot")

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_IDS = {
    int(uid.strip())
    for uid in os.getenv("ADMIN_IDS", "").split(",")
    if uid.strip().isdigit()
}
RSS_BASE_URL = os.getenv("RSS_BASE_URL", "https://rebornlive.pages.dev").rstrip("/")
RSS_ALL_URL = os.getenv("RSS_ALL_URL", f"{RSS_BASE_URL}/rss.xml")
RSS_LIVE_URL = os.getenv("RSS_LIVE_URL", f"{RSS_BASE_URL}/rss-live.xml")
RSS_UPCOMING_URL = os.getenv("RSS_UPCOMING_URL", f"{RSS_BASE_URL}/rss-upcoming.xml")
FALLBACK_RSS_BASE_URL = os.getenv("FALLBACK_RSS_BASE_URL", os.getenv("APP_URL", "")).strip().rstrip("/")
POLL_INTERVAL = max(30, int(os.getenv("POLL_INTERVAL_SECONDS", "90")))
BDT_TZ = pytz.timezone("Asia/Dhaka")
STATE_FILE = Path(__file__).parent / "bot_state.json"
MAX_THUMB_BYTES = 4 * 1024 * 1024  # Cap remote thumbnail downloads at 4MB to protect VPS RAM
CARD_RENDER_SEMAPHORE = asyncio.Semaphore(1)  # Serialize Pillow renders so concurrent clicks never spike RAM
LAST_RSS_DIAGNOSTIC: Dict[str, str] = {"status": "ok", "detail": "", "url": ""}


def _is_valid_http_url(raw_url: Any) -> bool:
    u = str(raw_url or "").strip()
    if not u or any(ch.isspace() for ch in u):
        return False
    try:
        parsed = urlparse(u)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return False
        if parsed.netloc.lower() in ("t.me", "telegram.me") and not parsed.path.strip("/"):
            return False
        return True
    except Exception:
        return False


def _sanitize_url(raw_url: Any, fallback: str = "") -> str:
    if _is_valid_http_url(raw_url):
        return str(raw_url).strip()
    if _is_valid_http_url(fallback):
        return fallback.strip()
    return ""


def default_state() -> Dict[str, Any]:
    raw_growth_link = os.getenv("GROWTH_INVITE_LINK", "").strip()
    return {
        # Safe default: stay paused until admin explicitly enables via /autopost on or Admin button
        "auto_post": os.getenv("AUTO_POST_DEFAULT", "false").lower() in ("true", "1", "yes"),
        "use_webview_card": os.getenv("USE_WEBVIEW_CARD", "true").lower() in ("true", "1", "yes"),
        "rss_all_url": RSS_ALL_URL,
        "channels": [],
        "users": {},  # str(user_id) -> {"id": int, "name": str, "username": str, "joined_at": str}
        "posted": {},  # guid -> {"status": "upcoming"|"live", "posted_at": iso}
        "cached_matches": [],
        "ended_archive": [],
        "growth": {
            "enabled": _is_valid_http_url(raw_growth_link),
            "name": os.getenv("GROWTH_CHANNEL_NAME", "RebornLive Community"),
            "invite_link": raw_growth_link if _is_valid_http_url(raw_growth_link) else "",
            "button_label": os.getenv("GROWTH_BUTTON_LABEL", "Join Backup Channel"),
        },
        "total_posts_sent": 0,
        "total_ads_sent": 0,
    }


def load_state() -> Dict[str, Any]:
    if STATE_FILE.exists():
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                base = default_state()
                base.update(data)
                if not isinstance(base.get("users"), dict):
                    base["users"] = {}
                if not isinstance(base.get("cached_matches"), list):
                    base["cached_matches"] = []
                return base
        except Exception as exc:
            logger.warning("Failed to load bot_state.json: %s", exc)
    return default_state()


def save_state(state: Dict[str, Any]) -> None:
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)


STATE = load_state()


def is_admin(user_id: Optional[int]) -> bool:
    if not user_id:
        return False
    if not ADMIN_IDS:
        return True
    return user_id in ADMIN_IDS


def track_user(update: Update) -> None:
    user = update.effective_user
    if not user or user.is_bot:
        return
    users = STATE.setdefault("users", {})
    uid = str(user.id)
    now = datetime.now(BDT_TZ).isoformat()
    existing = users.get(uid)
    users[uid] = {
        "id": user.id,
        "name": user.full_name or "User",
        "username": f"@{user.username}" if user.username else "",
        "joined_at": existing.get("joined_at", now) if existing else now,
        "last_seen": now,
        "blocked": False,
    }
    save_state(STATE)


def clean_html(raw: str) -> str:
    if not raw:
        return ""
    return BeautifulSoup(raw, "html.parser").get_text(" ", strip=True)


def extract_thumbnail(entry: Any) -> str:
    enclosures = entry.get("enclosures") or []
    for enc in enclosures:
        href = enc.get("href") or enc.get("url")
        if href:
            return href
    media_content = entry.get("media_content") or []
    for media in media_content:
        if media.get("url"):
            return media["url"]
    media_thumb = entry.get("media_thumbnail") or []
    for thumb in media_thumb:
        if thumb.get("url"):
            return thumb["url"]
    desc = entry.get("summary") or entry.get("description") or ""
    if "<img" in desc:
        soup = BeautifulSoup(desc, "html.parser")
        img = soup.find("img")
        if img and img.get("src"):
            return img["src"]
    return ""


def detect_status(entry: Any) -> str:
    blob = " ".join([
        str(entry.get("title", "")),
        str(entry.get("status", "")),
        clean_html(str(entry.get("summary", ""))),
    ]).lower()
    if "live now" in blob or "🔴" in blob or "[live]" in blob or "status: live" in blob:
        return "live"
    if "ended" in blob or "finished" in blob or "full time" in blob:
        return "ended"
    return "upcoming"


def detect_category(entry: Any) -> str:
    cats = []
    for tag in entry.get("tags", []):
        if tag.get("term"):
            cats.append(str(tag["term"]).lower())
    blob = (" ".join(cats) + " " + str(entry.get("title", "")) + " " + str(entry.get("summary", ""))).lower()
    if "cricket" in blob or "ipl" in blob or "bpl" in blob or "t20" in blob or "odi" in blob or "test" in blob:
        return "cricket"
    if "football" in blob or "soccer" in blob or "premier league" in blob or "champions league" in blob or "la liga" in blob:
        return "football"
    if "basketball" in blob or "nba" in blob:
        return "basketball"
    if "tennis" in blob or "atp" in blob or "wta" in blob:
        return "tennis"
    return cats[0] if cats else "sports"


def sport_emoji(category: str) -> str:
    c = (category or "").lower()
    if "cricket" in c:
        return "🏏"
    if "football" in c or "soccer" in c:
        return "⚽"
    if "basketball" in c or "nba" in c:
        return "🏀"
    if "tennis" in c:
        return "🎾"
    if "motor" in c or "f1" in c:
        return "🏎"
    return "🏆"


def format_bdt(entry: Any) -> str:
    published_parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if published_parsed:
        dt_utc = datetime(*published_parsed[:6], tzinfo=pytz.utc)
        dt_bdt = dt_utc.astimezone(BDT_TZ)
        return dt_bdt.strftime("%d %b %Y, %I:%M %p BDT")
    return datetime.now(BDT_TZ).strftime("%d %b %Y, %I:%M %p BDT")


def _candidate_rss_urls(primary_url: str) -> List[str]:
    urls = [primary_url]
    if FALLBACK_RSS_BASE_URL and primary_url.startswith(RSS_BASE_URL):
        urls.append(primary_url.replace(RSS_BASE_URL, FALLBACK_RSS_BASE_URL, 1))
    return list(dict.fromkeys(u for u in urls if u))


async def fetch_rss_matches(url: Optional[str] = None) -> List[Dict[str, Any]]:
    primary_url = url or STATE.get("rss_all_url") or RSS_ALL_URL
    text = ""
    used_url = primary_url
    last_err = ""

    async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
        for candidate in _candidate_rss_urls(primary_url):
            used_url = candidate
            try:
                resp = await client.get(candidate)
                resp.raise_for_status()
                content_type = resp.headers.get("content-type", "").lower()
                body = resp.text
                if "<rss" not in body.lower() and "<feed" not in body.lower() and "html" in content_type:
                    last_err = f"RSS URL returned HTML instead of XML ({candidate})"
                    logger.warning(last_err)
                    continue
                text = body
                last_err = ""
                break
            except Exception as exc:
                last_err = f"{type(exc).__name__}: {exc}"
                logger.warning("RSS fetch failed for %s: %s", candidate, exc)

    if not text:
        LAST_RSS_DIAGNOSTIC.update({"status": "error", "detail": last_err or "Empty RSS response", "url": used_url})
        return []

    parsed = feedparser.parse(text)
    matches: List[Dict[str, Any]] = []
    for idx, entry in enumerate(parsed.entries):
        guid = entry.get("id") or entry.get("guid") or entry.get("link") or f"item-{idx}"
        title = clean_html(entry.get("title", "Untitled Match"))
        desc = clean_html(entry.get("summary", ""))
        tournament = entry.get("tournament") or entry.get("category") or "International Tournament"
        if not tournament and entry.get("tags"):
            tournament = entry["tags"][0].get("term", "Sports")
        match_link = _sanitize_url(entry.get("link"), RSS_BASE_URL) or RSS_BASE_URL
        matches.append({
            "guid": str(guid),
            "title": title,
            "tournament": str(tournament),
            "category": detect_category(entry),
            "status": detect_status(entry),
            "bdt_time": format_bdt(entry),
            "thumbnail": extract_thumbnail(entry),
            "link": match_link,
            "description": desc[:260],
        })

    LAST_RSS_DIAGNOSTIC.update({"status": "ok", "detail": f"{len(matches)} matches loaded", "url": used_url})

    if matches:
        STATE["cached_matches"] = matches[:30]

    active_guids = {m["guid"] for m in matches}
    existing_archive = {m["guid"]: m for m in STATE.get("ended_archive", [])}
    for guid, info in list(STATE.get("posted", {}).items()):
        if guid not in active_guids and guid not in existing_archive:
            existing_archive[guid] = {
                "guid": guid,
                "title": info.get("title", "Completed Match"),
                "tournament": info.get("tournament", "Recent Match"),
                "category": info.get("category", "sports"),
                "status": "ended",
                "bdt_time": info.get("bdt_time", ""),
                "thumbnail": info.get("thumbnail", ""),
                "link": info.get("link", RSS_BASE_URL),
                "description": "Match has ended.",
            }
    STATE["ended_archive"] = list(existing_archive.values())[-50:]
    save_state(STATE)
    return matches


async def fetch_live_matches_resilient() -> List[Dict[str, Any]]:
    """Checks dedicated LIVE feed first, then falls back to ALL feed live items."""
    live = [m for m in await fetch_rss_matches(RSS_LIVE_URL) if m["status"] == "live"]
    if live:
        return live
    all_matches = await fetch_rss_matches(RSS_ALL_URL)
    return [m for m in all_matches if m["status"] == "live"]


def _format_caption_parts(
    match: Dict[str, Any],
    channel: Optional[Dict[str, Any]],
    include_desc: bool,
    include_growth: bool,
    title_limit: int = 180,
    desc_limit: int = 140,
) -> str:
    status = match.get("status", "upcoming")
    if status == "live":
        status_line = "🔴 <b>LIVE NOW — STREAMING</b>"
    elif status == "upcoming":
        status_line = "⏰ <b>UPCOMING FIXTURE</b>"
    else:
        status_line = "🏁 <b>FULL TIME · ENDED</b>"

    icon = sport_emoji(match.get("category", "sports"))
    title = html.escape((match.get("title") or "Live Match")[:title_limit])
    tournament = html.escape((match.get("tournament") or "Live Sports")[:100])
    category = html.escape(str(match.get("category", "sports")).title()[:40])
    bdt_time = html.escape((match.get("bdt_time") or "")[:60])
    link = html.escape(_sanitize_url(match.get("link"), RSS_BASE_URL) or RSS_BASE_URL)
    desc = html.escape((match.get("description") or "").strip()[:desc_limit]) if include_desc else ""

    lines = [
        status_line,
        "",
        f"{icon} <b>{title}</b>",
        "",
        f"<blockquote>🏆 <b>Tournament:</b> {tournament}\n"
        f"🎯 <b>Sport:</b> {category}\n"
        f"🕒 <b>BDT Time:</b> <code>{bdt_time}</code></blockquote>",
    ]
    if desc:
        lines.append(f"<i>{desc}</i>")

    lines.append("")
    lines.append(f"▶️ <a href=\"{link}\"><b>Watch Match Live HD</b></a>")

    growth = STATE.get("growth", {})
    use_growth = include_growth and (channel.get("attach_growth", True) if channel else True) and growth.get("enabled")
    g_link_raw = growth.get("invite_link", "")
    if use_growth and _is_valid_http_url(g_link_raw):
        g_name = html.escape((growth.get("name") or "Backup Channel")[:60])
        g_link = html.escape(g_link_raw.strip())
        lines.append("━━━━━━━━━━━━━━━")
        lines.append(f"📢 <b>Join Backup:</b> <a href=\"{g_link}\">{g_name}</a>")

    return "\n".join(lines)


def build_match_caption(match: Dict[str, Any], channel: Optional[Dict[str, Any]] = None, max_len: int = 1000) -> str:
    """Builds a clean Telegram HTML caption guaranteed to stay within Telegram's 1024-char photo caption limit."""
    for include_desc, include_growth, t_lim, d_lim in (
        (True, True, 180, 140),
        (True, True, 140, 70),
        (False, True, 140, 0),
        (False, False, 120, 0),
        (False, False, 70, 0),
    ):
        text = _format_caption_parts(match, channel, include_desc, include_growth, t_lim, d_lim)
        if len(text) <= max_len:
            return text
    return text[:max_len]


def build_match_keyboard(match: Dict[str, Any], channel: Optional[Dict[str, Any]] = None) -> Optional[InlineKeyboardMarkup]:
    buttons: List[List[InlineKeyboardButton]] = []
    match_url = _sanitize_url(match.get("link"), RSS_BASE_URL)
    if match_url:
        label = "📺 Watch Live HD" if match.get("status") == "live" else "📺 Open Match Stream"
        buttons.append([InlineKeyboardButton(label, url=match_url)])

    growth = STATE.get("growth", {})
    use_growth = (channel.get("attach_growth", True) if channel else True) and growth.get("enabled")
    g_url = growth.get("invite_link", "")
    if use_growth and _is_valid_http_url(g_url):
        g_label = (growth.get("button_label") or "Join Backup Channel")[:48]
        buttons.append([InlineKeyboardButton(f"🚀 {g_label}", url=g_url.strip())])

    return InlineKeyboardMarkup(buttons) if buttons else None


async def _fetch_thumbnail_bytes(url: str) -> Optional[bytes]:
    if not _is_valid_http_url(url):
        return None
    try:
        async with httpx.AsyncClient(timeout=8, follow_redirects=True) as client:
            resp = await client.get(url)
            if resp.status_code == 200 and resp.content:
                if len(resp.content) > MAX_THUMB_BYTES:
                    logger.warning("Skipping oversized thumbnail (%d bytes) to preserve VPS RAM", len(resp.content))
                    return None
                return resp.content
    except Exception:
        return None
    return None


async def build_match_card_once(match: Dict[str, Any]) -> Optional[bytes]:
    """Renders the Webview match card ONCE inside a semaphore lock so multiple channels share 1 buffer."""
    if not CARD_RENDERER_AVAILABLE or render_match_card_bytes is None or not STATE.get("use_webview_card", True):
        return None
    async with CARD_RENDER_SEMAPHORE:
        try:
            thumb_bytes = await _fetch_thumbnail_bytes(match.get("thumbnail", ""))
            return await asyncio.to_thread(render_match_card_bytes, match, thumb_bytes)
        except Exception as exc:
            logger.warning("Webview card render fallback: %s", exc)
            return None


def _mark_channel_inactive(chat_id: str) -> None:
    for ch in STATE.get("channels", []):
        if str(ch.get("chat_id")) == str(chat_id):
            ch["admin_active"] = False
            ch["auto_post"] = False
    save_state(STATE)


async def send_match_to_chat(
    bot: Any,
    chat_id: str,
    match: Dict[str, Any],
    channel: Optional[Dict[str, Any]] = None,
    card_bytes: Optional[bytes] = None,
) -> Tuple[bool, str]:
    """Sends a match post to a Telegram channel/group with card -> thumbnail -> HTML text fallback."""
    photo_caption = build_match_caption(match, channel, max_len=1000)
    full_caption = build_match_caption(match, channel, max_len=3800)
    markup = build_match_keyboard(match, channel)
    thumb = match.get("thumbnail", "")
    use_card = STATE.get("use_webview_card", True)
    last_error = ""

    # 1) Try rendered 1200x675 Webview card photo
    if use_card:
        rendered = card_bytes if card_bytes is not None else await build_match_card_once(match)
        if rendered:
            bio = io.BytesIO(rendered)
            bio.name = "match-card.jpg"
            try:
                await bot.send_photo(
                    chat_id=chat_id,
                    photo=bio,
                    caption=photo_caption,
                    parse_mode=ParseMode.HTML,
                    reply_markup=markup,
                )
                STATE["total_posts_sent"] = STATE.get("total_posts_sent", 0) + 1
                save_state(STATE)
                return True, ""
            except Forbidden as exc:
                logger.warning("Bot removed or lacks admin rights in %s: %s", chat_id, exc)
                _mark_channel_inactive(chat_id)
                return False, str(exc)
            except TelegramError as exc:
                last_error = str(exc)
                logger.warning("Webview card send_photo failed for %s (%s), trying fallback...", chat_id, exc)
                if "chat not found" in last_error.lower() or "kicked" in last_error.lower():
                    _mark_channel_inactive(chat_id)
                    return False, last_error
                if "not enough rights" in last_error.lower() or "write_forbidden" in last_error.lower():
                    return False, "Bot needs 'Post Messages' Admin permission in this channel"
            finally:
                bio.close()

    # 2) Fallback: Try remote thumbnail URL via send_photo
    if _is_valid_http_url(thumb):
        try:
            await bot.send_photo(
                chat_id=chat_id,
                photo=thumb,
                caption=photo_caption,
                parse_mode=ParseMode.HTML,
                reply_markup=markup,
            )
            STATE["total_posts_sent"] = STATE.get("total_posts_sent", 0) + 1
            save_state(STATE)
            return True, ""
        except Forbidden as exc:
            logger.warning("Bot removed or lacks admin rights in %s: %s", chat_id, exc)
            _mark_channel_inactive(chat_id)
            return False, str(exc)
        except TelegramError as exc:
            last_error = str(exc)
            logger.warning("Thumb send_photo failed for %s (%s), falling back to text...", chat_id, exc)
            if "not enough rights" in last_error.lower() or "write_forbidden" in last_error.lower():
                return False, "Bot needs 'Post Messages' Admin permission in this channel"

    # 3) Final fallback: send HTML text message (never blocked by photo issues)
    try:
        await bot.send_message(
            chat_id=chat_id,
            text=full_caption,
            parse_mode=ParseMode.HTML,
            reply_markup=markup,
            disable_web_page_preview=False,
        )
        STATE["total_posts_sent"] = STATE.get("total_posts_sent", 0) + 1
        save_state(STATE)
        return True, ""
    except Forbidden as exc:
        logger.warning("Bot removed or lacks admin rights in %s: %s", chat_id, exc)
        _mark_channel_inactive(chat_id)
        return False, str(exc)
    except Exception as exc:
        err_str = str(exc)
        logger.error("Failed to send to %s: %s", chat_id, err_str)
        return False, err_str or last_error


def format_match_list(matches: List[Dict[str, Any]], heading: str) -> str:
    if not matches:
        diag = LAST_RSS_DIAGNOSTIC.get("detail") if LAST_RSS_DIAGNOSTIC.get("status") == "error" else ""
        hint = f"\n\n⚠️ <i>{html.escape(diag)}</i>" if diag else ""
        return f"<b>{html.escape(heading)}</b>\n\nNo matches found right now.{hint}"
    rows = [f"<b>{html.escape(heading)}</b> ({len(matches)})\n"]
    for idx, m in enumerate(matches[:15], start=1):
        badge = "🔴 LIVE" if m["status"] == "live" else ("⏰ UPCOMING" if m["status"] == "upcoming" else "🏁 ENDED")
        rows.append(
            f"{idx}. {badge} — <b>{html.escape(m['title'])}</b>\n"
            f"   {html.escape(m['tournament'])} · <code>{html.escape(m['bdt_time'])}</code>\n"
            f"   ▶️ <a href=\"{html.escape(m['link'])}\">Open Match</a>"
        )
    return "\n\n".join(rows)


async def safe_edit_or_reply(
    target_msg: Any,
    text: str,
    reply_markup: Optional[InlineKeyboardMarkup] = None,
    disable_web_page_preview: bool = True,
    prefer_edit: bool = True,
) -> Any:
    if prefer_edit and hasattr(target_msg, "edit_text"):
        try:
            return await target_msg.edit_text(
                text,
                parse_mode=ParseMode.HTML,
                reply_markup=reply_markup,
                disable_web_page_preview=disable_web_page_preview,
            )
        except BadRequest as exc:
            if "message is not modified" in str(exc).lower():
                return target_msg
        except Exception:
            pass
    return await target_msg.reply_text(
        text,
        parse_mode=ParseMode.HTML,
        reply_markup=reply_markup,
        disable_web_page_preview=disable_web_page_preview,
    )


def build_reply_keyboard(user_id: Optional[int]) -> ReplyKeyboardMarkup:
    if is_admin(user_id):
        rows = [
            [KeyboardButton("🔴 Live"), KeyboardButton("⏰ Upcoming"), KeyboardButton("🏁 Ended")],
            [KeyboardButton("📣 Broadcast Ad"), KeyboardButton("📺 All Channels"), KeyboardButton("⚙️ Auto-Post")],
            [KeyboardButton("➕ Add to Channel"), KeyboardButton("🛠 Admin Menu")],
        ]
    else:
        rows = [
            [KeyboardButton("🔴 Live"), KeyboardButton("⏰ Upcoming"), KeyboardButton("🏁 Ended")],
            [KeyboardButton("📢 Post to My Channel"), KeyboardButton("📺 My Channels")],
            [KeyboardButton("🏏 Cricket"), KeyboardButton("⚽ Football"), KeyboardButton("➕ Add to Channel")],
        ]
    return ReplyKeyboardMarkup(rows, resize_keyboard=True)


def build_main_menu_markup(bot_username: str, user_id: Optional[int]) -> InlineKeyboardMarkup:
    uname = bot_username.lstrip("@")
    inline_rows = [
        [
            InlineKeyboardButton("🔴 Live Matches", callback_data="menu:live"),
            InlineKeyboardButton("⏰ Upcoming", callback_data="menu:upcoming"),
        ],
        [
            InlineKeyboardButton("🏁 Ended", callback_data="menu:ended"),
            InlineKeyboardButton("🏏 Cricket", callback_data="menu:cricket"),
            InlineKeyboardButton("⚽ Football", callback_data="menu:football"),
        ],
        [
            InlineKeyboardButton("📢 Post to My Channel", callback_data="user:post_menu"),
            InlineKeyboardButton("📺 My Connected Channels", callback_data="user:mychannels"),
        ],
        [
            InlineKeyboardButton(
                "➕ Add Bot to Your Channel",
                url=f"https://t.me/{uname}?startchannel&admin=post_messages+edit_messages+delete_messages+pin_messages",
            ),
            InlineKeyboardButton("🔗 Link @Channel", callback_data="user:link_channel"),
        ],
    ]
    if is_admin(user_id):
        inline_rows.append([InlineKeyboardButton("🛠 Full Admin Control Panel", callback_data="admin:home")])
    return InlineKeyboardMarkup(inline_rows)


def MAIN_MENU_TEXT() -> str:
    return (
        "<b>RebornLive Match & Auto-Post Bot</b>\n\n"
        "• Check live, upcoming & ended matches in BDT\n"
        "• Search any team or tournament: <code>/search Bangladesh</code>\n"
        "• Connect your own channel or group to auto-post or manually publish matches & custom posts!"
    )


def build_match_list_keyboard(refresh_cb: str, user_id: Optional[int]) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton("🔄 Refresh", callback_data=refresh_cb),
            InlineKeyboardButton("🔴 Live", callback_data="menu:live"),
            InlineKeyboardButton("⏰ Upcoming", callback_data="menu:upcoming"),
        ],
        [
            InlineKeyboardButton("⬅️ Back to Menu", callback_data="menu:home"),
        ],
    ]
    if is_admin(user_id):
        rows[-1].append(InlineKeyboardButton("🛠 Admin Panel", callback_data="admin:home"))
    return InlineKeyboardMarkup(rows)


def build_add_to_channel_keyboard(bot_username: str) -> InlineKeyboardMarkup:
    uname = bot_username.lstrip("@")
    channel_url = f"https://t.me/{uname}?startchannel&admin=post_messages+edit_messages+delete_messages+pin_messages"
    group_url = f"https://t.me/{uname}?startgroup&admin=post_messages+delete_messages+pin_messages"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📢 Add Bot to My Channel (Admin)", url=channel_url)],
        [InlineKeyboardButton("👥 Add Bot to My Group (Admin)", url=group_url)],
        [InlineKeyboardButton("🔗 Link Existing @Channel Manually", callback_data="user:link_channel")],
        [InlineKeyboardButton("📺 Manage & Post to My Channels", callback_data="user:mychannels")],
        [InlineKeyboardButton("⬅️ Back to Menu", callback_data="menu:home")],
    ])


def build_user_channel_keyboard(chat_id: str, ch: Dict[str, Any]) -> InlineKeyboardMarkup:
    auto_label = "⏸ Pause Auto-Post" if ch.get("auto_post", True) else "▶️ Resume Auto-Post"
    toggle_cb = f"uch:pause:{chat_id}" if ch.get("auto_post", True) else f"uch:resume:{chat_id}"
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🎯 Post Match", callback_data=f"uch:pick_post:{chat_id}"),
            InlineKeyboardButton("🔴 Post All Live", callback_data=f"uch:postlive:{chat_id}"),
            InlineKeyboardButton("📝 Custom Post", callback_data=f"uch:custom_post:{chat_id}"),
        ],
        [
            InlineKeyboardButton("All Matches", callback_data=f"uch:sf:all:{chat_id}"),
            InlineKeyboardButton("Live Only", callback_data=f"uch:sf:live:{chat_id}"),
            InlineKeyboardButton("Upcoming", callback_data=f"uch:sf:upcoming:{chat_id}"),
        ],
        [
            InlineKeyboardButton("All Sports", callback_data=f"uch:cf:all:{chat_id}"),
            InlineKeyboardButton("Cricket", callback_data=f"uch:cf:cricket:{chat_id}"),
            InlineKeyboardButton("Football", callback_data=f"uch:cf:football:{chat_id}"),
        ],
        [
            InlineKeyboardButton("📢 Test Post", callback_data=f"uch:test:{chat_id}"),
            InlineKeyboardButton(auto_label, callback_data=toggle_cb),
        ],
        [
            InlineKeyboardButton("🗑 Remove", callback_data=f"uch:del:{chat_id}"),
            InlineKeyboardButton("⬅️ Back to Menu", callback_data="menu:home"),
        ],
    ])


def build_admin_panel_keyboard() -> InlineKeyboardMarkup:
    auto_label = "Auto-Post: ON" if STATE.get("auto_post") else "Auto-Post: OFF"
    card_label = "Webview Card: ON" if STATE.get("use_webview_card", True) else "Webview Card: OFF"
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("📢 Post All Live", callback_data="admin:postlive"),
            InlineKeyboardButton("🎯 Pick & Post Match", callback_data="admin:pick_post"),
        ],
        [
            InlineKeyboardButton("📝 Quick Channel Post", callback_data="admin:quick_post"),
            InlineKeyboardButton("📣 Broadcast Ad", callback_data="admin:broadcast_start"),
        ],
        [
            InlineKeyboardButton(f"⚙️ {auto_label}", callback_data="admin:toggle_auto"),
            InlineKeyboardButton(f"🖼 {card_label}", callback_data="admin:toggle_card"),
        ],
        [
            InlineKeyboardButton("📺 All Channels", callback_data="admin:channels"),
            InlineKeyboardButton("👥 Users & Stats", callback_data="admin:stats"),
        ],
        [
            InlineKeyboardButton("➕ Add Bot to Channel", callback_data="user:addchannel_guide"),
            InlineKeyboardButton("⬅️ Back to Menu", callback_data="menu:home"),
        ],
    ])


def admin_back_markup(include_refresh_cb: Optional[str] = None) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    if include_refresh_cb:
        rows.append([
            InlineKeyboardButton("🔄 Refresh", callback_data=include_refresh_cb),
            InlineKeyboardButton("⬅️ Back to Admin", callback_data="admin:home"),
        ])
    else:
        rows.append([InlineKeyboardButton("⬅️ Back to Admin", callback_data="admin:home")])
    return InlineKeyboardMarkup(rows)


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    track_user(update)
    user_id = update.effective_user.id if update.effective_user else None
    bot_username = context.bot.username or "RebornLiveBot"

    await update.message.reply_text(
        MAIN_MENU_TEXT(),
        parse_mode=ParseMode.HTML,
        reply_markup=build_main_menu_markup(bot_username, user_id),
    )
    await update.message.reply_text(
        "Quick menu enabled below 👇 (or tap the <b>☰ Menu</b> button on the left).",
        parse_mode=ParseMode.HTML,
        reply_markup=build_reply_keyboard(user_id),
    )


async def cmd_addtochannel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    track_user(update)
    bot_username = context.bot.username or "RebornLiveBot"
    await update.message.reply_text(
        "<b>Add Bot to Your Channel or Group</b>\n\n"
        "Tap a button below and select your Telegram channel or group. "
        "Make sure <b>Post Messages</b> is enabled when promoting the bot!",
        parse_mode=ParseMode.HTML,
        reply_markup=build_add_to_channel_keyboard(bot_username),
    )


def _user_channel_card_text(ch: Dict[str, Any], footer: str = "") -> str:
    admin_flag = "✅ Admin Active" if ch.get("admin_active", True) else "⛔ Admin Removed"
    perm_flag = "" if ch.get("can_post", True) else " · ⚠️ Need Post Permission"
    post_flag = "Auto-Post ON" if ch.get("auto_post", True) else "Paused"
    base = (
        f"📺 <b>{html.escape(ch['title'])}</b> (<code>{html.escape(str(ch['chat_id']))}</code>)\n"
        f"Status: {admin_flag}{perm_flag} · {post_flag}\n"
        f"Members: <b>{ch.get('members', 0):,}</b> · Feed: <code>{ch.get('status_filter', 'all')} / {ch.get('category_filter', 'all')}</code>"
    )
    return f"{base}\n{footer}" if footer else base


async def send_my_channels_view(target_msg: Any, user_id: int, prefer_edit: bool = False) -> None:
    all_channels = STATE.get("channels", [])
    mine = all_channels if is_admin(user_id) else [c for c in all_channels if c.get("owner_id") == user_id]
    if not mine:
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("➕ Add Bot to Channel", callback_data="user:addchannel_guide")],
            [InlineKeyboardButton("🔗 Link Already-Added @Channel", callback_data="user:link_channel")],
            [InlineKeyboardButton("⬅️ Back to Menu", callback_data="menu:home")],
        ])
        await safe_edit_or_reply(
            target_msg,
            "You haven't connected any channels yet.\n\n"
            "Add this bot as Admin to your channel or tap <b>🔗 Link Already-Added @Channel</b> if the bot is already an Admin there!",
            reply_markup=kb,
            prefer_edit=prefer_edit,
        )
        return
    for idx, ch in enumerate(mine[:10]):
        await safe_edit_or_reply(
            target_msg,
            _user_channel_card_text(ch),
            reply_markup=build_user_channel_keyboard(str(ch["chat_id"]), ch),
            prefer_edit=(prefer_edit and idx == 0),
        )


async def send_user_post_menu_view(target_msg: Any, user_id: int, prefer_edit: bool = False) -> None:
    all_channels = STATE.get("channels", [])
    mine = [c for c in all_channels if is_admin(user_id) or c.get("owner_id") == user_id]
    if not mine:
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("➕ Add Bot to Channel", callback_data="user:addchannel_guide")],
            [InlineKeyboardButton("🔗 Link @Channel", callback_data="user:link_channel")],
            [InlineKeyboardButton("⬅️ Back to Menu", callback_data="menu:home")],
        ])
        await safe_edit_or_reply(
            target_msg,
            "<b>📢 Post to My Channel</b>\n\n"
            "No connected channel found for your account yet.\n"
            "Add this bot as Admin to your channel (or link your existing channel with <b>🔗 Link @Channel</b>) to post matches & custom messages!",
            reply_markup=kb,
            prefer_edit=prefer_edit,
        )
        return
    if len(mine) == 1:
        ch = mine[0]
        await safe_edit_or_reply(
            target_msg,
            _user_channel_card_text(ch, "👇 Choose <b>🎯 Post Match</b>, <b>🔴 Post All Live</b>, or <b>📝 Custom Post</b> below:"),
            reply_markup=build_user_channel_keyboard(str(ch["chat_id"]), ch),
            prefer_edit=prefer_edit,
        )
        return
    rows = []
    for ch in mine[:10]:
        badge = "✅" if ch.get("admin_active", True) else "⛔"
        rows.append([InlineKeyboardButton(f"{badge} {ch['title'][:36]}", callback_data=f"uch:view:{ch['chat_id']}")])
    rows.append([InlineKeyboardButton("🔗 Link Another @Channel", callback_data="user:link_channel")])
    rows.append([InlineKeyboardButton("⬅️ Back to Menu", callback_data="menu:home")])
    await safe_edit_or_reply(
        target_msg,
        "<b>📢 Post to My Channel</b>\n\nSelect one of your connected channels to post matches or custom content:",
        reply_markup=InlineKeyboardMarkup(rows),
        prefer_edit=prefer_edit,
    )


async def _link_user_channel(bot: Any, user_id: int, user_name: str, chat_ref: str) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    try:
        chat = await bot.get_chat(chat_ref)
    except Exception as exc:
        return False, f"Could not access <code>{html.escape(chat_ref)}</code>: {html.escape(str(exc))}", None

    if getattr(chat, "type", "") not in ("channel", "group", "supergroup"):
        return False, "Only Telegram channels, groups, or supergroups can be linked.", None

    if not is_admin(user_id):
        try:
            user_member = await bot.get_chat_member(chat.id, user_id)
            if user_member.status not in (ChatMember.ADMINISTRATOR, ChatMember.OWNER):
                return False, "Only Administrators or the Owner of this channel/group can link it.", None
        except Exception as exc:
            return False, f"Could not verify your Admin role in this chat: {html.escape(str(exc))}", None

    try:
        me_member = await bot.get_chat_member(chat.id, bot.id)
        is_bot_admin = me_member.status in (ChatMember.ADMINISTRATOR, ChatMember.OWNER)
        can_post = (
            getattr(me_member, "can_post_messages", True) is not False
            if chat.type == "channel"
            else getattr(me_member, "can_send_messages", True) is not False
        )
    except Exception as exc:
        return False, f"Bot is not in this channel/group yet: {html.escape(str(exc))}", None

    if not is_bot_admin:
        return False, "Please promote this bot as <b>Administrator</b> in that channel/group first (with Post Messages ON).", None

    count = 0
    try:
        count = await bot.get_chat_member_count(chat.id)
    except Exception:
        pass

    resolved_id = str(chat.id)
    uname_tag = f"@{chat.username}".lower() if getattr(chat, "username", None) else ""
    channels: List[Dict[str, Any]] = STATE.setdefault("channels", [])
    existing = next(
        (
            c for c in channels
            if str(c.get("chat_id")) in (resolved_id, chat_ref)
            or (uname_tag and str(c.get("username", "")).lower() == uname_tag)
        ),
        None,
    )

    if existing:
        if existing.get("owner_id") and existing["owner_id"] != user_id and not is_admin(user_id) and not is_admin(existing.get("owner_id")):
            return False, "This channel is already linked to another owner.", None
        existing["chat_id"] = resolved_id
        if uname_tag:
            existing["username"] = f"@{chat.username}"
        existing["title"] = chat.title or chat_ref
        existing["chat_type"] = chat.type
        existing["admin_active"] = True
        existing["can_post"] = can_post
        existing["members"] = count or existing.get("members", 0)
        existing["owner_id"] = user_id
        existing["owner_name"] = user_name
        ch_obj = existing
    else:
        ch_obj = {
            "chat_id": resolved_id,
            "username": f"@{chat.username}" if getattr(chat, "username", None) else (chat_ref if chat_ref.startswith("@") else ""),
            "title": chat.title or chat_ref,
            "chat_type": chat.type,
            "status_filter": "all",
            "category_filter": "all",
            "attach_growth": True,
            "auto_post": True,
            "user_enabled": True,
            "admin_active": True,
            "can_post": can_post,
            "auto_detected": False,
            "owner_id": user_id,
            "owner_name": user_name,
            "members": count,
        }
        channels.append(ch_obj)
    save_state(STATE)
    return True, "", ch_obj


async def cmd_mychannels(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    track_user(update)
    if not update.effective_user:
        return
    await send_my_channels_view(update.message, update.effective_user.id, prefer_edit=False)


async def cmd_postmychannel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    track_user(update)
    if not update.effective_user:
        return
    await send_user_post_menu_view(update.message, update.effective_user.id, prefer_edit=False)


async def cmd_linkchannel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    track_user(update)
    if not update.effective_user:
        return
    if not context.args:
        context.user_data["user_link_channel"] = {"step": "awaiting_ref"}
        await update.message.reply_text(
            "<b>🔗 Link Your Channel or Group</b>\n\n"
            "Send your channel username (e.g. <code>@my_sports_channel</code>) or chat ID (e.g. <code>-1001234567890</code>).\n"
            "Make sure you are Admin/Owner there and this bot is already promoted to Administrator.",
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back to Menu", callback_data="menu:home")]]),
        )
        return
    chat_ref = context.args[0].strip()
    ok, err, ch_obj = await _link_user_channel(
        context.bot,
        update.effective_user.id,
        update.effective_user.full_name or "User",
        chat_ref,
    )
    if not ok or not ch_obj:
        await update.message.reply_text(
            f"❌ {err}",
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back to Menu", callback_data="menu:home")]]),
        )
        return
    await update.message.reply_text(
        _user_channel_card_text(ch_obj, "✅ <i>Channel linked! Use the buttons below to post matches or custom messages.</i>"),
        parse_mode=ParseMode.HTML,
        reply_markup=build_user_channel_keyboard(str(ch_obj["chat_id"]), ch_obj),
    )


async def cmd_live(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    track_user(update)
    user_id = update.effective_user.id if update.effective_user else None
    await update.effective_chat.send_action(ChatAction.TYPING)
    status_msg = await update.message.reply_text("⏳ <b>Checking Live Matches...</b>", parse_mode=ParseMode.HTML)
    try:
        matches = await fetch_live_matches_resilient()
        await status_msg.edit_text(
            format_match_list(matches, "🔴 Live Matches Now") + "\n\n✅ <i>Feed updated</i>",
            parse_mode=ParseMode.HTML,
            reply_markup=build_match_list_keyboard("menu:live", user_id),
            disable_web_page_preview=True,
        )
    except Exception as exc:
        await status_msg.edit_text(
            f"❌ Failed to load Live feed: {html.escape(str(exc))}",
            parse_mode=ParseMode.HTML,
            reply_markup=build_match_list_keyboard("menu:live", user_id),
        )


async def cmd_upcoming(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    track_user(update)
    user_id = update.effective_user.id if update.effective_user else None
    await update.effective_chat.send_action(ChatAction.TYPING)
    status_msg = await update.message.reply_text("⏳ <b>Checking Upcoming Matches...</b>", parse_mode=ParseMode.HTML)
    try:
        matches = await fetch_rss_matches(RSS_UPCOMING_URL)
        upcoming_only = [m for m in matches if m["status"] == "upcoming"] or [
            m for m in await fetch_rss_matches(RSS_ALL_URL) if m["status"] == "upcoming"
        ]
        await status_msg.edit_text(
            format_match_list(upcoming_only, "⏰ Upcoming Matches (BDT)") + "\n\n✅ <i>Feed updated</i>",
            parse_mode=ParseMode.HTML,
            reply_markup=build_match_list_keyboard("menu:upcoming", user_id),
            disable_web_page_preview=True,
        )
    except Exception as exc:
        await status_msg.edit_text(
            f"❌ Failed to load Upcoming feed: {html.escape(str(exc))}",
            parse_mode=ParseMode.HTML,
            reply_markup=build_match_list_keyboard("menu:upcoming", user_id),
        )


async def cmd_ended(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    track_user(update)
    user_id = update.effective_user.id if update.effective_user else None
    await update.effective_chat.send_action(ChatAction.TYPING)
    status_msg = await update.message.reply_text("⏳ <b>Checking Ended Matches...</b>", parse_mode=ParseMode.HTML)
    try:
        matches = await fetch_rss_matches()
        ended = [m for m in matches if m["status"] == "ended"] + STATE.get("ended_archive", [])
        await status_msg.edit_text(
            format_match_list(ended[:15], "🏁 Recently Ended Matches") + "\n\n✅ <i>Completed</i>",
            parse_mode=ParseMode.HTML,
            reply_markup=build_match_list_keyboard("menu:ended", user_id),
            disable_web_page_preview=True,
        )
    except Exception as exc:
        await status_msg.edit_text(
            f"❌ Failed to check ended matches: {html.escape(str(exc))}",
            parse_mode=ParseMode.HTML,
            reply_markup=build_match_list_keyboard("menu:ended", user_id),
        )


async def cmd_category(update: Update, context: ContextTypes.DEFAULT_TYPE, category: str) -> None:
    track_user(update)
    user_id = update.effective_user.id if update.effective_user else None
    await update.effective_chat.send_action(ChatAction.TYPING)
    status_msg = await update.message.reply_text(
        f"⏳ <b>Loading {html.escape(category.title())} matches...</b>",
        parse_mode=ParseMode.HTML,
    )
    try:
        matches = await fetch_rss_matches(f"{RSS_ALL_URL}?category={category}")
        filtered = [m for m in matches if category in m["category"].lower() or category in m["title"].lower()]
        cb = "menu:cricket" if category == "cricket" else "menu:football"
        await status_msg.edit_text(
            format_match_list(filtered, f"{sport_emoji(category)} {category.title()} Matches") + "\n\n✅ <i>Completed</i>",
            parse_mode=ParseMode.HTML,
            reply_markup=build_match_list_keyboard(cb, user_id),
            disable_web_page_preview=True,
        )
    except Exception as exc:
        await status_msg.edit_text(
            f"❌ Error loading matches: {html.escape(str(exc))}",
            parse_mode=ParseMode.HTML,
            reply_markup=build_match_list_keyboard("menu:home", user_id),
        )


async def cmd_search(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    track_user(update)
    user_id = update.effective_user.id if update.effective_user else None
    query = " ".join(context.args).strip().lower()
    if not query:
        await update.message.reply_text(
            "Usage: <code>/search team_or_tournament</code>",
            parse_mode=ParseMode.HTML,
            reply_markup=build_match_list_keyboard("menu:live", user_id),
        )
        return
    await update.effective_chat.send_action(ChatAction.TYPING)
    status_msg = await update.message.reply_text(
        f"⏳ <b>Searching matches for</b> <code>{html.escape(query)}</code>...",
        parse_mode=ParseMode.HTML,
    )
    all_matches = await fetch_rss_matches() + STATE.get("ended_archive", [])
    results = [
        m for m in all_matches
        if query in m["title"].lower()
        or query in m["tournament"].lower()
        or query in m["category"].lower()
        or query in m.get("description", "").lower()
    ]
    await status_msg.edit_text(
        format_match_list(results, f"Search Results: {query}") + "\n\n✅ <i>Search complete</i>",
        parse_mode=ParseMode.HTML,
        reply_markup=build_match_list_keyboard("menu:live", user_id),
        disable_web_page_preview=True,
    )


def _admin_home_text() -> str:
    active_ch = sum(1 for c in STATE.get("channels", []) if c.get("admin_active", True))
    total_users = len(STATE.get("users", {}))
    auto_state = "ON" if STATE.get("auto_post") else "OFF (Safe Mode)"
    card_state = (
        "ON (1200×675 Visual Card)"
        if (STATE.get("use_webview_card", True) and CARD_RENDERER_AVAILABLE)
        else ("OFF (Pillow not installed)" if not CARD_RENDERER_AVAILABLE else "OFF (Raw Thumb)")
    )
    return (
        f"<b>🛠 Full-Control Admin Command Center</b>\n\n"
        f"• Active Channels/Groups: <b>{active_ch}</b>\n"
        f"• Registered Bot Users: <b>{total_users:,}</b>\n"
        f"• Global Auto-Post: <b>{auto_state}</b>\n"
        f"• Webview Card Design: <b>{card_state}</b>\n"
        f"• Total Match Posts: <b>{STATE.get('total_posts_sent', 0):,}</b>\n"
        f"• Broadcast Ads Sent: <b>{STATE.get('total_ads_sent', 0):,}</b>\n\n"
        f"<b>Quick Commands:</b>\n"
        f"• <code>/post [team]</code> — Post a match to channels\n"
        f"• <code>/postlive</code> — Send all Live matches now\n"
        f"• <code>/broadcast</code> or <code>/ad</code> — Broadcast Ad wizard\n"
        f"• <code>/addchannel @username</code> — Link a channel manually\n"
        f"• <code>/autopost on</code> or <code>/autopost off</code>"
    )


async def send_admin_home(target_msg: Any, prefer_edit: bool = False) -> None:
    await safe_edit_or_reply(
        target_msg,
        _admin_home_text(),
        reply_markup=build_admin_panel_keyboard(),
        prefer_edit=prefer_edit,
    )


async def cmd_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    track_user(update)
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("Access denied.")
        return
    await send_admin_home(update.message, prefer_edit=False)


async def start_broadcast_wizard(target_msg: Any, context: ContextTypes.DEFAULT_TYPE, prefer_edit: bool = False) -> None:
    context.user_data["broadcast_wizard"] = {"step": "choose_audience", "pin": False}
    ch_cnt = sum(1 for c in STATE.get("channels", []) if c.get("admin_active", True))
    usr_cnt = len(STATE.get("users", {}))
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton(f"📺 All Channels & Groups ({ch_cnt})", callback_data="bc:aud:channels")],
        [InlineKeyboardButton(f"👤 All Bot Users ({usr_cnt})", callback_data="bc:aud:users")],
        [InlineKeyboardButton("🌐 Everyone (Channels + Users)", callback_data="bc:aud:all")],
        [
            InlineKeyboardButton("⬅️ Back to Admin", callback_data="admin:home"),
            InlineKeyboardButton("❌ Cancel", callback_data="bc:cancel"),
        ],
    ])
    await safe_edit_or_reply(
        target_msg,
        "<b>📣 Broadcast Ad Wizard (Step 1/3)</b>\n\nSelect who should receive your ad or announcement:",
        reply_markup=keyboard,
        prefer_edit=prefer_edit,
    )


async def cmd_broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    track_user(update)
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("Access denied.")
        return
    await start_broadcast_wizard(update.message, context, prefer_edit=False)


async def cmd_addchannel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    track_user(update)
    if not is_admin(update.effective_user.id):
        return
    if not context.args:
        await update.message.reply_text(
            "Usage: <code>/addchannel @channel_or_id [all|live|upcoming] [all|cricket|football]</code>",
            parse_mode=ParseMode.HTML,
            reply_markup=admin_back_markup(),
        )
        return
    chat_ref = context.args[0].strip()
    status_filter = context.args[1].lower() if len(context.args) > 1 else "all"
    category_filter = context.args[2].lower() if len(context.args) > 2 else "all"

    try:
        chat = await context.bot.get_chat(chat_ref)
        count = await context.bot.get_chat_member_count(chat.id)
        me_member = await context.bot.get_chat_member(chat.id, context.bot.id)
        title = chat.title or chat_ref
        resolved_id = str(chat.id)
    except Exception as exc:
        await update.message.reply_text(
            f"❌ Could not access <code>{html.escape(chat_ref)}</code>: {html.escape(str(exc))}",
            parse_mode=ParseMode.HTML,
            reply_markup=admin_back_markup(),
        )
        return

    is_adm = me_member.status in (ChatMember.ADMINISTRATOR, ChatMember.OWNER)
    can_post = getattr(me_member, "can_post_messages", True) is not False
    if chat.type != "channel":
        can_post = getattr(me_member, "can_send_messages", True) is not False

    uname_tag = f"@{chat.username}".lower() if getattr(chat, "username", None) else ""
    channels = [
        c for c in STATE.get("channels", [])
        if str(c.get("chat_id")) not in (resolved_id, chat_ref)
        and (not uname_tag or str(c.get("username", "")).lower() != uname_tag)
    ]
    channels.append({
        "chat_id": resolved_id,
        "username": f"@{chat.username}" if getattr(chat, "username", None) else (chat_ref if chat_ref.startswith("@") else ""),
        "title": title,
        "chat_type": getattr(chat, "type", "channel"),
        "status_filter": status_filter,
        "category_filter": category_filter,
        "attach_growth": True,
        "auto_post": True,
        "admin_active": is_adm,
        "can_post": can_post,
        "auto_detected": False,
        "owner_id": update.effective_user.id,
        "members": count,
    })
    STATE["channels"] = channels
    save_state(STATE)

    warn_line = ""
    if not is_adm:
        warn_line = "\n⚠️ <b>Warning:</b> Bot is NOT an Administrator in this chat yet! Promote it so posting works."
    elif not can_post:
        warn_line = "\n⚠️ <b>Warning:</b> Enable <b>Post Messages</b> permission for this bot in Channel Admins!"

    await update.message.reply_text(
        f"✅ Added <b>{html.escape(title)}</b> (<code>{html.escape(resolved_id)}</code>)\n"
        f"Members: <b>{count:,}</b> · Filter: {status_filter} / {category_filter}\n"
        f"Global Auto-Post: <b>{'ON' if STATE.get('auto_post') else 'OFF (run /autopost on to start)'}</b>"
        f"{warn_line}",
        parse_mode=ParseMode.HTML,
        reply_markup=admin_back_markup(),
    )


async def cmd_removechannel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id) or not context.args:
        return
    target = context.args[0].strip()
    STATE["channels"] = [c for c in STATE.get("channels", []) if str(c["chat_id"]) != target and str(c.get("username", "")) != target]
    save_state(STATE)
    await update.message.reply_text(
        f"🗑 Removed <code>{html.escape(target)}</code>.",
        parse_mode=ParseMode.HTML,
        reply_markup=admin_back_markup(),
    )


def _format_channels_summary() -> str:
    channels = STATE.get("channels", [])
    if not channels:
        return (
            "<b>📺 Managed Channels & Groups</b>\n\n"
            "No channels connected yet.\n"
            "Promote this bot as <b>Administrator</b> in your channel/group (with <b>Post Messages</b> ON) "
            "or run <code>/addchannel @username</code>."
        )
    lines = [
        f"<b>📺 Managed Channels & Groups</b> (Global Auto-Post: <b>{'ON' if STATE.get('auto_post') else 'OFF'}</b>)\n"
    ]
    for ch in channels:
        admin_flag = "✅ Admin" if ch.get("admin_active", True) else "⛔ Removed"
        perm_flag = "" if ch.get("can_post", True) else " · ⚠️ No Post Perm"
        post_flag = "Auto ON" if ch.get("auto_post", True) else "Paused"
        origin_flag = "Auto-Detected" if ch.get("auto_detected") else "Manual"
        lines.append(
            f"• <b>{html.escape(ch['title'])}</b> (<code>{html.escape(str(ch['chat_id']))}</code>)\n"
            f"  {admin_flag}{perm_flag} · {post_flag} · {origin_flag}\n"
            f"  Members: {ch.get('members', 0):,} · Feed: {ch.get('status_filter', 'all')} / {ch.get('category_filter', 'all')}"
        )
    return "\n\n".join(lines)


def _channels_panel_markup() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🔄 Verify Permissions", callback_data="admin:verify_channels"),
            InlineKeyboardButton("➕ Add Channel", callback_data="user:addchannel_guide"),
        ],
        [InlineKeyboardButton("⬅️ Back to Admin", callback_data="admin:home")],
    ])


async def cmd_channels(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id):
        return
    await update.message.reply_text(
        _format_channels_summary(),
        parse_mode=ParseMode.HTML,
        reply_markup=_channels_panel_markup(),
    )


async def _post_single_match_to_channels(
    bot: Any,
    match: Dict[str, Any],
    channels: List[Dict[str, Any]],
) -> Tuple[int, List[str]]:
    card_bytes = await build_match_card_once(match)
    sent = 0
    errors: List[str] = []
    try:
        for ch in channels:
            ok, err = await send_match_to_chat(bot, ch["chat_id"], match, ch, card_bytes=card_bytes)
            if ok:
                sent += 1
            else:
                errors.append(f"• {html.escape(ch['title'])}: <code>{html.escape(err[:120])}</code>")
    finally:
        del card_bytes
        gc.collect()
    return sent, errors


async def cmd_post(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id):
        return
    query = " ".join(context.args).strip().lower()
    status_msg = await update.message.reply_text("⏳ <b>Running:</b> Fetching feed & preparing match card...", parse_mode=ParseMode.HTML)
    matches = await fetch_rss_matches()
    if not matches:
        matches = STATE.get("cached_matches", [])
    target_match = next(
        (m for m in matches if not query or query in m["title"].lower() or query in m["tournament"].lower()),
        None,
    )
    if not target_match:
        diag = LAST_RSS_DIAGNOSTIC.get("detail", "")
        hint = f"\n⚠️ <i>{html.escape(diag)}</i>" if diag else ""
        await status_msg.edit_text(
            f"❌ No matching match found in feed.{hint}\n\n"
            f"Tip: Use <b>📝 Quick Channel Post</b> in /admin to post directly anytime!",
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("📝 Quick Channel Post", callback_data="admin:quick_post")],
                [InlineKeyboardButton("⬅️ Back to Admin", callback_data="admin:home")],
            ]),
        )
        return
    active_channels = [c for c in STATE.get("channels", []) if c.get("admin_active", True)]
    if not active_channels:
        await status_msg.edit_text(
            "⚠️ No active Admin channels connected yet.\n\nAdd the bot as Admin to your channel or run <code>/addchannel @username</code>.",
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("➕ Add Bot to Channel", callback_data="user:addchannel_guide")],
                [InlineKeyboardButton("⬅️ Back to Admin", callback_data="admin:home")],
            ]),
        )
        return

    await status_msg.edit_text(
        f"⏳ <b>Running:</b> Rendering Webview card once & posting to {len(active_channels)} channel(s)...",
        parse_mode=ParseMode.HTML,
    )
    sent, errors = await _post_single_match_to_channels(context.bot, target_match, active_channels)
    err_block = ("\n\n<b>Channel Errors:</b>\n" + "\n".join(errors[:5])) if errors else ""
    await status_msg.edit_text(
        f"{'✅' if sent > 0 else '❌'} <b>Finished!</b> Posted <b>{html.escape(target_match['title'])}</b> to <b>{sent}/{len(active_channels)}</b> channel(s).{err_block}",
        parse_mode=ParseMode.HTML,
        reply_markup=admin_back_markup(),
    )


async def _run_postlive_flow(progress_msg: Any, bot: Any) -> None:
    matches = await fetch_live_matches_resilient()
    active_channels = [c for c in STATE.get("channels", []) if c.get("admin_active", True)]
    if not matches:
        diag = LAST_RSS_DIAGNOSTIC.get("detail", "")
        diag_note = f"\n\n⚠️ <b>Feed diagnostic:</b> <code>{html.escape(diag)}</code>" if LAST_RSS_DIAGNOSTIC.get("status") == "error" else ""
        await safe_edit_or_reply(
            progress_msg,
            f"ℹ️ No LIVE matches found in RSS feed right now.{diag_note}\n\n"
            f"You can pick an Upcoming/Cached match or send a Quick Channel Post below.",
            reply_markup=InlineKeyboardMarkup([
                [
                    InlineKeyboardButton("🎯 Pick & Post Match", callback_data="admin:pick_post"),
                    InlineKeyboardButton("📝 Quick Channel Post", callback_data="admin:quick_post"),
                ],
                [InlineKeyboardButton("⬅️ Back to Admin", callback_data="admin:home")],
            ]),
            prefer_edit=True,
        )
        return
    if not active_channels:
        await safe_edit_or_reply(
            progress_msg,
            "⚠️ No active Admin channels connected yet.\n\nPromote the bot as Admin in your channel (with <b>Post Messages</b> ON) or use <code>/addchannel @username</code>.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("➕ Add Bot to Channel", callback_data="user:addchannel_guide")],
                [InlineKeyboardButton("⬅️ Back to Admin", callback_data="admin:home")],
            ]),
            prefer_edit=True,
        )
        return

    sent = 0
    all_errors: List[str] = []
    for idx, match in enumerate(matches, start=1):
        await safe_edit_or_reply(
            progress_msg,
            f"⏳ <b>Running ({idx}/{len(matches)}):</b> Rendering card once & delivering <b>{html.escape(match['title'])}</b>...",
            prefer_edit=True,
        )
        s_cnt, errs = await _post_single_match_to_channels(bot, match, active_channels)
        sent += s_cnt
        all_errors.extend(errs)

    err_block = ("\n\n<b>Errors:</b>\n" + "\n".join(dict.fromkeys(all_errors[:5]))) if all_errors else ""
    await safe_edit_or_reply(
        progress_msg,
        f"{'✅' if sent > 0 else '❌'} <b>Finished!</b> Broadcasted <b>{len(matches)}</b> live match(es) (<b>{sent}</b> channel deliveries).{err_block}",
        reply_markup=admin_back_markup(),
        prefer_edit=True,
    )


async def cmd_postlive(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id):
        return
    status_msg = await update.message.reply_text("⏳ <b>Running:</b> Fetching LIVE matches...", parse_mode=ParseMode.HTML)
    await _run_postlive_flow(status_msg, context.bot)


async def cmd_promote(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id):
        return
    raw = " ".join(context.args).strip()
    if "|" not in raw:
        await update.message.reply_text(
            "Usage: <code>/promote https://t.me/your_group | Promo message text</code>",
            parse_mode=ParseMode.HTML,
            reply_markup=admin_back_markup(),
        )
        return
    invite_link, promo_text = [part.strip() for part in raw.split("|", 1)]
    if not _is_valid_http_url(invite_link):
        await update.message.reply_text("❌ Invalid invite link URL. Must start with https://", reply_markup=admin_back_markup())
        return
    markup = InlineKeyboardMarkup([[InlineKeyboardButton("🚀 Join Channel / Group", url=invite_link)]])
    active_channels = [c for c in STATE.get("channels", []) if c.get("admin_active", True)]
    if not active_channels:
        await update.message.reply_text("⚠️ No active Admin channels connected yet.", reply_markup=admin_back_markup())
        return
    status_msg = await update.message.reply_text(
        f"⏳ <b>Running:</b> Sending growth promo to {len(active_channels)} channel(s)...",
        parse_mode=ParseMode.HTML,
    )
    sent = 0
    errors: List[str] = []
    for ch in active_channels:
        try:
            await context.bot.send_message(
                chat_id=ch["chat_id"],
                text=promo_text,
                parse_mode=ParseMode.HTML,
                reply_markup=markup,
            )
            sent += 1
        except Exception as exc:
            errors.append(f"• {html.escape(ch['title'])}: <code>{html.escape(str(exc)[:100])}</code>")
            logger.error("Promo failed for %s: %s", ch["chat_id"], exc)
    err_note = ("\n\n<b>Errors:</b>\n" + "\n".join(errors[:5])) if errors else ""
    await status_msg.edit_text(
        f"✅ <b>Finished!</b> Growth promo delivered to <b>{sent}/{len(active_channels)}</b> channel(s).{err_note}",
        parse_mode=ParseMode.HTML,
        reply_markup=admin_back_markup(),
    )


async def cmd_autopost(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id):
        return
    arg = (context.args[0].lower() if context.args else "")
    if arg in ("on", "true", "1"):
        STATE["auto_post"] = True
    elif arg in ("off", "false", "0"):
        STATE["auto_post"] = False
    else:
        STATE["auto_post"] = not STATE.get("auto_post", False)
    save_state(STATE)
    await update.message.reply_text(
        f"Auto-post is now <b>{'ON' if STATE['auto_post'] else 'OFF'}</b>.",
        parse_mode=ParseMode.HTML,
        reply_markup=admin_back_markup(),
    )


async def cmd_stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id):
        return
    total_members = 0
    for ch in STATE.get("channels", []):
        try:
            cnt = await context.bot.get_chat_member_count(ch["chat_id"])
            ch["members"] = cnt
            total_members += cnt
        except Exception:
            total_members += ch.get("members", 0)
    save_state(STATE)
    total_users = len(STATE.get("users", {}))
    await update.message.reply_text(
        f"<b>📊 Network Growth & Bot Stats</b>\n\n"
        f"• Managed Channels/Groups: <b>{len(STATE.get('channels', []))}</b>\n"
        f"• Combined Channel Reach: <b>{total_members:,}</b>\n"
        f"• Bot Subscribers (DM): <b>{total_users:,}</b>\n"
        f"• Total Match Posts: <b>{STATE.get('total_posts_sent', 0):,}</b>\n"
        f"• Broadcast Ads Sent: <b>{STATE.get('total_ads_sent', 0):,}</b>\n"
        f"• Auto-Post: <b>{'Enabled' if STATE.get('auto_post') else 'Paused'}</b>",
        parse_mode=ParseMode.HTML,
        reply_markup=admin_back_markup("admin:stats"),
    )


async def cmd_users(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id):
        return
    users = list(STATE.get("users", {}).values())
    active_users = [u for u in users if not u.get("blocked")]
    recent = active_users[-15:]
    lines = [f"<b>👥 Bot Users</b> (Active: {len(active_users):,} / Total: {len(users):,})\n"]
    for u in reversed(recent):
        uname = f" ({u['username']})" if u.get("username") else ""
        lines.append(f"• <b>{html.escape(u.get('name', 'User'))}</b>{html.escape(uname)} — <code>{u['id']}</code>")
    await update.message.reply_text(
        "\n".join(lines),
        parse_mode=ParseMode.HTML,
        reply_markup=admin_back_markup(),
    )


async def execute_broadcast(context: ContextTypes.DEFAULT_TYPE, wiz: Dict[str, Any]) -> Dict[str, Any]:
    audience = wiz.get("audience", "channels")
    text = wiz.get("text", "")
    photo_id = wiz.get("photo_id")
    video_id = wiz.get("video_id")
    btn_text = wiz.get("btn_text")
    btn_url = wiz.get("btn_url")
    pin = bool(wiz.get("pin", False))

    markup = (
        InlineKeyboardMarkup([[InlineKeyboardButton(btn_text, url=btn_url)]])
        if btn_text and _is_valid_http_url(btn_url)
        else None
    )

    targets: List[tuple] = []
    if audience in ("channels", "all"):
        for ch in STATE.get("channels", []):
            if ch.get("admin_active", True):
                targets.append(("channel", ch["chat_id"], ch.get("title", str(ch["chat_id"]))))
    if audience in ("users", "all"):
        for _, u in STATE.get("users", {}).items():
            if not u.get("blocked"):
                targets.append(("user", u["id"], u.get("name", str(u["id"]))))

    sent = 0
    failed = 0
    errors: List[str] = []
    for kind, target_id, label in targets:
        try:
            msg = None
            if photo_id:
                msg = await context.bot.send_photo(
                    chat_id=target_id,
                    photo=photo_id,
                    caption=text[:1024],
                    parse_mode=ParseMode.HTML,
                    reply_markup=markup,
                )
            elif video_id:
                msg = await context.bot.send_video(
                    chat_id=target_id,
                    video=video_id,
                    caption=text[:1024],
                    parse_mode=ParseMode.HTML,
                    reply_markup=markup,
                )
            else:
                msg = await context.bot.send_message(
                    chat_id=target_id,
                    text=text,
                    parse_mode=ParseMode.HTML,
                    reply_markup=markup,
                    disable_web_page_preview=False,
                )
            if kind == "channel" and pin and msg:
                try:
                    await context.bot.pin_chat_message(chat_id=target_id, message_id=msg.message_id, disable_notification=False)
                except Exception:
                    pass
            sent += 1
        except Forbidden as exc:
            failed += 1
            if kind == "user" and str(target_id) in STATE.get("users", {}):
                STATE["users"][str(target_id)]["blocked"] = True
            else:
                errors.append(f"• {html.escape(label)}: <code>{html.escape(str(exc)[:90])}</code>")
        except Exception as exc:
            logger.warning("Broadcast error to %s: %s", target_id, exc)
            failed += 1
            if kind == "channel":
                errors.append(f"• {html.escape(label)}: <code>{html.escape(str(exc)[:90])}</code>")

    STATE["total_ads_sent"] = STATE.get("total_ads_sent", 0) + sent
    save_state(STATE)
    return {"sent": sent, "failed": failed, "errors": errors}


async def handle_text_or_media(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user:
        return
    track_user(update)
    user_id = update.effective_user.id
    text = (update.message.text or "").strip()

    # User Link @Channel Wizard
    ulink = context.user_data.get("user_link_channel")
    if ulink and ulink.get("step") == "awaiting_ref" and text:
        context.user_data.pop("user_link_channel", None)
        chat_ref = text.split()[0].strip()
        ok, err, ch_obj = await _link_user_channel(
            context.bot,
            user_id,
            update.effective_user.full_name or "User",
            chat_ref,
        )
        if not ok or not ch_obj:
            await update.message.reply_text(
                f"❌ {err}",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("🔄 Try Again", callback_data="user:link_channel")],
                    [InlineKeyboardButton("⬅️ Back to Menu", callback_data="menu:home")],
                ]),
            )
            return
        await update.message.reply_text(
            _user_channel_card_text(ch_obj, "✅ <i>Channel linked! Post matches or custom messages below:</i>"),
            parse_mode=ParseMode.HTML,
            reply_markup=build_user_channel_keyboard(str(ch_obj["chat_id"]), ch_obj),
        )
        return

    # User Custom Post Wizard (post directly to user's own connected channel)
    upost = context.user_data.get("user_custom_post")
    if upost and upost.get("step") == "awaiting_content":
        target_id = str(upost.get("chat_id", ""))
        ch = next((c for c in STATE.get("channels", []) if str(c.get("chat_id")) == target_id), None)
        if not ch or (not is_admin(user_id) and ch.get("owner_id") != user_id):
            context.user_data.pop("user_custom_post", None)
            await update.message.reply_text(
                "⚠️ Permission denied or channel not found.",
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back to Menu", callback_data="menu:home")]]),
            )
            return

        raw_caption = update.message.caption_html or update.message.text_html or text or ""
        btn_text = None
        btn_url = None
        cleaned_lines = []
        for line in raw_caption.splitlines():
            if line.strip().upper().startswith("BTN:") and "|" in line:
                btn_part = line.strip()[4:].strip()
                lbl, url = [p.strip() for p in btn_part.split("|", 1)]
                if lbl and _is_valid_http_url(url):
                    btn_text, btn_url = lbl, url
                    continue
            cleaned_lines.append(line)

        context.user_data.pop("user_custom_post", None)
        post_text = "\n".join(cleaned_lines).strip()
        photo_id = update.message.photo[-1].file_id if update.message.photo else None
        video_id = update.message.video.file_id if update.message.video else None
        markup = (
            InlineKeyboardMarkup([[InlineKeyboardButton(btn_text, url=btn_url)]])
            if btn_text and btn_url
            else None
        )
        prog = await update.message.reply_text(
            f"⏳ <b>Running:</b> Posting to <b>{html.escape(ch['title'])}</b>...",
            parse_mode=ParseMode.HTML,
        )
        try:
            if photo_id:
                await context.bot.send_photo(
                    chat_id=ch["chat_id"],
                    photo=photo_id,
                    caption=post_text[:1024],
                    parse_mode=ParseMode.HTML,
                    reply_markup=markup,
                )
            elif video_id:
                await context.bot.send_video(
                    chat_id=ch["chat_id"],
                    video=video_id,
                    caption=post_text[:1024],
                    parse_mode=ParseMode.HTML,
                    reply_markup=markup,
                )
            else:
                await context.bot.send_message(
                    chat_id=ch["chat_id"],
                    text=post_text,
                    parse_mode=ParseMode.HTML,
                    reply_markup=markup,
                    disable_web_page_preview=False,
                )
            STATE["total_posts_sent"] = STATE.get("total_posts_sent", 0) + 1
            save_state(STATE)
            await prog.edit_text(
                f"✅ <b>Posted!</b> Delivered to <b>{html.escape(ch['title'])}</b>.",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("📝 Post Another", callback_data=f"uch:custom_post:{target_id}")],
                    [InlineKeyboardButton("⬅️ Back to Channel", callback_data=f"uch:view:{target_id}")],
                ]),
            )
        except Exception as exc:
            await prog.edit_text(
                f"❌ <b>Failed to post:</b> <code>{html.escape(str(exc)[:140])}</code>",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back to Channel", callback_data=f"uch:view:{target_id}")]]),
            )
        return

    # Quick Channel Post wizard (direct text/photo/video -> channels)
    qpost = context.user_data.get("quick_post_wizard")
    if is_admin(user_id) and qpost and qpost.get("step") == "awaiting_content":
        raw_caption = update.message.caption_html or update.message.text_html or text or ""
        btn_text = None
        btn_url = None
        cleaned_lines = []
        for line in raw_caption.splitlines():
            if line.strip().upper().startswith("BTN:") and "|" in line:
                btn_part = line.strip()[4:].strip()
                lbl, url = [p.strip() for p in btn_part.split("|", 1)]
                if lbl and _is_valid_http_url(url):
                    btn_text, btn_url = lbl, url
                    continue
            cleaned_lines.append(line)

        context.user_data.pop("quick_post_wizard", None)
        wiz = {
            "audience": "channels",
            "text": "\n".join(cleaned_lines).strip(),
            "photo_id": update.message.photo[-1].file_id if update.message.photo else None,
            "video_id": update.message.video.file_id if update.message.video else None,
            "btn_text": btn_text,
            "btn_url": btn_url,
            "pin": False,
        }
        active_channels = [c for c in STATE.get("channels", []) if c.get("admin_active", True)]
        if not active_channels:
            await update.message.reply_text(
                "⚠️ No active Admin channels connected yet.",
                reply_markup=admin_back_markup(),
            )
            return
        prog = await update.message.reply_text(
            f"⏳ <b>Running:</b> Posting directly to {len(active_channels)} channel(s)...",
            parse_mode=ParseMode.HTML,
        )
        stats = await execute_broadcast(context, wiz)
        err_block = ("\n\n<b>Errors:</b>\n" + "\n".join(stats["errors"][:5])) if stats.get("errors") else ""
        await prog.edit_text(
            f"{'✅' if stats['sent'] > 0 else '❌'} <b>Channel Post Finished!</b>\n\n"
            f"• Delivered: <b>{stats['sent']}</b>\n"
            f"• Failed: <b>{stats['failed']}</b>{err_block}",
            parse_mode=ParseMode.HTML,
            reply_markup=admin_back_markup(),
        )
        return

    # Broadcast Ad Wizard
    wiz = context.user_data.get("broadcast_wizard")
    if is_admin(user_id) and wiz and wiz.get("step") == "awaiting_content":
        raw_caption = update.message.caption_html or update.message.text_html or text or ""
        btn_text = None
        btn_url = None
        cleaned_lines = []
        for line in raw_caption.splitlines():
            if line.strip().upper().startswith("BTN:") and "|" in line:
                btn_part = line.strip()[4:].strip()
                lbl, url = [p.strip() for p in btn_part.split("|", 1)]
                if lbl and _is_valid_http_url(url):
                    btn_text, btn_url = lbl, url
                    continue
            cleaned_lines.append(line)

        wiz["text"] = "\n".join(cleaned_lines).strip()
        wiz["photo_id"] = update.message.photo[-1].file_id if update.message.photo else None
        wiz["video_id"] = update.message.video.file_id if update.message.video else None
        wiz["btn_text"] = btn_text
        wiz["btn_url"] = btn_url
        wiz["step"] = "confirm"

        pin_label = "📌 Pin in Channels: ON" if wiz.get("pin") else "📌 Pin in Channels: OFF"
        confirm_kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("🚀 Send Broadcast Ad Now", callback_data="bc:send")],
            [InlineKeyboardButton(pin_label, callback_data="bc:toggle_pin")],
            [
                InlineKeyboardButton("⬅️ Back to Admin", callback_data="admin:home"),
                InlineKeyboardButton("❌ Cancel", callback_data="bc:cancel"),
            ],
        ])
        await update.message.reply_text(
            f"<b>📣 Broadcast Ad Preview Ready (Step 3/3)</b>\n\n"
            f"Audience: <b>{wiz.get('audience', 'channels').upper()}</b>\n"
            f"Button: <b>{html.escape(btn_text) if btn_text else 'None'}</b>\n\n"
            f"Tap <b>Send Broadcast Ad Now</b> below to deliver.",
            parse_mode=ParseMode.HTML,
            reply_markup=confirm_kb,
        )
        return

    # Persistent ReplyKeyboard quick buttons
    if text == "🔴 Live":
        await cmd_live(update, context)
    elif text == "⏰ Upcoming":
        await cmd_upcoming(update, context)
    elif text in ("🏁 Ended", "✅ Ended"):
        await cmd_ended(update, context)
    elif text == "🏏 Cricket":
        await cmd_category(update, context, "cricket")
    elif text == "⚽ Football":
        await cmd_category(update, context, "football")
    elif text == "➕ Add to Channel":
        await cmd_addtochannel(update, context)
    elif text == "📢 Post to My Channel":
        await cmd_postmychannel(update, context)
    elif text == "📺 My Channels":
        await cmd_mychannels(update, context)
    elif text == "📣 Broadcast Ad" and is_admin(user_id):
        await start_broadcast_wizard(update.message, context, prefer_edit=False)
    elif text == "📺 All Channels" and is_admin(user_id):
        await cmd_channels(update, context)
    elif text == "⚙️ Auto-Post" and is_admin(user_id):
        STATE["auto_post"] = not STATE.get("auto_post", False)
        save_state(STATE)
        await update.message.reply_text(
            f"Auto-post is now <b>{'ON' if STATE['auto_post'] else 'OFF'}</b>.",
            parse_mode=ParseMode.HTML,
            reply_markup=admin_back_markup(),
        )
    elif text == "🛠 Admin Menu" and is_admin(user_id):
        await send_admin_home(update.message, prefer_edit=False)
    elif text and not text.startswith("/"):
        context.args = text.split()
        await cmd_search(update, context)


async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    track_user(update)
    query = update.callback_query
    data = query.data or ""
    user_id = query.from_user.id
    bot_username = context.bot.username or "RebornLiveBot"

    if data == "menu:home":
        context.user_data.pop("user_custom_post", None)
        context.user_data.pop("user_link_channel", None)
        await query.answer()
        await safe_edit_or_reply(
            query.message,
            MAIN_MENU_TEXT(),
            reply_markup=build_main_menu_markup(bot_username, user_id),
            prefer_edit=True,
        )
        return

    if data.startswith("menu:"):
        await query.answer("⏳ Fetching latest matches...")
    elif (
        data in ("admin:postlive", "bc:send")
        or data.startswith(("admin:pick_m:", "uch:test:", "uch:postlive:", "uch:pick_m:"))
    ):
        await query.answer("⏳ Running...")
    elif data.startswith(("uch:", "admin:", "bc:", "user:")):
        await query.answer("⏳ Processing...")
    else:
        await query.answer()

    if data in ("menu:live", "menu:upcoming", "menu:ended", "menu:cricket", "menu:football"):
        await safe_edit_or_reply(query.message, "⏳ <b>Loading matches from RSS feed...</b>", prefer_edit=True)
        try:
            if data == "menu:live":
                matches = await fetch_live_matches_resilient()
                heading = "🔴 Live Matches"
            elif data == "menu:upcoming":
                raw = await fetch_rss_matches(RSS_UPCOMING_URL)
                matches = [m for m in raw if m["status"] == "upcoming"] or [
                    m for m in await fetch_rss_matches(RSS_ALL_URL) if m["status"] == "upcoming"
                ]
                heading = "⏰ Upcoming Matches"
            elif data == "menu:ended":
                matches = ([m for m in await fetch_rss_matches() if m["status"] == "ended"] + STATE.get("ended_archive", []))[:15]
                heading = "🏁 Ended Matches"
            elif data == "menu:cricket":
                matches = [
                    m for m in await fetch_rss_matches(f"{RSS_ALL_URL}?category=cricket")
                    if "cricket" in m["category"].lower() or "cricket" in m["title"].lower()
                ]
                heading = "🏏 Cricket Matches"
            else:
                matches = [
                    m for m in await fetch_rss_matches(f"{RSS_ALL_URL}?category=football")
                    if "football" in m["category"].lower() or "football" in m["title"].lower()
                ]
                heading = "⚽ Football Matches"

            await safe_edit_or_reply(
                query.message,
                format_match_list(matches, heading) + "\n\n✅ <i>Updated just now</i>",
                reply_markup=build_match_list_keyboard(data, user_id),
                disable_web_page_preview=True,
                prefer_edit=True,
            )
        except Exception as exc:
            await safe_edit_or_reply(
                query.message,
                f"❌ Could not fetch feed: {html.escape(str(exc))}",
                reply_markup=build_match_list_keyboard(data, user_id),
                prefer_edit=True,
            )
    elif data == "user:addchannel_guide":
        await safe_edit_or_reply(
            query.message,
            "<b>Add Bot to Channel or Group</b>\n\n"
            "Tap below to pick any channel or group where you are Admin (ensure <b>Post Messages</b> is enabled):",
            reply_markup=build_add_to_channel_keyboard(bot_username),
            prefer_edit=True,
        )
    elif data == "user:mychannels":
        await send_my_channels_view(query.message, user_id, prefer_edit=True)
    elif data == "user:post_menu":
        await send_user_post_menu_view(query.message, user_id, prefer_edit=True)
    elif data == "user:link_channel":
        context.user_data["user_link_channel"] = {"step": "awaiting_ref"}
        await safe_edit_or_reply(
            query.message,
            "<b>🔗 Link Your Channel or Group</b>\n\n"
            "Send your channel username (e.g. <code>@my_sports_channel</code>) or chat ID (e.g. <code>-1001234567890</code>) right here.\n\n"
            "<i>Note: You must be an Admin/Owner of that channel, and this bot must already be promoted as Administrator with Post Messages ON.</i>",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back to Menu", callback_data="menu:home")]]),
            prefer_edit=True,
        )

    # User self-service channel settings & posting to their own channel
    elif data.startswith("uch:"):
        parts = data.split(":")
        action = parts[1]
        if action == "view" and len(parts) >= 3:
            target_id = parts[2]
            context.user_data.pop("user_custom_post", None)
            ch = next((c for c in STATE.get("channels", []) if str(c.get("chat_id")) == target_id), None)
            if not ch or (not is_admin(user_id) and ch.get("owner_id") != user_id):
                await query.message.reply_text("Permission denied.")
                return
            await safe_edit_or_reply(
                query.message,
                _user_channel_card_text(ch),
                reply_markup=build_user_channel_keyboard(target_id, ch),
                prefer_edit=True,
            )
        elif action == "pick_post" and len(parts) >= 3:
            target_id = parts[2]
            ch = next((c for c in STATE.get("channels", []) if str(c.get("chat_id")) == target_id), None)
            if not ch or (not is_admin(user_id) and ch.get("owner_id") != user_id):
                await query.message.reply_text("Permission denied.")
                return
            await safe_edit_or_reply(query.message, "⏳ <b>Loading matches for your channel...</b>", prefer_edit=True)
            matches = await fetch_rss_matches()
            if not matches:
                matches = STATE.get("cached_matches", [])
            context.user_data[f"uch_matches:{target_id}"] = matches[:10]
            if not matches:
                await safe_edit_or_reply(
                    query.message,
                    f"ℹ️ No RSS matches loaded right now for <b>{html.escape(ch['title'])}</b>.\n\n"
                    f"You can still use <b>📝 Custom Post</b> to send your own match post or image!",
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton("📝 Custom Post", callback_data=f"uch:custom_post:{target_id}")],
                        [InlineKeyboardButton("⬅️ Back to Channel", callback_data=f"uch:view:{target_id}")],
                    ]),
                    prefer_edit=True,
                )
                return
            rows = []
            for idx, m in enumerate(matches[:10]):
                badge = "🔴" if m["status"] == "live" else ("⏰" if m["status"] == "upcoming" else "🏁")
                rows.append([InlineKeyboardButton(f"{badge} {m['title'][:40]}", callback_data=f"uch:pick_m:{target_id}:{idx}")])
            rows.append([
                InlineKeyboardButton("🔄 Refresh", callback_data=f"uch:pick_post:{target_id}"),
                InlineKeyboardButton("⬅️ Back to Channel", callback_data=f"uch:view:{target_id}"),
            ])
            await safe_edit_or_reply(
                query.message,
                f"<b>🎯 Post Match to {html.escape(ch['title'])}</b>\n\nTap any match below to send its 1200×675 card straight to your channel:",
                reply_markup=InlineKeyboardMarkup(rows),
                prefer_edit=True,
            )
        elif action == "pick_m" and len(parts) >= 4:
            target_id, idx_str = parts[2], parts[3]
            ch = next((c for c in STATE.get("channels", []) if str(c.get("chat_id")) == target_id), None)
            if not ch or (not is_admin(user_id) and ch.get("owner_id") != user_id):
                await query.message.reply_text("Permission denied.")
                return
            matches = context.user_data.get(f"uch_matches:{target_id}") or STATE.get("cached_matches") or []
            if not idx_str.isdigit() or int(idx_str) >= len(matches):
                await safe_edit_or_reply(
                    query.message,
                    "⚠️ Match list expired. Refresh below.",
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton("🔄 Reload Matches", callback_data=f"uch:pick_post:{target_id}")],
                        [InlineKeyboardButton("⬅️ Back to Channel", callback_data=f"uch:view:{target_id}")],
                    ]),
                    prefer_edit=True,
                )
                return
            match = matches[int(idx_str)]
            await safe_edit_or_reply(
                query.message,
                f"⏳ <b>Running:</b> Rendering Webview card & posting <b>{html.escape(match['title'])}</b> to <b>{html.escape(ch['title'])}</b>...",
                prefer_edit=True,
            )
            ok, err = await send_match_to_chat(context.bot, ch["chat_id"], match, ch)
            gc.collect()
            msg_text = (
                f"✅ <b>Finished!</b> Posted <b>{html.escape(match['title'])}</b> to <b>{html.escape(ch['title'])}</b>."
                if ok
                else f"❌ <b>Failed to post:</b> <code>{html.escape(err[:140])}</code>"
            )
            await safe_edit_or_reply(
                query.message,
                msg_text,
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("🎯 Post Another Match", callback_data=f"uch:pick_post:{target_id}")],
                    [InlineKeyboardButton("⬅️ Back to Channel", callback_data=f"uch:view:{target_id}")],
                ]),
                prefer_edit=True,
            )
        elif action == "postlive" and len(parts) >= 3:
            target_id = parts[2]
            ch = next((c for c in STATE.get("channels", []) if str(c.get("chat_id")) == target_id), None)
            if not ch or (not is_admin(user_id) and ch.get("owner_id") != user_id):
                await query.message.reply_text("Permission denied.")
                return
            await safe_edit_or_reply(
                query.message,
                f"⏳ <b>Running:</b> Fetching LIVE matches for <b>{html.escape(ch['title'])}</b>...",
                prefer_edit=True,
            )
            matches = await fetch_live_matches_resilient()
            if not matches:
                await safe_edit_or_reply(
                    query.message,
                    f"ℹ️ No LIVE matches found right now for <b>{html.escape(ch['title'])}</b>.\n\nTry <b>🎯 Post Match</b> or <b>📝 Custom Post</b> instead!",
                    reply_markup=InlineKeyboardMarkup([
                        [
                            InlineKeyboardButton("🎯 Post Match", callback_data=f"uch:pick_post:{target_id}"),
                            InlineKeyboardButton("📝 Custom Post", callback_data=f"uch:custom_post:{target_id}"),
                        ],
                        [InlineKeyboardButton("⬅️ Back to Channel", callback_data=f"uch:view:{target_id}")],
                    ]),
                    prefer_edit=True,
                )
                return
            sent = 0
            last_err = ""
            for idx, m in enumerate(matches, start=1):
                await safe_edit_or_reply(
                    query.message,
                    f"⏳ <b>Running ({idx}/{len(matches)}):</b> Posting <b>{html.escape(m['title'])}</b> to <b>{html.escape(ch['title'])}</b>...",
                    prefer_edit=True,
                )
                ok, err = await send_match_to_chat(context.bot, ch["chat_id"], m, ch)
                if ok:
                    sent += 1
                elif err:
                    last_err = err
            gc.collect()
            err_note = f"\n\n⚠️ <code>{html.escape(last_err[:120])}</code>" if (sent == 0 and last_err) else ""
            await safe_edit_or_reply(
                query.message,
                f"{'✅' if sent > 0 else '❌'} <b>Finished!</b> Sent <b>{sent}/{len(matches)}</b> live match(es) to <b>{html.escape(ch['title'])}</b>.{err_note}",
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back to Channel", callback_data=f"uch:view:{target_id}")]]),
                prefer_edit=True,
            )
        elif action == "custom_post" and len(parts) >= 3:
            target_id = parts[2]
            ch = next((c for c in STATE.get("channels", []) if str(c.get("chat_id")) == target_id), None)
            if not ch or (not is_admin(user_id) and ch.get("owner_id") != user_id):
                await query.message.reply_text("Permission denied.")
                return
            context.user_data["user_custom_post"] = {"step": "awaiting_content", "chat_id": target_id}
            await safe_edit_or_reply(
                query.message,
                f"<b>📝 Custom Post → {html.escape(ch['title'])}</b>\n\n"
                f"Send any <b>Text, Photo, or Video</b> here now and the bot will publish it straight to your channel.\n\n"
                f"<i>Optional button:</i> Add a final line like:\n"
                f"<code>BTN: Watch Live | https://example.com/live</code>",
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back to Channel", callback_data=f"uch:view:{target_id}")]]),
                prefer_edit=True,
            )
        elif action in ("sf", "cf") and len(parts) >= 4:
            val, target_id = parts[2], parts[3]
            ch = next((c for c in STATE.get("channels", []) if str(c.get("chat_id")) == target_id), None)
            if not ch or (not is_admin(user_id) and ch.get("owner_id") != user_id):
                await query.message.reply_text("Permission denied.")
                return
            if action == "sf":
                ch["status_filter"] = val
            else:
                ch["category_filter"] = val
            save_state(STATE)
            await safe_edit_or_reply(
                query.message,
                _user_channel_card_text(ch, f"✅ <i>Filter saved ({val})</i>"),
                reply_markup=build_user_channel_keyboard(target_id, ch),
                prefer_edit=True,
            )
        elif action in ("pause", "resume", "del", "test") and len(parts) >= 3:
            target_id = parts[2]
            ch = next((c for c in STATE.get("channels", []) if str(c.get("chat_id")) == target_id), None)
            if not ch or (not is_admin(user_id) and ch.get("owner_id") != user_id):
                await query.message.reply_text("Permission denied.")
                return
            if action == "test":
                matches = await fetch_rss_matches()
                sample = (matches or STATE.get("cached_matches") or [{
                    "guid": f"test-{int(datetime.now().timestamp())}",
                    "title": "RebornLive Channel Connection Test",
                    "tournament": "Bot Delivery Check",
                    "category": "sports",
                    "status": "live",
                    "bdt_time": datetime.now(BDT_TZ).strftime("%d %b %Y, %I:%M %p BDT"),
                    "thumbnail": "",
                    "link": RSS_BASE_URL,
                    "description": "Test match card confirming your channel can receive automatic broadcasts.",
                }])[0]
                ok, err = await send_match_to_chat(context.bot, ch["chat_id"], sample, ch)
                status_note = "✅ <i>Test post delivered to channel!</i>" if ok else f"❌ <i>Test post failed: {html.escape(err[:120])}</i>"
                await safe_edit_or_reply(
                    query.message,
                    _user_channel_card_text(ch, status_note),
                    reply_markup=build_user_channel_keyboard(target_id, ch),
                    prefer_edit=True,
                )
            elif action == "del":
                STATE["channels"] = [c for c in STATE.get("channels", []) if str(c.get("chat_id")) != target_id]
                save_state(STATE)
                await safe_edit_or_reply(
                    query.message,
                    f"🗑 Removed channel <code>{html.escape(target_id)}</code>.",
                    reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back to Menu", callback_data="menu:home")]]),
                    prefer_edit=True,
                )
            else:
                ch["auto_post"] = (action == "resume")
                ch["user_enabled"] = (action == "resume")
                save_state(STATE)
                await safe_edit_or_reply(
                    query.message,
                    _user_channel_card_text(ch, f"✅ <i>{'Resumed' if ch['auto_post'] else 'Paused'}</i>"),
                    reply_markup=build_user_channel_keyboard(target_id, ch),
                    prefer_edit=True,
                )

    # Broadcast Ad Wizard Callbacks
    elif data.startswith("bc:") and is_admin(user_id):
        if data == "bc:cancel":
            context.user_data.pop("broadcast_wizard", None)
            await safe_edit_or_reply(
                query.message,
                "❌ Broadcast Ad cancelled.",
                reply_markup=admin_back_markup(),
                prefer_edit=True,
            )
        elif data.startswith("bc:aud:"):
            aud = data.split("bc:aud:", 1)[1]
            context.user_data["broadcast_wizard"] = {"step": "awaiting_content", "audience": aud, "pin": False}
            await safe_edit_or_reply(
                query.message,
                f"<b>📣 Broadcast Ad Wizard (Step 2/3)</b>\n"
                f"Audience: <b>{aud.upper()}</b>\n\n"
                f"Now send your Ad message (Text, Photo with caption, or Video with caption).\n\n"
                f"<i>Optional inline button:</i> Add a final line like:\n"
                f"<code>BTN: Join VIP Channel | https://t.me/your_link</code>",
                reply_markup=InlineKeyboardMarkup([[
                    InlineKeyboardButton("⬅️ Back", callback_data="admin:broadcast_start"),
                    InlineKeyboardButton("❌ Cancel", callback_data="bc:cancel"),
                ]]),
                prefer_edit=True,
            )
        elif data == "bc:toggle_pin":
            wiz = context.user_data.get("broadcast_wizard")
            if wiz:
                wiz["pin"] = not wiz.get("pin", False)
                pin_label = "📌 Pin in Channels: ON" if wiz["pin"] else "📌 Pin in Channels: OFF"
                confirm_kb = InlineKeyboardMarkup([
                    [InlineKeyboardButton("🚀 Send Broadcast Ad Now", callback_data="bc:send")],
                    [InlineKeyboardButton(pin_label, callback_data="bc:toggle_pin")],
                    [
                        InlineKeyboardButton("⬅️ Back to Admin", callback_data="admin:home"),
                        InlineKeyboardButton("❌ Cancel", callback_data="bc:cancel"),
                    ],
                ])
                await query.message.edit_reply_markup(reply_markup=confirm_kb)
        elif data == "bc:send":
            wiz = context.user_data.pop("broadcast_wizard", None)
            if not wiz:
                await safe_edit_or_reply(
                    query.message,
                    "Broadcast session expired. Start again below.",
                    reply_markup=admin_back_markup(),
                    prefer_edit=True,
                )
                return
            await safe_edit_or_reply(query.message, "⏳ <b>Running:</b> Delivering Broadcast Ad to recipients...", prefer_edit=True)
            stats = await execute_broadcast(context, wiz)
            err_note = ("\n\n<b>Channel Errors:</b>\n" + "\n".join(stats["errors"][:5])) if stats.get("errors") else ""
            await safe_edit_or_reply(
                query.message,
                f"✅ <b>Broadcast Ad Finished!</b>\n\n"
                f"• Delivered: <b>{stats['sent']}</b>\n"
                f"• Failed / Blocked: <b>{stats['failed']}</b>{err_note}",
                reply_markup=admin_back_markup(),
                prefer_edit=True,
            )

    # Admin Panel Callbacks
    elif data.startswith("admin:") and is_admin(user_id):
        if data == "admin:home":
            context.user_data.pop("quick_post_wizard", None)
            await send_admin_home(query.message, prefer_edit=True)
        elif data == "admin:broadcast_start":
            await start_broadcast_wizard(query.message, context, prefer_edit=True)
        elif data == "admin:quick_post":
            active_cnt = sum(1 for c in STATE.get("channels", []) if c.get("admin_active", True))
            context.user_data["quick_post_wizard"] = {"step": "awaiting_content"}
            await safe_edit_or_reply(
                query.message,
                f"<b>📝 Quick Channel Post</b>\n\n"
                f"Send any <b>Text, Photo, or Video</b> here now and the bot will post it straight to your <b>{active_cnt}</b> active channel(s).\n\n"
                f"<i>Optional Watch button:</i> Add a final line like:\n"
                f"<code>BTN: Watch Live HD | https://example.com/live</code>",
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back to Admin", callback_data="admin:home")]]),
                prefer_edit=True,
            )
        elif data == "admin:pick_post":
            await safe_edit_or_reply(query.message, "⏳ <b>Loading matches to post...</b>", prefer_edit=True)
            matches = await fetch_rss_matches()
            if not matches:
                matches = STATE.get("cached_matches", [])
            context.user_data["pick_post_matches"] = matches[:10]
            if not matches:
                diag = LAST_RSS_DIAGNOSTIC.get("detail", "")
                diag_line = f"⚠️ <code>{html.escape(diag)}</code>\n\n" if diag else ""
                await safe_edit_or_reply(
                    query.message,
                    f"ℹ️ No matches available in RSS feed yet.\n"
                    f"{diag_line}"
                    f"Use <b>📝 Quick Channel Post</b> to post custom match updates anytime!",
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton("📝 Quick Channel Post", callback_data="admin:quick_post")],
                        [InlineKeyboardButton("⬅️ Back to Admin", callback_data="admin:home")],
                    ]),
                    prefer_edit=True,
                )
                return
            rows = []
            for idx, m in enumerate(matches[:10]):
                badge = "🔴" if m["status"] == "live" else ("⏰" if m["status"] == "upcoming" else "🏁")
                rows.append([InlineKeyboardButton(f"{badge} {m['title'][:42]}", callback_data=f"admin:pick_m:{idx}")])
            rows.append([
                InlineKeyboardButton("🔄 Refresh Feed", callback_data="admin:pick_post"),
                InlineKeyboardButton("⬅️ Back to Admin", callback_data="admin:home"),
            ])
            await safe_edit_or_reply(
                query.message,
                "<b>🎯 Pick & Post Match</b>\n\nTap any match below to render its 1200×675 card & post immediately to all active Admin channels:",
                reply_markup=InlineKeyboardMarkup(rows),
                prefer_edit=True,
            )
        elif data.startswith("admin:pick_m:"):
            idx_str = data.split("admin:pick_m:", 1)[1]
            matches = context.user_data.get("pick_post_matches") or STATE.get("cached_matches") or []
            if not idx_str.isdigit() or int(idx_str) >= len(matches):
                await safe_edit_or_reply(
                    query.message,
                    "⚠️ Match list expired. Refresh below.",
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton("🔄 Reload Matches", callback_data="admin:pick_post")],
                        [InlineKeyboardButton("⬅️ Back to Admin", callback_data="admin:home")],
                    ]),
                    prefer_edit=True,
                )
                return
            target_match = matches[int(idx_str)]
            active_channels = [c for c in STATE.get("channels", []) if c.get("admin_active", True)]
            if not active_channels:
                await safe_edit_or_reply(
                    query.message,
                    "⚠️ No active Admin channels connected yet.",
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton("➕ Add Bot to Channel", callback_data="user:addchannel_guide")],
                        [InlineKeyboardButton("⬅️ Back to Admin", callback_data="admin:home")],
                    ]),
                    prefer_edit=True,
                )
                return
            await safe_edit_or_reply(
                query.message,
                f"⏳ <b>Running:</b> Rendering Webview card & posting <b>{html.escape(target_match['title'])}</b> to {len(active_channels)} channel(s)...",
                prefer_edit=True,
            )
            sent, errors = await _post_single_match_to_channels(context.bot, target_match, active_channels)
            err_block = ("\n\n<b>Channel Errors:</b>\n" + "\n".join(errors[:5])) if errors else ""
            await safe_edit_or_reply(
                query.message,
                f"{'✅' if sent > 0 else '❌'} <b>Finished!</b> Posted <b>{html.escape(target_match['title'])}</b> to <b>{sent}/{len(active_channels)}</b> channel(s).{err_block}",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("🎯 Pick Another Match", callback_data="admin:pick_post")],
                    [InlineKeyboardButton("⬅️ Back to Admin", callback_data="admin:home")],
                ]),
                prefer_edit=True,
            )
        elif data == "admin:toggle_auto":
            STATE["auto_post"] = not STATE.get("auto_post", False)
            save_state(STATE)
            await safe_edit_or_reply(
                query.message,
                _admin_home_text() + "\n\n✅ <i>Updated Auto-Post setting</i>",
                reply_markup=build_admin_panel_keyboard(),
                prefer_edit=True,
            )
        elif data == "admin:toggle_card":
            STATE["use_webview_card"] = not STATE.get("use_webview_card", True)
            save_state(STATE)
            await safe_edit_or_reply(
                query.message,
                _admin_home_text() + "\n\n✅ <i>Updated Card Design setting</i>",
                reply_markup=build_admin_panel_keyboard(),
                prefer_edit=True,
            )
        elif data == "admin:autopost_on":
            STATE["auto_post"] = True
            save_state(STATE)
            active_cnt = sum(1 for c in STATE.get("channels", []) if c.get("admin_active", True) and c.get("auto_post", True))
            await safe_edit_or_reply(
                query.message,
                f"✅ <b>Auto-Post Enabled</b> across {active_cnt} active admin channel(s).",
                reply_markup=admin_back_markup(),
                prefer_edit=True,
            )
        elif data.startswith("admin:pause_ch:"):
            target_id = data.split("admin:pause_ch:", 1)[1]
            for ch in STATE.get("channels", []):
                if str(ch.get("chat_id")) == target_id:
                    ch["auto_post"] = False
            save_state(STATE)
            await safe_edit_or_reply(
                query.message,
                f"⏸ <b>Finished:</b> Paused auto-posting for <code>{html.escape(target_id)}</code>.",
                reply_markup=admin_back_markup(),
                prefer_edit=True,
            )
        elif data.startswith("admin:resume_ch:"):
            target_id = data.split("admin:resume_ch:", 1)[1]
            for ch in STATE.get("channels", []):
                if str(ch.get("chat_id")) == target_id:
                    ch["auto_post"] = True
            save_state(STATE)
            await safe_edit_or_reply(
                query.message,
                f"▶️ <b>Finished:</b> Resumed auto-posting for <code>{html.escape(target_id)}</code>.",
                reply_markup=admin_back_markup(),
                prefer_edit=True,
            )
        elif data == "admin:postlive":
            await safe_edit_or_reply(query.message, "⏳ <b>Running:</b> Fetching LIVE matches...", prefer_edit=True)
            await _run_postlive_flow(query.message, context.bot)
        elif data == "admin:channels":
            await safe_edit_or_reply(
                query.message,
                _format_channels_summary(),
                reply_markup=_channels_panel_markup(),
                prefer_edit=True,
            )
        elif data == "admin:verify_channels":
            channels = STATE.get("channels", [])
            if not channels:
                await safe_edit_or_reply(
                    query.message,
                    _format_channels_summary(),
                    reply_markup=_channels_panel_markup(),
                    prefer_edit=True,
                )
                return
            await safe_edit_or_reply(query.message, "⏳ <b>Verifying channel permissions...</b>", prefer_edit=True)
            for ch in channels:
                try:
                    chat_obj = await context.bot.get_chat(ch["chat_id"])
                    me_m = await context.bot.get_chat_member(chat_obj.id, context.bot.id)
                    cnt = await context.bot.get_chat_member_count(chat_obj.id)
                    ch["chat_id"] = str(chat_obj.id)
                    ch["title"] = chat_obj.title or ch["title"]
                    ch["members"] = cnt
                    ch["admin_active"] = me_m.status in (ChatMember.ADMINISTRATOR, ChatMember.OWNER)
                    if chat_obj.type == "channel":
                        ch["can_post"] = getattr(me_m, "can_post_messages", True) is not False
                    else:
                        ch["can_post"] = getattr(me_m, "can_send_messages", True) is not False
                except Exception:
                    ch["admin_active"] = False
            save_state(STATE)
            await safe_edit_or_reply(
                query.message,
                _format_channels_summary() + "\n\n✅ <i>Verification complete</i>",
                reply_markup=_channels_panel_markup(),
                prefer_edit=True,
            )
        elif data == "admin:stats":
            total_members = sum(c.get("members", 0) for c in STATE.get("channels", []))
            total_users = len(STATE.get("users", {}))
            await safe_edit_or_reply(
                query.message,
                f"<b>📊 Network Growth & Bot Stats</b>\n\n"
                f"• Managed Channels/Groups: <b>{len(STATE.get('channels', []))}</b>\n"
                f"• Combined Channel Reach: <b>{total_members:,}</b>\n"
                f"• Bot Subscribers (DM): <b>{total_users:,}</b>\n"
                f"• Total Match Posts: <b>{STATE.get('total_posts_sent', 0):,}</b>\n"
                f"• Broadcast Ads Sent: <b>{STATE.get('total_ads_sent', 0):,}</b>\n"
                f"• Auto-Post: <b>{'Enabled' if STATE.get('auto_post') else 'Paused'}</b>",
                reply_markup=admin_back_markup("admin:stats"),
                prefer_edit=True,
            )


async def handle_my_chat_member(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Auto-detect when any user or admin promotes/removes the bot in a channel or group."""
    event = update.my_chat_member
    if not event:
        return
    chat = event.chat
    if chat.type not in ("channel", "group", "supergroup"):
        return

    new_member = event.new_chat_member
    new_status = new_member.status
    actor = event.from_user
    actor_id = actor.id if actor else None
    actor_name = actor.full_name if actor else "Unknown"
    chat_id_str = str(chat.id)
    uname_tag = f"@{chat.username}".lower() if getattr(chat, "username", None) else ""
    title = chat.title or (f"@{chat.username}" if chat.username else chat_id_str)
    channels: List[Dict[str, Any]] = STATE.setdefault("channels", [])
    existing = next(
        (
            c for c in channels
            if str(c.get("chat_id")) == chat_id_str
            or (uname_tag and str(c.get("chat_id", "")).lower() == uname_tag)
            or (uname_tag and str(c.get("username", "")).lower() == uname_tag)
        ),
        None,
    )

    if new_status in (ChatMember.ADMINISTRATOR, ChatMember.OWNER):
        member_count = 0
        try:
            member_count = await context.bot.get_chat_member_count(chat.id)
        except Exception:
            pass

        can_post = True
        if chat.type == "channel":
            can_post = getattr(new_member, "can_post_messages", True) is not False

        if existing:
            existing["chat_id"] = chat_id_str
            if uname_tag:
                existing["username"] = f"@{chat.username}"
            existing["title"] = title
            existing["chat_type"] = chat.type
            existing["admin_active"] = True
            existing["can_post"] = can_post
            existing["auto_post"] = True
            if actor_id and not is_admin(actor_id):
                existing["user_enabled"] = True
            existing["members"] = member_count or existing.get("members", 0)
            existing["auto_detected"] = True
            if actor_id:
                existing["owner_id"] = actor_id
                existing["owner_name"] = actor_name
            ch_obj = existing
        else:
            ch_obj = {
                "chat_id": chat_id_str,
                "username": f"@{chat.username}" if chat.username else "",
                "title": title,
                "chat_type": chat.type,
                "status_filter": "all",
                "category_filter": "all",
                "attach_growth": True,
                "auto_post": True,
                "user_enabled": bool(actor_id and not is_admin(actor_id)),
                "admin_active": True,
                "can_post": can_post,
                "auto_detected": True,
                "owner_id": actor_id,
                "owner_name": actor_name,
                "members": member_count,
                "detected_at": datetime.now(BDT_TZ).isoformat(),
            }
            channels.append(ch_obj)
        save_state(STATE)
        logger.info("Auto-detected Admin promotion in %s (%s) by %s (can_post=%s)", title, chat_id_str, actor_name, can_post)

        perm_warning = "" if can_post else "\n\n⚠️ <b>Warning:</b> Please turn ON the <b>Post Messages</b> permission for this bot in Administrators!"

        if actor_id and not is_admin(actor_id):
            try:
                await context.bot.send_message(
                    chat_id=actor_id,
                    text=(
                        f"🎉 <b>Channel Connected!</b>\n\n"
                        f"📺 <b>{html.escape(title)}</b> is now linked.\n"
                        f"Use <b>🎯 Post Match</b>, <b>🔴 Post All Live</b>, or <b>📝 Custom Post</b> to post directly to your channel, or customize auto-post filters below:{perm_warning}"
                    ),
                    parse_mode=ParseMode.HTML,
                    reply_markup=build_user_channel_keyboard(chat_id_str, ch_obj),
                )
            except Exception:
                pass

        auto_state = "ON" if STATE.get("auto_post") else "PAUSED (safe mode — send /autopost on to start)"
        keyboard = [
            [InlineKeyboardButton("▶️ Turn Global Auto-Post ON", callback_data="admin:autopost_on")],
            [InlineKeyboardButton("⏸ Pause This Channel", callback_data=f"admin:pause_ch:{chat_id_str}")],
            [InlineKeyboardButton("🛠 Open Admin Panel", callback_data="admin:home")],
        ]
        for admin_id in ADMIN_IDS:
            try:
                await context.bot.send_message(
                    chat_id=admin_id,
                    text=(
                        f"✅ <b>New Admin Channel Connected!</b>\n\n"
                        f"📺 <b>{html.escape(title)}</b> (<code>{html.escape(chat_id_str)}</code>)\n"
                        f"👤 Added by: {html.escape(actor_name)} (<code>{actor_id}</code>)\n"
                        f"👥 Members: <b>{member_count:,}</b>\n"
                        f"⚙️ Global Auto-Post: <b>{auto_state}</b>{perm_warning}"
                    ),
                    parse_mode=ParseMode.HTML,
                    reply_markup=InlineKeyboardMarkup(keyboard),
                )
            except Exception as exc:
                logger.warning("Could not notify admin %s: %s", admin_id, exc)

    elif new_status in (ChatMember.LEFT, ChatMember.BANNED, ChatMember.RESTRICTED, ChatMember.MEMBER):
        if existing:
            existing["admin_active"] = False
            existing["auto_post"] = False
            save_state(STATE)
            logger.info("Bot removed/demoted from %s (%s); posting stopped.", title, chat_id_str)
            for admin_id in ADMIN_IDS:
                try:
                    await context.bot.send_message(
                        chat_id=admin_id,
                        text=(
                            f"⛔ <b>Admin Access Removed — Posting Stopped</b>\n\n"
                            f"📺 <b>{html.escape(title)}</b> (<code>{html.escape(chat_id_str)}</code>)\n"
                            f"Auto-posting to this chat has been automatically disabled."
                        ),
                        parse_mode=ParseMode.HTML,
                        reply_markup=admin_back_markup(),
                    )
                except Exception:
                    pass


async def rss_autopost_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    global_auto = bool(STATE.get("auto_post", False))
    channels = [
        c for c in STATE.get("channels", [])
        if c.get("admin_active", True)
        and c.get("auto_post", True)
        and (global_auto or (not is_admin(c.get("owner_id")) and c.get("user_enabled", False)))
    ]
    if not channels:
        return
    try:
        matches = await fetch_rss_matches()
    except Exception as exc:
        logger.warning("RSS auto-post poll failed: %s", exc)
        return

    posted = STATE.setdefault("posted", {})
    changed = False
    for match in matches:
        guid = match["guid"]
        status = match["status"]
        prev = posted.get(guid)
        should_post = (prev is None) or (prev.get("status") == "upcoming" and status == "live")
        if not should_post or status == "ended":
            continue

        target_channels = []
        for ch in channels:
            s_filter = ch.get("status_filter", "all")
            c_filter = ch.get("category_filter", "all")
            if s_filter != "all" and s_filter != status:
                continue
            if c_filter != "all" and c_filter != match["category"]:
                continue
            target_channels.append(ch)

        if target_channels:
            card_bytes = await build_match_card_once(match)
            for ch in target_channels:
                await send_match_to_chat(context.bot, ch["chat_id"], match, ch, card_bytes=card_bytes)
            del card_bytes

        posted[guid] = {
            "status": status,
            "title": match["title"],
            "tournament": match["tournament"],
            "category": match["category"],
            "bdt_time": match["bdt_time"],
            "thumbnail": match["thumbnail"],
            "link": match["link"],
            "posted_at": datetime.now(BDT_TZ).isoformat(),
        }
        changed = True

    if changed:
        save_state(STATE)
    gc.collect()


async def post_init(app: Application) -> None:
    """Configure Telegram 3-line Menu commands separately for regular users and Admin IDs."""
    user_commands = [
        BotCommand("start", "Open main menu & add bot to channel"),
        BotCommand("live", "Show all LIVE matches now"),
        BotCommand("upcoming", "Show upcoming matches (BDT)"),
        BotCommand("ended", "Show recently ended matches"),
        BotCommand("search", "Search any match, team or tournament"),
        BotCommand("cricket", "Cricket matches"),
        BotCommand("football", "Football matches"),
        BotCommand("postmychannel", "Post match or custom post to your channel"),
        BotCommand("addtochannel", "Add bot to your channel or group"),
        BotCommand("linkchannel", "Connect your channel by @username or ID"),
        BotCommand("mychannels", "Manage your connected channels"),
    ]
    admin_commands = user_commands + [
        BotCommand("admin", "Full-Control Admin Panel"),
        BotCommand("broadcast", "Send Broadcast Ad to channels & users"),
        BotCommand("ad", "Quick Broadcast Ad wizard"),
        BotCommand("channels", "View all network channels & groups"),
        BotCommand("addchannel", "Add a channel by @username or ID"),
        BotCommand("post", "Post a match to all channels"),
        BotCommand("postlive", "Broadcast all LIVE matches now"),
        BotCommand("promote", "Cross-promote another channel/group"),
        BotCommand("autopost", "Toggle Auto-Post ON / OFF"),
        BotCommand("stats", "Network member reach & stats"),
        BotCommand("users", "Bot users directory"),
    ]

    try:
        await app.bot.set_my_commands(user_commands, scope=BotCommandScopeDefault())
        await app.bot.set_chat_menu_button(menu_button=MenuButtonCommands())
        for admin_id in ADMIN_IDS:
            await app.bot.set_my_commands(admin_commands, scope=BotCommandScopeChat(chat_id=admin_id))
        logger.info("Configured 3-line Telegram Menu commands for users & %d admin(s)", len(ADMIN_IDS))
    except Exception as exc:
        logger.warning("Failed to configure Telegram menu commands: %s", exc)


def main() -> None:
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN is missing. Set BOT_TOKEN in .env before starting bot.py")

    app = Application.builder().token(BOT_TOKEN).post_init(post_init).build()
    app.add_handler(ChatMemberHandler(handle_my_chat_member, ChatMemberHandler.MY_CHAT_MEMBER))
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_start))
    app.add_handler(CommandHandler("live", cmd_live))
    app.add_handler(CommandHandler("upcoming", cmd_upcoming))
    app.add_handler(CommandHandler("ended", cmd_ended))
    app.add_handler(CommandHandler("cricket", lambda u, c: cmd_category(u, c, "cricket")))
    app.add_handler(CommandHandler("football", lambda u, c: cmd_category(u, c, "football")))
    app.add_handler(CommandHandler("search", cmd_search))
    app.add_handler(CommandHandler("addtochannel", cmd_addtochannel))
    app.add_handler(CommandHandler("linkchannel", cmd_linkchannel))
    app.add_handler(CommandHandler("postmychannel", cmd_postmychannel))
    app.add_handler(CommandHandler("mychannels", cmd_mychannels))
    app.add_handler(CommandHandler("admin", cmd_admin))
    app.add_handler(CommandHandler("broadcast", cmd_broadcast))
    app.add_handler(CommandHandler("ad", cmd_broadcast))
    app.add_handler(CommandHandler("addchannel", cmd_addchannel))
    app.add_handler(CommandHandler("removechannel", cmd_removechannel))
    app.add_handler(CommandHandler("channels", cmd_channels))
    app.add_handler(CommandHandler("post", cmd_post))
    app.add_handler(CommandHandler("postlive", cmd_postlive))
    app.add_handler(CommandHandler("promote", cmd_promote))
    app.add_handler(CommandHandler("autopost", cmd_autopost))
    app.add_handler(CommandHandler("stats", cmd_stats))
    app.add_handler(CommandHandler("users", cmd_users))
    app.add_handler(CallbackQueryHandler(handle_callback))
    app.add_handler(MessageHandler((filters.TEXT | filters.PHOTO | filters.VIDEO) & ~filters.COMMAND, handle_text_or_media))

    app.job_queue.run_repeating(rss_autopost_job, interval=POLL_INTERVAL, first=10)
    logger.info("RebornLive Telegram Bot started (poll interval: %ss | auto_post=%s)", POLL_INTERVAL, STATE.get("auto_post"))
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
