import express, { Request, Response } from 'express';
import fs from 'fs';
import path from 'path';
import dotenv from 'dotenv';
import { XMLParser } from 'fast-xml-parser';
import JSZip from 'jszip';
import { Resvg } from '@resvg/resvg-js';
import type {
  BotSettings,
  ChannelConfig,
  DashboardSnapshot,
  FeedDiagnostic,
  GrowthCampaign,
  GrowthSettings,
  MatchItem,
  MatchStatus,
  PostLogEntry,
} from './src/types';

dotenv.config();

const PORT = Number(process.env.PORT || 3000);
const DATA_DIR = path.resolve(process.cwd(), 'data');
const STORE_FILE = path.join(DATA_DIR, 'store.json');
const BOT_DIR = path.resolve(process.cwd(), 'bot');

interface InternalStore {
  botToken: string;
  lastTelegramUpdateId?: number;
  bot: BotSettings;
  growth: GrowthSettings;
  matches: MatchItem[];
  channels: ChannelConfig[];
  campaigns: GrowthCampaign[];
  logs: PostLogEntry[];
  diagnostics: FeedDiagnostic[];
}

function isTelegramRemovalError(msg: string): boolean {
  return /forbidden|not a member|kicked|not enough rights|chat not found|administrator rights/i.test(msg);
}

const DEFAULT_TEMPLATE = `{status_badge}

{sport_icon} <b>{title}</b>

<blockquote>🏆 <b>Tournament:</b> {tournament}
🎯 <b>Sport:</b> {category}
🕒 <b>BDT Time:</b> <code>{bdt_time}</code></blockquote>

▶️ <a href="{link}"><b>Watch Match Live HD</b></a>`;

function formatBdtNow(date = new Date()): string {
  return new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Asia/Dhaka',
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hour12: true,
  }).format(date) + ' BDT';
}

function getDefaultMatches(): MatchItem[] {
  const now = Date.now();
  return [
    {
      id: 'match-ban-ind-t20',
      guid: 'rebornlive-ban-ind-t20-2026',
      title: 'Bangladesh vs India — 2nd T20I',
      tournament: 'Asia T20 Tri-Series 2026',
      teams: ['Bangladesh', 'India'],
      category: 'cricket',
      status: 'live',
      bdtTime: formatBdtNow(new Date(now - 35 * 60 * 1000)),
      isoTime: new Date(now - 35 * 60 * 1000).toISOString(),
      thumbnail: '/src/assets/images/cricket_match_thumb_1796666118082.jpg',
      link: 'https://rebornlive.pages.dev/watch/ban-vs-ind-t20',
      description: 'Live HD broadcast from Sher-e-Bangla National Cricket Stadium, Dhaka.',
      sourceFeed: 'https://rebornlive.pages.dev/rss-live.xml',
      lastSeenAt: new Date().toISOString(),
    },
    {
      id: 'match-rma-bar-ucl',
      guid: 'rebornlive-rma-bar-ucl-2026',
      title: 'Real Madrid vs FC Barcelona',
      tournament: 'UEFA Champions League',
      teams: ['Real Madrid', 'FC Barcelona'],
      category: 'football',
      status: 'live',
      bdtTime: formatBdtNow(new Date(now - 20 * 60 * 1000)),
      isoTime: new Date(now - 20 * 60 * 1000).toISOString(),
      thumbnail: '/src/assets/images/football_match_thumb_1796666162873.jpg',
      link: 'https://rebornlive.pages.dev/watch/real-madrid-vs-barcelona',
      description: 'El Clasico European knockout tie live stream with English & Bengali commentary.',
      sourceFeed: 'https://rebornlive.pages.dev/rss-live.xml',
      lastSeenAt: new Date().toISOString(),
    },
    {
      id: 'match-ars-mci-epl',
      guid: 'rebornlive-ars-mci-epl-2026',
      title: 'Arsenal vs Manchester City',
      tournament: 'English Premier League',
      teams: ['Arsenal', 'Manchester City'],
      category: 'football',
      status: 'upcoming',
      bdtTime: formatBdtNow(new Date(now + 2 * 60 * 60 * 1000)),
      isoTime: new Date(now + 2 * 60 * 60 * 1000).toISOString(),
      thumbnail: '/src/assets/images/football_match_thumb_1796666162873.jpg',
      link: 'https://rebornlive.pages.dev/watch/arsenal-vs-man-city',
      description: 'Premier League title clash kickoff from Emirates Stadium.',
      sourceFeed: 'https://rebornlive.pages.dev/rss-upcoming.xml',
      lastSeenAt: new Date().toISOString(),
    },
    {
      id: 'match-pak-aus-odi',
      guid: 'rebornlive-pak-aus-odi-2026',
      title: 'Pakistan vs Australia — 3rd ODI',
      tournament: 'ICC Champions Trophy Warm-Up',
      teams: ['Pakistan', 'Australia'],
      category: 'cricket',
      status: 'upcoming',
      bdtTime: formatBdtNow(new Date(now + 4.5 * 60 * 60 * 1000)),
      isoTime: new Date(now + 4.5 * 60 * 60 * 1000).toISOString(),
      thumbnail: '/src/assets/images/cricket_match_thumb_1796666118082.jpg',
      link: 'https://rebornlive.pages.dev/watch/pak-vs-aus-odi',
      description: 'Day-night ODI international fixture.',
      sourceFeed: 'https://rebornlive.pages.dev/rss-upcoming.xml',
      lastSeenAt: new Date().toISOString(),
    },
    {
      id: 'match-lal-bos-nba',
      guid: 'rebornlive-lal-bos-nba-2026',
      title: 'Los Angeles Lakers vs Boston Celtics',
      tournament: 'NBA Regular Season',
      teams: ['Los Angeles Lakers', 'Boston Celtics'],
      category: 'basketball',
      status: 'upcoming',
      bdtTime: formatBdtNow(new Date(now + 6 * 60 * 60 * 1000)),
      isoTime: new Date(now + 6 * 60 * 60 * 1000).toISOString(),
      thumbnail: '/src/assets/images/tournament_arena_thumb_1796666109022.jpg',
      link: 'https://rebornlive.pages.dev/watch/lakers-vs-celtics',
      description: 'Prime-time NBA rivalry showdown.',
      sourceFeed: 'https://rebornlive.pages.dev/rss-upcoming.xml',
      lastSeenAt: new Date().toISOString(),
    },
    {
      id: 'match-eng-sa-test',
      guid: 'rebornlive-eng-sa-ended-2026',
      title: 'England vs South Africa — Final T20I',
      tournament: 'Bilateral T20 Series 2026',
      teams: ['England', 'South Africa'],
      category: 'cricket',
      status: 'ended',
      bdtTime: formatBdtNow(new Date(now - 5 * 60 * 60 * 1000)),
      isoTime: new Date(now - 5 * 60 * 60 * 1000).toISOString(),
      thumbnail: '/src/assets/images/cricket_match_thumb_1796666118082.jpg',
      link: 'https://rebornlive.pages.dev/watch/eng-vs-sa-t20',
      description: 'Match completed. England won by 14 runs.',
      sourceFeed: 'https://rebornlive.pages.dev/rss.xml',
      lastSeenAt: new Date(now - 4 * 60 * 60 * 1000).toISOString(),
    },
  ];
}

function createInitialStore(): InternalStore {
  const envToken = process.env.TELEGRAM_BOT_TOKEN?.trim() || '';
  return {
    botToken: envToken,
    bot: {
      hasToken: Boolean(envToken),
      maskedToken: envToken ? maskToken(envToken) : '',
      botUsername: '',
      botName: '',
      adminChatIds: process.env.ADMIN_IDS || '',
      rssBaseUrl: 'https://rebornlive.pages.dev',
      rssAllUrl: 'https://rebornlive.pages.dev/rss.xml',
      rssLiveUrl: 'https://rebornlive.pages.dev/rss-live.xml',
      rssUpcomingUrl: 'https://rebornlive.pages.dev/rss-upcoming.xml',
      pollIntervalSec: 90,
      autoPostEnabled: false,
      useWebviewCard: true,
      postTemplate: DEFAULT_TEMPLATE,
    },
    growth: {
      globalPromoEnabled: true,
      targetChannelName: 'RebornLive VIP & Backup Group',
      targetInviteLink: 'https://t.me/rebornlive_backup',
      promoButtonLabel: 'Join Backup Channel',
      promoFooterHtml: '📢 <b>Join Backup & Chat:</b> <a href="https://t.me/rebornlive_backup">RebornLive VIP Group</a>',
    },
    matches: getDefaultMatches(),
    channels: [],
    campaigns: [],
    logs: [],
    diagnostics: [],
  };
}

function maskToken(token: string): string {
  if (!token) return '';
  if (token.length <= 12) return '••••••••';
  return `${token.slice(0, 8)}••••••${token.slice(-6)}`;
}

