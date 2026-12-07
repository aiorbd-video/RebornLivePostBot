import asyncio
import gc
import html
import io
import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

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
from telegram.error import Forbidden
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    ChatMemberHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from card_renderer import render_match_card_bytes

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
POLL_INTERVAL = max(30, int(os.getenv("POLL_INTERVAL_SECONDS", "90")))
BDT_TZ = pytz.timezone("Asia/Dhaka")
STATE_FILE = Path(__file__).parent / "bot_state.json"
MAX_THUMB_BYTES = 4 * 1024 * 1024  # Cap remote thumbnail downloads at 4MB to protect VPS RAM
CARD_RENDER_SEMAPHORE = asyncio.Semaphore(1)  # Serialize Pillow renders so concurrent clicks never spike RAM


def default_state() -> Dict[str, Any]:
    return {
        # Safe default: stay paused until admin explicitly enables via /autopost on or Admin button
        "auto_post": os.getenv("AUTO_POST_DEFAULT", "false").lower() in ("true", "1", "yes"),
        "use_webview_card": os.getenv("USE_WEBVIEW_CARD", "true").lower() in ("true", "1", "yes"),
        "rss_all_url": RSS_ALL_URL,
        "channels": [],
        "users": {},  # str(user_id) -> {"id": int, "name": str, "username": str, "joined_at": str}
        "posted": {},  # guid -> {"status": "upcoming"|"live", "posted_at": iso}
        "ended_archive": [],
        "growth": {
            "enabled": bool(os.getenv("GROWTH_INVITE_LINK", "").strip()),
            "name": os.getenv("GROWTH_CHANNEL_NAME", "RebornLive Community"),
            "invite_link": os.getenv("GROWTH_INVITE_LINK", "https://t.me/"),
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


async def fetch_rss_matches(url: Optional[str] = None) -> List[Dict[str, Any]]:
    target_url = url or STATE.get("rss_all_url") or RSS_ALL_URL
    async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
        resp = await client.get(target_url)
        resp.raise_for_status()
        content_type = resp.headers.get("content-type", "").lower()
        text = resp.text
        if "<rss" not in text.lower() and "<feed" not in text.lower() and "html" in content_type:
            logger.warning("RSS URL returned HTML instead of XML: %s", target_url)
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
        matches.append({
            "guid": str(guid),
            "title": title,
            "tournament": str(tournament),
            "category": detect_category(entry),
            "status": detect_status(entry),
            "bdt_time": format_bdt(entry),
            "thumbnail": extract_thumbnail(entry),
            "link": entry.get("link", RSS_BASE_URL),
            "description": desc[:260],
        })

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


def build_match_caption(match: Dict[str, Any], channel: Optional[Dict[str, Any]] = None) -> str:
    """Builds a clean, scannable Telegram channel card using native HTML blockquote formatting."""
    status = match["status"]
    if status == "live":
        status_line = "🔴 <b>LIVE NOW — STREAMING</b>"
    elif status == "upcoming":
        status_line = "⏰ <b>UPCOMING FIXTURE</b>"
    else:
        status_line = "🏁 <b>FULL TIME · ENDED</b>"

    icon = sport_emoji(match.get("category", "sports"))
    title = html.escape(match["title"])
    tournament = html.escape(match.get("tournament", "Live Sports"))
    category = html.escape(match.get("category", "sports").title())
    bdt_time = html.escape(match.get("bdt_time", ""))
    link = html.escape(match.get("link", RSS_BASE_URL))
    desc = html.escape((match.get("description") or "").strip())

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
        lines.append(f"<i>{desc[:140]}</i>")

    lines.append("")
    lines.append(f"▶️ <a href=\"{link}\"><b>Watch Match Live HD</b></a>")

    growth = STATE.get("growth", {})
    use_growth = (channel.get("attach_growth", True) if channel else True) and growth.get("enabled")
    if use_growth and growth.get("invite_link", "").startswith("http"):
        g_name = html.escape(growth.get("name", "Backup Channel"))
        g_link = html.escape(growth.get("invite_link", ""))
        lines.append("━━━━━━━━━━━━━━━")
        lines.append(f"📢 <b>Join Backup:</b> <a href=\"{g_link}\">{g_name}</a>")

    return "\n".join(lines)


def build_match_keyboard(match: Dict[str, Any], channel: Optional[Dict[str, Any]] = None) -> InlineKeyboardMarkup:
    label = "📺 Watch Live HD" if match["status"] == "live" else "📺 Open Match Stream"
    buttons = [
        [InlineKeyboardButton(label, url=match.get("link", RSS_BASE_URL))]
    ]
    growth = STATE.get("growth", {})
    use_growth = (channel.get("attach_growth", True) if channel else True) and growth.get("enabled")
    if use_growth and growth.get("invite_link", "").startswith("http"):
        g_label = growth.get("button_label") or "Join Backup Channel"
        buttons.append([InlineKeyboardButton(f"🚀 {g_label}", url=growth["invite_link"])])
    return InlineKeyboardMarkup(buttons)


async def _fetch_thumbnail_bytes(url: str) -> Optional[bytes]:
    if not url or not url.startswith("http"):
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
    if not STATE.get("use_webview_card", True):
        return None
    async with CARD_RENDER_SEMAPHORE:
        try:
            thumb_bytes = await _fetch_thumbnail_bytes(match.get("thumbnail", ""))
            return await asyncio.to_thread(render_match_card_bytes, match, thumb_bytes)
        except Exception as exc:
            logger.warning("Webview card render fallback: %s", exc)
            return None


async def send_match_to_chat(
    bot: Any,
    chat_id: str,
    match: Dict[str, Any],
    channel: Optional[Dict[str, Any]] = None,
    card_bytes: Optional[bytes] = None,
) -> bool:
    caption = build_match_caption(match, channel)
    markup = build_match_keyboard(match, channel)
    thumb = match.get("thumbnail", "")
    use_card = STATE.get("use_webview_card", True)
    try:
        if use_card:
            rendered = card_bytes if card_bytes is not None else await build_match_card_once(match)
            if rendered:
                bio = io.BytesIO(rendered)
                bio.name = "match-card.jpg"
                try:
                    await bot.send_photo(
                        chat_id=chat_id,
                        photo=bio,
                        caption=caption,
                        parse_mode=ParseMode.HTML,
                        reply_markup=markup,
                    )
                    STATE["total_posts_sent"] = STATE.get("total_posts_sent", 0) + 1
                    save_state(STATE)
                    return True
                finally:
                    bio.close()

        if thumb.startswith("http"):
            await bot.send_photo(
                chat_id=chat_id,
                photo=thumb,
                caption=caption,
                parse_mode=ParseMode.HTML,
                reply_markup=markup,
            )
        else:
            await bot.send_message(
                chat_id=chat_id,
                text=caption,
                parse_mode=ParseMode.HTML,
                reply_markup=markup,
                disable_web_page_preview=False,
            )
        STATE["total_posts_sent"] = STATE.get("total_posts_sent", 0) + 1
        save_state(STATE)
        return True
    except Forbidden as exc:
        logger.warning("Bot removed or lacks admin rights in %s: %s", chat_id, exc)
        for ch in STATE.get("channels", []):
            if str(ch.get("chat_id")) == str(chat_id):
                ch["admin_active"] = False
                ch["auto_post"] = False
        save_state(STATE)
        return False
    except Exception as exc:
        logger.error("Failed to send to %s: %s", chat_id, exc)
        return False


def format_match_list(matches: List[Dict[str, Any]], heading: str) -> str:
    if not matches:
        return f"<b>{html.escape(heading)}</b>\n\nNo matches found right now."
    rows = [f"<b>{html.escape(heading)}</b> ({len(matches)})\n"]
    for idx, m in enumerate(matches[:15], start=1):
        badge = "🔴 LIVE" if m["status"] == "live" else ("⏰ UPCOMING" if m["status"] == "upcoming" else "🏁 ENDED")
        rows.append(
            f"{idx}. {badge} — <b>{html.escape(m['title'])}</b>\n"
            f"   {html.escape(m['tournament'])} · <code>{html.escape(m['bdt_time'])}</code>\n"
            f"   ▶️ <a href=\"{html.escape(m['link'])}\">Open Match</a>"
        )
    return "\n\n".join(rows)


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
            [KeyboardButton("🏏 Cricket"), KeyboardButton("⚽ Football")],
            [KeyboardButton("➕ Add to Channel"), KeyboardButton("📺 My Channels")],
        ]
    return ReplyKeyboardMarkup(rows, resize_keyboard=True)


def build_add_to_channel_keyboard(bot_username: str) -> InlineKeyboardMarkup:
    uname = bot_username.lstrip("@")
    channel_url = f"https://t.me/{uname}?startchannel&admin=post_messages+edit_messages+delete_messages+pin_messages"
    group_url = f"https://t.me/{uname}?startgroup&admin=post_messages+delete_messages+pin_messages"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📢 Add Bot to My Channel (Admin)", url=channel_url)],
        [InlineKeyboardButton("👥 Add Bot to My Group (Admin)", url=group_url)],
        [InlineKeyboardButton("📺 Manage My Connected Channels", callback_data="user:mychannels")],
    ])


