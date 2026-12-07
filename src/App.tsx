import { useCallback, useEffect, useMemo, useState } from 'react';
import { RefreshCw, Send } from 'lucide-react';
import { BotStudio } from './components/BotStudio';
import { ChannelManager } from './components/ChannelManager';
import { GrowthEngine } from './components/GrowthEngine';
import { MatchExplorer } from './components/MatchExplorer';
import { PostComposer } from './components/PostComposer';
import { MobileMenuButton, Sidebar, type NavTab } from './components/Sidebar';
import type { ChannelConfig, DashboardSnapshot, MatchItem, MatchStatus, PostLogEntry } from './types';

const TAB_TITLES: Record<NavTab, { title: string; subtitle: string }> = {
  matches: {
    title: 'Matches & Search',
    subtitle: 'Check live, upcoming, and ended fixtures across RSS 2.0 feeds or search any team and tournament',
  },
  composer: {
    title: 'Post to Channel',
    subtitle: 'Broadcast match alerts, thumbnails, and growth inline buttons across Telegram channels and groups',
  },
  channels: {
    title: 'Channels & Groups',
    subtitle: 'Manage Telegram destinations, verify bot admin permissions, and route RSS categories per chat',
  },
  growth: {
    title: 'Growth Engine',
    subtitle: 'Cross-promote target groups and channels using automated footers, inline CTAs, and pinned promo blasts',
  },
  bot: {
    title: 'Bot & Requirements',
    subtitle: 'Configure Telegram Bot API credentials, auto-poster polling, and export bot.py + requirements.txt',
  },
};

