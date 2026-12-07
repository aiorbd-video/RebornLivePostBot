import { useState } from 'react';
import { CheckCircle2, Loader2, Plus, Radar, RefreshCw, ShieldCheck, Trash2, Users } from 'lucide-react';
import type { ChannelConfig, ChannelRole, ChatKind, FeedFilterMode } from '../types';

interface ChannelManagerProps {
  channels: ChannelConfig[];
  hasBotToken: boolean;
  onAddChannel: (payload: Partial<ChannelConfig>) => Promise<void>;
  onUpdateChannel: (id: string, updates: Partial<ChannelConfig>) => Promise<void>;
  onDeleteChannel: (id: string) => Promise<void>;
  onVerifyChannel: (id: string) => Promise<{ ok: boolean; error?: string }>;
  onSyncAllMembers: () => Promise<void>;
  onDiscoverChannels: () => Promise<{ ok: boolean; added?: number; removed?: number; error?: string }>;
}

export function ChannelManager({
  channels,
  hasBotToken,
  onAddChannel,
  onUpdateChannel,
  onDeleteChannel,
  onVerifyChannel,
  onSyncAllMembers,
  onDiscoverChannels,
}: ChannelManagerProps) {
  const [name, setName] = useState('');
  const [chatId, setChatId] = useState('');
  const [inviteLink, setInviteLink] = useState('');
  const [kind, setKind] = useState<ChatKind>('channel');
  const [role, setRole] = useState<ChannelRole>('source');
  const [feedFilter, setFeedFilter] = useState<FeedFilterMode>('all');
  const [categoryFilter, setCategoryFilter] = useState('all');
  const [adding, setAdding] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [discovering, setDiscovering] = useState(false);
  const [verifyingId, setVerifyingId] = useState<string | null>(null);
  const [busyChannelId, setBusyChannelId] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<{ ok: boolean; text: string } | null>(null);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!chatId.trim()) return;
    setAdding(true);
    setStatusMsg(null);
    try {
      await onAddChannel({
        name: name.trim() || chatId.trim(),
        chatId: chatId.trim(),
        inviteLink: inviteLink.trim(),
        kind,
        role,
        feedFilter,
        categoryFilter,
        enabled: true,
        autoPost: role !== 'growth_target',
        attachGrowthPromo: role !== 'growth_target',
      });
      setName('');
      setChatId('');
      setInviteLink('');
      setStatusMsg({ ok: true, text: 'Channel added to directory.' });
    } finally {
      setAdding(false);
    }
  };

  const handleVerify = async (id: string) => {
    setVerifyingId(id);
    setStatusMsg(null);
    try {
      const res = await onVerifyChannel(id);
      setStatusMsg(
        res.ok
          ? { ok: true, text: 'Verified Telegram chat & refreshed live member count.' }
          : { ok: false, text: res.error || 'Could not reach chat. Make sure bot is Admin.' }
      );
    } finally {
      setVerifyingId(null);
    }
  };

  const handleRowUpdate = async (id: string, updates: Parameters<typeof onUpdateChannel>[1]) => {
    setBusyChannelId(id);
    try {
      await onUpdateChannel(id, updates);
    } finally {
      setBusyChannelId(null);
    }
  };

  const handleRowDelete = async (id: string) => {
    setBusyChannelId(id);
    try {
      await onDeleteChannel(id);
    } finally {
      setBusyChannelId(null);
    }
  };

  const handleSyncAll = async () => {
    setSyncing(true);
    setStatusMsg(null);
    try {
      await onSyncAllMembers();
      setStatusMsg({ ok: true, text: 'Refreshed member counts across connected channels.' });
    } catch (err) {
      setStatusMsg({ ok: false, text: err instanceof Error ? err.message : 'Member sync failed.' });
    } finally {
      setSyncing(false);
    }
  };

  const handleDiscover = async () => {
    setDiscovering(true);
    setStatusMsg(null);
    try {
      const res = await onDiscoverChannels();
      if (res.ok) {
        setStatusMsg({
          ok: true,
          text: `Scan complete: ${res.added || 0} new admin channel(s) detected, ${res.removed || 0} removed.`,
        });
      } else {
        setStatusMsg({ ok: false, text: res.error || 'Could not scan Telegram updates.' });
      }
    } finally {
      setDiscovering(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* Add Channel / Group Form */}
      <form onSubmit={handleCreate} className="bg-white border border-slate-200 rounded-xl p-5 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-slate-100 pb-3">
          <div>
            <h2 className="font-display text-base font-semibold text-slate-900">Add Channel or Group</h2>
            <p className="text-xs text-slate-500">
              Promote your bot as Administrator in any channel/group to auto-detect it, or register an @username / -100... chat ID manually.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2 shrink-0 self-start">
            <button
              type="button"
              onClick={handleDiscover}
              disabled={discovering || !hasBotToken}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-medium text-teal-800 bg-teal-50 border border-teal-200 rounded-lg hover:bg-teal-100 disabled:opacity-50 whitespace-nowrap shrink-0"
            >
              <Radar className={`w-3.5 h-3.5 ${discovering ? 'animate-spin' : ''}`} />
              {discovering ? 'Scanning...' : 'Scan Admin Channels'}
            </button>
            <button
              type="button"
              onClick={handleSyncAll}
              disabled={syncing || !hasBotToken || channels.length === 0}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-medium text-slate-700 bg-white border border-slate-200 rounded-lg hover:bg-slate-50 disabled:opacity-50 whitespace-nowrap shrink-0"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${syncing ? 'animate-spin' : ''}`} />
              Sync Member Counts
            </button>
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3.5">
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Channel / Group @username or ID</label>
            <input
              type="text"
              required
              value={chatId}
              onChange={(e) => setChatId(e.target.value)}
              placeholder="@rebornlive_sports or -1001234567890"
              className="w-full px-3 py-2 font-mono text-xs bg-slate-50 border border-slate-200 rounded-lg focus:outline-none focus:border-teal-600"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Display Label</label>
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="RebornLive Cricket HD"
              className="w-full px-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-lg focus:outline-none focus:border-teal-600"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Public / Invite Link</label>
            <input
              type="url"
              value={inviteLink}
              onChange={(e) => setInviteLink(e.target.value)}
              placeholder="https://t.me/+..."
              className="w-full px-3 py-2 font-mono text-xs bg-slate-50 border border-slate-200 rounded-lg focus:outline-none focus:border-teal-600"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Chat Type</label>
            <select
              value={kind}
              onChange={(e) => setKind(e.target.value as ChatKind)}
              className="w-full px-3 py-2 text-xs bg-white border border-slate-200 rounded-lg"
            >
              <option value="channel">Telegram Channel</option>
              <option value="group">Telegram Group</option>
              <option value="supergroup">Supergroup</option>
            </select>
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Network Role</label>
            <select
              value={role}
              onChange={(e) => setRole(e.target.value as ChannelRole)}
              className="w-full px-3 py-2 text-xs bg-white border border-slate-200 rounded-lg"
            >
              <option value="source">Source Broadcast Channel</option>
              <option value="growth_target">Growth Target (Receive Traffic)</option>
              <option value="both">Both Source & Growth Target</option>
            </select>
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">RSS Feed Routing</label>
            <div className="grid grid-cols-2 gap-2">
              <select
                value={feedFilter}
                onChange={(e) => setFeedFilter(e.target.value as FeedFilterMode)}
                className="w-full px-2.5 py-2 text-xs bg-white border border-slate-200 rounded-lg"
              >
                <option value="all">All Status</option>
                <option value="live">Live Only</option>
                <option value="upcoming">Upcoming</option>
              </select>
              <select
                value={categoryFilter}
                onChange={(e) => setCategoryFilter(e.target.value)}
                className="w-full px-2.5 py-2 text-xs bg-white border border-slate-200 rounded-lg"
              >
                <option value="all">All Sports</option>
                <option value="cricket">Cricket</option>
                <option value="football">Football</option>
                <option value="basketball">Basketball</option>
              </select>
            </div>
          </div>
        </div>

        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pt-1">
          {statusMsg ? (
            <p className={`text-xs font-medium ${statusMsg.ok ? 'text-emerald-700' : 'text-red-600'}`}>
              {statusMsg.text}
            </p>
          ) : (
            <span />
          )}
          <button
            type="submit"
            disabled={adding}
            className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-medium text-white bg-slate-900 rounded-lg hover:bg-slate-800 disabled:opacity-50 whitespace-nowrap shrink-0 self-end"
          >
            <Plus className="w-3.5 h-3.5" />
            {adding ? 'Adding...' : 'Add Channel / Group'}
          </button>
        </div>
      </form>

      {/* Channel & Group Directory Table */}
      <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-200 flex items-center justify-between">
          <h3 className="font-display text-sm font-semibold text-slate-900">
            Managed Channels & Groups ({channels.length})
          </h3>
        </div>

        {channels.length === 0 ? (
          <div className="p-10 text-center text-xs text-slate-500">
            No channels or groups registered yet. Add your first Telegram channel or group above to start posting and tracking members.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50/70 text-[11px] font-semibold text-slate-500">
                  <th className="py-3 px-4">Channel / Group</th>
                  <th className="py-3 px-3">Role</th>
                  <th className="py-3 px-3">Feed Rule</th>
                  <th className="py-3 px-3 text-right">Members</th>
                  <th className="py-3 px-3 text-right">Posts</th>
                  <th className="py-3 px-3">Auto-Post</th>
                  <th className="py-3 px-3">Growth CTA</th>
                  <th className="py-3 px-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-xs">
                {channels.map((ch) => (
                  <tr key={ch.id} className="hover:bg-slate-50/60 transition-colors">
                    <td className="py-3 px-4">
                      <div className="font-medium text-slate-900 flex items-center gap-1.5">
                        <span>{ch.name}</span>
                        {ch.lastVerifiedAt && (
                          <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600 shrink-0" aria-label="Verified" />
                        )}
                      </div>
                      <div className="font-mono text-[11px] text-slate-500">
                        {ch.chatId} · {ch.kind}
                        {ch.autoDetected && ' · Auto-Detected'}
                        {ch.adminStatus === 'removed' && (
                          <span className="text-red-600 font-sans font-medium"> · Admin Removed</span>
                        )}
                      </div>
                    </td>
                    <td className="py-3 px-3 text-slate-600 capitalize">
                      {ch.role.replace('_', ' ')}
                    </td>
                    <td className="py-3 px-3">
                      <div className="flex items-center gap-1.5">
                        <select
                          aria-label="Feed status filter"
                          value={ch.feedFilter}
                          disabled={busyChannelId === ch.id}
                          onChange={(e) => handleRowUpdate(ch.id, { feedFilter: e.target.value as FeedFilterMode })}
                          className="text-xs border border-slate-200 rounded px-2 py-1 bg-white disabled:opacity-50"
                        >
                          <option value="all">All</option>
                          <option value="live">Live</option>
                          <option value="upcoming">Upcoming</option>
                        </select>
                        <select
                          aria-label="Category filter"
                          value={ch.categoryFilter}
                          disabled={busyChannelId === ch.id}
                          onChange={(e) => handleRowUpdate(ch.id, { categoryFilter: e.target.value })}
                          className="text-xs border border-slate-200 rounded px-2 py-1 bg-white disabled:opacity-50"
                        >
                          <option value="all">All</option>
                          <option value="cricket">Cricket</option>
                          <option value="football">Football</option>
                        </select>
                      </div>
                    </td>
                    <td className="py-3 px-3 text-right font-mono tabular-nums text-slate-800">
                      <span className="inline-flex items-center gap-1 justify-end">
                        <Users className="w-3.5 h-3.5 text-slate-400" />
                        {ch.memberCount.toLocaleString()}
                      </span>
                    </td>
                    <td className="py-3 px-3 text-right font-mono tabular-nums text-slate-700">
                      {ch.postsSent}
                    </td>
                    <td className="py-3 px-3">
                      <button
                        type="button"
                        disabled={busyChannelId === ch.id}
                        onClick={() => handleRowUpdate(ch.id, { autoPost: !ch.autoPost })}
                        className={`px-2.5 py-1 rounded text-[11px] font-medium whitespace-nowrap disabled:opacity-50 ${
                          ch.autoPost
                            ? 'bg-teal-50 text-teal-800 border border-teal-200'
                            : 'bg-slate-100 text-slate-500 border border-slate-200'
                        }`}
                      >
                        {busyChannelId === ch.id ? 'Updating...' : ch.autoPost ? 'Active' : 'Paused'}
                      </button>
                    </td>
                    <td className="py-3 px-3">
                      <button
                        type="button"
                        disabled={busyChannelId === ch.id}
                        onClick={() => handleRowUpdate(ch.id, { attachGrowthPromo: !ch.attachGrowthPromo })}
                        className={`px-2.5 py-1 rounded text-[11px] font-medium whitespace-nowrap disabled:opacity-50 ${
                          ch.attachGrowthPromo
                            ? 'bg-sky-50 text-sky-800 border border-sky-200'
                            : 'bg-slate-100 text-slate-500 border border-slate-200'
                        }`}
                      >
                        {ch.attachGrowthPromo ? 'Attached' : 'Off'}
                      </button>
                    </td>
                    <td className="py-3 px-4 text-right">
                      <div className="inline-flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => handleVerify(ch.id)}
                          disabled={!hasBotToken || verifyingId === ch.id}
                          title="Verify via Telegram API"
                          className="inline-flex items-center gap-1 px-2.5 py-1 text-[11px] font-medium text-slate-700 bg-white border border-slate-200 rounded hover:bg-slate-50 disabled:opacity-40 whitespace-nowrap"
                        >
                          {verifyingId === ch.id ? (
                            <Loader2 className="w-3.5 h-3.5 text-teal-700 animate-spin" />
                          ) : (
                            <ShieldCheck className="w-3.5 h-3.5 text-teal-700" />
                          )}
                          {verifyingId === ch.id ? 'Verifying...' : 'Verify'}
                        </button>
                        <button
                          type="button"
                          onClick={() => handleRowDelete(ch.id)}
                          disabled={busyChannelId === ch.id}
                          aria-label={`Remove ${ch.name}`}
                          className="p-1.5 text-slate-400 hover:text-red-600 border border-slate-200 rounded disabled:opacity-40"
                        >
                          {busyChannelId === ch.id ? (
                            <Loader2 className="w-3.5 h-3.5 animate-spin text-teal-700" />
                          ) : (
                            <Trash2 className="w-3.5 h-3.5" />
                          )}
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
