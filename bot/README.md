# RebornLive Telegram Auto-Poster & Growth Bot

A full-featured async Python Telegram bot built with `python-telegram-bot` v21+ to auto-post matches from RebornLive RSS 2.0 feeds (`rss.xml`, `rss-live.xml`, `rss-upcoming.xml`, `?category=cricket`, `?category=football`), check live/upcoming/ended matches, search by team or tournament, and cross-promote target channels/groups.

## Quick Setup

1. Install Python 3.10+ and dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Copy `.env.example` to `.env` and fill in your `BOT_TOKEN` (from `@BotFather`) and your numeric `ADMIN_IDS` (get yours from `@userinfobot`):
   ```bash
   cp .env.example .env
   ```
3. Start the bot:
   ```bash
   python bot.py
   ```
4. Add your bot as **Administrator** to any Telegram channel or group (with permission to post and pin messages).
   - The bot automatically detects the promotion via `my_chat_member`, adds the channel to its list, and notifies you.
   - For safety, auto-posting starts **PAUSED** (`OFF`) until you send `/autopost on` (or tap the button in the admin notification).
   - Each match post renders a `1200x675` Webview Match Card banner image (`card_renderer.py`, toggleable via `USE_WEBVIEW_CARD` or `/admin`).
   - If the bot is ever removed or demoted from Admin in a channel, it automatically stops posting to that channel.

## Commands

### User & Channel Owner Commands
- `/start` — Open interactive match menu, reply keyboard & Add-to-Channel button
- `/postmychannel` — Post any match card, all live matches, or custom posts directly to your own channel
- `/addtochannel` — One-tap link for any user to add the bot as Admin to their channel or group
- `/linkchannel <@username or chat_id>` — Link an existing channel where you & the bot are Admin
- `/mychannels` — Manage your connected channels (post matches, filter Cricket/Football/Live-Only, or pause/resume)
- `/live` — Show all currently LIVE NOW matches
- `/upcoming` — Show all UPCOMING matches with BDT time
- `/ended` — Show recently ended matches
- `/cricket` / `/football` — Filter matches by sport
- `/search <team or tournament>` — Search any match, team, or tournament

### Full-Control Admin Commands (3-Line Menu for `ADMIN_IDS`)
- `/admin` — Open interactive Telegram Admin Control Panel
- `/broadcast` or `/ad` — Interactive Broadcast Ad wizard (send Text, Photo, or Video ads + CTA button + Pin to all channels and/or all bot users)
- `/channels` — List all managed & user-added channels/groups with member counts
- `/addchannel <chat_id> [all|live|upcoming] [all|cricket|football]` — Manually register a channel or group
- `/removechannel <chat_id>` — Remove a channel or group
- `/post <search_query>` — Post matching match to all enabled channels
- `/postlive` — Immediately broadcast all LIVE NOW matches
- `/promote <invite_link> | <promo_text>` — Send cross-channel growth blast with CTA button
- `/autopost <on|off>` — Toggle background RSS auto-posting
- `/stats` — View network member reach, user count & delivery stats
- `/users` — List recent bot subscribers
