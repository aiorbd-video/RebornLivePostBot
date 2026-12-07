import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { CheckCircle2, Loader2, RefreshCw, Send, X, XCircle } from 'lucide-react';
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
  const [actionFeedback, setActionFeedback] = useState<{
    state: 'running' | 'done' | 'error';
    text: string;
  } | null>(null);
  const toastTimerRef = useRef<number | null>(null);

  const notifyAction = useCallback((state: 'running' | 'done' | 'error', text: string) => {
    if (toastTimerRef.current) {
      window.clearTimeout(toastTimerRef.current);
      toastTimerRef.current = null;
    }
    setActionFeedback({ state, text });
    if (state !== 'running') {
      toastTimerRef.current = window.setTimeout(() => {
        setActionFeedback(null);
      }, 3600);
    }
  }, []);

  const runTrackedAction = useCallback(
    async <T,>(runningText: string, doneText: string | ((res: T) => string), fn: () => Promise<T>): Promise<T> => {
      notifyAction('running', runningText);
      try {
        const res = await fn();
        const msg = typeof doneText === 'function' ? doneText(res) : doneText;
        notifyAction('done', msg);
        return res;
      } catch (err) {
        notifyAction('error', err instanceof Error ? err.message : 'Action failed');
        throw err;
      }
    },
    [notifyAction]
  );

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
      await runTrackedAction('Syncing RSS 2.0 feeds...', 'Finished: RSS feeds checked & updated.', async () => {
        const res = await fetch('/api/rss/sync', { method: 'POST' });
        const data = await res.json();
        if (data.snapshot) setSnapshot(data.snapshot);
      });
    } finally {
      setSyncing(false);
    }
  };

  const handlePostMatch = (match: MatchItem) => {
    setPreselectedMatch(match);
    setActiveTab('composer');
    notifyAction('done', `Loaded "${match.title}" in Post Composer.`);
  };

  const handleUpdateMatchStatus = async (id: string, status: MatchStatus) => {
    await runTrackedAction(`Updating match status to ${status.toUpperCase()}...`, `Finished: Match marked ${status.toUpperCase()}.`, async () => {
      const res = await fetch(`/api/matches/${id}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ status }),
      });
      const data = await res.json();
      if (!res.ok || !data.ok) throw new Error(data.error || 'Failed to update status');
      if (data.snapshot) setSnapshot(data.snapshot);
    });
  };

  const handleDeleteMatch = async (id: string) => {
    await runTrackedAction('Removing match...', 'Finished: Match removed.', async () => {
      const res = await fetch(`/api/matches/${id}`, { method: 'DELETE' });
      const data = await res.json();
      if (!res.ok || !data.ok) throw new Error(data.error || 'Failed to remove match');
      if (data.snapshot) setSnapshot(data.snapshot);
    });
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
    await runTrackedAction('Saving new match...', `Finished: Added "${payload.title}".`, async () => {
      const res = await fetch('/api/matches', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok || !data.ok) throw new Error(data.error || 'Failed to save match');
      if (data.snapshot) setSnapshot(data.snapshot);
    });
  };

  const handleImportXml = async (xml: string) => {
    await runTrackedAction('Parsing & importing RSS XML...', 'Finished: RSS XML matches imported.', async () => {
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
    });
  };

  const handleResetSample = async () => {
    await runTrackedAction('Loading sample fixtures...', 'Finished: Sample match schedule restored.', async () => {
      const res = await fetch('/api/matches/reset-sample', { method: 'POST' });
      const data = await res.json();
      if (data.snapshot) setSnapshot(data.snapshot);
    });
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
    notifyAction(
      'running',
      payload.useWebviewCard ? 'Rendering Webview Card & sending to Telegram...' : 'Sending post to Telegram...'
    );
    const res = await fetch('/api/telegram/post', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (data.snapshot) setSnapshot(data.snapshot);
    if (!res.ok || !data.ok) {
      const errMsg = data.error || 'Broadcast failed';
      notifyAction('error', errMsg);
      return { ok: false, error: errMsg };
    }
    const results = (data.results || []) as Array<{ ok: boolean; error?: string }>;
    const sentCount = results.filter((r) => r.ok).length;
    const firstError = results.find((r) => !r.ok)?.error;
    if (sentCount > 0) {
      notifyAction('done', `Finished: Delivered post to ${sentCount} channel(s).`);
    } else {
      notifyAction('error', firstError || 'All deliveries failed');
    }
    return {
      ok: sentCount > 0,
      sentCount,
      error: sentCount === 0 ? firstError || 'All deliveries failed' : undefined,
    };
  };

  const handleAddChannel = async (payload: Partial<ChannelConfig>) => {
    await runTrackedAction('Adding channel / group...', 'Finished: Channel registered.', async () => {
      const res = await fetch('/api/channels', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok || !data.ok) throw new Error(data.error || 'Failed to add channel');
      if (data.snapshot) setSnapshot(data.snapshot);
    });
  };

  const handleUpdateChannel = async (id: string, updates: Partial<ChannelConfig>) => {
    await runTrackedAction('Updating channel rule...', 'Finished: Channel settings updated.', async () => {
      const res = await fetch(`/api/channels/${id}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(updates),
      });
      const data = await res.json();
      if (!res.ok || !data.ok) throw new Error(data.error || 'Failed to update channel');
      if (data.snapshot) setSnapshot(data.snapshot);
    });
  };

  const handleDeleteChannel = async (id: string) => {
    await runTrackedAction('Removing channel...', 'Finished: Channel removed.', async () => {
      const res = await fetch(`/api/channels/${id}`, { method: 'DELETE' });
      const data = await res.json();
      if (!res.ok || !data.ok) throw new Error(data.error || 'Failed to delete channel');
      if (data.snapshot) setSnapshot(data.snapshot);
    });
  };

  const handleVerifyChannel = async (id: string) => {
    notifyAction('running', 'Verifying bot admin access & member count...');
    const res = await fetch(`/api/channels/${id}/verify`, { method: 'POST' });
    const data = await res.json();
    if (data.snapshot) setSnapshot(data.snapshot);
    if (data.ok) {
      notifyAction('done', 'Finished: Channel verified & members updated.');
    } else {
      notifyAction('error', data.error || 'Verification failed');
    }
    return { ok: Boolean(data.ok), error: data.error };
  };

  const handleSyncAllMembers = async () => {
    await runTrackedAction('Syncing member counts from Telegram...', 'Finished: Member counts refreshed.', async () => {
      const res = await fetch('/api/channels/sync-members', { method: 'POST' });
      const data = await res.json();
      if (!res.ok || !data.ok) throw new Error(data.error || 'Sync failed');
      if (data.snapshot) setSnapshot(data.snapshot);
    });
  };

  const handleDiscoverChannels = async () => {
    notifyAction('running', 'Scanning Telegram updates for Admin channels...');
    const res = await fetch('/api/channels/discover', { method: 'POST' });
    const data = await res.json();
    if (data.snapshot) setSnapshot(data.snapshot);
    if (data.ok) {
      notifyAction('done', `Finished: ${data.added || 0} new channel(s) detected.`);
    } else {
      notifyAction('error', data.error || 'Scan failed');
    }
    return { ok: Boolean(data.ok), added: data.added, removed: data.removed, error: data.error };
  };

  const handleSaveGrowthSettings = async (settings: DashboardSnapshot['growth']) => {
    await runTrackedAction('Saving growth promotion rules...', 'Finished: Growth rules saved.', async () => {
      const res = await fetch('/api/growth/settings', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(settings),
      });
      const data = await res.json();
      if (data.snapshot) setSnapshot(data.snapshot);
    });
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
    await runTrackedAction('Saving cross-promo campaign...', `Finished: Campaign "${payload.name}" saved.`, async () => {
      const res = await fetch('/api/growth/campaigns', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok || !data.ok) throw new Error(data.error || 'Failed to save campaign');
      if (data.snapshot) setSnapshot(data.snapshot);
    });
  };

  const handleRunCampaign = async (id: string) => {
    notifyAction('running', 'Launching cross-promo blast across channels...');
    const res = await fetch(`/api/growth/campaigns/${id}/run`, { method: 'POST' });
    const data = await res.json();
    if (data.snapshot) setSnapshot(data.snapshot);
    if (data.ok) {
      notifyAction('done', `Finished: Growth blast sent to ${data.sent || 0} channel(s).`);
    } else {
      notifyAction('error', data.error || 'Blast failed');
    }
    return { ok: Boolean(data.ok), sent: data.sent, error: data.error };
  };

  const handleDeleteCampaign = async (id: string) => {
    await runTrackedAction('Deleting campaign...', 'Finished: Campaign deleted.', async () => {
      const res = await fetch(`/api/growth/campaigns/${id}`, { method: 'DELETE' });
      const data = await res.json();
      if (data.snapshot) setSnapshot(data.snapshot);
    });
  };

  const handleSaveBotConfig = async (payload: Record<string, unknown>) => {
    notifyAction('running', 'Saving Bot configuration...');
    const res = await fetch('/api/bot/config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (data.snapshot) setSnapshot(data.snapshot);
    if (data.ok) {
      notifyAction('done', 'Finished: Bot settings saved.');
    } else {
      notifyAction('error', data.error || 'Failed to save config');
    }
    return { ok: Boolean(data.ok), error: data.error };
  };

  const handleTestBotToken = async (token?: string) => {
    notifyAction('running', 'Verifying Bot Token with Telegram API...');
    const res = await fetch('/api/bot/test', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(token ? { botToken: token } : {}),
    });
    const data = await res.json();
    if (data.snapshot) setSnapshot(data.snapshot);
    if (data.ok) {
      notifyAction('done', `Finished: Verified @${data.bot?.username || 'bot'}.`);
    } else {
      notifyAction('error', data.error || 'Verification failed');
    }
    return { ok: Boolean(data.ok), username: data.bot?.username, error: data.error };
  };

  const handleSyncMenu = async () => {
    notifyAction('running', 'Syncing 3-Line Telegram Menu commands...');
    const res = await fetch('/api/bot/sync-menu', { method: 'POST' });
    const data = await res.json();
    if (data.snapshot) setSnapshot(data.snapshot);
    if (data.ok) {
      notifyAction('done', `Finished: Menu synced (${data.adminMenusSynced || 0} admin IDs).`);
    } else {
      notifyAction('error', data.error || 'Menu sync failed');
    }
    return { ok: Boolean(data.ok), adminMenusSynced: data.adminMenusSynced, error: data.error };
  };

  const handleClearBotToken = async () => {
    await runTrackedAction('Clearing stored bot token...', 'Finished: Bot token cleared.', async () => {
      const res = await fetch('/api/bot/clear-token', { method: 'POST' });
      const data = await res.json();
      if (data.snapshot) setSnapshot(data.snapshot);
    });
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
      {/* Live Running / Finished Action Feedback Toast */}
      {actionFeedback && (
        <div
          role="status"
          aria-live="polite"
          className={`fixed bottom-5 right-5 z-50 flex items-center gap-2.5 px-4 py-3 rounded-xl shadow-lg border text-xs font-medium max-w-sm ${
            actionFeedback.state === 'running'
              ? 'bg-slate-900 text-white border-slate-700'
              : actionFeedback.state === 'done'
                ? 'bg-emerald-950 text-emerald-50 border-emerald-700'
                : 'bg-red-950 text-red-50 border-red-700'
          }`}
        >
          {actionFeedback.state === 'running' && <Loader2 className="w-4 h-4 text-teal-300 animate-spin shrink-0" />}
          {actionFeedback.state === 'done' && <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />}
          {actionFeedback.state === 'error' && <XCircle className="w-4 h-4 text-red-400 shrink-0" />}
          <span className="leading-snug">{actionFeedback.text}</span>
          {actionFeedback.state !== 'running' && (
            <button
              type="button"
              onClick={() => setActionFeedback(null)}
              aria-label="Dismiss notification"
              className="ml-1 text-white/60 hover:text-white shrink-0"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          )}
        </div>
      )}
    </div>
  );
}