export default function App() {
  const [snapshot, setSnapshot] = useState<DashboardSnapshot | null>(null);
  const [loading, setLoading] = useState(true);
  const [activeTab, setActiveTab] = useState<NavTab>('matches');
  const [mobileOpen, setMobileOpen] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [preselectedMatch, setPreselectedMatch] = useState<MatchItem | null>(null);

  const fetchDashboard = useCallback(async () => {
    try {
      const res = await fetch('/api/dashboard');
      if (res.ok) {
        const data = (await res.json()) as DashboardSnapshot;
        setSnapshot(data);
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchDashboard();
  }, [fetchDashboard]);

  const counts = useMemo(() => {
    const matches = snapshot?.matches || [];
    return {
      live: matches.filter((m) => m.status === 'live').length,
      upcoming: matches.filter((m) => m.status === 'upcoming').length,
      channels: snapshot?.channels.length || 0,
      campaigns: snapshot?.campaigns.length || 0,
    };
  }, [snapshot]);

  const handleSyncRss = async () => {
    setSyncing(true);
    try {
      const res = await fetch('/api/rss/sync', { method: 'POST' });
      const data = await res.json();
      if (data.snapshot) setSnapshot(data.snapshot);
    } finally {
      setSyncing(false);
    }
  };

  const handlePostMatch = (match: MatchItem) => {
    setPreselectedMatch(match);
    setActiveTab('composer');
  };

  const handleUpdateMatchStatus = async (id: string, status: MatchStatus) => {
    const res = await fetch(`/api/matches/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ status }),
    });
    const data = await res.json();
    if (data.snapshot) setSnapshot(data.snapshot);
  };

  const handleDeleteMatch = async (id: string) => {
    const res = await fetch(`/api/matches/${id}`, { method: 'DELETE' });
    const data = await res.json();
    if (data.snapshot) setSnapshot(data.snapshot);
  };

  const handleCreateMatch = async (payload: {
    title: string;
    tournament: string;
    category: string;
    status: MatchStatus;
    link: string;
    thumbnail: string;
    description: string;
  }) => {
    const res = await fetch('/api/matches', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (data.snapshot) setSnapshot(data.snapshot);
  };

  const handleImportXml = async (xml: string) => {
    const res = await fetch('/api/rss/parse-xml', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ xml }),
    });
    const data = await res.json();
    if (!res.ok || !data.ok) {
      throw new Error(data.error || 'Failed to parse RSS XML');
    }
    if (data.snapshot) setSnapshot(data.snapshot);
  };

  const handleResetSample = async () => {
    const res = await fetch('/api/matches/reset-sample', { method: 'POST' });
    const data = await res.json();
    if (data.snapshot) setSnapshot(data.snapshot);
  };

  const handleSendPost = async (payload: {
    channelIds: string[];
    matchId?: string;
    htmlText: string;
    imageUrl?: string;
    useWebviewCard?: boolean;
    buttons: Array<{ text: string; url: string }>;
    pin: boolean;
    kind: PostLogEntry['kind'];
    title: string;
  }) => {
    const res = await fetch('/api/telegram/post', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (data.snapshot) setSnapshot(data.snapshot);
    if (!res.ok || !data.ok) {
      return { ok: false, error: data.error || 'Broadcast failed' };
    }
    const results = (data.results || []) as Array<{ ok: boolean; error?: string }>;
    const sentCount = results.filter((r) => r.ok).length;
    const firstError = results.find((r) => !r.ok)?.error;
    return {
      ok: sentCount > 0,
      sentCount,
      error: sentCount === 0 ? firstError || 'All deliveries failed' : undefined,
    };
  };

  const handleAddChannel = async (payload: Partial<ChannelConfig>) => {
    const res = await fetch('/api/channels', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (data.snapshot) setSnapshot(data.snapshot);
  };

  const handleUpdateChannel = async (id: string, updates: Partial<ChannelConfig>) => {
    const res = await fetch(`/api/channels/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(updates),
    });
    const data = await res.json();
    if (data.snapshot) setSnapshot(data.snapshot);
  };

  const handleDeleteChannel = async (id: string) => {
    const res = await fetch(`/api/channels/${id}`, { method: 'DELETE' });
    const data = await res.json();
    if (data.snapshot) setSnapshot(data.snapshot);
  };

  const handleVerifyChannel = async (id: string) => {
    const res = await fetch(`/api/channels/${id}/verify`, { method: 'POST' });
    const data = await res.json();
    if (data.snapshot) setSnapshot(data.snapshot);
    return { ok: Boolean(data.ok), error: data.error };
  };

  const handleSyncAllMembers = async () => {
    const res = await fetch('/api/channels/sync-members', { method: 'POST' });
    const data = await res.json();
    if (!res.ok || !data.ok) throw new Error(data.error || 'Sync failed');
    if (data.snapshot) setSnapshot(data.snapshot);
  };

  const handleDiscoverChannels = async () => {
    const res = await fetch('/api/channels/discover', { method: 'POST' });
    const data = await res.json();
    if (data.snapshot) setSnapshot(data.snapshot);
    return { ok: Boolean(data.ok), added: data.added, removed: data.removed, error: data.error };
  };

  const handleSaveGrowthSettings = async (settings: DashboardSnapshot['growth']) => {
    const res = await fetch('/api/growth/settings', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(settings),
    });
    const data = await res.json();
    if (data.snapshot) setSnapshot(data.snapshot);
  };

  const handleCreateCampaign = async (payload: {
    name: string;
    targetChannelName: string;
    targetInviteLink: string;
    buttonLabel: string;
    messageHtml: string;
    imageUrl?: string;
    sourceChannelIds: string[];
    pinMessage: boolean;
  }) => {
    const res = await fetch('/api/growth/campaigns', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (data.snapshot) setSnapshot(data.snapshot);
  };

  const handleRunCampaign = async (id: string) => {
    const res = await fetch(`/api/growth/campaigns/${id}/run`, { method: 'POST' });
    const data = await res.json();
    if (data.snapshot) setSnapshot(data.snapshot);
    return { ok: Boolean(data.ok), sent: data.sent, error: data.error };
  };

  const handleDeleteCampaign = async (id: string) => {
    const res = await fetch(`/api/growth/campaigns/${id}`, { method: 'DELETE' });
    const data = await res.json();
    if (data.snapshot) setSnapshot(data.snapshot);
  };

  const handleSaveBotConfig = async (payload: Record<string, unknown>) => {
    const res = await fetch('/api/bot/config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (data.snapshot) setSnapshot(data.snapshot);
    return { ok: Boolean(data.ok), error: data.error };
  };

  const handleTestBotToken = async (token?: string) => {
    const res = await fetch('/api/bot/test', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(token ? { botToken: token } : {}),
    });
    const data = await res.json();
    if (data.snapshot) setSnapshot(data.snapshot);
    return { ok: Boolean(data.ok), username: data.bot?.username, error: data.error };
  };

  const handleSyncMenu = async () => {
    const res = await fetch('/api/bot/sync-menu', { method: 'POST' });
    const data = await res.json();
    if (data.snapshot) setSnapshot(data.snapshot);
    return { ok: Boolean(data.ok), adminMenusSynced: data.adminMenusSynced, error: data.error };
  };

  const handleClearBotToken = async () => {
    const res = await fetch('/api/bot/clear-token', { method: 'POST' });
    const data = await res.json();
    if (data.snapshot) setSnapshot(data.snapshot);
  };

  const meta = TAB_TITLES[activeTab];

  return (
    <div className="min-h-screen flex bg-slate-50 text-slate-900">
      <Sidebar
        activeTab={activeTab}
        onSelectTab={setActiveTab}
        counts={counts}
        botConnected={Boolean(snapshot?.bot.hasToken)}
        botUsername={snapshot?.bot.botUsername || ''}
        autoPostEnabled={Boolean(snapshot?.bot.autoPostEnabled)}
        mobileOpen={mobileOpen}
        onCloseMobile={() => setMobileOpen(false)}
      />

      <div className="flex-1 flex flex-col min-w-0">
        {/* Top Bar Contract: Breadcrumb on left, 1 primary action on right */}
        <header className="h-16 bg-white border-b border-slate-200 px-4 sm:px-8 flex items-center justify-between gap-4 shrink-0 sticky top-0 z-30">
          <div className="flex items-center gap-3 min-w-0">
            <MobileMenuButton onClick={() => setMobileOpen(true)} />
            <div className="flex items-center gap-2 text-sm truncate">
              <span className="text-slate-400 hidden sm:inline">RebornLive</span>
              <span className="text-slate-300 hidden sm:inline">/</span>
              <span className="font-display font-semibold text-slate-900 truncate">{meta.title}</span>
            </div>
          </div>

          <div className="flex items-center gap-2.5 shrink-0">
            {activeTab === 'matches' ? (
              <button
                type="button"
                onClick={handleSyncRss}
                disabled={syncing}
                className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-medium text-white bg-slate-900 hover:bg-slate-800 disabled:opacity-60 rounded-lg whitespace-nowrap shrink-0"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${syncing ? 'animate-spin' : ''}`} />
                {syncing ? 'Syncing...' : 'Sync RSS'}
              </button>
            ) : (
              <button
                type="button"
                onClick={() => setActiveTab('composer')}
                className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-medium text-white bg-teal-700 hover:bg-teal-800 rounded-lg whitespace-nowrap shrink-0"
              >
                <Send className="w-3.5 h-3.5" />
                Post to Channel
              </button>
            )}
          </div>
        </header>

        <main className="flex-1 p-4 sm:p-8 max-w-7xl w-full mx-auto space-y-6">
          <div>
            <h1 className="font-display text-2xl font-bold tracking-tight text-slate-900">{meta.title}</h1>
            <p className="text-sm text-slate-600 mt-1">{meta.subtitle}</p>
          </div>

          {loading || !snapshot ? (
            <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
              {[0, 1, 2].map((idx) => (
                <div key={idx} className="bg-white border border-slate-200 rounded-xl h-72 animate-pulse" />
              ))}
            </div>
          ) : (
            <>
              {activeTab === 'matches' && (
                <MatchExplorer
                  matches={snapshot.matches}
                  diagnostics={snapshot.diagnostics}
                  lastSyncAt={snapshot.bot.lastSyncAt}
                  lastSyncMessage={snapshot.bot.lastSyncMessage}
                  lastSyncStatus={snapshot.bot.lastSyncStatus}
                  syncing={syncing}
                  onSyncRss={handleSyncRss}
                  onPostMatch={handlePostMatch}
                  onUpdateMatchStatus={handleUpdateMatchStatus}
                  onDeleteMatch={handleDeleteMatch}
                  onCreateMatch={handleCreateMatch}
                  onImportXml={handleImportXml}
                  onResetSample={handleResetSample}
                />
              )}

              {activeTab === 'composer' && (
                <PostComposer
                  matches={snapshot.matches}
                  channels={snapshot.channels}
                  growth={snapshot.growth}
                  logs={snapshot.logs}
                  preselectedMatch={preselectedMatch}
                  hasBotToken={snapshot.bot.hasToken}
                  defaultUseWebviewCard={snapshot.bot.useWebviewCard ?? true}
                  onSendPost={handleSendPost}
                  onNavigateToBot={() => setActiveTab('bot')}
                  onNavigateToChannels={() => setActiveTab('channels')}
                />
              )}

              {activeTab === 'channels' && (
                <ChannelManager
                  channels={snapshot.channels}
                  hasBotToken={snapshot.bot.hasToken}
                  onAddChannel={handleAddChannel}
                  onUpdateChannel={handleUpdateChannel}
                  onDeleteChannel={handleDeleteChannel}
                  onVerifyChannel={handleVerifyChannel}
                  onSyncAllMembers={handleSyncAllMembers}
                  onDiscoverChannels={handleDiscoverChannels}
                />
              )}

              {activeTab === 'growth' && (
                <GrowthEngine
                  channels={snapshot.channels}
                  growth={snapshot.growth}
                  campaigns={snapshot.campaigns}
                  hasBotToken={snapshot.bot.hasToken}
                  onSaveGrowthSettings={handleSaveGrowthSettings}
                  onCreateCampaign={handleCreateCampaign}
                  onRunCampaign={handleRunCampaign}
                  onDeleteCampaign={handleDeleteCampaign}
                />
              )}

              {activeTab === 'bot' && (
                <BotStudio
                  bot={snapshot.bot}
                  diagnostics={snapshot.diagnostics}
                  onSaveBotConfig={handleSaveBotConfig}
                  onTestBotToken={handleTestBotToken}
                  onSyncMenu={handleSyncMenu}
                  onClearBotToken={handleClearBotToken}
                />
              )}
            </>
          )}
        </main>
      </div>
    </div>
  );
}