def build_user_channel_keyboard(chat_id: str, ch: Dict[str, Any]) -> InlineKeyboardMarkup:
    auto_label = "⏸ Pause Auto-Post" if ch.get("auto_post", True) else "▶️ Resume Auto-Post"
    toggle_cb = f"uch:pause:{chat_id}" if ch.get("auto_post", True) else f"uch:resume:{chat_id}"
    return InlineKeyboardMarkup([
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
            InlineKeyboardButton(auto_label, callback_data=toggle_cb),
            InlineKeyboardButton("🗑 Remove", callback_data=f"uch:del:{chat_id}"),
        ],
    ])


def build_admin_panel_keyboard() -> InlineKeyboardMarkup:
    auto_label = "Auto-Post: ON" if STATE.get("auto_post") else "Auto-Post: OFF"
    card_label = "Webview Card: ON" if STATE.get("use_webview_card", True) else "Webview Card: OFF"
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("📣 Broadcast Ad", callback_data="admin:broadcast_start"),
            InlineKeyboardButton("📢 Post All Live", callback_data="admin:postlive"),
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
        ],
    ])


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    track_user(update)
    user_id = update.effective_user.id if update.effective_user else None
    bot_username = context.bot.username or "RebornLiveBot"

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
            InlineKeyboardButton(
                "➕ Add Bot to Your Channel",
                url=f"https://t.me/{bot_username}?startchannel&admin=post_messages+edit_messages+delete_messages+pin_messages",
            ),
        ],
        [
            InlineKeyboardButton("📺 My Connected Channels", callback_data="user:mychannels"),
        ],
    ]
    if is_admin(user_id):
        inline_rows.append([InlineKeyboardButton("🛠 Full Admin Control Panel", callback_data="admin:home")])

    await update.message.reply_text(
        "<b>RebornLive Match & Auto-Post Bot</b>\n\n"
        "• Check live, upcoming & ended matches in BDT\n"
        "• Search any team or tournament: <code>/search Bangladesh</code>\n"
        "• Add this bot as Admin to your own channel or group to receive automatic live match cards!",
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup(inline_rows),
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
        "As soon as the bot becomes Administrator, it will automatically connect and let you choose Cricket, Football, Live-Only, or All Matches!",
        parse_mode=ParseMode.HTML,
        reply_markup=build_add_to_channel_keyboard(bot_username),
    )