function loadStore(): InternalStore {
  try {
    if (!fs.existsSync(DATA_DIR)) {
      fs.mkdirSync(DATA_DIR, { recursive: true });
    }
    if (fs.existsSync(STORE_FILE)) {
      const raw = fs.readFileSync(STORE_FILE, 'utf-8');
      const parsed = JSON.parse(raw) as Partial<InternalStore>;
      const base = createInitialStore();
      const mergedToken = parsed.botToken || base.botToken;
      return {
        ...base,
        ...parsed,
        botToken: mergedToken,
        bot: {
          ...base.bot,
          ...(parsed.bot || {}),
          hasToken: Boolean(mergedToken),
          maskedToken: maskToken(mergedToken),
        },
        growth: { ...base.growth, ...(parsed.growth || {}) },
        matches: Array.isArray(parsed.matches) ? parsed.matches : base.matches,
        channels: Array.isArray(parsed.channels) ? parsed.channels : [],
        campaigns: Array.isArray(parsed.campaigns) ? parsed.campaigns : [],
        logs: Array.isArray(parsed.logs) ? parsed.logs : [],
        diagnostics: Array.isArray(parsed.diagnostics) ? parsed.diagnostics : [],
      };
    }
  } catch (err) {
    console.error('Error loading store:', err);
  }
  const initial = createInitialStore();
  saveStore(initial);
  return initial;
}

function saveStore(store: InternalStore): void {
  try {
    if (!fs.existsSync(DATA_DIR)) {
      fs.mkdirSync(DATA_DIR, { recursive: true });
    }
    fs.writeFileSync(STORE_FILE, JSON.stringify(store, null, 2), 'utf-8');
  } catch (err) {
    console.error('Error saving store:', err);
  }
}

let store: InternalStore = loadStore();

function toSnapshot(): DashboardSnapshot {
  return {
    bot: {
      ...store.bot,
      hasToken: Boolean(store.botToken),
      maskedToken: maskToken(store.botToken),
    },
    growth: store.growth,
    matches: store.matches,
    channels: store.channels,
    campaigns: store.campaigns,
    logs: store.logs.slice(0, 100),
    diagnostics: store.diagnostics,
  };
}

function stripHtml(raw: string): string {
  return raw
    .replace(/<[^>]*>/g, ' ')
    .replace(/&nbsp;/g, ' ')
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/\s+/g, ' ')
    .trim();
}

function escapeHtml(raw: string): string {
  return raw
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function extractImageFromHtml(raw: string): string {
  const match = raw.match(/<img[^>]+src=["']([^"']+)["']/i);
  return match ? match[1] : '';
}

function parseTeamsFromTitle(title: string): string[] {
  const cleaned = title.split(/[—\-|]/)[0].trim();
  const vsParts = cleaned.split(/\s+vs\.?\s+|\s+v\s+/i);
  if (vsParts.length >= 2) {
    return vsParts.map((t) => t.trim()).filter(Boolean);
  }
  return [cleaned];
}

function inferCategory(rawCat: string, title: string, desc: string): string {
  const blob = `${rawCat} ${title} ${desc}`.toLowerCase();
  if (/cricket|ipl|bpl|psl|bbl|t20|odi|test match|icc/.test(blob)) return 'cricket';
  if (/football|soccer|premier league|champions league|la liga|bundesliga|serie a|uefa|fifa/.test(blob)) return 'football';
  if (/basketball|nba|euroleague/.test(blob)) return 'basketball';
  if (/tennis|atp|wta|wimbledon|open/.test(blob)) return 'tennis';
  if (/f1|formula 1|motogp|motorsport|ufc|mma|boxing/.test(blob)) return 'motorsport';
  return rawCat ? rawCat.toLowerCase() : 'other';
}

function inferStatus(title: string, desc: string, explicitStatus: string, feedUrl: string): MatchStatus {
  const blob = `${explicitStatus} ${title} ${desc}`.toLowerCase();
  if (blob.includes('live now') || blob.includes('🔴') || blob.includes('[live]') || explicitStatus.toLowerCase() === 'live') {
    return 'live';
  }
  if (blob.includes('ended') || blob.includes('finished') || blob.includes('full time') || blob.includes('completed')) {
    return 'ended';
  }
  if (blob.includes('upcoming') || blob.includes('⏰')) {
    return 'upcoming';
  }
  if (feedUrl.includes('rss-live')) return 'live';
  if (feedUrl.includes('rss-upcoming')) return 'upcoming';
  return 'upcoming';
}

function parseRssXmlToMatches(xmlText: string, sourceFeed: string): MatchItem[] {
  const parser = new XMLParser({
    ignoreAttributes: false,
    attributeNamePrefix: '@_',
    trimValues: true,
  });
  const parsed = parser.parse(xmlText);
  const channel = parsed?.rss?.channel || parsed?.feed;
  if (!channel) return [];

  const rawItems = channel.item || channel.entry || [];
  const items = Array.isArray(rawItems) ? rawItems : [rawItems];

  return items
    .filter(Boolean)
    .map((item: Record<string, unknown>, idx: number): MatchItem => {
      const rawTitle = String(
        (typeof item.title === 'object' && item.title !== null ? (item.title as Record<string, unknown>)['#text'] : item.title) ||
          'Untitled Match'
      );
      const title = stripHtml(rawTitle);
      const rawDesc = String(item.description || item.summary || item['content:encoded'] || '');
      const desc = stripHtml(rawDesc);

      let guid = String(
        (typeof item.guid === 'object' && item.guid !== null ? (item.guid as Record<string, unknown>)['#text'] : item.guid) ||
          item.id ||
          item.link ||
          `${sourceFeed}-${idx}-${title}`
      );

      let link = '';
      if (typeof item.link === 'string') link = item.link;
      else if (typeof item.link === 'object' && item.link !== null) {
        link = String((item.link as Record<string, unknown>)['@_href'] || '');
      }
      if (!link) link = store.bot.rssBaseUrl;

      let thumbnail = '';
      const enclosure = item.enclosure as Record<string, unknown> | undefined;
      if (enclosure && enclosure['@_url']) thumbnail = String(enclosure['@_url']);
      const mediaContent = item['media:content'] as Record<string, unknown> | undefined;
      if (!thumbnail && mediaContent && mediaContent['@_url']) thumbnail = String(mediaContent['@_url']);
      const mediaThumb = item['media:thumbnail'] as Record<string, unknown> | undefined;
      if (!thumbnail && mediaThumb && mediaThumb['@_url']) thumbnail = String(mediaThumb['@_url']);
      if (!thumbnail) thumbnail = extractImageFromHtml(rawDesc);

      const rawCats = Array.isArray(item.category)
        ? item.category.map((c) => (typeof c === 'object' && c !== null ? String((c as Record<string, unknown>)['#text'] || '') : String(c)))
        : item.category
          ? [typeof item.category === 'object' ? String((item.category as Record<string, unknown>)['#text'] || '') : String(item.category)]
          : [];
      const category = inferCategory(rawCats.join(' '), title, desc);
      const tournament =
        String(item.tournament || item['reborn:tournament'] || rawCats.find((c) => c.toLowerCase() !== category) || 'Live Sports');

      const explicitStatus = String(item.status || item['reborn:status'] || '');
      const status = inferStatus(title, desc, explicitStatus, sourceFeed);

      const pubDateRaw = String(item.pubDate || item.published || item.updated || '');
      const parsedDate = pubDateRaw ? new Date(pubDateRaw) : new Date();
      const validDate = Number.isNaN(parsedDate.getTime()) ? new Date() : parsedDate;

      const cleanTitle = title.replace(/^🔴\s*LIVE\s*NOW\s*[:\-–|]?\s*/i, '').replace(/^⏰\s*UPCOMING\s*[:\-–|]?\s*/i, '').trim();

      return {
        id: `rss-${Buffer.from(guid).toString('base64url').slice(0, 18)}`,
        guid,
        title: cleanTitle || title,
        tournament,
        teams: parseTeamsFromTitle(cleanTitle || title),
        category,
        status,
        bdtTime: formatBdtNow(validDate),
        isoTime: validDate.toISOString(),
        thumbnail:
          thumbnail ||
          (category === 'cricket'
            ? '/src/assets/images/cricket_match_thumb_1796666118082.jpg'
            : category === 'football'
              ? '/src/assets/images/football_match_thumb_1796666162873.jpg'
              : '/src/assets/images/tournament_arena_thumb_1796666109022.jpg'),
        link,
        description: desc.slice(0, 260),
        sourceFeed,
        lastSeenAt: new Date().toISOString(),
      };
    });
}

async function syncAllRssFeeds(): Promise<{ added: number; updated: number; endedCount: number; diagnostics: FeedDiagnostic[] }> {
  const feedsToCheck = [
    { label: 'All Matches (rss.xml)', url: store.bot.rssAllUrl },
    { label: 'Live Only (rss-live.xml)', url: store.bot.rssLiveUrl },
    { label: 'Upcoming Only (rss-upcoming.xml)', url: store.bot.rssUpcomingUrl },
  ].filter((f) => Boolean(f.url));

  const diagnostics: FeedDiagnostic[] = [];
  const fetchedMap = new Map<string, MatchItem>();

  for (const feed of feedsToCheck) {
    try {
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 10000);
      const response = await fetch(feed.url, {
        signal: controller.signal,
        headers: { Accept: 'application/rss+xml, application/xml, text/xml, */*' },
      });
      clearTimeout(timeout);

      const contentType = response.headers.get('content-type') || 'unknown';
      const body = await response.text();
      const looksLikeXml = /<rss[\s>]|<feed[\s>]/i.test(body);

      if (!response.ok) {
        diagnostics.push({
          url: feed.url,
          label: feed.label,
          ok: false,
          contentType,
          itemCount: 0,
          statusCode: response.status,
          warning: `HTTP ${response.status}`,
          checkedAt: formatBdtNow(),
        });
        continue;
      }

      if (!looksLikeXml) {
        diagnostics.push({
          url: feed.url,
          label: feed.label,
          ok: false,
          contentType,
          itemCount: 0,
          statusCode: response.status,
          warning: `Returned ${contentType.split(';')[0]} (HTML page) instead of RSS 2.0 XML`,
          checkedAt: formatBdtNow(),
        });
        continue;
      }

      const items = parseRssXmlToMatches(body, feed.url);
      for (const item of items) {
        const existing = fetchedMap.get(item.guid);
        if (!existing || item.status === 'live') {
          fetchedMap.set(item.guid, item);
        }
      }
      diagnostics.push({
        url: feed.url,
        label: feed.label,
        ok: true,
        contentType,
        itemCount: items.length,
        statusCode: response.status,
        checkedAt: formatBdtNow(),
      });
    } catch (err) {
      diagnostics.push({
        url: feed.url,
        label: feed.label,
        ok: false,
        contentType: 'error',
        itemCount: 0,
        statusCode: 0,
        warning: err instanceof Error ? err.message : 'Network error',
        checkedAt: formatBdtNow(),
      });
    }
  }

  store.diagnostics = diagnostics;
  const anyXmlSuccess = diagnostics.some((d) => d.ok);
  let added = 0;
  let updated = 0;
  let endedCount = 0;

  if (anyXmlSuccess) {
    const existingByGuid = new Map(store.matches.map((m) => [m.guid, m]));
    for (const [guid, fresh] of fetchedMap.entries()) {
      const prev = existingByGuid.get(guid);
      if (!prev) {
        existingByGuid.set(guid, fresh);
        added += 1;
      } else {
        existingByGuid.set(guid, {
          ...prev,
          ...fresh,
          id: prev.id,
          postedAsLive: prev.postedAsLive,
          postedAsUpcoming: prev.postedAsUpcoming,
        });
        updated += 1;
      }
    }

    // Any previously RSS-sourced active match no longer present in the live XML feed is marked Ended
    for (const [guid, existing] of existingByGuid.entries()) {
      if (
        existing.sourceFeed.startsWith('http') &&
        !fetchedMap.has(guid) &&
        existing.status !== 'ended'
      ) {
        existingByGuid.set(guid, { ...existing, status: 'ended' });
        endedCount += 1;
      }
    }

    store.matches = Array.from(existingByGuid.values());
    store.bot.lastSyncStatus = 'ok';
    store.bot.lastSyncMessage = `Synced ${fetchedMap.size} item(s) from RSS XML`;
  } else {
    store.bot.lastSyncStatus = 'html_fallback';
    store.bot.lastSyncMessage = 'Remote RSS URL returned HTML instead of XML. Using active match catalog; test raw XML or update RSS URL.';
  }

  store.bot.lastSyncAt = formatBdtNow();
  saveStore(store);
  return { added, updated, endedCount, diagnostics };
}

