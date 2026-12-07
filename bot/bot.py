import os
import json
import html
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import feedparser
import httpx
import pytz
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from telegram import ChatMember, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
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


def default_state() -> Dict[str, Any]:
    return {
        # Safe default: stay paused until admin explicitly enables via /autopost on or Admin button
        "auto_post": os.getenv("AUTO_POST_DEFAULT", "false").lower() in ("true", "1", "yes"),
        "rss_all_url": RSS_ALL_URL,
        "channels": [],
        "posted": {},  # guid -> {"status": "upcoming"|"live", "posted_at": iso}
        "ended_archive": [],  # cached matches that left active feed
        "growth": {
            "enabled": bool(os.getenv("GROWTH_INVITE_LINK", "").strip()),
            "name": os.getenv("GROWTH_CHANNEL_NAME", "RebornLive Community"),
            "invite_link": os.getenv("GROWTH_INVITE_LINK", "https://t.me/"),
            "button_label": os.getenv("GROWTH_BUTTON_LABEL", "Join Backup Channel"),
        },
        "total_posts_sent": 0,
    }


def load_state() -> Dict[str, Any]:
    if STATE_FILE.exists():
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                base = default_state()
                base.update(data)
                return base
        except Exception as exc:
            logger.warning("Failed to load bot_state.json: %s", exc)
    return default_state()


def save_state(state: Dict[str, Any]) -> None:
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)


STATE = load_state()


def is_admin(user_id: Optional[int]) -> bool:
    if not ADMIN_IDS:
        return True
    return user_id in ADMIN_IDS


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
    return cats[0] if cats else "sports"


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

    # Track ended matches automatically when items drop off active feed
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
    status = match["status"]
    status_line = "🔴 <b>LIVE NOW</b>" if status == "live" else ("⏰ <b>UPCOMING</b>" if status == "upcoming" else "✅ <b>ENDED</b>")
    title = html.escape(match["title"])
    tournament = html.escape(match.get("tournament", "Live Sports"))
    category = html.escape(match.get("category", "sports").upper())
    bdt_time = html.escape(match.get("bdt_time", ""))
    link = html.escape(match.get("link", RSS_BASE_URL))

    lines = [
        status_line,
        f"🏆 <b>{title}</b>",
        f"🏟 Tournament: {tournament} ({category})",
        f"🕒 Time: <code>{bdt_time}</code>",
        "",
        f"▶️ <a href=\"{link}\">Watch Match Stream</a>",
    ]

    growth = STATE.get("growth", {})
    use_growth = (channel.get("attach_growth", True) if channel else True) and growth.get("enabled")
    if use_growth and growth.get("invite_link"):
        g_name = html.escape(growth.get("name", "Backup Channel"))
        g_link = html.escape(growth.get("invite_link", ""))
        lines.append(f"📢 Join {g_name}: {g_link}")

    return "\n".join(lines)


def build_match_keyboard(match: Dict[str, Any], channel: Optional[Dict[str, Any]] = None) -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton("📺 Watch Live / Stream", url=match.get("link", RSS_BASE_URL))]
    ]
    growth = STATE.get("growth", {})
    use_growth = (channel.get("attach_growth", True) if channel else True) and growth.get("enabled")
    if use_growth and growth.get("invite_link", "").startswith("http"):
        label = growth.get("button_label") or "Join Growth Channel"
        buttons.append([InlineKeyboardButton(f"🚀 {label}", url=growth["invite_link"])])
    return InlineKeyboardMarkup(buttons)


