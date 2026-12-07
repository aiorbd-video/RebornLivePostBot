import { useEffect, useState } from 'react';
import {
  Check,
  CheckCircle2,
  Copy,
  Download,
  KeyRound,
  Loader2,
  Play,
  Rss,
  Save,
  ShieldCheck,
  Trash2,
} from 'lucide-react';
import type { BotSettings, FeedDiagnostic } from '../types';

interface BotStudioProps {
  bot: BotSettings;
  diagnostics: FeedDiagnostic[];
  onSaveBotConfig: (payload: Record<string, unknown>) => Promise<{ ok: boolean; error?: string }>;
  onTestBotToken: (token?: string) => Promise<{ ok: boolean; username?: string; error?: string }>;
  onSyncMenu: () => Promise<{ ok: boolean; adminMenusSynced?: number; error?: string }>;
  onClearBotToken: () => Promise<void>;
}

type BotFileKey = 'requirements.txt' | 'bot.py' | 'card_renderer.py' | '.env.example' | 'README.md';

export function BotStudio({
  bot,
  diagnostics,
  onSaveBotConfig,
  onTestBotToken,
  onSyncMenu,
  onClearBotToken,
}: BotStudioProps) {
  const [tokenInput, setTokenInput] = useState('');
  const [adminChatIds, setAdminChatIds] = useState(bot.adminChatIds);
  const [rssBaseUrl, setRssBaseUrl] = useState(bot.rssBaseUrl);
  const [rssAllUrl, setRssAllUrl] = useState(bot.rssAllUrl);
  const [rssLiveUrl, setRssLiveUrl] = useState(bot.rssLiveUrl);
  const [rssUpcomingUrl, setRssUpcomingUrl] = useState(bot.rssUpcomingUrl);
  const [pollIntervalSec, setPollIntervalSec] = useState(bot.pollIntervalSec);
  const [autoPostEnabled, setAutoPostEnabled] = useState(bot.autoPostEnabled);
  const [useWebviewCard, setUseWebviewCard] = useState(bot.useWebviewCard ?? true);
  const [postTemplate, setPostTemplate] = useState(bot.postTemplate);

  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [syncingMenu, setSyncingMenu] = useState(false);
  const [clearing, setClearing] = useState(false);
  const [statusMsg, setStatusMsg] = useState<{ ok: boolean; text: string } | null>(null);

  const [botFiles, setBotFiles] = useState<Record<BotFileKey, string> | null>(null);
  const [activeFile, setActiveFile] = useState<BotFileKey>('requirements.txt');
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  useEffect(() => {
    fetch('/api/bot-files')
      .then((r) => r.json())
      .then((data) => setBotFiles(data))
      .catch(() => {});
  }, [bot.rssBaseUrl, bot.rssAllUrl]);

  const copyText = (key: string, value: string) => {
    navigator.clipboard.writeText(value);
    setCopiedKey(key);
    setTimeout(() => setCopiedKey(null), 1800);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setStatusMsg(null);
    try {
      const res = await onSaveBotConfig({
        ...(tokenInput.trim() ? { botToken: tokenInput.trim() } : {}),
        adminChatIds,
        rssBaseUrl,
        rssAllUrl,
        rssLiveUrl,
        rssUpcomingUrl,
        pollIntervalSec,
        autoPostEnabled,
        useWebviewCard,
        postTemplate,
      });
      if (res.ok) {
        setTokenInput('');
        setStatusMsg({ ok: true, text: 'Bot configuration and RSS endpoints saved.' });
      } else {
        setStatusMsg({ ok: false, text: res.error || 'Failed to save configuration.' });
      }
    } finally {
      setSaving(false);
    }
  };

  const handleTest = async () => {
    setTesting(true);
    setStatusMsg(null);
    try {
      const res = await onTestBotToken(tokenInput.trim() || undefined);
      setStatusMsg(
        res.ok
          ? { ok: true, text: `Verified bot @${res.username || 'bot'} via Telegram Bot API.` }
          : { ok: false, text: res.error || 'Bot token verification failed.' }
      );
    } finally {
      setTesting(false);
    }
  };

  const handleSyncMenu = async () => {
    setSyncingMenu(true);
    setStatusMsg(null);
    try {
      const res = await onSyncMenu();
      setStatusMsg(
        res.ok
          ? {
              ok: true,
              text: `Synced 3-line Telegram Menu commands for public users and ${res.adminMenusSynced || 0} admin ID(s).`,
            }
          : { ok: false, text: res.error || 'Failed to sync menu commands.' }
      );
    } finally {
      setSyncingMenu(false);
    }
  };

  const addChannelDeepLink = bot.botUsername
    ? `https://t.me/${bot.botUsername.replace(/^@/, '')}?startchannel&admin=post_messages+edit_messages+delete_messages+pin_messages`
    : '';

  const origin = typeof window !== 'undefined' ? window.location.origin : '';
  const rssEndpoints = [
    { label: 'All Live & Upcoming', url: `${rssBaseUrl}/rss.xml`, mirror: `${origin}/rss.xml` },
    { label: 'Live Only', url: `${rssBaseUrl}/rss-live.xml`, mirror: `${origin}/rss-live.xml` },
    { label: 'Upcoming Only', url: `${rssBaseUrl}/rss-upcoming.xml`, mirror: `${origin}/rss-upcoming.xml` },
    { label: 'Cricket Filter', url: `${rssBaseUrl}/rss.xml?category=cricket`, mirror: `${origin}/rss.xml?category=cricket` },
    { label: 'Football Filter', url: `${rssBaseUrl}/rss.xml?category=football`, mirror: `${origin}/rss.xml?category=football` },
  ];

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-6 items-start">
        {/* Left: Bot Token & Auto-Poster Settings */}
        <form onSubmit={handleSave} className="xl:col-span-7 bg-white border border-slate-200 rounded-xl p-5 space-y-5">
          <div className="flex items-center justify-between border-b border-slate-100 pb-3">
            <div>
              <h2 className="font-display text-base font-semibold text-slate-900">Telegram Bot & Scheduler</h2>
              <p className="text-xs text-slate-500">
                Connect your @BotFather token to enable direct channel posting and automatic RSS polling.
              </p>
            </div>
            {bot.hasToken && (
              <span className="inline-flex items-center gap-1 text-xs font-medium text-emerald-700">
                <CheckCircle2 className="w-4 h-4" />
                @{bot.botUsername || 'Connected'}
              </span>
            )}
          </div>

          <div className="space-y-3">
            <label className="block text-xs font-medium text-slate-700">
              Telegram Bot Token {bot.hasToken && <span className="font-mono text-slate-400 ml-1">({bot.maskedToken})</span>}
            </label>
            <div className="flex flex-col sm:flex-row gap-2">
              <div className="relative flex-1">
                <KeyRound className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                <input
                  type="password"
                  value={tokenInput}
                  onChange={(e) => setTokenInput(e.target.value)}
                  placeholder={bot.hasToken ? 'Enter new token to replace existing' : '1234567890:ABCdefGHIjklMNOpqrsTUVwxyz'}
                  className="w-full pl-9 pr-3 py-2 font-mono text-xs bg-slate-50 border border-slate-200 rounded-lg focus:outline-none focus:border-teal-600"
                />
              </div>
              <button
                type="button"
                onClick={handleTest}
                disabled={testing || (!tokenInput.trim() && !bot.hasToken)}
                className="inline-flex items-center justify-center gap-1.5 px-3.5 py-2 text-xs font-medium text-slate-700 bg-white border border-slate-200 rounded-lg hover:bg-slate-50 disabled:opacity-50 whitespace-nowrap shrink-0"
              >
                {testing ? <Loader2 className="w-3.5 h-3.5 text-teal-700 animate-spin" /> : <ShieldCheck className="w-3.5 h-3.5 text-teal-700" />}
                {testing ? 'Testing...' : 'Test Bot'}
              </button>
              {bot.hasToken && (
                <>
                  <button
                    type="button"
                    onClick={handleSyncMenu}
                    disabled={syncingMenu}
                    className="inline-flex items-center justify-center gap-1.5 px-3.5 py-2 text-xs font-medium text-teal-800 bg-teal-50 border border-teal-200 rounded-lg hover:bg-teal-100 disabled:opacity-50 whitespace-nowrap shrink-0"
                  >
                    {syncingMenu && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                    {syncingMenu ? 'Syncing...' : 'Sync 3-Line Menu'}
                  </button>
                  <button
                    type="button"
                    onClick={async () => {
                      setClearing(true);
                      try {
                        await onClearBotToken();
                      } finally {
                        setClearing(false);
                      }
                    }}
                    disabled={clearing}
                    aria-label="Clear stored bot token"
                    className="p-2 text-slate-400 hover:text-red-600 border border-slate-200 rounded-lg disabled:opacity-50 shrink-0"
                  >
                    {clearing ? <Loader2 className="w-4 h-4 animate-spin text-teal-700" /> : <Trash2 className="w-4 h-4" />}
                  </button>
                </>
              )}
            </div>
            {addChannelDeepLink && (
              <div className="flex items-center justify-between gap-2 px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-xs">
                <span className="truncate text-slate-600">
                  <span className="font-medium text-slate-800">User Add-to-Channel Link:</span>{' '}
                  <span className="font-mono text-[11px]">{addChannelDeepLink}</span>
                </span>
                <button
                  type="button"
                  onClick={() => copyText('add_channel_link', addChannelDeepLink)}
                  className="inline-flex items-center gap-1 text-[11px] font-medium text-teal-700 hover:text-teal-900 whitespace-nowrap shrink-0"
                >
                  {copiedKey === 'add_channel_link' ? <Check className="w-3 h-3" /> : <Copy className="w-3 h-3" />}
                  {copiedKey === 'add_channel_link' ? 'Copied' : 'Copy'}
                </button>
              </div>
            )}
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">Admin Telegram User IDs</label>
              <input
                type="text"
                value={adminChatIds}
                onChange={(e) => setAdminChatIds(e.target.value)}
                placeholder="123456789, 987654321"
                className="w-full px-3 py-2 font-mono text-xs bg-slate-50 border border-slate-200 rounded-lg"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">RSS Poll Interval (seconds)</label>
              <input
                type="number"
                min={30}
                value={pollIntervalSec}
                onChange={(e) => setPollIntervalSec(Number(e.target.value) || 60)}
                className="w-full px-3 py-2 font-mono text-xs bg-slate-50 border border-slate-200 rounded-lg tabular-nums"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">Primary RSS Domain</label>
              <input
                type="url"
                value={rssBaseUrl}
                onChange={(e) => {
                  const base = e.target.value.replace(/\/+$/, '');
                  setRssBaseUrl(e.target.value);
                  if (base.startsWith('http')) {
                    setRssAllUrl(`${base}/rss.xml`);
                    setRssLiveUrl(`${base}/rss-live.xml`);
                    setRssUpcomingUrl(`${base}/rss-upcoming.xml`);
                  }
                }}
                className="w-full px-3 py-2 font-mono text-xs bg-slate-50 border border-slate-200 rounded-lg"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">All Matches RSS URL</label>
              <input
                type="url"
                value={rssAllUrl}
                onChange={(e) => setRssAllUrl(e.target.value)}
                className="w-full px-3 py-2 font-mono text-xs bg-slate-50 border border-slate-200 rounded-lg"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">Live Only RSS URL</label>
              <input
                type="url"
                value={rssLiveUrl}
                onChange={(e) => setRssLiveUrl(e.target.value)}
                className="w-full px-3 py-2 font-mono text-xs bg-slate-50 border border-slate-200 rounded-lg"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">Upcoming Only RSS URL</label>
              <input
                type="url"
                value={rssUpcomingUrl}
                onChange={(e) => setRssUpcomingUrl(e.target.value)}
                className="w-full px-3 py-2 font-mono text-xs bg-slate-50 border border-slate-200 rounded-lg"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">
              Auto-Post Caption Template (Variables: {'{status_badge}'}, {'{title}'}, {'{tournament}'}, {'{category}'}, {'{bdt_time}'}, {'{link}'})
            </label>
            <textarea
              rows={5}
              value={postTemplate}
              onChange={(e) => setPostTemplate(e.target.value)}
              className="w-full p-3 font-mono text-xs bg-slate-50 border border-slate-200 rounded-lg"
            />
          </div>

          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pt-2 border-t border-slate-100">
            <div className="flex flex-col gap-2">
              <label className="inline-flex items-center gap-2 text-xs font-medium text-slate-800 cursor-pointer">
                <input
                  type="checkbox"
                  checked={autoPostEnabled}
                  onChange={(e) => setAutoPostEnabled(e.target.checked)}
                  className="rounded border-slate-300 text-teal-700"
                />
                <Play className="w-3.5 h-3.5 text-teal-700" />
                Enable Server Auto-Poster Loop
              </label>

              <label className="inline-flex items-center gap-2 text-xs font-medium text-slate-700 cursor-pointer">
                <input
                  type="checkbox"
                  checked={useWebviewCard}
                  onChange={(e) => setUseWebviewCard(e.target.checked)}
                  className="rounded border-slate-300 text-teal-700"
                />
                Render Webview Match Card Image (PNG) for Auto-Posts
              </label>
            </div>

            <button
              type="submit"
              disabled={saving}
              className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-medium text-white bg-slate-900 rounded-lg hover:bg-slate-800 disabled:opacity-60 whitespace-nowrap self-start sm:self-center"
            >
              {saving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
              {saving ? 'Saving...' : 'Save Bot Settings'}
            </button>
          </div>

          {statusMsg && (
            <div
              className={`p-3 rounded-lg text-xs font-medium border ${
                statusMsg.ok
                  ? 'bg-emerald-50 text-emerald-800 border-emerald-200'
                  : 'bg-red-50 text-red-800 border-red-200'
              }`}
            >
              {statusMsg.text}
            </div>
          )}
        </form>

        {/* Right: RSS 2.0 Feed Directory & Diagnostics */}
        <div className="xl:col-span-5 space-y-6">
          <div className="bg-white border border-slate-200 rounded-xl p-5 space-y-3.5">
            <div className="flex items-center gap-2 border-b border-slate-100 pb-3">
              <Rss className="w-4 h-4 text-teal-700" />
              <h3 className="font-display text-sm font-semibold text-slate-900">RSS 2.0 Feed Endpoints</h3>
            </div>
            <div className="divide-y divide-slate-100">
              {rssEndpoints.map((ep) => (
                <div key={ep.label} className="py-2.5 space-y-1">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-medium text-slate-800">{ep.label}</span>
                    <button
                      type="button"
                      onClick={() => copyText(ep.label, ep.url)}
                      className="inline-flex items-center gap-1 text-[11px] font-medium text-teal-700 hover:text-teal-900 whitespace-nowrap"
                    >
                      {copiedKey === ep.label ? <Check className="w-3 h-3" /> : <Copy className="w-3 h-3" />}
                      {copiedKey === ep.label ? 'Copied' : 'Copy URL'}
                    </button>
                  </div>
                  <p className="font-mono text-[11px] text-slate-500 break-all">{ep.url}</p>
                  <p className="font-mono text-[10px] text-slate-400 break-all">
                    Console RSS mirror:{' '}
                    <a href={ep.mirror} target="_blank" rel="noreferrer" className="underline hover:text-slate-700">
                      {ep.mirror}
                    </a>
                  </p>
                </div>
              ))}
            </div>
          </div>

          {diagnostics.length > 0 && (
            <div className="bg-white border border-slate-200 rounded-xl p-5 space-y-3">
              <h3 className="font-display text-sm font-semibold text-slate-900">Last RSS Feed Check</h3>
              <div className="divide-y divide-slate-100 text-xs">
                {diagnostics.map((d) => (
                  <div key={d.url} className="py-2 flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <p className="font-medium text-slate-800">{d.label}</p>
                      <p className="font-mono text-[11px] text-slate-500 truncate">{d.url}</p>
                      {d.warning && <p className="text-amber-700 mt-0.5">{d.warning}</p>}
                    </div>
                    <span className={`font-mono shrink-0 ${d.ok ? 'text-emerald-700' : 'text-amber-700'}`}>
                      {d.ok ? `${d.itemCount} items` : `HTTP ${d.statusCode}`}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Python Bot & requirements.txt Code Explorer */}
      <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-200 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div>
            <h3 className="font-display text-base font-semibold text-slate-900">
              Standalone Python Telegram Bot Package
            </h3>
            <p className="text-xs text-slate-500">
              Includes <span className="font-mono">requirements.txt</span>, async <span className="font-mono">bot.py</span> with /live, /upcoming, /ended, /search, /admin, and /promote commands.
            </p>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={() => botFiles && copyText('active_file', botFiles[activeFile] || '')}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-medium text-slate-700 bg-white border border-slate-200 rounded-lg hover:bg-slate-50 whitespace-nowrap"
            >
              {copiedKey === 'active_file' ? <Check className="w-3.5 h-3.5 text-emerald-600" /> : <Copy className="w-3.5 h-3.5" />}
              {copiedKey === 'active_file' ? 'Copied' : `Copy ${activeFile}`}
            </button>
            <a
              href="/api/bot-files/download"
              className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-medium text-white bg-teal-700 hover:bg-teal-800 rounded-lg whitespace-nowrap"
            >
              <Download className="w-3.5 h-3.5" />
              Download Bot ZIP
            </a>
          </div>
        </div>

        <div className="px-5 pt-3 border-b border-slate-200 bg-slate-50 flex items-center gap-1 overflow-x-auto">
          {(['requirements.txt', 'bot.py', 'card_renderer.py', '.env.example', 'README.md'] as BotFileKey[]).map((fileKey) => (
            <button
              key={fileKey}
              type="button"
              onClick={() => setActiveFile(fileKey)}
              className={`px-3.5 py-2 font-mono text-xs font-medium rounded-t-lg border-t border-x transition-colors whitespace-nowrap shrink-0 ${
                activeFile === fileKey
                  ? 'bg-slate-950 text-teal-300 border-slate-950'
                  : 'bg-transparent text-slate-600 border-transparent hover:text-slate-900'
              }`}
            >
              {fileKey}
            </button>
          ))}
        </div>

        <pre className="p-5 bg-slate-950 text-slate-100 font-mono text-xs leading-relaxed overflow-x-auto max-h-[460px]">
          <code>{botFiles ? botFiles[activeFile] : 'Loading bot source files...'}</code>
        </pre>
      </div>
    </div>
  );
}