async function telegramApi(method: string, payload: Record<string, unknown>, tokenOverride?: string): Promise<Record<string, unknown>> {
  const token = tokenOverride || store.botToken;
  if (!token) {
    throw new Error('Telegram Bot Token is not configured');
  }
  const resp = await fetch(`https://api.telegram.org/bot${token}/${method}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  const data = (await resp.json()) as { ok: boolean; result?: unknown; description?: string };
  if (!data.ok) {
    throw new Error(data.description || `Telegram API ${method} failed`);
  }
  return data as Record<string, unknown>;
}

function getSportIcon(category: string): string {
  const c = category.toLowerCase();
  if (c.includes('cricket')) return '🏏';
  if (c.includes('football') || c.includes('soccer')) return '⚽';
  if (c.includes('basketball') || c.includes('nba')) return '🏀';
  if (c.includes('tennis')) return '🎾';
  if (c.includes('motor') || c.includes('f1')) return '🏎';
  return '🏆';
}

function buildMatchHtml(match: MatchItem, templateOverride?: string, includeGrowthFooter = true): string {
  const badge =
    match.status === 'live'
      ? '🔴 <b>LIVE NOW — STREAMING</b>'
      : match.status === 'upcoming'
        ? '⏰ <b>UPCOMING FIXTURE</b>'
        : '🏁 <b>FULL TIME · ENDED</b>';

  const tpl = templateOverride || store.bot.postTemplate || DEFAULT_TEMPLATE;
  let rendered = tpl
    .replaceAll('{status_badge}', badge)
    .replaceAll('{sport_icon}', getSportIcon(match.category))
    .replaceAll('{status}', match.status.toUpperCase())
    .replaceAll('{title}', escapeHtml(match.title))
    .replaceAll('{tournament}', escapeHtml(match.tournament))
    .replaceAll('{category}', escapeHtml(match.category.toUpperCase()))
    .replaceAll('{bdt_time}', escapeHtml(match.bdtTime))
    .replaceAll('{link}', escapeHtml(match.link));

  if (includeGrowthFooter && store.growth.globalPromoEnabled && store.growth.promoFooterHtml.trim()) {
    rendered += `\n\n━━━━━━━━━━━━━━━\n${store.growth.promoFooterHtml.trim()}`;
  }
  return rendered;
}

function escapeXml(raw: string): string {
  return raw
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&apos;');
}

function splitMatchTeams(title: string): { teamA: string; teamB: string; subtitle: string } | null {
  const [mainPart, subtitle = ''] = title.split(/\s*[—\-|]\s*/, 2);
  const vsParts = mainPart.split(/\s+(?:vs\.?|v)\s+/i);
  if (vsParts.length === 2 && vsParts[0].trim() && vsParts[1].trim()) {
    return { teamA: vsParts[0].trim(), teamB: vsParts[1].trim(), subtitle: subtitle.trim() };
  }
  return null;
}

function wrapTextLines(text: string, maxChars: number, maxLines: number): string[] {
  const words = text.trim().split(/\s+/);
  const lines: string[] = [];
  let cur = '';
  for (const w of words) {
    if ((cur + ' ' + w).trim().length <= maxChars) {
      cur = (cur + ' ' + w).trim();
    } else {
      if (cur) lines.push(cur);
      cur = w;
      if (lines.length >= maxLines) break;
    }
  }
  if (cur && lines.length < maxLines) lines.push(cur);
  return lines;
}

const MAX_THUMB_BYTES = 4 * 1024 * 1024;
const MAX_CARD_CACHE = 8;
const cardPngCache = new Map<string, Buffer>();
const cardInFlight = new Map<string, Promise<Buffer>>();

async function resolveImageDataUri(thumbnailUrl: string): Promise<string | null> {
  if (!thumbnailUrl) return null;
  try {
    if (thumbnailUrl.startsWith('/src/assets/')) {
      const localPath = path.resolve(process.cwd(), thumbnailUrl.replace(/^\//, ''));
      if (fs.existsSync(localPath)) {
        const ext = path.extname(localPath).toLowerCase();
        const mime = ext === '.png' ? 'image/png' : 'image/jpeg';
        const b64 = fs.readFileSync(localPath).toString('base64');
        return `data:${mime};base64,${b64}`;
      }
    } else if (/^https?:\/\//i.test(thumbnailUrl)) {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 5000);
      const resp = await fetch(thumbnailUrl, { signal: controller.signal });
      clearTimeout(timer);
      if (resp.ok) {
        const contentLen = Number(resp.headers.get('content-length') || 0);
        if (contentLen > MAX_THUMB_BYTES) return null;
        const ctype = resp.headers.get('content-type')?.split(';')[0] || 'image/jpeg';
        const ab = await resp.arrayBuffer();
        if (ab.byteLength > MAX_THUMB_BYTES) return null;
        const buf = Buffer.from(ab);
        return `data:${ctype};base64,${buf.toString('base64')}`;
      }
    }
  } catch {
    return null;
  }
  return null;
}

async function renderMatchCardPng(match: MatchItem): Promise<Buffer> {
  const cacheKey = `${match.id}|${match.status}|${match.title}|${match.tournament}|${match.bdtTime}|${match.thumbnail}`;
  const cached = cardPngCache.get(cacheKey);
  if (cached) {
    cardPngCache.delete(cacheKey);
    cardPngCache.set(cacheKey, cached);
    return cached;
  }

  const inflight = cardInFlight.get(cacheKey);
  if (inflight) return inflight;

  const task = (async () => {
    try {
      const png = await _renderMatchCardPngUncached(match);
      if (cardPngCache.size >= MAX_CARD_CACHE) {
        const oldestKey = cardPngCache.keys().next().value;
        if (oldestKey) cardPngCache.delete(oldestKey);
      }
      cardPngCache.set(cacheKey, png);
      return png;
    } finally {
      cardInFlight.delete(cacheKey);
    }
  })();

  cardInFlight.set(cacheKey, task);
  return task;
}

async function _renderMatchCardPngUncached(match: MatchItem): Promise<Buffer> {
  const bgDataUri = await resolveImageDataUri(match.thumbnail);
  const statusUpper = match.status === 'live' ? 'LIVE NOW' : match.status === 'upcoming' ? 'UPCOMING' : 'ENDED';
  const badgeColor = match.status === 'live' ? '#dc2626' : match.status === 'upcoming' ? '#d97706' : '#475569';
  const badgeWidth = match.status === 'live' ? 168 : match.status === 'upcoming' ? 174 : 138;
  const ctaLabel = match.status === 'live' ? 'WATCH LIVE HD' : 'MATCH STREAM';
  const teams = splitMatchTeams(match.title);

  let heroBlock = '';
  if (teams) {
    const teamA = escapeXml(teams.teamA.slice(0, 26));
    const teamB = escapeXml(teams.teamB.slice(0, 26));
    const sub = teams.subtitle ? escapeXml(teams.subtitle.slice(0, 62)) : '';
    heroBlock = `
      <text x="64" y="292" fill="#ffffff" font-family="Noto Sans" font-size="56" font-weight="700" letter-spacing="-0.5">${teamA}</text>
      <rect x="64" y="324" width="66" height="42" rx="8" fill="#14b8a6" />
      <text x="97" y="352" text-anchor="middle" fill="#ffffff" font-family="Noto Sans" font-size="23" font-weight="700">VS</text>
      <text x="148" y="362" fill="#f1f5f9" font-family="Noto Sans" font-size="54" font-weight="700" letter-spacing="-0.5">${teamB}</text>
      ${sub ? `<text x="64" y="420" fill="#cbd5e1" font-family="Noto Sans" font-size="25" font-weight="400">${sub}</text>` : ''}
    `;
  } else {
    const wrapped = wrapTextLines(match.title, 30, 2);
    heroBlock = wrapped
      .map(
        (line, i) =>
          `<text x="64" y="${296 + i * 68}" fill="#ffffff" font-family="Noto Sans" font-size="54" font-weight="700" letter-spacing="-0.5">${escapeXml(line)}</text>`
      )
      .join('\n');
  }

  const descLine = match.description
    ? `<text x="64" y="476" fill="#94a3b8" font-family="Noto Sans" font-size="23" font-weight="400">${escapeXml(match.description.slice(0, 74))}</text>`
    : '';

  const svg = `<?xml version="1.0" encoding="UTF-8"?>
<svg width="1200" height="675" viewBox="0 0 1200 675" xmlns="http://www.w3.org/2000/svg">
  <defs>
    <linearGradient id="bgFallback" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#0f172a" />
      <stop offset="100%" stop-color="#134e4a" />
    </linearGradient>
    <linearGradient id="scrimV" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#090d16" stop-opacity="0.62" />
      <stop offset="50%" stop-color="#090d16" stop-opacity="0.72" />
      <stop offset="100%" stop-color="#090d16" stop-opacity="0.95" />
    </linearGradient>
    <linearGradient id="scrimH" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="#090d16" stop-opacity="0.55" />
      <stop offset="65%" stop-color="#090d16" stop-opacity="0.1" />
      <stop offset="100%" stop-color="#090d16" stop-opacity="0.2" />
    </linearGradient>
  </defs>

  <rect width="1200" height="675" fill="url(#bgFallback)" />
  ${bgDataUri ? `<image href="${bgDataUri}" x="0" y="0" width="1200" height="675" preserveAspectRatio="xMidYMid slice" />` : ''}
  <rect width="1200" height="675" fill="url(#scrimV)" />
  <rect width="1200" height="675" fill="url(#scrimH)" />

  <rect x="24" y="24" width="1152" height="627" rx="20" fill="none" stroke="#ffffff" stroke-opacity="0.16" stroke-width="2" />

  <rect x="64" y="58" width="${badgeWidth}" height="44" rx="8" fill="${badgeColor}" />
  ${match.status === 'live' ? '<circle cx="88" cy="80" r="6" fill="#ffffff" />' : ''}
  <text x="${match.status === 'live' ? 104 : 84}" y="87" fill="#ffffff" font-family="Noto Sans" font-size="20" font-weight="700" letter-spacing="0.8">${statusUpper}</text>

  <text x="${64 + badgeWidth + 24}" y="87" fill="#cbd5e1" font-family="Noto Sans" font-size="20" font-weight="700" letter-spacing="1.2">${escapeXml(match.category.toUpperCase())}</text>
  <text x="1136" y="87" text-anchor="end" fill="#2dd4bf" font-family="Noto Sans" font-size="22" font-weight="700" letter-spacing="2">REBORNLIVE</text>

  <text x="64" y="205" fill="#2dd4bf" font-family="Noto Sans" font-size="25" font-weight="700">${escapeXml(match.tournament)}</text>

  ${heroBlock}
  ${descLine}

  <line x1="64" y1="538" x2="1136" y2="538" stroke="#ffffff" stroke-opacity="0.2" stroke-width="2" />
  <text x="64" y="592" fill="#e2e8f0" font-family="JetBrains Mono" font-size="22" font-weight="500">BDT: ${escapeXml(match.bdtTime)}</text>

  <rect x="892" y="556" width="244" height="56" rx="10" fill="#0f766e" />
  <text x="1014" y="591" text-anchor="middle" fill="#ffffff" font-family="Noto Sans" font-size="20" font-weight="700" letter-spacing="0.6">${ctaLabel}</text>
</svg>`;

  const fontFiles = [
    '/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf',
    '/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf',
    '/usr/share/fonts/truetype/noto/NotoSansBengali-Bold.ttf',
    '/usr/share/fonts/truetype/jetbrains-mono/JetBrainsMono-Medium.ttf',
  ].filter((p) => fs.existsSync(p));

  const resvg = new Resvg(svg, {
    fitTo: { mode: 'width', value: 1200 },
    font: {
      fontFiles,
      loadSystemFonts: true,
      defaultFontFamily: 'Noto Sans',
    },
  });
  return resvg.render().asPng();
}

function isValidTelegramButtonUrl(rawUrl: string): boolean {
  const u = rawUrl.trim();
  if (!/^https?:\/\/\S+$/i.test(u)) return false;
  try {
    const parsed = new URL(u);
    if ((parsed.hostname === 't.me' || parsed.hostname === 'telegram.me') && parsed.pathname.replace(/\//g, '').length === 0) {
      return false;
    }
    return Boolean(parsed.hostname);
  } catch {
    return false;
  }
}

function safeTelegramPhotoCaption(htmlText: string): string {
  if (htmlText.length <= 1000) return htmlText;
  // Strip HTML tags safely before truncating so Telegram never rejects unclosed tags
  const plain = htmlText
    .replace(/<br\s*\/?>/gi, '\n')
    .replace(/<\/?(?:b|strong|i|em|code|blockquote|a)(?:\s+[^>]*)?>/gi, '')
    .replace(/<[^>]+>/g, '')
    .trim();
  return plain.length > 1000 ? `${plain.slice(0, 997)}...` : plain;
}

async function sendTelegramPost(params: {
  chatId: string;
  htmlText: string;
  imageUrl?: string;
  photoBuffer?: Buffer;
  photoFilename?: string;
  buttons?: Array<{ text: string; url: string }>;
  pin?: boolean;
}): Promise<number> {
  const inlineKeyboard = (params.buttons || [])
    .filter((b) => b.text.trim() && isValidTelegramButtonUrl(b.url))
    .map((b) => [{ text: b.text.trim(), url: b.url.trim() }]);

  const replyMarkup = inlineKeyboard.length > 0 ? { inline_keyboard: inlineKeyboard } : undefined;
  const photoCaption = safeTelegramPhotoCaption(params.htmlText);
  let messageId = 0;

  const img = (params.imageUrl || '').trim();
  if (params.photoBuffer && params.photoBuffer.length > 0) {
    try {
      const form = new FormData();
      form.append('chat_id', params.chatId);
      form.append('caption', photoCaption);
      form.append('parse_mode', 'HTML');
      if (replyMarkup) form.append('reply_markup', JSON.stringify(replyMarkup));
      form.append('photo', new Blob([new Uint8Array(params.photoBuffer)], { type: 'image/png' }), params.photoFilename || 'match-card.png');

      const resp = await fetch(`https://api.telegram.org/bot${store.botToken}/sendPhoto`, {
        method: 'POST',
        body: form,
      });
      const json = (await resp.json()) as { ok: boolean; result?: { message_id?: number }; description?: string };
      if (!json.ok) throw new Error(json.description || 'Telegram sendPhoto failed');
      messageId = json.result?.message_id || 0;
    } catch (err) {
      const errMsg = err instanceof Error ? err.message : '';
      if (isTelegramRemovalError(errMsg)) throw err;
      // Fallback to text post if photo upload failed for formatting/size reasons
    }
  } else if (img && img.startsWith('/src/assets/')) {
    const localFilePath = path.resolve(process.cwd(), img.replace(/^\//, ''));
    if (fs.existsSync(localFilePath)) {
      try {
        const form = new FormData();
        form.append('chat_id', params.chatId);
        form.append('caption', photoCaption);
        form.append('parse_mode', 'HTML');
        if (replyMarkup) form.append('reply_markup', JSON.stringify(replyMarkup));
        const fileBuf = fs.readFileSync(localFilePath);
        form.append('photo', new Blob([fileBuf], { type: 'image/jpeg' }), path.basename(localFilePath));

        const resp = await fetch(`https://api.telegram.org/bot${store.botToken}/sendPhoto`, {
          method: 'POST',
          body: form,
        });
        const json = (await resp.json()) as { ok: boolean; result?: { message_id?: number }; description?: string };
        if (!json.ok) throw new Error(json.description || 'Telegram sendPhoto failed');
        messageId = json.result?.message_id || 0;
      } catch (err) {
        const errMsg = err instanceof Error ? err.message : '';
        if (isTelegramRemovalError(errMsg)) throw err;
      }
    }
  } else if (img && /^https?:\/\//i.test(img)) {
    try {
      const res = await telegramApi('sendPhoto', {
        chat_id: params.chatId,
        photo: img,
        caption: photoCaption,
        parse_mode: 'HTML',
        ...(replyMarkup ? { reply_markup: replyMarkup } : {}),
      });
      messageId = (res.result as { message_id?: number })?.message_id || 0;
    } catch (err) {
      const errMsg = err instanceof Error ? err.message : '';
      if (isTelegramRemovalError(errMsg)) throw err;
    }
  }

  if (!messageId) {
    const res = await telegramApi('sendMessage', {
      chat_id: params.chatId,
      text: params.htmlText,
      parse_mode: 'HTML',
      disable_web_page_preview: false,
      ...(replyMarkup ? { reply_markup: replyMarkup } : {}),
    });
    messageId = (res.result as { message_id?: number })?.message_id || 0;
  }

  if (params.pin && messageId) {
    try {
      await telegramApi('pinChatMessage', {
        chat_id: params.chatId,
        message_id: messageId,
        disable_notification: false,
      });
    } catch {
      // Ignore pin errors if bot lacks pin permission
    }
  }
  return messageId;
}

async function runAutoPosterTick(): Promise<void> {
  if (!store.bot.autoPostEnabled || !store.botToken) return;
  const activeChannels = store.channels.filter((c) => c.enabled && c.autoPost);
  if (activeChannels.length === 0) return;

  await syncAllRssFeeds();

  let changed = false;
  for (const match of store.matches) {
    if (match.status === 'ended') continue;
    const needsPost =
      (match.status === 'live' && !match.postedAsLive) ||
      (match.status === 'upcoming' && !match.postedAsUpcoming);

    if (!needsPost) continue;

    const matchingChannels = activeChannels.filter(
      (ch) =>
        (ch.feedFilter === 'all' || ch.feedFilter === match.status) &&
        (ch.categoryFilter === 'all' || ch.categoryFilter.toLowerCase() === match.category.toLowerCase())
    );
    if (matchingChannels.length === 0) continue;

    let cardBuffer: Buffer | undefined;
    if (store.bot.useWebviewCard !== false) {
      try {
        cardBuffer = await renderMatchCardPng(match);
      } catch {
        cardBuffer = undefined;
      }
    }

    for (const ch of matchingChannels) {
      const buttons: Array<{ text: string; url: string }> = [
        { text: '📺 Watch Match Stream', url: match.link },
      ];
      if (ch.attachGrowthPromo && ch.customCtaLabel && ch.customCtaUrl) {
        buttons.push({ text: ch.customCtaLabel, url: ch.customCtaUrl });
      } else if (ch.attachGrowthPromo && store.growth.globalPromoEnabled && store.growth.targetInviteLink) {
        buttons.push({ text: `🚀 ${store.growth.promoButtonLabel}`, url: store.growth.targetInviteLink });
      }

      try {
        const msgId = await sendTelegramPost({
          chatId: ch.chatId,
          htmlText: buildMatchHtml(match, undefined, ch.attachGrowthPromo),
          imageUrl: match.thumbnail,
          photoBuffer: cardBuffer,
          photoFilename: `${match.id}.png`,
          buttons,
        });
        ch.postsSent += 1;
        store.logs.unshift({
          id: `log-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
          timestamp: formatBdtNow(),
          channelId: ch.id,
          channelName: ch.name,
          chatId: ch.chatId,
          matchId: match.id,
          title: match.title,
          kind: 'match_auto',
          status: 'sent',
          telegramMessageId: msgId,
        });
      } catch (err) {
        const errMsg = err instanceof Error ? err.message : 'Unknown error';
        if (isTelegramRemovalError(errMsg)) {
          ch.adminStatus = 'removed';
          ch.autoPost = false;
          ch.enabled = false;
        }
        store.logs.unshift({
          id: `log-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
          timestamp: formatBdtNow(),
          channelId: ch.id,
          channelName: ch.name,
          chatId: ch.chatId,
          matchId: match.id,
          title: match.title,
          kind: 'match_auto',
          status: 'failed',
          error: errMsg,
        });
      }
    }

    if (match.status === 'live') match.postedAsLive = true;
    if (match.status === 'upcoming') match.postedAsUpcoming = true;
    changed = true;
  }

  if (changed) {
    store.logs = store.logs.slice(0, 200);
    saveStore(store);
  }
}

function generateLocalRssXml(req: Request, statusParam?: string): string {
  const statusFilter = (statusParam || String(req.query.status || '')).toLowerCase();
  const categoryFilter = String(req.query.category || '').toLowerCase();
  const origin = `${req.protocol}://${req.get('host')}`;

  const items = store.matches.filter((m) => {
    if (statusFilter && m.status !== statusFilter) return false;
    if (categoryFilter && m.category.toLowerCase() !== categoryFilter) return false;
    return true;
  });

  const itemXml = items
    .map((m) => {
      const badge = m.status === 'live' ? '🔴 LIVE NOW' : m.status === 'upcoming' ? '⏰ UPCOMING' : '✅ ENDED';
      const imgUrl = m.thumbnail.startsWith('http') ? m.thumbnail : `${origin}${m.thumbnail}`;
      return `    <item>
      <title><![CDATA[${badge} — ${m.title}]]></title>
      <link>${escapeHtml(m.link)}</link>
      <guid isPermaLink="false">${escapeHtml(m.guid)}</guid>
      <pubDate>${new Date(m.isoTime).toUTCString()}</pubDate>
      <category>${escapeHtml(m.category)}</category>
      <category>${escapeHtml(m.tournament)}</category>
      <description><![CDATA[${badge} | ${m.tournament} | ${m.bdtTime} — ${m.description || ''}]]></description>
      <enclosure url="${escapeHtml(imgUrl)}" type="image/jpeg" />
    </item>`;
    })
    .join('\n');

  return `<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">
  <channel>
    <title>RebornLive Sports Feed</title>
    <link>${escapeHtml(store.bot.rssBaseUrl)}</link>
    <description>Live and upcoming cricket, football, and sports broadcasts (BDT)</description>
    <language>en-us</language>
    <lastBuildDate>${new Date().toUTCString()}</lastBuildDate>
${itemXml}
  </channel>
</rss>`;
}

function readBotFile(filename: string): string {
  const safePath = path.join(BOT_DIR, filename);
  if (!fs.existsSync(safePath)) return '';
  return fs.readFileSync(safePath, 'utf-8');
}

async function startServer() {
  const app = express();
  app.use(express.json({ limit: '4mb' }));

  // Built-in RSS 2.0 XML feeds
  app.get(['/rss.xml', '/feed.xml'], (req: Request, res: Response) => {
    res.setHeader('Content-Type', 'application/rss+xml; charset=utf-8');
    res.send(generateLocalRssXml(req));
  });
  app.get('/rss-live.xml', (req: Request, res: Response) => {
    res.setHeader('Content-Type', 'application/rss+xml; charset=utf-8');
    res.send(generateLocalRssXml(req, 'live'));
  });
  app.get('/rss-upcoming.xml', (req: Request, res: Response) => {
    res.setHeader('Content-Type', 'application/rss+xml; charset=utf-8');
    res.send(generateLocalRssXml(req, 'upcoming'));
  });

  // Dashboard snapshot
  app.get('/api/dashboard', (_req: Request, res: Response) => {
    res.json(toSnapshot());
  });

  // Bot configuration & verification
  app.post('/api/bot/config', async (req: Request, res: Response) => {
    try {
      const {
        botToken,
        adminChatIds,
        rssBaseUrl,
        rssAllUrl,
        rssLiveUrl,
        rssUpcomingUrl,
        pollIntervalSec,
        autoPostEnabled,
        useWebviewCard,
        postTemplate,
      } = req.body as Record<string, unknown>;

      if (typeof botToken === 'string' && botToken.trim()) {
        const trimmed = botToken.trim();
        const me = await telegramApi('getMe', {}, trimmed);
        const result = me.result as { username?: string; first_name?: string };
        store.botToken = trimmed;
        store.bot.botUsername = result.username || '';
        store.bot.botName = result.first_name || '';
      }

      if (typeof adminChatIds === 'string') store.bot.adminChatIds = adminChatIds;
      if (typeof rssBaseUrl === 'string' && rssBaseUrl.trim()) store.bot.rssBaseUrl = rssBaseUrl.trim().replace(/\/+$/, '');
      if (typeof rssAllUrl === 'string' && rssAllUrl.trim()) store.bot.rssAllUrl = rssAllUrl.trim();
      if (typeof rssLiveUrl === 'string' && rssLiveUrl.trim()) store.bot.rssLiveUrl = rssLiveUrl.trim();
      if (typeof rssUpcomingUrl === 'string' && rssUpcomingUrl.trim()) store.bot.rssUpcomingUrl = rssUpcomingUrl.trim();
      if (typeof pollIntervalSec === 'number') store.bot.pollIntervalSec = Math.max(30, pollIntervalSec);
      if (typeof autoPostEnabled === 'boolean') store.bot.autoPostEnabled = autoPostEnabled;
      if (typeof useWebviewCard === 'boolean') store.bot.useWebviewCard = useWebviewCard;
      if (typeof postTemplate === 'string') store.bot.postTemplate = postTemplate;

      saveStore(store);
      res.json({ ok: true, snapshot: toSnapshot() });
    } catch (err) {
      res.status(400).json({ ok: false, error: err instanceof Error ? err.message : 'Failed to update bot config' });
    }
  });

  app.post('/api/bot/test', async (req: Request, res: Response) => {
    try {
      const token = typeof req.body?.botToken === 'string' && req.body.botToken.trim()
        ? req.body.botToken.trim()
        : store.botToken;
      const me = await telegramApi('getMe', {}, token);
      const result = me.result as { id: number; username?: string; first_name?: string };
      if (token === store.botToken) {
        store.bot.botUsername = result.username || '';
        store.bot.botName = result.first_name || '';
        saveStore(store);
      }
      res.json({ ok: true, bot: result, snapshot: toSnapshot() });
    } catch (err) {
      res.status(400).json({ ok: false, error: err instanceof Error ? err.message : 'Bot verification failed' });
    }
  });

  app.post('/api/bot/sync-menu', async (_req: Request, res: Response) => {
    if (!store.botToken) {
      res.status(400).json({ ok: false, error: 'Configure Telegram Bot Token first.' });
      return;
    }
    const userCommands = [
      { command: 'start', description: 'Open main menu & add bot to channel' },
      { command: 'live', description: 'Show all LIVE matches now' },
      { command: 'upcoming', description: 'Show upcoming matches (BDT)' },
      { command: 'ended', description: 'Show recently ended matches' },
      { command: 'search', description: 'Search any match, team or tournament' },
      { command: 'cricket', description: 'Cricket matches' },
      { command: 'football', description: 'Football matches' },
      { command: 'addtochannel', description: 'Add bot to your channel or group' },
      { command: 'mychannels', description: 'Manage your connected channels' },
    ];
    const adminCommands = [
      ...userCommands,
      { command: 'admin', description: 'Full-Control Admin Panel' },
      { command: 'broadcast', description: 'Send Broadcast Ad to channels & users' },
      { command: 'ad', description: 'Quick Broadcast Ad wizard' },
      { command: 'channels', description: 'View all network channels & groups' },
      { command: 'post', description: 'Post a match to all channels' },
      { command: 'postlive', description: 'Broadcast all LIVE matches now' },
      { command: 'promote', description: 'Cross-promote another channel/group' },
      { command: 'autopost', description: 'Toggle Auto-Post ON / OFF' },
      { command: 'stats', description: 'Network member reach & stats' },
      { command: 'users', description: 'Bot users directory' },
    ];

    try {
      await telegramApi('setMyCommands', {
        commands: userCommands,
        scope: { type: 'default' },
      });
      await telegramApi('setChatMenuButton', {
        menu_button: { type: 'commands' },
      });

      const adminIds = store.bot.adminChatIds
        .split(',')
        .map((id) => id.trim())
        .filter((id) => /^\d+$/.test(id));

      let adminMenusSynced = 0;
      for (const aid of adminIds) {
        try {
          await telegramApi('setMyCommands', {
            commands: adminCommands,
            scope: { type: 'chat', chat_id: Number(aid) },
          });
          adminMenusSynced += 1;
        } catch {
          // admin may not have started chat with bot yet
        }
      }
      res.json({ ok: true, adminMenusSynced, snapshot: toSnapshot() });
    } catch (err) {
      res.status(400).json({ ok: false, error: err instanceof Error ? err.message : 'Menu sync failed' });
    }
  });

  app.post('/api/bot/clear-token', (_req: Request, res: Response) => {
    store.botToken = '';
    store.bot.hasToken = false;
    store.bot.maskedToken = '';
    store.bot.botUsername = '';
    store.bot.botName = '';
    store.bot.autoPostEnabled = false;
    saveStore(store);
    res.json({ ok: true, snapshot: toSnapshot() });
  });

  // RSS Sync & Raw XML Import
  app.post('/api/rss/sync', async (_req: Request, res: Response) => {
    const result = await syncAllRssFeeds();
    res.json({ ok: true, ...result, snapshot: toSnapshot() });
  });

  app.post('/api/rss/parse-xml', (req: Request, res: Response) => {
    try {
      const xml = String(req.body?.xml || '').trim();
      if (!xml) {
        res.status(400).json({ ok: false, error: 'XML payload is empty' });
        return;
      }
      const items = parseRssXmlToMatches(xml, 'manual-xml-import');
      if (items.length === 0) {
        res.status(400).json({ ok: false, error: 'No <item> entries found in RSS XML' });
        return;
      }
      const existingByGuid = new Map(store.matches.map((m) => [m.guid, m]));
      for (const item of items) {
        existingByGuid.set(item.guid, item);
      }
      store.matches = Array.from(existingByGuid.values());
      store.bot.lastSyncAt = formatBdtNow();
      store.bot.lastSyncStatus = 'ok';
      store.bot.lastSyncMessage = `Imported ${items.length} match(es) from RSS XML`;
      saveStore(store);
      res.json({ ok: true, imported: items.length, snapshot: toSnapshot() });
    } catch (err) {
      res.status(400).json({ ok: false, error: err instanceof Error ? err.message : 'Invalid RSS XML' });
    }
  });

  // Matches CRUD
  app.post('/api/matches', (req: Request, res: Response) => {
    const { title, tournament, category, status, link, thumbnail, description, bdtTime } = req.body as Record<string, string>;
    if (!title?.trim()) {
      res.status(400).json({ ok: false, error: 'Match title is required' });
      return;
    }
    const now = new Date();
    const cleanStatus: MatchStatus = status === 'live' || status === 'ended' ? status : 'upcoming';
    const cat = (category || 'cricket').toLowerCase();
    const newMatch: MatchItem = {
      id: `match-${Date.now()}`,
      guid: `manual-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      title: title.trim(),
      tournament: tournament?.trim() || 'Live Tournament',
      teams: parseTeamsFromTitle(title.trim()),
      category: cat,
      status: cleanStatus,
      bdtTime: bdtTime?.trim() || formatBdtNow(now),
      isoTime: now.toISOString(),
      thumbnail:
        thumbnail?.trim() ||
        (cat === 'football'
          ? '/src/assets/images/football_match_thumb_1796666162873.jpg'
          : '/src/assets/images/cricket_match_thumb_1796666118082.jpg'),
      link: link?.trim() || store.bot.rssBaseUrl,
      description: description?.trim() || '',
      sourceFeed: 'admin-console',
      lastSeenAt: now.toISOString(),
    };
    store.matches.unshift(newMatch);
    saveStore(store);
    res.json({ ok: true, match: newMatch, snapshot: toSnapshot() });
  });

  app.patch('/api/matches/:id', (req: Request, res: Response) => {
    const idx = store.matches.findIndex((m) => m.id === req.params.id);
    if (idx === -1) {
      res.status(404).json({ ok: false, error: 'Match not found' });
      return;
    }
    const current = store.matches[idx];
    const updates = req.body as Partial<MatchItem>;
    store.matches[idx] = { ...current, ...updates };
    saveStore(store);
    res.json({ ok: true, match: store.matches[idx], snapshot: toSnapshot() });
  });

  app.delete('/api/matches/:id', (req: Request, res: Response) => {
    store.matches = store.matches.filter((m) => m.id !== req.params.id);
    saveStore(store);
    res.json({ ok: true, snapshot: toSnapshot() });
  });

  app.post('/api/matches/reset-sample', (_req: Request, res: Response) => {
    store.matches = getDefaultMatches();
    saveStore(store);
    res.json({ ok: true, snapshot: toSnapshot() });
  });

  app.get('/api/matches/:id/card.png', async (req: Request, res: Response) => {
    const match = store.matches.find((m) => m.id === req.params.id);
    if (!match) {
      res.status(404).send('Match not found');
      return;
    }
    try {
      const png = await renderMatchCardPng(match);
      res.setHeader('Content-Type', 'image/png');
      res.setHeader('Cache-Control', 'no-store');
      res.send(png);
    } catch (err) {
      res.status(500).send(err instanceof Error ? err.message : 'Card render failed');
    }
  });

  // Channels & Groups Management
  app.post('/api/channels', async (req: Request, res: Response) => {
    const body = req.body as Partial<ChannelConfig>;
    if (!body.chatId?.trim()) {
      res.status(400).json({ ok: false, error: 'Channel @username or Chat ID is required' });
      return;
    }

    const chatId = body.chatId.trim();
    let memberCount = Number(body.memberCount || 0);
    let verifiedTitle = '';
    let lastVerifiedAt = '';

    if (store.botToken) {
      try {
        const chatRes = await telegramApi('getChat', { chat_id: chatId });
        const chatObj = chatRes.result as { title?: string; username?: string };
        verifiedTitle = chatObj.title || chatObj.username || '';
        const countRes = await telegramApi('getChatMemberCount', { chat_id: chatId });
        memberCount = Number(countRes.result || 0);
        lastVerifiedAt = formatBdtNow();
      } catch {
        // Save channel even if bot cannot access yet so admin can configure first
      }
    }

    const ch: ChannelConfig = {
      id: `ch-${Date.now()}`,
      name: body.name?.trim() || verifiedTitle || chatId,
      chatId,
      inviteLink: body.inviteLink?.trim() || (chatId.startsWith('@') ? `https://t.me/${chatId.slice(1)}` : ''),
      kind: body.kind || 'channel',
      role: body.role || 'source',
      enabled: body.enabled ?? true,
      autoPost: body.autoPost ?? true,
      feedFilter: body.feedFilter || 'all',
      categoryFilter: body.categoryFilter || 'all',
      attachGrowthPromo: body.attachGrowthPromo ?? true,
      growthTargetChannelId: body.growthTargetChannelId,
      customCtaLabel: body.customCtaLabel?.trim() || '',
      customCtaUrl: body.customCtaUrl?.trim() || '',
      memberCount,
      initialMemberCount: memberCount,
      lastVerifiedAt: lastVerifiedAt || undefined,
      verifiedTitle: verifiedTitle || undefined,
      postsSent: 0,
    };

    store.channels.unshift(ch);
    saveStore(store);
    res.json({ ok: true, channel: ch, snapshot: toSnapshot() });
  });

  app.patch('/api/channels/:id', (req: Request, res: Response) => {
    const idx = store.channels.findIndex((c) => c.id === req.params.id);
    if (idx === -1) {
      res.status(404).json({ ok: false, error: 'Channel not found' });
      return;
    }
    store.channels[idx] = { ...store.channels[idx], ...(req.body as Partial<ChannelConfig>) };
    saveStore(store);
    res.json({ ok: true, channel: store.channels[idx], snapshot: toSnapshot() });
  });

  app.delete('/api/channels/:id', (req: Request, res: Response) => {
    store.channels = store.channels.filter((c) => c.id !== req.params.id);
    saveStore(store);
    res.json({ ok: true, snapshot: toSnapshot() });
  });

  app.post('/api/channels/:id/verify', async (req: Request, res: Response) => {
    const ch = store.channels.find((c) => c.id === req.params.id);
    if (!ch) {
      res.status(404).json({ ok: false, error: 'Channel not found' });
      return;
    }
    try {
      const chatRes = await telegramApi('getChat', { chat_id: ch.chatId });
      const chatObj = chatRes.result as { title?: string; type?: string; invite_link?: string };
      const countRes = await telegramApi('getChatMemberCount', { chat_id: ch.chatId });
      const count = Number(countRes.result || 0);
      if (!ch.initialMemberCount && count > 0) ch.initialMemberCount = count;
      ch.memberCount = count;
      ch.verifiedTitle = chatObj.title || ch.name;
      if (chatObj.title && ch.name === ch.chatId) ch.name = chatObj.title;
      if (chatObj.invite_link && !ch.inviteLink) ch.inviteLink = chatObj.invite_link;
      ch.lastVerifiedAt = formatBdtNow();
      ch.adminStatus = 'admin';
      saveStore(store);
      res.json({ ok: true, channel: ch, snapshot: toSnapshot() });
    } catch (err) {
      const errMsg = err instanceof Error ? err.message : 'Verification failed';
      if (isTelegramRemovalError(errMsg)) {
        ch.adminStatus = 'removed';
        ch.autoPost = false;
        ch.enabled = false;
        saveStore(store);
      }
      res.status(400).json({ ok: false, error: errMsg, snapshot: toSnapshot() });
    }
  });

  app.post('/api/channels/discover', async (_req: Request, res: Response) => {
    if (!store.botToken) {
      res.status(400).json({ ok: false, error: 'Configure your Telegram Bot Token first.' });
      return;
    }
    try {
      const updatesRes = await telegramApi('getUpdates', {
        offset: store.lastTelegramUpdateId ? store.lastTelegramUpdateId + 1 : undefined,
        limit: 100,
        timeout: 0,
        allowed_updates: ['my_chat_member'],
      });
      const updates = (updatesRes.result || []) as Array<{
        update_id: number;
        my_chat_member?: {
          chat: { id: number; title?: string; username?: string; type: string };
          new_chat_member: { status: string };
        };
      }>;

      let added = 0;
      let removed = 0;
      for (const upd of updates) {
        store.lastTelegramUpdateId = Math.max(store.lastTelegramUpdateId || 0, upd.update_id);
        const event = upd.my_chat_member;
        if (!event) continue;
        const { chat, new_chat_member } = event;
        if (!['channel', 'group', 'supergroup'].includes(chat.type)) continue;

        const chatIdStr = chat.username ? `@${chat.username}` : String(chat.id);
        const numericIdStr = String(chat.id);
        const existing = store.channels.find(
          (c) => c.chatId === numericIdStr || c.chatId === chatIdStr
        );

        if (new_chat_member.status === 'administrator' || new_chat_member.status === 'creator') {
          let memberCount = existing?.memberCount || 0;
          try {
            const countRes = await telegramApi('getChatMemberCount', { chat_id: chat.id });
            memberCount = Number(countRes.result || memberCount);
          } catch {
            // ignore count failure
          }

          if (existing) {
            existing.name = chat.title || existing.name;
            existing.adminStatus = 'admin';
            existing.enabled = true;
            existing.autoPost = true;
            existing.autoDetected = true;
            existing.memberCount = memberCount;
            existing.lastVerifiedAt = formatBdtNow();
          } else {
            store.channels.unshift({
              id: `ch-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
              name: chat.title || chatIdStr,
              chatId: numericIdStr,
              inviteLink: chat.username ? `https://t.me/${chat.username}` : '',
              kind: chat.type === 'supergroup' ? 'supergroup' : chat.type === 'group' ? 'group' : 'channel',
              role: 'source',
              enabled: true,
              autoPost: true,
              feedFilter: 'all',
              categoryFilter: 'all',
              attachGrowthPromo: true,
              memberCount,
              initialMemberCount: memberCount,
              lastVerifiedAt: formatBdtNow(),
              verifiedTitle: chat.title || undefined,
              postsSent: 0,
              autoDetected: true,
              adminStatus: 'admin',
            });
            added += 1;
          }
        } else if (['left', 'kicked', 'restricted', 'member'].includes(new_chat_member.status)) {
          if (existing) {
            existing.adminStatus = 'removed';
            existing.autoPost = false;
            existing.enabled = false;
            removed += 1;
          }
        }
      }

      saveStore(store);
      res.json({ ok: true, added, removed, scanned: updates.length, snapshot: toSnapshot() });
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Discovery failed';
      const friendly = /conflict/i.test(msg)
        ? 'Python bot.py is already polling Telegram updates with this token; bot.py will auto-detect new Admin channels automatically.'
        : msg;
      res.status(400).json({ ok: false, error: friendly });
    }
  });

  app.post('/api/channels/sync-members', async (_req: Request, res: Response) => {
    if (!store.botToken) {
      res.status(400).json({ ok: false, error: 'Configure Telegram Bot Token first' });
      return;
    }
    let synced = 0;
    for (const ch of store.channels) {
      try {
        const countRes = await telegramApi('getChatMemberCount', { chat_id: ch.chatId });
        const count = Number(countRes.result || 0);
        if (!ch.initialMemberCount && count > 0) ch.initialMemberCount = count;
        ch.memberCount = count;
        ch.adminStatus = 'admin';
        ch.lastVerifiedAt = formatBdtNow();
        synced += 1;
      } catch (err) {
        const errMsg = err instanceof Error ? err.message : '';
        if (isTelegramRemovalError(errMsg)) {
          ch.adminStatus = 'removed';
          ch.autoPost = false;
          ch.enabled = false;
        }
      }
    }
    saveStore(store);
    res.json({ ok: true, synced, snapshot: toSnapshot() });
  });

  // Post Match / Custom Message to Telegram Channels
  app.post('/api/telegram/post', async (req: Request, res: Response) => {
    if (!store.botToken) {
      res.status(400).json({ ok: false, error: 'Configure your Telegram Bot Token in Bot & Requirements first.' });
      return;
    }

    const {
      channelIds,
      matchId,
      htmlText,
      imageUrl,
      useWebviewCard,
      buttons,
      pin,
      kind,
      title,
    } = req.body as {
      channelIds: string[];
      matchId?: string;
      htmlText: string;
      imageUrl?: string;
      useWebviewCard?: boolean;
      buttons?: Array<{ text: string; url: string }>;
      pin?: boolean;
      kind?: PostLogEntry['kind'];
      title?: string;
    };

    if (!Array.isArray(channelIds) || channelIds.length === 0) {
      res.status(400).json({ ok: false, error: 'Select at least one target channel or group.' });
      return;
    }

    let cardBuffer: Buffer | undefined;
    const shouldRenderCard = useWebviewCard ?? store.bot.useWebviewCard ?? true;
    if (shouldRenderCard && matchId) {
      const matched = store.matches.find((m) => m.id === matchId);
      if (matched) {
        try {
          const targetMatch = imageUrl && imageUrl.trim() ? { ...matched, thumbnail: imageUrl.trim() } : matched;
          cardBuffer = await renderMatchCardPng(targetMatch);
        } catch {
          cardBuffer = undefined;
        }
      }
    }

    const results: Array<{ channelId: string; channelName: string; ok: boolean; messageId?: number; error?: string }> = [];
    for (const cid of channelIds) {
      const ch = store.channels.find((c) => c.id === cid);
      if (!ch) continue;
      try {
        const messageId = await sendTelegramPost({
          chatId: ch.chatId,
          htmlText,
          imageUrl,
          photoBuffer: cardBuffer,
          photoFilename: matchId ? `${matchId}.png` : 'match-card.png',
          buttons,
          pin,
        });
        ch.postsSent += 1;
        store.logs.unshift({
          id: `log-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
          timestamp: formatBdtNow(),
          channelId: ch.id,
          channelName: ch.name,
          chatId: ch.chatId,
          matchId,
          title: title || 'Custom Broadcast',
          kind: kind || 'match_manual',
          status: 'sent',
          telegramMessageId: messageId,
        });
        results.push({ channelId: ch.id, channelName: ch.name, ok: true, messageId });
      } catch (err) {
        const message = err instanceof Error ? err.message : 'Send failed';
        store.logs.unshift({
          id: `log-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
          timestamp: formatBdtNow(),
          channelId: ch.id,
          channelName: ch.name,
          chatId: ch.chatId,
          matchId,
          title: title || 'Custom Broadcast',
          kind: kind || 'match_manual',
          status: 'failed',
          error: message,
        });
        results.push({ channelId: ch.id, channelName: ch.name, ok: false, error: message });
      }
    }

    store.logs = store.logs.slice(0, 200);
    saveStore(store);
    res.json({ ok: true, results, snapshot: toSnapshot() });
  });

  // Growth Engine Settings & Campaigns
  app.post('/api/growth/settings', (req: Request, res: Response) => {
    store.growth = { ...store.growth, ...(req.body as Partial<GrowthSettings>) };
    saveStore(store);
    res.json({ ok: true, snapshot: toSnapshot() });
  });

  app.post('/api/growth/campaigns', (req: Request, res: Response) => {
    const body = req.body as Partial<GrowthCampaign>;
    if (!body.name?.trim() || !body.messageHtml?.trim() || !body.targetInviteLink?.trim()) {
      res.status(400).json({ ok: false, error: 'Campaign name, invite link, and message are required.' });
      return;
    }
    const campaign: GrowthCampaign = {
      id: `camp-${Date.now()}`,
      name: body.name.trim(),
      targetChannelName: body.targetChannelName?.trim() || 'Target Growth Channel',
      targetInviteLink: body.targetInviteLink.trim(),
      buttonLabel: body.buttonLabel?.trim() || 'Join Now',
      messageHtml: body.messageHtml.trim(),
      imageUrl: body.imageUrl?.trim() || '/src/assets/images/channel_growth_banner_1796666216345.jpg',
      sourceChannelIds: Array.isArray(body.sourceChannelIds) ? body.sourceChannelIds : [],
      pinMessage: Boolean(body.pinMessage),
      createdAt: formatBdtNow(),
      totalDeliveries: 0,
    };
    store.campaigns.unshift(campaign);
    saveStore(store);
    res.json({ ok: true, campaign, snapshot: toSnapshot() });
  });

  app.post('/api/growth/campaigns/:id/run', async (req: Request, res: Response) => {
    if (!store.botToken) {
      res.status(400).json({ ok: false, error: 'Configure your Telegram Bot Token first.' });
      return;
    }
    const camp = store.campaigns.find((c) => c.id === req.params.id);
    if (!camp) {
      res.status(404).json({ ok: false, error: 'Campaign not found' });
      return;
    }
    const targetIds = camp.sourceChannelIds.length > 0
      ? camp.sourceChannelIds
      : store.channels.filter((c) => c.enabled && c.role !== 'growth_target').map((c) => c.id);

    let sent = 0;
    for (const cid of targetIds) {
      const ch = store.channels.find((c) => c.id === cid);
      if (!ch) continue;
      try {
        const msgId = await sendTelegramPost({
          chatId: ch.chatId,
          htmlText: camp.messageHtml,
          imageUrl: camp.imageUrl,
          buttons: [{ text: `🚀 ${camp.buttonLabel}`, url: camp.targetInviteLink }],
          pin: camp.pinMessage,
        });
        sent += 1;
        ch.postsSent += 1;
        store.logs.unshift({
          id: `log-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
          timestamp: formatBdtNow(),
          channelId: ch.id,
          channelName: ch.name,
          chatId: ch.chatId,
          title: `Growth: ${camp.name}`,
          kind: 'growth_promo',
          status: 'sent',
          telegramMessageId: msgId,
        });
      } catch (err) {
        store.logs.unshift({
          id: `log-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
          timestamp: formatBdtNow(),
          channelId: ch.id,
          channelName: ch.name,
          chatId: ch.chatId,
          title: `Growth: ${camp.name}`,
          kind: 'growth_promo',
          status: 'failed',
          error: err instanceof Error ? err.message : 'Send failed',
        });
      }
    }
    camp.lastRunAt = formatBdtNow();
    camp.totalDeliveries += sent;
    store.logs = store.logs.slice(0, 200);
    saveStore(store);
    res.json({ ok: true, sent, snapshot: toSnapshot() });
  });

  app.delete('/api/growth/campaigns/:id', (req: Request, res: Response) => {
    store.campaigns = store.campaigns.filter((c) => c.id !== req.params.id);
    saveStore(store);
    res.json({ ok: true, snapshot: toSnapshot() });
  });

  // Bot Files & ZIP Download
  app.get('/api/bot-files', (_req: Request, res: Response) => {
    const customEnv = `BOT_TOKEN=${store.botToken ? 'YOUR_TELEGRAM_BOT_TOKEN_HERE' : 'YOUR_TELEGRAM_BOT_TOKEN_HERE'}
ADMIN_IDS=${store.bot.adminChatIds || '123456789'}
RSS_BASE_URL=${store.bot.rssBaseUrl}
RSS_ALL_URL=${store.bot.rssAllUrl}
RSS_LIVE_URL=${store.bot.rssLiveUrl}
RSS_UPCOMING_URL=${store.bot.rssUpcomingUrl}
POLL_INTERVAL_SECONDS=${store.bot.pollIntervalSec}
AUTO_POST_DEFAULT=false
USE_WEBVIEW_CARD=${store.bot.useWebviewCard !== false ? 'true' : 'false'}
GROWTH_CHANNEL_NAME=${store.growth.targetChannelName}
GROWTH_INVITE_LINK=${store.growth.targetInviteLink}
GROWTH_BUTTON_LABEL=${store.growth.promoButtonLabel}
`;
    res.json({
      'requirements.txt': readBotFile('requirements.txt'),
      'bot.py': readBotFile('bot.py'),
      'card_renderer.py': readBotFile('card_renderer.py'),
      '.env.example': customEnv,
      'README.md': readBotFile('README.md'),
    });
  });

  app.get('/api/bot-files/download', async (_req: Request, res: Response) => {
    try {
      const zip = new JSZip();
      const customEnv = `BOT_TOKEN=YOUR_TELEGRAM_BOT_TOKEN_HERE
ADMIN_IDS=${store.bot.adminChatIds || '123456789'}
RSS_BASE_URL=${store.bot.rssBaseUrl}
RSS_ALL_URL=${store.bot.rssAllUrl}
RSS_LIVE_URL=${store.bot.rssLiveUrl}
RSS_UPCOMING_URL=${store.bot.rssUpcomingUrl}
POLL_INTERVAL_SECONDS=${store.bot.pollIntervalSec}
AUTO_POST_DEFAULT=false
USE_WEBVIEW_CARD=${store.bot.useWebviewCard !== false ? 'true' : 'false'}
GROWTH_CHANNEL_NAME=${store.growth.targetChannelName}
GROWTH_INVITE_LINK=${store.growth.targetInviteLink}
GROWTH_BUTTON_LABEL=${store.growth.promoButtonLabel}
`;
      zip.file('requirements.txt', readBotFile('requirements.txt'));
      zip.file('bot.py', readBotFile('bot.py'));
      zip.file('card_renderer.py', readBotFile('card_renderer.py'));
      zip.file('.env.example', customEnv);
      zip.file('README.md', readBotFile('README.md'));

      const buffer = await zip.generateAsync({ type: 'nodebuffer' });
      res.setHeader('Content-Type', 'application/zip');
      res.setHeader('Content-Disposition', 'attachment; filename="rebornlive-telegram-bot.zip"');
      res.send(buffer);
    } catch (err) {
      res.status(500).json({ ok: false, error: err instanceof Error ? err.message : 'ZIP export failed' });
    }
  });

  // Vite dev middleware or static production build
  if (process.env.NODE_ENV !== 'production') {
    const { createServer: createViteServer } = await import('vite');
    const vite = await createViteServer({
      server: { middlewareMode: true },
      appType: 'spa',
    });
    app.use(vite.middlewares);
  } else {
    const distDir = path.resolve(process.cwd(), 'dist');
    app.use(express.static(distDir));
    app.get('*', (_req: Request, res: Response) => {
      res.sendFile(path.join(distDir, 'index.html'));
    });
  }

  app.listen(PORT, '0.0.0.0', () => {
    console.log(`RebornLive Bot Console listening on http://0.0.0.0:${PORT}`);
  });

  // Periodic auto-poster loop
  setInterval(() => {
    runAutoPosterTick().catch((err) => console.error('Auto-poster tick error:', err));
  }, 60 * 1000);
}

startServer();
