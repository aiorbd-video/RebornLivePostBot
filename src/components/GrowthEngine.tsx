import { useState } from 'react';
import { ArrowUpRight, Loader2, Megaphone, Pin, Plus, Rocket, Save, Trash2 } from 'lucide-react';
import type { ChannelConfig, GrowthCampaign, GrowthSettings } from '../types';
import { MatchThumbnail } from './MatchThumbnail';

interface GrowthEngineProps {
  channels: ChannelConfig[];
  growth: GrowthSettings;
  campaigns: GrowthCampaign[];
  hasBotToken: boolean;
  onSaveGrowthSettings: (settings: GrowthSettings) => Promise<void>;
  onCreateCampaign: (payload: {
    name: string;
    targetChannelName: string;
    targetInviteLink: string;
    buttonLabel: string;
    messageHtml: string;
    imageUrl?: string;
    sourceChannelIds: string[];
    pinMessage: boolean;
  }) => Promise<void>;
  onRunCampaign: (id: string) => Promise<{ ok: boolean; sent?: number; error?: string }>;
  onDeleteCampaign: (id: string) => Promise<void>;
}

export function GrowthEngine({
  channels,
  growth,
  campaigns,
  hasBotToken,
  onSaveGrowthSettings,
  onCreateCampaign,
  onRunCampaign,
  onDeleteCampaign,
}: GrowthEngineProps) {
  const [globalSettings, setGlobalSettings] = useState<GrowthSettings>(growth);
  const [savingSettings, setSavingSettings] = useState(false);
  const [settingsMsg, setSettingsMsg] = useState('');

  const [campName, setCampName] = useState('');
  const [campTargetName, setCampTargetName] = useState(growth.targetChannelName);
  const [campInviteLink, setCampInviteLink] = useState(growth.targetInviteLink);
  const [campButtonLabel, setCampButtonLabel] = useState('Join Main Group');
  const [campMessage, setCampMessage] = useState(
    '🔥 <b>Join Our Official Community Group!</b>\n\nLive match discussions, instant backup stream links, and highlights.\n\n👇 Tap below to join before kickoff!'
  );
  const [campImageUrl, setCampImageUrl] = useState('/src/assets/images/channel_growth_banner_1796666216345.jpg');
  const [campPin, setCampPin] = useState(true);
  const [campSourceIds, setCampSourceIds] = useState<string[]>(() =>
    channels.filter((c) => c.role !== 'growth_target').map((c) => c.id)
  );
  const [runningId, setRunningId] = useState<string | null>(null);
  const [creatingCamp, setCreatingCamp] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [runStatus, setRunStatus] = useState<{ ok: boolean; text: string } | null>(null);

  const totalMembers = channels.reduce((acc, c) => acc + c.memberCount, 0);
  const netGrowth = channels.reduce((acc, c) => acc + Math.max(0, c.memberCount - c.initialMemberCount), 0);
  const targetChannels = channels.filter((c) => c.role === 'growth_target' || c.role === 'both');
  const totalBlasts = campaigns.reduce((acc, c) => acc + c.totalDeliveries, 0);

  const handleSaveSettings = async (e: React.FormEvent) => {
    e.preventDefault();
    setSavingSettings(true);
    setSettingsMsg('');
    try {
      await onSaveGrowthSettings(globalSettings);
      setSettingsMsg('Global cross-promotion rules saved.');
    } finally {
      setSavingSettings(false);
    }
  };

  const handleCreateCampaign = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!campName.trim() || !campInviteLink.trim() || !campMessage.trim() || creatingCamp) return;
    setCreatingCamp(true);
    try {
      await onCreateCampaign({
        name: campName,
        targetChannelName: campTargetName,
        targetInviteLink: campInviteLink,
        buttonLabel: campButtonLabel,
        messageHtml: campMessage,
        imageUrl: campImageUrl,
        sourceChannelIds: campSourceIds,
        pinMessage: campPin,
      });
      setCampName('');
    } finally {
      setCreatingCamp(false);
    }
  };

  const handleDeleteCamp = async (id: string) => {
    setDeletingId(id);
    try {
      await onDeleteCampaign(id);
    } finally {
      setDeletingId(null);
    }
  };

  const handleLaunch = async (id: string) => {
    setRunningId(id);
    setRunStatus(null);
    try {
      const res = await onRunCampaign(id);
      setRunStatus(
        res.ok
          ? { ok: true, text: `Growth blast delivered to ${res.sent || 0} source channel(s).` }
          : { ok: false, text: res.error || 'Failed to launch growth campaign.' }
      );
    } finally {
      setRunningId(null);
    }
  };

  return (
    <div className="space-y-6">
      {/* 4-Column Growth KPI Strip */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        <div className="bg-white border border-slate-200 rounded-xl p-4">
          <p className="text-xs font-medium text-slate-500">Combined Network Reach</p>
          <p className="font-mono text-2xl font-semibold text-slate-900 tabular-nums mt-1">
            {totalMembers.toLocaleString()}
          </p>
          <p className="text-xs text-slate-500 mt-1">Across {channels.length} connected chat(s)</p>
        </div>
        <div className="bg-white border border-slate-200 rounded-xl p-4">
          <p className="text-xs font-medium text-slate-500">Growth Target Channels</p>
          <p className="font-mono text-2xl font-semibold text-slate-900 tabular-nums mt-1">
            {targetChannels.length}
          </p>
          <p className="text-xs text-slate-500 mt-1">Groups & channels receiving traffic</p>
        </div>
        <div className="bg-white border border-slate-200 rounded-xl p-4">
          <p className="text-xs font-medium text-slate-500">Promo Blasts Delivered</p>
          <p className="font-mono text-2xl font-semibold text-slate-900 tabular-nums mt-1">
            {totalBlasts.toLocaleString()}
          </p>
          <p className="text-xs text-slate-500 mt-1">Across {campaigns.length} campaign(s)</p>
        </div>
        <div className="bg-white border border-slate-200 rounded-xl p-4">
          <p className="text-xs font-medium text-slate-500">Tracked Net Member Gain</p>
          <p className="font-mono text-2xl font-semibold text-emerald-700 tabular-nums mt-1">
            +{netGrowth.toLocaleString()}
          </p>
          <p className="text-xs text-slate-500 mt-1">Since initial channel verification</p>
        </div>
      </div>

      {/* Global Auto-Promo Injection Settings */}
      <form onSubmit={handleSaveSettings} className="bg-white border border-slate-200 rounded-xl p-5 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-slate-100 pb-3">
          <div>
            <h2 className="font-display text-base font-semibold text-slate-900">
              Auto-Promo Footer & CTA Injection
            </h2>
            <p className="text-xs text-slate-500">
              Automatically attach a target group/channel invite link and inline button to every automated RSS match post.
            </p>
          </div>
          <label className="inline-flex items-center gap-2 text-xs font-medium text-slate-800 cursor-pointer shrink-0">
            <input
              type="checkbox"
              checked={globalSettings.globalPromoEnabled}
              onChange={(e) => setGlobalSettings({ ...globalSettings, globalPromoEnabled: e.target.checked })}
              className="rounded border-slate-300 text-teal-700 focus:ring-teal-600"
            />
            Enable Global Auto-Promo
          </label>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Target Group / Channel Name</label>
            <input
              type="text"
              value={globalSettings.targetChannelName}
              onChange={(e) => setGlobalSettings({ ...globalSettings, targetChannelName: e.target.value })}
              className="w-full px-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-lg"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Target Invite Link</label>
            <input
              type="url"
              value={globalSettings.targetInviteLink}
              onChange={(e) => setGlobalSettings({ ...globalSettings, targetInviteLink: e.target.value })}
              placeholder="https://t.me/+..."
              className="w-full px-3 py-2 font-mono text-xs bg-slate-50 border border-slate-200 rounded-lg"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Inline Button Label</label>
            <input
              type="text"
              value={globalSettings.promoButtonLabel}
              onChange={(e) => setGlobalSettings({ ...globalSettings, promoButtonLabel: e.target.value })}
              className="w-full px-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-lg"
            />
          </div>
        </div>

        <div>
          <label className="block text-xs font-medium text-slate-700 mb-1">HTML Footer Appended to Match Captions</label>
          <textarea
            rows={2}
            value={globalSettings.promoFooterHtml}
            onChange={(e) => setGlobalSettings({ ...globalSettings, promoFooterHtml: e.target.value })}
            className="w-full p-2.5 font-mono text-xs bg-slate-50 border border-slate-200 rounded-lg"
          />
        </div>

        <div className="flex items-center justify-between">
          <p className="text-xs text-emerald-700 font-medium">{settingsMsg}</p>
          <button
            type="submit"
            disabled={savingSettings}
            className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-medium text-white bg-slate-900 rounded-lg hover:bg-slate-800 whitespace-nowrap shrink-0"
          >
            <Save className="w-3.5 h-3.5" />
            {savingSettings ? 'Saving...' : 'Save Growth Rules'}
          </button>
        </div>
      </form>

      {/* Cross-Channel Growth Campaign Builder & Active Campaigns */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-6 items-start">
        <form onSubmit={handleCreateCampaign} className="xl:col-span-5 bg-white border border-slate-200 rounded-xl p-5 space-y-4">
          <div className="border-b border-slate-100 pb-3">
            <h3 className="font-display text-base font-semibold text-slate-900">Create Cross-Promo Campaign</h3>
            <p className="text-xs text-slate-500">Blast pinned growth invites across high-traffic match channels</p>
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Campaign Title</label>
            <input
              type="text"
              required
              value={campName}
              onChange={(e) => setCampName(e.target.value)}
              placeholder="Cricket Final Backup Channel Push"
              className="w-full px-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-lg"
            />
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">Target Group / Channel</label>
              <input
                type="text"
                value={campTargetName}
                onChange={(e) => setCampTargetName(e.target.value)}
                className="w-full px-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-lg"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">CTA Button Text</label>
              <input
                type="text"
                value={campButtonLabel}
                onChange={(e) => setCampButtonLabel(e.target.value)}
                className="w-full px-3 py-2 text-xs bg-slate-50 border border-slate-200 rounded-lg"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Target Invite Link</label>
            <input
              type="url"
              required
              value={campInviteLink}
              onChange={(e) => setCampInviteLink(e.target.value)}
              className="w-full px-3 py-2 font-mono text-xs bg-slate-50 border border-slate-200 rounded-lg"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Promo Message (HTML)</label>
            <textarea
              rows={4}
              required
              value={campMessage}
              onChange={(e) => setCampMessage(e.target.value)}
              className="w-full p-2.5 font-mono text-xs bg-slate-50 border border-slate-200 rounded-lg"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Banner Image URL (Optional)</label>
            <input
              type="text"
              value={campImageUrl}
              onChange={(e) => setCampImageUrl(e.target.value)}
              className="w-full px-3 py-2 font-mono text-xs bg-slate-50 border border-slate-200 rounded-lg"
            />
          </div>

          {channels.length > 0 && (
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1.5">Broadcast Source Channels</label>
              <div className="flex flex-wrap gap-2">
                {channels.map((ch) => {
                  const active = campSourceIds.includes(ch.id);
                  return (
                    <button
                      key={ch.id}
                      type="button"
                      onClick={() =>
                        setCampSourceIds((prev) =>
                          prev.includes(ch.id) ? prev.filter((i) => i !== ch.id) : [...prev, ch.id]
                        )
                      }
                      className={`px-2.5 py-1.5 text-xs rounded-md border transition-colors ${
                        active
                          ? 'bg-slate-900 text-white border-slate-900'
                          : 'bg-white text-slate-600 border-slate-200'
                      }`}
                    >
                      {ch.name}
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          <div className="flex items-center justify-between pt-2">
            <label className="inline-flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
              <input
                type="checkbox"
                checked={campPin}
                onChange={(e) => setCampPin(e.target.checked)}
                className="rounded border-slate-300 text-teal-700"
              />
              <Pin className="w-3.5 h-3.5 text-slate-400" />
              Pin promo in channels
            </label>
            <button
              type="submit"
              disabled={creatingCamp}
              className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-medium text-white bg-slate-900 rounded-lg hover:bg-slate-800 disabled:opacity-60 whitespace-nowrap"
            >
              {creatingCamp ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Plus className="w-3.5 h-3.5" />}
              {creatingCamp ? 'Saving...' : 'Save Campaign'}
            </button>
          </div>
        </form>

        {/* Active Campaigns List */}
        <div className="xl:col-span-7 space-y-4">
          {runStatus && (
            <div
              className={`p-3 rounded-lg text-xs font-medium border ${
                runStatus.ok
                  ? 'bg-emerald-50 text-emerald-800 border-emerald-200'
                  : 'bg-red-50 text-red-800 border-red-200'
              }`}
            >
              {runStatus.text}
            </div>
          )}

          <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
            <div className="px-5 py-4 border-b border-slate-200 flex items-center justify-between">
              <h3 className="font-display text-sm font-semibold text-slate-900">
                Cross-Promotion Campaigns ({campaigns.length})
              </h3>
            </div>

            {campaigns.length === 0 ? (
              <div className="p-8 text-center space-y-3">
                <Megaphone className="w-6 h-6 text-slate-400 mx-auto" />
                <p className="text-xs text-slate-500 max-w-sm mx-auto">
                  Create a cross-promo campaign to funnel viewers from your match channels into your secondary groups or VIP channels.
                </p>
              </div>
            ) : (
              <div className="divide-y divide-slate-100">
                {campaigns.map((camp) => (
                  <div key={camp.id} className="p-4 flex flex-col sm:flex-row gap-4 justify-between">
                    <div className="flex gap-3.5 min-w-0">
                      <MatchThumbnail
                        src={camp.imageUrl}
                        alt={camp.name}
                        category="Promo"
                        className="w-24 h-16 rounded-lg shrink-0"
                      />
                      <div className="min-w-0 space-y-1">
                        <p className="font-display text-sm font-semibold text-slate-900 truncate">
                          {camp.name}
                        </p>
                        <div className="flex items-center flex-wrap gap-1.5 text-xs text-slate-500">
                          <span>Target: {camp.targetChannelName}</span>
                          <span aria-hidden="true">·</span>
                          <span className="font-mono tabular-nums">{camp.totalDeliveries} deliveries</span>
                          {camp.lastRunAt && (
                            <>
                              <span aria-hidden="true">·</span>
                              <span className="font-mono">{camp.lastRunAt}</span>
                            </>
                          )}
                        </div>
                        <a
                          href={camp.targetInviteLink}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 font-mono text-[11px] text-teal-700 hover:underline truncate max-w-xs"
                        >
                          {camp.targetInviteLink}
                          <ArrowUpRight className="w-3 h-3 shrink-0" />
                        </a>
                      </div>
                    </div>

                    <div className="flex items-center gap-2 shrink-0 self-start sm:self-center">
                      <button
                        type="button"
                        onClick={() => handleLaunch(camp.id)}
                        disabled={!hasBotToken || runningId === camp.id}
                        className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-medium text-white bg-teal-700 hover:bg-teal-800 disabled:opacity-50 rounded-lg whitespace-nowrap"
                      >
                        {runningId === camp.id ? (
                          <Loader2 className="w-3.5 h-3.5 animate-spin" />
                        ) : (
                          <Rocket className="w-3.5 h-3.5" />
                        )}
                        {runningId === camp.id ? 'Sending...' : 'Launch Blast'}
                      </button>
                      <button
                        type="button"
                        onClick={() => handleDeleteCamp(camp.id)}
                        disabled={deletingId === camp.id}
                        aria-label={`Delete ${camp.name}`}
                        className="p-2 text-slate-400 hover:text-red-600 border border-slate-200 rounded-lg disabled:opacity-50"
                      >
                        {deletingId === camp.id ? (
                          <Loader2 className="w-3.5 h-3.5 animate-spin text-teal-700" />
                        ) : (
                          <Trash2 className="w-3.5 h-3.5" />
                        )}
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