async def send_my_channels_view(target_msg: Any, user_id: int) -> None:
    all_channels = STATE.get("channels", [])
    mine = all_channels if is_admin(user_id) else [c for c in all_channels if c.get("owner_id") == user_id]
    if not mine:
        await target_msg.reply_text(
            "You haven't connected any channels yet.\nUse /addtochannel to add this bot as Admin to your channel or group!",
            parse_mode=ParseMode.HTML,
        )
        return
    for ch in mine[:10]:
        admin_flag = "✅ Admin Active" if ch.get("admin_active", True) else "⛔ Admin Removed"
        post_flag = "Auto-Post ON" if ch.get("auto_post", True) else "Paused"
        await target_msg.reply_text(
            f"📺 <b>{html.escape(ch['title'])}</b> (<code>{html.escape(str(ch['chat_id']))}</code>)\n"
            f"Status: {admin_flag} · {post_flag}\n"
            f"Members: <b>{ch.get('members', 0):,}</b> · Feed: <code>{ch.get('status_filter', 'all')} / {ch.get('category_filter', 'all')}</code>",
            parse_mode=ParseMode.HTML,
            reply_markup=build_user_channel_keyboard(str(ch["chat_id"]), ch),
        )


async def cmd_mychannels(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    track_user(update)
    if not update.effective_user:
        return
    await send_my_channels_view(update.message, update.effective_user.id)


async def cmd_live(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    track_user(update)
    await update.effective_chat.send_action(ChatAction.TYPING)
    status_msg = await update.message.reply_text("⏳ <b>Checking Live Matches...</b>", parse_mode=ParseMode.HTML)
    try:
        matches = await fetch_rss_matches(RSS_LIVE_URL)
        live_only = [m for m in matches if m["status"] == "live"] or matches
        await status_msg.edit_text(
            format_match_list(live_only, "🔴 Live Matches Now") + "\n\n✅ <i>Feed updated</i>",
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
        )
    except Exception as exc:
        await status_msg.edit_text(f"❌ Failed to load Live feed: {html.escape(str(exc))}", parse_mode=ParseMode.HTML)


async def cmd_upcoming(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    track_user(update)
    await update.effective_chat.send_action(ChatAction.TYPING)
    status_msg = await update.message.reply_text("⏳ <b>Checking Upcoming Matches...</b>", parse_mode=ParseMode.HTML)
    try:
        matches = await fetch_rss_matches(RSS_UPCOMING_URL)
        upcoming_only = [m for m in matches if m["status"] == "upcoming"] or matches
        await status_msg.edit_text(
            format_match_list(upcoming_only, "⏰ Upcoming Matches (BDT)") + "\n\n✅ <i>Feed updated</i>",
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
        )
    except Exception as exc:
        await status_msg.edit_text(f"❌ Failed to load Upcoming feed: {html.escape(str(exc))}", parse_mode=ParseMode.HTML)


async def cmd_ended(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    track_user(update)
    await update.effective_chat.send_action(ChatAction.TYPING)
    status_msg = await update.message.reply_text("⏳ <b>Checking Ended Matches...</b>", parse_mode=ParseMode.HTML)
    try:
        matches = await fetch_rss_matches()
        ended = [m for m in matches if m["status"] == "ended"] + STATE.get("ended_archive", [])
        await status_msg.edit_text(
            format_match_list(ended[:15], "🏁 Recently Ended Matches") + "\n\n✅ <i>Completed</i>",
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
        )
    except Exception as exc:
        await status_msg.edit_text(f"❌ Failed to check ended matches: {html.escape(str(exc))}", parse_mode=ParseMode.HTML)


async def cmd_category(update: Update, context: ContextTypes.DEFAULT_TYPE, category: str) -> None:
    track_user(update)
    await update.effective_chat.send_action(ChatAction.TYPING)
    status_msg = await update.message.reply_text(
        f"⏳ <b>Loading {html.escape(category.title())} matches...</b>",
        parse_mode=ParseMode.HTML,
    )
    try:
        matches = await fetch_rss_matches(f"{RSS_ALL_URL}?category={category}")
        filtered = [m for m in matches if category in m["category"].lower() or category in m["title"].lower()]
        await status_msg.edit_text(
            format_match_list(filtered, f"{sport_emoji(category)} {category.title()} Matches") + "\n\n✅ <i>Completed</i>",
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
        )
    except Exception as exc:
        await status_msg.edit_text(f"❌ Error loading matches: {html.escape(str(exc))}", parse_mode=ParseMode.HTML)


async def cmd_search(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    track_user(update)
    query = " ".join(context.args).strip().lower()
    if not query:
        await update.message.reply_text("Usage: <code>/search team_or_tournament</code>", parse_mode=ParseMode.HTML)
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
        disable_web_page_preview=True,
    )


async def send_admin_home(target_msg: Any) -> None:
    active_ch = sum(1 for c in STATE.get("channels", []) if c.get("admin_active", True))
    total_users = len(STATE.get("users", {}))
    auto_state = "ON" if STATE.get("auto_post") else "OFF (Safe Mode)"
    card_state = "ON (1200×675 Visual Card)" if STATE.get("use_webview_card", True) else "OFF (Raw Thumb)"
    await target_msg.reply_text(
        f"<b>🛠 Full-Control Admin Command Center</b>\n\n"
        f"• Active Channels/Groups: <b>{active_ch}</b>\n"
        f"• Registered Bot Users: <b>{total_users:,}</b>\n"
        f"• Global Auto-Post: <b>{auto_state}</b>\n"
        f"• Webview Card Design: <b>{card_state}</b>\n"
        f"• Total Match Posts: <b>{STATE.get('total_posts_sent', 0):,}</b>\n"
        f"• Broadcast Ads Sent: <b>{STATE.get('total_ads_sent', 0):,}</b>\n\n"
        f"<b>Quick Commands:</b>\n"
        f"• <code>/broadcast</code> or <code>/ad</code> — Broadcast Ad wizard\n"
        f"• <code>/postlive</code> — Send all Live matches now\n"
        f"• <code>/promote https://t.me/link | Text</code>\n"
        f"• <code>/autopost on</code> or <code>/autopost off</code>",
        parse_mode=ParseMode.HTML,
        reply_markup=build_admin_panel_keyboard(),
    )


async def cmd_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    track_user(update)
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("Access denied.")
        return
    await send_admin_home(update.message)


async def start_broadcast_wizard(target_msg: Any, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data["broadcast_wizard"] = {"step": "choose_audience", "pin": False}
    ch_cnt = sum(1 for c in STATE.get("channels", []) if c.get("admin_active", True))
    usr_cnt = len(STATE.get("users", {}))
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton(f"📺 All Channels & Groups ({ch_cnt})", callback_data="bc:aud:channels")],
        [InlineKeyboardButton(f"👤 All Bot Users ({usr_cnt})", callback_data="bc:aud:users")],
        [InlineKeyboardButton(f"🌐 Everyone (Channels + Users)", callback_data="bc:aud:all")],
        [InlineKeyboardButton("❌ Cancel", callback_data="bc:cancel")],
    ])
    await target_msg.reply_text(
        "<b>📣 Broadcast Ad Wizard (Step 1/3)</b>\n\n"
        "Select who should receive your ad or announcement:",
        parse_mode=ParseMode.HTML,
        reply_markup=keyboard,
    )


async def cmd_broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    track_user(update)
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("Access denied.")
        return
    await start_broadcast_wizard(update.message, context)


async def cmd_addchannel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    track_user(update)
    if not is_admin(update.effective_user.id):
        return
    if not context.args:
        await update.message.reply_text("Usage: <code>/addchannel @channel_or_id [all|live|upcoming] [all|cricket|football]</code>", parse_mode=ParseMode.HTML)
        return
    chat_id = context.args[0].strip()
    status_filter = context.args[1].lower() if len(context.args) > 1 else "all"
    category_filter = context.args[2].lower() if len(context.args) > 2 else "all"

    try:
        chat = await context.bot.get_chat(chat_id)
        count = await context.bot.get_chat_member_count(chat_id)
        title = chat.title or chat_id
    except Exception as exc:
        await update.message.reply_text(f"Could not access {html.escape(chat_id)}: {html.escape(str(exc))}", parse_mode=ParseMode.HTML)
        return

    channels = [c for c in STATE.get("channels", []) if str(c["chat_id"]) != str(chat_id)]
    channels.append({
        "chat_id": str(chat_id),
        "title": title,
        "chat_type": getattr(chat, "type", "channel"),
        "status_filter": status_filter,
        "category_filter": category_filter,
        "attach_growth": True,
        "auto_post": True,
        "admin_active": True,
        "auto_detected": False,
        "owner_id": update.effective_user.id,
        "members": count,
    })
    STATE["channels"] = channels
    save_state(STATE)
    await update.message.reply_text(
        f"✅ Added <b>{html.escape(title)}</b> (<code>{html.escape(chat_id)}</code>)\n"
        f"Members: <b>{count:,}</b> · Filter: {status_filter} / {category_filter}\n"
        f"Global Auto-Post: <b>{'ON' if STATE.get('auto_post') else 'OFF (run /autopost on to start)'}</b>",
        parse_mode=ParseMode.HTML,
    )


async def cmd_removechannel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id) or not context.args:
        return
    target = context.args[0].strip()
    STATE["channels"] = [c for c in STATE.get("channels", []) if str(c["chat_id"]) != target]
    save_state(STATE)
    await update.message.reply_text(f"Removed <code>{html.escape(target)}</code>.", parse_mode=ParseMode.HTML)


async def cmd_channels(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id):
        return
    channels = STATE.get("channels", [])
    if not channels:
        await update.message.reply_text(
            "No channels detected yet.\n\nPromote this bot as <b>Administrator</b> in any channel/group, "
            "or run <code>/addchannel @username</code>.",
            parse_mode=ParseMode.HTML,
        )
        return
    lines = [
        f"<b>Managed Channels & Groups</b> (Global Auto-Post: <b>{'ON' if STATE.get('auto_post') else 'OFF'}</b>)\n"
    ]
    for ch in channels:
        admin_flag = "✅ Admin Active" if ch.get("admin_active", True) else "⛔ Admin Removed"
        post_flag = "Auto-Post ON" if ch.get("auto_post", True) else "Paused"
        origin_flag = "Auto-Detected" if ch.get("auto_detected") else "Manual"
        lines.append(
            f"• <b>{html.escape(ch['title'])}</b> (<code>{html.escape(str(ch['chat_id']))}</code>)\n"
            f"  {admin_flag} · {post_flag} · {origin_flag}\n"
            f"  Members: {ch.get('members', 0):,} · Feed: {ch['status_filter']} / {ch['category_filter']}"
        )
    await update.message.reply_text("\n\n".join(lines), parse_mode=ParseMode.HTML)


async def cmd_post(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id):
        return
    query = " ".join(context.args).strip().lower()
    status_msg = await update.message.reply_text("⏳ <b>Running:</b> Fetching feed & preparing match card...", parse_mode=ParseMode.HTML)
    matches = await fetch_rss_matches()
    target_match = next(
        (m for m in matches if not query or query in m["title"].lower() or query in m["tournament"].lower()),
        None,
    )
    if not target_match:
        await status_msg.edit_text("❌ No matching match found in feed.")
        return
    active_channels = [c for c in STATE.get("channels", []) if c.get("admin_active", True)]
    if not active_channels:
        await status_msg.edit_text("⚠️ No active Admin channels connected yet.")
        return

    await status_msg.edit_text(
        f"⏳ <b>Running:</b> Rendering Webview card once & posting to {len(active_channels)} channel(s)...",
        parse_mode=ParseMode.HTML,
    )
    card_bytes = await build_match_card_once(target_match)
    sent = 0
    for ch in active_channels:
        if await send_match_to_chat(context.bot, ch["chat_id"], target_match, ch, card_bytes=card_bytes):
            sent += 1
    del card_bytes
    gc.collect()
    await status_msg.edit_text(
        f"✅ <b>Finished!</b> Posted <b>{html.escape(target_match['title'])}</b> to <b>{sent}/{len(active_channels)}</b> channel(s).",
        parse_mode=ParseMode.HTML,
    )


async def cmd_postlive(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id):
        return
    status_msg = await update.message.reply_text("⏳ <b>Running:</b> Fetching LIVE matches...", parse_mode=ParseMode.HTML)
    matches = [m for m in await fetch_rss_matches(RSS_LIVE_URL) if m["status"] == "live"]
    active_channels = [c for c in STATE.get("channels", []) if c.get("admin_active", True)]
    if not matches:
        await status_msg.edit_text("ℹ️ No LIVE matches found right now.")
        return
    if not active_channels:
        await status_msg.edit_text("⚠️ No active Admin channels connected yet.")
        return

    sent = 0
    for idx, match in enumerate(matches, start=1):
        await status_msg.edit_text(
            f"⏳ <b>Running ({idx}/{len(matches)}):</b> Rendering card once & delivering <b>{html.escape(match['title'])}</b>...",
            parse_mode=ParseMode.HTML,
        )
        card_bytes = await build_match_card_once(match)
        for ch in active_channels:
            if await send_match_to_chat(context.bot, ch["chat_id"], match, ch, card_bytes=card_bytes):
                sent += 1
        del card_bytes
    gc.collect()
    await status_msg.edit_text(
        f"✅ <b>Finished!</b> Broadcasted <b>{len(matches)}</b> live match(es) ({sent} channel deliveries).",
        parse_mode=ParseMode.HTML,
    )


async def cmd_promote(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id):
        return
    raw = " ".join(context.args).strip()
    if "|" not in raw:
        await update.message.reply_text("Usage: <code>/promote https://t.me/your_group | Promo message text</code>", parse_mode=ParseMode.HTML)
        return
    invite_link, promo_text = [part.strip() for part in raw.split("|", 1)]
    markup = InlineKeyboardMarkup([[InlineKeyboardButton("🚀 Join Channel / Group", url=invite_link)]])
    active_channels = [c for c in STATE.get("channels", []) if c.get("admin_active", True)]
    status_msg = await update.message.reply_text(
        f"⏳ <b>Running:</b> Sending growth promo to {len(active_channels)} channel(s)...",
        parse_mode=ParseMode.HTML,
    )
    sent = 0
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
            logger.error("Promo failed for %s: %s", ch["chat_id"], exc)
    await status_msg.edit_text(
        f"✅ <b>Finished!</b> Growth promo delivered to <b>{sent}/{len(active_channels)}</b> channel(s).",
        parse_mode=ParseMode.HTML,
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
    await update.message.reply_text(f"Auto-post is now <b>{'ON' if STATE['auto_post'] else 'OFF'}</b>.", parse_mode=ParseMode.HTML)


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
    await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


async def execute_broadcast(context: ContextTypes.DEFAULT_TYPE, wiz: Dict[str, Any]) -> Dict[str, int]:
    audience = wiz.get("audience", "channels")
    text = wiz.get("text", "")
    photo_id = wiz.get("photo_id")
    video_id = wiz.get("video_id")
    btn_text = wiz.get("btn_text")
    btn_url = wiz.get("btn_url")
    pin = bool(wiz.get("pin", False))

    markup = (
        InlineKeyboardMarkup([[InlineKeyboardButton(btn_text, url=btn_url)]])
        if btn_text and btn_url
        else None
    )

    targets: List[tuple] = []
    if audience in ("channels", "all"):
        for ch in STATE.get("channels", []):
            if ch.get("admin_active", True):
                targets.append(("channel", ch["chat_id"]))
    if audience in ("users", "all"):
        for uid, u in STATE.get("users", {}).items():
            if not u.get("blocked"):
                targets.append(("user", u["id"]))

    sent = 0
    failed = 0
    for kind, target_id in targets:
        try:
            msg = None
            if photo_id:
                msg = await context.bot.send_photo(
                    chat_id=target_id,
                    photo=photo_id,
                    caption=text,
                    parse_mode=ParseMode.HTML,
                    reply_markup=markup,
                )
            elif video_id:
                msg = await context.bot.send_video(
                    chat_id=target_id,
                    video=video_id,
                    caption=text,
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
        except Forbidden:
            failed += 1
            if kind == "user" and str(target_id) in STATE.get("users", {}):
                STATE["users"][str(target_id)]["blocked"] = True
        except Exception as exc:
            logger.warning("Broadcast error to %s: %s", target_id, exc)
            failed += 1

    STATE["total_ads_sent"] = STATE.get("total_ads_sent", 0) + sent
    save_state(STATE)
    return {"sent": sent, "failed": failed}


async def handle_text_or_media(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user:
        return
    track_user(update)
    user_id = update.effective_user.id
    text = (update.message.text or "").strip()

    # Check if admin is inside Broadcast Ad Wizard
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
                if lbl and url.startswith("http"):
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
            [InlineKeyboardButton("❌ Cancel", callback_data="bc:cancel")],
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
    elif text == "📺 My Channels":
        await cmd_mychannels(update, context)
    elif text == "📣 Broadcast Ad" and is_admin(user_id):
        await start_broadcast_wizard(update.message, context)
    elif text == "📺 All Channels" and is_admin(user_id):
        await cmd_channels(update, context)
    elif text == "⚙️ Auto-Post" and is_admin(user_id):
        STATE["auto_post"] = not STATE.get("auto_post", False)
        save_state(STATE)
        await update.message.reply_text(f"Auto-post is now <b>{'ON' if STATE['auto_post'] else 'OFF'}</b>.", parse_mode=ParseMode.HTML)
    elif text == "🛠 Admin Menu" and is_admin(user_id):
        await send_admin_home(update.message)
    elif text and not text.startswith("/"):
        # Direct search fallback: typing any team or tournament searches matches!
        context.args = text.split()
        await cmd_search(update, context)


async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    track_user(update)
    query = update.callback_query
    data = query.data or ""
    user_id = query.from_user.id

    # Immediate toast acknowledgement so every button tap clearly registers right away
    if data.startswith("menu:"):
        await query.answer("⏳ Fetching latest matches...")
    elif data in ("admin:postlive", "bc:send"):
        await query.answer("⏳ Running broadcast...")
    elif data.startswith(("uch:", "admin:", "bc:")):
        await query.answer("⏳ Processing...")
    else:
        await query.answer()

    if data in ("menu:live", "menu:upcoming", "menu:ended", "menu:cricket", "menu:football"):
        progress = await query.message.reply_text("⏳ <b>Loading matches from RSS feed...</b>", parse_mode=ParseMode.HTML)
        try:
            if data == "menu:live":
                matches = [m for m in await fetch_rss_matches(RSS_LIVE_URL) if m["status"] == "live"]
                heading = "🔴 Live Matches"
            elif data == "menu:upcoming":
                matches = [m for m in await fetch_rss_matches(RSS_UPCOMING_URL) if m["status"] == "upcoming"]
                heading = "⏰ Upcoming Matches"
            elif data == "menu:ended":
                matches = ([m for m in await fetch_rss_matches() if m["status"] == "ended"] + STATE.get("ended_archive", []))[:15]
                heading = "🏁 Ended Matches"
            elif data == "menu:cricket":
                matches = await fetch_rss_matches(f"{RSS_ALL_URL}?category=cricket")
                heading = "🏏 Cricket Matches"
            else:
                matches = await fetch_rss_matches(f"{RSS_ALL_URL}?category=football")
                heading = "⚽ Football Matches"
            await progress.edit_text(
                format_match_list(matches, heading) + "\n\n✅ <i>Updated just now</i>",
                parse_mode=ParseMode.HTML,
                disable_web_page_preview=True,
            )
        except Exception as exc:
            await progress.edit_text(f"❌ Could not fetch feed: {html.escape(str(exc))}", parse_mode=ParseMode.HTML)
    elif data == "user:addchannel_guide":
        bot_username = context.bot.username or "RebornLiveBot"
        await query.message.reply_text(
            "<b>Add Bot to Channel or Group</b>\nTap below to pick any channel or group where you are Admin:",
            parse_mode=ParseMode.HTML,
            reply_markup=build_add_to_channel_keyboard(bot_username),
        )
    elif data == "user:mychannels":
        await send_my_channels_view(query.message, user_id)

    # User self-service channel settings (for channel owner OR super admin)
    elif data.startswith("uch:"):
        parts = data.split(":")
        action = parts[1]
        if action in ("sf", "cf") and len(parts) >= 4:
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
            admin_flag = "✅ Admin Active" if ch.get("admin_active", True) else "⛔ Admin Removed"
            post_flag = "Auto-Post ON" if ch.get("auto_post", True) else "Paused"
            await query.message.edit_text(
                f"📺 <b>{html.escape(ch['title'])}</b> (<code>{html.escape(str(ch['chat_id']))}</code>)\n"
                f"Status: {admin_flag} · {post_flag}\n"
                f"Members: <b>{ch.get('members', 0):,}</b> · Feed: <code>{ch.get('status_filter', 'all')} / {ch.get('category_filter', 'all')}</code>\n"
                f"✅ <i>Filter saved ({val})</i>",
                parse_mode=ParseMode.HTML,
                reply_markup=build_user_channel_keyboard(target_id, ch),
            )
        elif action in ("pause", "resume", "del") and len(parts) >= 3:
            target_id = parts[2]
            ch = next((c for c in STATE.get("channels", []) if str(c.get("chat_id")) == target_id), None)
            if not ch or (not is_admin(user_id) and ch.get("owner_id") != user_id):
                await query.message.reply_text("Permission denied.")
                return
            if action == "del":
                STATE["channels"] = [c for c in STATE.get("channels", []) if str(c.get("chat_id")) != target_id]
                save_state(STATE)
                await query.message.edit_text(f"🗑 Removed channel <code>{html.escape(target_id)}</code>.", parse_mode=ParseMode.HTML)
            else:
                ch["auto_post"] = (action == "resume")
                save_state(STATE)
                admin_flag = "✅ Admin Active" if ch.get("admin_active", True) else "⛔ Admin Removed"
                post_flag = "Auto-Post ON" if ch.get("auto_post", True) else "Paused"
                await query.message.edit_text(
                    f"📺 <b>{html.escape(ch['title'])}</b> (<code>{html.escape(str(ch['chat_id']))}</code>)\n"
                    f"Status: {admin_flag} · {post_flag}\n"
                    f"Members: <b>{ch.get('members', 0):,}</b> · Feed: <code>{ch.get('status_filter', 'all')} / {ch.get('category_filter', 'all')}</code>\n"
                    f"✅ <i>{'Resumed' if ch['auto_post'] else 'Paused'}</i>",
                    parse_mode=ParseMode.HTML,
                    reply_markup=build_user_channel_keyboard(target_id, ch),
                )

    # Broadcast Ad Wizard Callbacks
    elif data.startswith("bc:") and is_admin(user_id):
        if data == "bc:cancel":
            context.user_data.pop("broadcast_wizard", None)
            await query.message.edit_text("❌ Broadcast Ad cancelled.")
        elif data.startswith("bc:aud:"):
            aud = data.split("bc:aud:", 1)[1]
            context.user_data["broadcast_wizard"] = {"step": "awaiting_content", "audience": aud, "pin": False}
            await query.message.edit_text(
                f"<b>📣 Broadcast Ad Wizard (Step 2/3)</b>\n"
                f"Audience: <b>{aud.upper()}</b>\n\n"
                f"Now send your Ad message (Text, Photo with caption, or Video with caption).\n\n"
                f"<i>Optional inline button:</i> Add a final line like:\n"
                f"<code>BTN: Join VIP Channel | https://t.me/your_link</code>",
                parse_mode=ParseMode.HTML,
            )
        elif data == "bc:toggle_pin":
            wiz = context.user_data.get("broadcast_wizard")
            if wiz:
                wiz["pin"] = not wiz.get("pin", False)
                pin_label = "📌 Pin in Channels: ON" if wiz["pin"] else "📌 Pin in Channels: OFF"
                confirm_kb = InlineKeyboardMarkup([
                    [InlineKeyboardButton("🚀 Send Broadcast Ad Now", callback_data="bc:send")],
                    [InlineKeyboardButton(pin_label, callback_data="bc:toggle_pin")],
                    [InlineKeyboardButton("❌ Cancel", callback_data="bc:cancel")],
                ])
                await query.message.edit_reply_markup(reply_markup=confirm_kb)
        elif data == "bc:send":
            wiz = context.user_data.pop("broadcast_wizard", None)
            if not wiz:
                await query.message.reply_text("Broadcast session expired. Run /broadcast again.")
                return
            await query.message.edit_text("⏳ <b>Running:</b> Delivering Broadcast Ad to recipients...", parse_mode=ParseMode.HTML)
            stats = await execute_broadcast(context, wiz)
            await query.message.edit_text(
                f"✅ <b>Broadcast Ad Finished!</b>\n\n"
                f"• Delivered: <b>{stats['sent']}</b>\n"
                f"• Failed / Blocked: <b>{stats['failed']}</b>",
                parse_mode=ParseMode.HTML,
            )

    # Admin Panel Callbacks
    elif data.startswith("admin:") and is_admin(user_id):
        if data == "admin:home":
            await send_admin_home(query.message)
        elif data == "admin:broadcast_start":
            await start_broadcast_wizard(query.message, context)
        elif data == "admin:toggle_auto":
            STATE["auto_post"] = not STATE.get("auto_post", False)
            save_state(STATE)
            await query.message.edit_text(
                f"<b>🛠 Full-Control Admin Command Center</b>\n\n"
                f"• Global Auto-Post: <b>{'ON' if STATE['auto_post'] else 'OFF (Safe Mode)'}</b>\n"
                f"• Webview Card Design: <b>{'ON (1200×675 Visual Card)' if STATE.get('use_webview_card', True) else 'OFF'}</b>\n"
                f"✅ <i>Updated Auto-Post setting</i>",
                parse_mode=ParseMode.HTML,
                reply_markup=build_admin_panel_keyboard(),
            )
        elif data == "admin:toggle_card":
            STATE["use_webview_card"] = not STATE.get("use_webview_card", True)
            save_state(STATE)
            await query.message.edit_text(
                f"<b>🛠 Full-Control Admin Command Center</b>\n\n"
                f"• Global Auto-Post: <b>{'ON' if STATE.get('auto_post') else 'OFF (Safe Mode)'}</b>\n"
                f"• Webview Card Design: <b>{'ON (1200×675 Visual Card)' if STATE['use_webview_card'] else 'OFF (Raw Thumb)'}</b>\n"
                f"✅ <i>Updated Card Design setting</i>",
                parse_mode=ParseMode.HTML,
                reply_markup=build_admin_panel_keyboard(),
            )
        elif data == "admin:autopost_on":
            STATE["auto_post"] = True
            save_state(STATE)
            active_cnt = sum(1 for c in STATE.get("channels", []) if c.get("admin_active", True) and c.get("auto_post", True))
            await query.message.reply_text(
                f"✅ <b>Auto-Post Enabled</b> across {active_cnt} active admin channel(s).",
                parse_mode=ParseMode.HTML,
            )
        elif data.startswith("admin:pause_ch:"):
            target_id = data.split("admin:pause_ch:", 1)[1]
            for ch in STATE.get("channels", []):
                if str(ch.get("chat_id")) == target_id:
                    ch["auto_post"] = False
            save_state(STATE)
            await query.message.reply_text(f"⏸ <b>Finished:</b> Paused auto-posting for <code>{html.escape(target_id)}</code>.", parse_mode=ParseMode.HTML)
        elif data.startswith("admin:resume_ch:"):
            target_id = data.split("admin:resume_ch:", 1)[1]
            for ch in STATE.get("channels", []):
                if str(ch.get("chat_id")) == target_id:
                    ch["auto_post"] = True
            save_state(STATE)
            await query.message.reply_text(f"▶️ <b>Finished:</b> Resumed auto-posting for <code>{html.escape(target_id)}</code>.", parse_mode=ParseMode.HTML)
        elif data == "admin:postlive":
            progress = await query.message.reply_text("⏳ <b>Running:</b> Fetching LIVE matches...", parse_mode=ParseMode.HTML)
            matches = [m for m in await fetch_rss_matches(RSS_LIVE_URL) if m["status"] == "live"]
            active_channels = [c for c in STATE.get("channels", []) if c.get("admin_active", True)]
            if not matches:
                await progress.edit_text("ℹ️ No LIVE matches found right now.")
                return
            if not active_channels:
                await progress.edit_text("⚠️ No active Admin channels connected yet.")
                return
            sent = 0
            for idx, match in enumerate(matches, start=1):
                await progress.edit_text(
                    f"⏳ <b>Running ({idx}/{len(matches)}):</b> Rendering card once & sending <b>{html.escape(match['title'])}</b>...",
                    parse_mode=ParseMode.HTML,
                )
                card_bytes = await build_match_card_once(match)
                for ch in active_channels:
                    if await send_match_to_chat(context.bot, ch["chat_id"], match, ch, card_bytes=card_bytes):
                        sent += 1
                del card_bytes
            gc.collect()
            await progress.edit_text(
                f"✅ <b>Finished!</b> Sent <b>{len(matches)}</b> live match(es) ({sent} channel deliveries).",
                parse_mode=ParseMode.HTML,
            )
        elif data == "admin:channels":
            lines = [
                f"• {c['title']} ({c['chat_id']}) — {c.get('members', 0):,} members "
                f"[{'Admin' if c.get('admin_active', True) else 'Removed'} / {'ON' if c.get('auto_post', True) else 'Paused'}]"
                for c in STATE.get("channels", [])
            ]
            await query.message.reply_text("\n".join(lines) if lines else "No channels configured.")
        elif data == "admin:stats":
            total_members = sum(c.get("members", 0) for c in STATE.get("channels", []))
            total_users = len(STATE.get("users", {}))
            await query.message.reply_text(
                f"Channels: {len(STATE.get('channels', []))} | Channel Reach: {total_members:,} | "
                f"Users: {total_users:,} | Posts: {STATE.get('total_posts_sent', 0)} | Ads: {STATE.get('total_ads_sent', 0)}"
            )


async def handle_my_chat_member(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Auto-detect when any user or admin promotes/removes the bot in a channel or group."""
    event = update.my_chat_member
    if not event:
        return
    chat = event.chat
    if chat.type not in ("channel", "group", "supergroup"):
        return

    new_status = event.new_chat_member.status
    actor = event.from_user
    actor_id = actor.id if actor else None
    actor_name = actor.full_name if actor else "Unknown"
    chat_id_str = str(chat.id)
    title = chat.title or (f"@{chat.username}" if chat.username else chat_id_str)
    channels: List[Dict[str, Any]] = STATE.setdefault("channels", [])
    existing = next((c for c in channels if str(c.get("chat_id")) == chat_id_str), None)

    if new_status == ChatMember.ADMINISTRATOR:
        member_count = 0
        try:
            member_count = await context.bot.get_chat_member_count(chat.id)
        except Exception:
            pass

        if existing:
            existing["title"] = title
            existing["chat_type"] = chat.type
            existing["admin_active"] = True
            existing["auto_post"] = True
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
                "admin_active": True,
                "auto_detected": True,
                "owner_id": actor_id,
                "owner_name": actor_name,
                "members": member_count,
                "detected_at": datetime.now(BDT_TZ).isoformat(),
            }
            channels.append(ch_obj)
        save_state(STATE)
        logger.info("Auto-detected Admin promotion in %s (%s) by %s", title, chat_id_str, actor_name)

        # If a non-admin user added the bot, send them a self-service setup DM
        if actor_id and not is_admin(actor_id):
            try:
                await context.bot.send_message(
                    chat_id=actor_id,
                    text=(
                        f"🎉 <b>Channel Connected!</b>\n\n"
                        f"📺 <b>{html.escape(title)}</b> is now linked.\n"
                        f"Choose which match updates to receive below:"
                    ),
                    parse_mode=ParseMode.HTML,
                    reply_markup=build_user_channel_keyboard(chat_id_str, ch_obj),
                )
            except Exception:
                pass

        # Notify super-admins
        auto_state = "ON" if STATE.get("auto_post") else "PAUSED (safe mode — send /autopost on to start)"
        keyboard = [
            [InlineKeyboardButton("▶️ Turn Global Auto-Post ON", callback_data="admin:autopost_on")],
            [InlineKeyboardButton("⏸ Pause This Channel", callback_data=f"admin:pause_ch:{chat_id_str}")],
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
                        f"⚙️ Global Auto-Post: <b>{auto_state}</b>"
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
                    )
                except Exception:
                    pass


async def rss_autopost_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    if not STATE.get("auto_post", False):
        return
    channels = [c for c in STATE.get("channels", []) if c.get("admin_active", True) and c.get("auto_post", True)]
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
        BotCommand("addtochannel", "Add bot to your channel or group"),
        BotCommand("mychannels", "Manage your connected channels"),
    ]
    admin_commands = user_commands + [
        BotCommand("admin", "Full-Control Admin Panel"),
        BotCommand("broadcast", "Send Broadcast Ad to channels & users"),
        BotCommand("ad", "Quick Broadcast Ad wizard"),
        BotCommand("channels", "View all network channels & groups"),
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