async def send_match_to_chat(bot: Any, chat_id: str, match: Dict[str, Any], channel: Optional[Dict[str, Any]] = None) -> bool:
    caption = build_match_caption(match, channel)
    markup = build_match_keyboard(match, channel)
    thumb = match.get("thumbnail", "")
    try:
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
        badge = "🔴 LIVE" if m["status"] == "live" else ("⏰ UPCOMING" if m["status"] == "upcoming" else "✅ ENDED")
        rows.append(
            f"{idx}. {badge} — <b>{html.escape(m['title'])}</b>\n"
            f"   {html.escape(m['tournament'])} · {html.escape(m['bdt_time'])}\n"
            f"   <a href=\"{html.escape(m['link'])}\">Open Match</a>"
        )
    return "\n\n".join(rows)


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    keyboard = [
        [
            InlineKeyboardButton("🔴 Live Matches", callback_data="menu:live"),
            InlineKeyboardButton("⏰ Upcoming", callback_data="menu:upcoming"),
        ],
        [
            InlineKeyboardButton("✅ Ended", callback_data="menu:ended"),
            InlineKeyboardButton("🏏 Cricket", callback_data="menu:cricket"),
            InlineKeyboardButton("⚽ Football", callback_data="menu:football"),
        ],
    ]
    if is_admin(update.effective_user.id if update.effective_user else None):
        keyboard.append([InlineKeyboardButton("🛠 Admin Control Panel", callback_data="admin:home")])

    await update.message.reply_text(
        "<b>RebornLive Match & Channel Bot</b>\n\n"
        "Check live, upcoming, or ended matches, or search any team or tournament:\n"
        "<code>/search Bangladesh</code> or <code>/search Premier League</code>",
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


async def cmd_live(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    matches = await fetch_rss_matches(RSS_LIVE_URL)
    live_only = [m for m in matches if m["status"] == "live"] or matches
    await update.message.reply_text(
        format_match_list(live_only, "🔴 Live Matches Now"),
        parse_mode=ParseMode.HTML,
        disable_web_page_preview=True,
    )


async def cmd_upcoming(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    matches = await fetch_rss_matches(RSS_UPCOMING_URL)
    upcoming_only = [m for m in matches if m["status"] == "upcoming"] or matches
    await update.message.reply_text(
        format_match_list(upcoming_only, "⏰ Upcoming Matches (BDT)"),
        parse_mode=ParseMode.HTML,
        disable_web_page_preview=True,
    )


async def cmd_ended(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    matches = await fetch_rss_matches()
    ended = [m for m in matches if m["status"] == "ended"] + STATE.get("ended_archive", [])
    await update.message.reply_text(
        format_match_list(ended[:15], "✅ Recently Ended Matches"),
        parse_mode=ParseMode.HTML,
        disable_web_page_preview=True,
    )


async def cmd_category(update: Update, context: ContextTypes.DEFAULT_TYPE, category: str) -> None:
    matches = await fetch_rss_matches(f"{RSS_ALL_URL}?category={category}")
    filtered = [m for m in matches if category in m["category"].lower() or category in m["title"].lower()]
    await update.message.reply_text(
        format_match_list(filtered, f"{category.title()} Matches"),
        parse_mode=ParseMode.HTML,
        disable_web_page_preview=True,
    )


async def cmd_search(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = " ".join(context.args).strip().lower()
    if not query:
        await update.message.reply_text("Usage: <code>/search team_or_tournament</code>", parse_mode=ParseMode.HTML)
        return
    all_matches = await fetch_rss_matches() + STATE.get("ended_archive", [])
    results = [
        m for m in all_matches
        if query in m["title"].lower()
        or query in m["tournament"].lower()
        or query in m["category"].lower()
        or query in m.get("description", "").lower()
    ]
    await update.message.reply_text(
        format_match_list(results, f"Search Results: {query}"),
        parse_mode=ParseMode.HTML,
        disable_web_page_preview=True,
    )


async def cmd_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("Access denied.")
        return
    auto_label = "Auto-Post: ON" if STATE.get("auto_post") else "Auto-Post: OFF"
    keyboard = [
        [
            InlineKeyboardButton("📢 Post All Live", callback_data="admin:postlive"),
            InlineKeyboardButton(f"⚙️ {auto_label}", callback_data="admin:toggle_auto"),
        ],
        [
            InlineKeyboardButton("📺 Channels List", callback_data="admin:channels"),
            InlineKeyboardButton("📊 Network Stats", callback_data="admin:stats"),
        ],
    ]
    await update.message.reply_text(
        "<b>RebornLive Admin Control Center</b>\n\n"
        "Commands:\n"
        "• <code>/addchannel @username all all</code>\n"
        "• <code>/removechannel @username</code>\n"
        "• <code>/post Team Name</code>\n"
        "• <code>/promote https://t.me/group | Join our VIP group!</code>\n"
        "• <code>/autopost on|off</code>",
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


async def cmd_addchannel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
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
            "No channels detected yet.\n\nJust add this bot as <b>Administrator</b> in any channel or group, "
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
    matches = await fetch_rss_matches()
    target_match = next(
        (m for m in matches if not query or query in m["title"].lower() or query in m["tournament"].lower()),
        None,
    )
    if not target_match:
        await update.message.reply_text("No matching match found in feed.")
        return
    sent = 0
    for ch in STATE.get("channels", []):
        if not ch.get("admin_active", True):
            continue
        if await send_match_to_chat(context.bot, ch["chat_id"], target_match, ch):
            sent += 1
    await update.message.reply_text(f"Posted <b>{html.escape(target_match['title'])}</b> to {sent} channel(s).", parse_mode=ParseMode.HTML)


async def cmd_postlive(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id):
        return
    matches = [m for m in await fetch_rss_matches(RSS_LIVE_URL) if m["status"] == "live"]
    sent = 0
    for match in matches:
        for ch in STATE.get("channels", []):
            if not ch.get("admin_active", True):
                continue
            if await send_match_to_chat(context.bot, ch["chat_id"], match, ch):
                sent += 1
    await update.message.reply_text(f"Broadcasted {len(matches)} live match(es) across channels ({sent} deliveries).")


async def cmd_promote(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id):
        return
    raw = " ".join(context.args).strip()
    if "|" not in raw:
        await update.message.reply_text("Usage: <code>/promote https://t.me/your_group | Promo message text</code>", parse_mode=ParseMode.HTML)
        return
    invite_link, promo_text = [part.strip() for part in raw.split("|", 1)]
    markup = InlineKeyboardMarkup([[InlineKeyboardButton("🚀 Join Channel / Group", url=invite_link)]])
    sent = 0
    for ch in STATE.get("channels", []):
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
    await update.message.reply_text(f"Growth promo sent to {sent} channel(s).")


async def cmd_autopost(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id):
        return
    arg = (context.args[0].lower() if context.args else "")
    if arg in ("on", "true", "1"):
        STATE["auto_post"] = True
    elif arg in ("off", "false", "0"):
        STATE["auto_post"] = False
    else:
        STATE["auto_post"] = not STATE.get("auto_post", True)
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
    await update.message.reply_text(
        f"<b>Network Growth & Bot Stats</b>\n\n"
        f"• Managed Channels/Groups: <b>{len(STATE.get('channels', []))}</b>\n"
        f"• Combined Member Reach: <b>{total_members:,}</b>\n"
        f"• Total Posts Sent: <b>{STATE.get('total_posts_sent', 0):,}</b>\n"
        f"• Auto-Post: <b>{'Enabled' if STATE.get('auto_post') else 'Paused'}</b>",
        parse_mode=ParseMode.HTML,
    )


async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    data = query.data or ""
    if data == "menu:live":
        matches = [m for m in await fetch_rss_matches(RSS_LIVE_URL) if m["status"] == "live"]
        await query.message.reply_text(format_match_list(matches, "🔴 Live Matches"), parse_mode=ParseMode.HTML, disable_web_page_preview=True)
    elif data == "menu:upcoming":
        matches = [m for m in await fetch_rss_matches(RSS_UPCOMING_URL) if m["status"] == "upcoming"]
        await query.message.reply_text(format_match_list(matches, "⏰ Upcoming Matches"), parse_mode=ParseMode.HTML, disable_web_page_preview=True)
    elif data == "menu:ended":
        ended = [m for m in await fetch_rss_matches() if m["status"] == "ended"] + STATE.get("ended_archive", [])
        await query.message.reply_text(format_match_list(ended[:15], "✅ Ended Matches"), parse_mode=ParseMode.HTML, disable_web_page_preview=True)
    elif data == "menu:cricket":
        matches = await fetch_rss_matches(f"{RSS_ALL_URL}?category=cricket")
        await query.message.reply_text(format_match_list(matches, "🏏 Cricket Matches"), parse_mode=ParseMode.HTML, disable_web_page_preview=True)
    elif data == "menu:football":
        matches = await fetch_rss_matches(f"{RSS_ALL_URL}?category=football")
        await query.message.reply_text(format_match_list(matches, "⚽ Football Matches"), parse_mode=ParseMode.HTML, disable_web_page_preview=True)
    elif data.startswith("admin:") and is_admin(query.from_user.id):
        if data == "admin:toggle_auto":
            STATE["auto_post"] = not STATE.get("auto_post", False)
            save_state(STATE)
            await query.message.reply_text(f"Auto-post is now <b>{'ON' if STATE['auto_post'] else 'OFF'}</b>.", parse_mode=ParseMode.HTML)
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
            await query.message.reply_text(f"⏸ Paused auto-posting for <code>{html.escape(target_id)}</code>.", parse_mode=ParseMode.HTML)
        elif data.startswith("admin:resume_ch:"):
            target_id = data.split("admin:resume_ch:", 1)[1]
            for ch in STATE.get("channels", []):
                if str(ch.get("chat_id")) == target_id:
                    ch["auto_post"] = True
            save_state(STATE)
            await query.message.reply_text(f"▶️ Resumed auto-posting for <code>{html.escape(target_id)}</code>.", parse_mode=ParseMode.HTML)
        elif data == "admin:postlive":
            matches = [m for m in await fetch_rss_matches(RSS_LIVE_URL) if m["status"] == "live"]
            sent = 0
            for match in matches:
                for ch in STATE.get("channels", []):
                    if not ch.get("admin_active", True):
                        continue
                    if await send_match_to_chat(context.bot, ch["chat_id"], match, ch):
                        sent += 1
            await query.message.reply_text(f"Sent {len(matches)} live matches ({sent} deliveries).")
        elif data == "admin:channels":
            lines = [
                f"• {c['title']} ({c['chat_id']}) — {c.get('members', 0):,} members "
                f"[{'Admin' if c.get('admin_active', True) else 'Removed'} / {'ON' if c.get('auto_post', True) else 'Paused'}]"
                for c in STATE.get("channels", [])
            ]
            await query.message.reply_text("\n".join(lines) if lines else "No channels configured.")
        elif data == "admin:stats":
            total_members = sum(c.get("members", 0) for c in STATE.get("channels", []))
            await query.message.reply_text(f"Channels: {len(STATE.get('channels', []))} | Reach: {total_members:,} | Posts: {STATE.get('total_posts_sent', 0)}")


async def handle_my_chat_member(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Auto-detect when the bot is promoted to Admin or removed/demoted in any channel or group."""
    event = update.my_chat_member
    if not event:
        return
    chat = event.chat
    if chat.type not in ("channel", "group", "supergroup"):
        return

    new_status = event.new_chat_member.status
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
        else:
            channels.append({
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
                "members": member_count,
                "detected_at": datetime.now(BDT_TZ).isoformat(),
            })
        save_state(STATE)
        logger.info("Auto-detected Admin promotion in %s (%s)", title, chat_id_str)

        auto_state = "ON (posts will start automatically)" if STATE.get("auto_post") else "PAUSED (safe mode — send /autopost on to start)"
        keyboard = [
            [InlineKeyboardButton("▶️ Turn Global Auto-Post ON", callback_data="admin:autopost_on")],
            [InlineKeyboardButton("⏸ Pause Only This Channel", callback_data=f"admin:pause_ch:{chat_id_str}")],
        ]
        for admin_id in ADMIN_IDS:
            try:
                await context.bot.send_message(
                    chat_id=admin_id,
                    text=(
                        f"✅ <b>New Admin Channel Detected!</b>\n\n"
                        f"📺 <b>{html.escape(title)}</b> (<code>{html.escape(chat_id_str)}</code>)\n"
                        f"👥 Members: <b>{member_count:,}</b>\n"
                        f"⚙️ Auto-Post Status: <b>{auto_state}</b>"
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
        # Post if never posted, OR if previously posted as upcoming and now went LIVE!
        should_post = (prev is None) or (prev.get("status") == "upcoming" and status == "live")
        if not should_post or status == "ended":
            continue

        for ch in channels:
            s_filter = ch.get("status_filter", "all")
            c_filter = ch.get("category_filter", "all")
            if s_filter != "all" and s_filter != status:
                continue
            if c_filter != "all" and c_filter != match["category"]:
                continue
            await send_match_to_chat(context.bot, ch["chat_id"], match, ch)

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


def main() -> None:
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN is missing. Set BOT_TOKEN in .env before starting bot.py")

    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(ChatMemberHandler(handle_my_chat_member, ChatMemberHandler.MY_CHAT_MEMBER))
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_start))
    app.add_handler(CommandHandler("live", cmd_live))
    app.add_handler(CommandHandler("upcoming", cmd_upcoming))
    app.add_handler(CommandHandler("ended", cmd_ended))
    app.add_handler(CommandHandler("cricket", lambda u, c: cmd_category(u, c, "cricket")))
    app.add_handler(CommandHandler("football", lambda u, c: cmd_category(u, c, "football")))
    app.add_handler(CommandHandler("search", cmd_search))
    app.add_handler(CommandHandler("admin", cmd_admin))
    app.add_handler(CommandHandler("addchannel", cmd_addchannel))
    app.add_handler(CommandHandler("removechannel", cmd_removechannel))
    app.add_handler(CommandHandler("channels", cmd_channels))
    app.add_handler(CommandHandler("post", cmd_post))
    app.add_handler(CommandHandler("postlive", cmd_postlive))
    app.add_handler(CommandHandler("promote", cmd_promote))
    app.add_handler(CommandHandler("autopost", cmd_autopost))
    app.add_handler(CommandHandler("stats", cmd_stats))
    app.add_handler(CallbackQueryHandler(handle_callback))

    app.job_queue.run_repeating(rss_autopost_job, interval=POLL_INTERVAL, first=10)
    logger.info("RebornLive Telegram Bot started (poll interval: %ss | auto_post=%s)", POLL_INTERVAL, STATE.get("auto_post"))
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
