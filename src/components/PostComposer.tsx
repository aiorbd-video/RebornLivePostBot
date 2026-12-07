import { useEffect, useMemo, useState } from 'react';
import { Check, ExternalLink, Loader2, Pin, Send, Sparkles } from 'lucide-react';
import type { ChannelConfig, GrowthSettings, MatchItem, PostLogEntry } from '../types';
import { MatchThumbnail } from './MatchThumbnail';

interface PostComposerProps {
  matches: MatchItem[];
  channels: ChannelConfig[];
  growth: GrowthSettings;
  logs: PostLogEntry[];
  preselectedMatch: MatchItem | null;
  hasBotToken: boolean;
  defaultUseWebviewCard?: boolean;
  onSendPost: (payload: {
    channelIds: string[];
    matchId?: string;
    htmlText: string;
    imageUrl?: string;
    useWebviewCard?: boolean;
    buttons: Array<{ text: string; url: string }>;
    pin: boolean;
    kind: PostLogEntry['kind'];
    title: string;
  }) => Promise<{ ok: boolean; error?: string; sentCount?: number }>;
  onNavigateToBot: () => void;
  onNavigateToChannels: () => void;
}

type PostStyle = 'card' | 'compact' | 'hype';

function getSportEmoji(category: string): string {
  const c = category.toLowerCase();
  if (c.includes('cricket')) return '🏏';
  if (c.includes('football') || c.includes('soccer')) return '⚽';
  if (c.includes('basketball') || c.includes('nba')) return '🏀';
  if (c.includes('tennis')) return '🎾';
  if (c.includes('motor') || c.includes('f1')) return '🏎';
  return '🏆';
}

function formatMatchMessage(
  match: MatchItem,
  growth: GrowthSettings,
  includeGrowth: boolean,
  style: PostStyle = 'card'
): string {
  const icon = getSportEmoji(match.category);
  const statusLine =
    match.status === 'live'
      ? '🔴 <b>LIVE NOW — STREAMING</b>'
      : match.status === 'upcoming'
        ? '⏰ <b>UPCOMING FIXTURE</b>'
        : '🏁 <b>FULL TIME · ENDED</b>';

  let text = '';
  if (style === 'compact') {
    text = `${statusLine}\n${icon} <b>${match.title}</b>\n🏟 ${match.tournament} · <code>${match.bdtTime}</code>\n\n▶️ <a href="${match.link}"><b>Watch Match Live</b></a>`;
  } else if (style === 'hype') {
    text = `🔥 <b>MATCHDAY ALERT</b> · ${statusLine}\n\n${icon} <b>${match.title}</b>\n\n<blockquote>🏆 <b>Event:</b> ${match.tournament}\n🕒 <b>Kickoff (BDT):</b> <code>${match.bdtTime}</code>\n📡 <b>Quality:</b> Full HD · Zero Buffer</blockquote>\n\n👇 <b>Tap below to watch live now!</b>\n▶️ <a href="${match.link}"><b>Open Live Stream</b></a>`;
  } else {
    text = `${statusLine}\n\n${icon} <b>${match.title}</b>\n\n<blockquote>🏆 <b>Tournament:</b> ${match.tournament}\n🎯 <b>Sport:</b> ${match.category.toUpperCase()}\n🕒 <b>BDT Time:</b> <code>${match.bdtTime}</code></blockquote>${match.description ? `\n<i>${match.description.slice(0, 140)}</i>` : ''}\n\n▶️ <a href="${match.link}"><b>Watch Match Live HD</b></a>`;
  }

  if (includeGrowth && growth.globalPromoEnabled && growth.targetInviteLink) {
    text += `\n\n━━━━━━━━━━━━━━━\n📢 <b>Join Backup:</b> <a href="${growth.targetInviteLink}">${growth.targetChannelName}</a>`;
  }
  return text;
}

function renderInlineFormatting(text: string): React.ReactNode[] {
  const tokens = text.split(/(<b>.*?<\/b>|<i>.*?<\/i>|<code>.*?<\/code>|<a\s+href="[^"]+">.*?<\/a>)/gi);
  return tokens.filter(Boolean).map((tok, idx) => {
    const boldMatch = tok.match(/^<b>([\s\S]*)<\/b>$/i);
    if (boldMatch) return <strong key={idx} className="font-semibold text-white">{renderInlineFormatting(boldMatch[1])}</strong>;
    const italicMatch = tok.match(/^<i>([\s\S]*)<\/i>$/i);
    if (italicMatch) return <em key={idx} className="italic text-slate-300">{renderInlineFormatting(italicMatch[1])}</em>;
    const codeMatch = tok.match(/^<code>([\s\S]*)<\/code>$/i);
    if (codeMatch) return <code key={idx} className="font-mono text-[11px] bg-slate-900/80 text-teal-300 px-1 py-0.5 rounded">{codeMatch[1]}</code>;
    const linkMatch = tok.match(/^<a\s+href="([^"]+)">([\s\S]*)<\/a>$/i);
    if (linkMatch) {
      return (
        <span key={idx} className="text-sky-400 underline underline-offset-2">
          {renderInlineFormatting(linkMatch[2])}
        </span>
      );
    }
    return <span key={idx}>{tok.replace(/<[^>]*>/g, '')}</span>;
  });
}

export function PostComposer({
  matches,
  channels,
  growth,
  logs,
  preselectedMatch,
  hasBotToken,
  defaultUseWebviewCard = true,
  onSendPost,
  onNavigateToBot,
  onNavigateToChannels,
}: PostComposerProps) {
  const [selectedMatchId, setSelectedMatchId] = useState<string>(preselectedMatch?.id || matches[0]?.id || 'custom');
  const [postStyle, setPostStyle] = useState<PostStyle>('card');
  const [useWebviewCard, setUseWebviewCard] = useState<boolean>(defaultUseWebviewCard);
  const [selectedChannelIds, setSelectedChannelIds] = useState<string[]>(() =>
    channels.filter((c) => c.enabled).map((c) => c.id)
  );
  const [messageHtml, setMessageHtml] = useState<string>('');
  const [imageUrl, setImageUrl] = useState<string>('');
  const [primaryBtnText, setPrimaryBtnText] = useState('📺 Watch Live Now');
  const [primaryBtnUrl, setPrimaryBtnUrl] = useState('https://rebornlive.pages.dev/');
  const [includeGrowthBtn, setIncludeGrowthBtn] = useState(true);
  const [growthBtnText, setGrowthBtnText] = useState(`🚀 ${growth.promoButtonLabel || 'Join Backup Channel'}`);
  const [growthBtnUrl, setGrowthBtnUrl] = useState(growth.targetInviteLink || '');
  const [pinMessage, setPinMessage] = useState(false);
  const [sending, setSending] = useState(false);
  const [feedback, setFeedback] = useState<{ ok: boolean; text: string } | null>(null);

  const activeMatch = useMemo(
    () => matches.find((m) => m.id === selectedMatchId) || null,
    [matches, selectedMatchId]
  );

  useEffect(() => {
    if (preselectedMatch) {
      setSelectedMatchId(preselectedMatch.id);
      setMessageHtml(formatMatchMessage(preselectedMatch, growth, includeGrowthBtn));
      setImageUrl(preselectedMatch.thumbnail);
      setPrimaryBtnText(preselectedMatch.status === 'live' ? '📺 Watch Live Now' : '📺 Open Match Page');
      setPrimaryBtnUrl(preselectedMatch.link);
    }
  }, [preselectedMatch]);

  useEffect(() => {
    if (selectedChannelIds.length === 0 && channels.length > 0) {
      setSelectedChannelIds(channels.filter((c) => c.enabled).map((c) => c.id));
    }
  }, [channels]);

  useEffect(() => {
    if (!messageHtml && activeMatch) {
      setMessageHtml(formatMatchMessage(activeMatch, growth, includeGrowthBtn));
      setImageUrl(activeMatch.thumbnail);
      setPrimaryBtnUrl(activeMatch.link);
    }
  }, [activeMatch]);

  const handleSelectMatch = (id: string) => {
    setSelectedMatchId(id);
    if (id === 'custom') {
      setImageUrl('/src/assets/images/channel_growth_banner_1796666216345.jpg');
      setMessageHtml(
        `📢 <b>Matchday Broadcast Update</b>\n\nAll live HD sports links are updated for today's fixtures.\n\n▶️ <a href="https://rebornlive.pages.dev/">Open Live Portal</a>`
      );
      return;
    }
    const found = matches.find((m) => m.id === id);
    if (found) {
      setMessageHtml(formatMatchMessage(found, growth, includeGrowthBtn));
      setImageUrl(found.thumbnail);
      setPrimaryBtnText(found.status === 'live' ? '📺 Watch Live Now' : '📺 Open Match Page');
      setPrimaryBtnUrl(found.link);
    }
  };

  const toggleChannel = (id: string) => {
    setSelectedChannelIds((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]
    );
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setFeedback(null);
    if (selectedChannelIds.length === 0) {
      setFeedback({ ok: false, text: 'Select at least one target channel or group.' });
      return;
    }
    setSending(true);
    try {
      const buttons: Array<{ text: string; url: string }> = [];
      if (primaryBtnText.trim() && primaryBtnUrl.trim()) {
        buttons.push({ text: primaryBtnText.trim(), url: primaryBtnUrl.trim() });
      }
      if (includeGrowthBtn && growthBtnText.trim() && growthBtnUrl.trim()) {
        buttons.push({ text: growthBtnText.trim(), url: growthBtnUrl.trim() });
      }

      const result = await onSendPost({
        channelIds: selectedChannelIds,
        matchId: activeMatch?.id,
        htmlText: messageHtml,
        imageUrl: imageUrl.trim() || undefined,
        useWebviewCard: Boolean(activeMatch && useWebviewCard),
        buttons,
        pin: pinMessage,
        kind: activeMatch ? 'match_manual' : 'custom_broadcast',
        title: activeMatch ? activeMatch.title : 'Custom Channel Post',
      });

      if (result.ok) {
        setFeedback({
          ok: true,
          text: `Delivered to ${result.sentCount ?? selectedChannelIds.length} channel(s).`,
        });
      } else {
        setFeedback({ ok: false, text: result.error || 'Failed to send post.' });
      }
    } finally {
      setSending(false);
    }
  };

  // Structured Telegram blocks supporting <blockquote> cards cleanly
  const previewBlocks = useMemo(() => {
    const blocks: Array<{ kind: 'blockquote' | 'line'; lines: string[] }> = [];
    const normalized = messageHtml.replace(/<blockquote>([\s\S]*?)<\/blockquote>/gi, (_, inner) => `\n@@BQ_START@@\n${inner}\n@@BQ_END@@\n`);
    let inBq = false;
    let bqLines: string[] = [];

    for (const line of normalized.split('\n')) {
      if (line === '@@BQ_START@@') {
        inBq = true;
        bqLines = [];
        continue;
      }
      if (line === '@@BQ_END@@') {
        inBq = false;
        blocks.push({ kind: 'blockquote', lines: bqLines });
        continue;
      }
      if (inBq) {
        bqLines.push(line);
      } else {
        blocks.push({ kind: 'line', lines: [line] });
      }
    }
    return blocks;
  }, [messageHtml]);

  return (
    <div className="space-y-6">
      {(!hasBotToken || channels.length === 0) && (
        <div className="bg-amber-50 border border-amber-200 rounded-xl p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="text-xs text-amber-900 space-y-0.5">
            <p className="font-semibold">Setup required for live Telegram delivery</p>
            <p className="text-amber-800">
              {!hasBotToken
                ? 'Add your Telegram Bot Token in Bot & Requirements to enable real sending.'
                : 'Add at least one Telegram channel or group in Channels & Groups.'}
            </p>
          </div>
          <button
            type="button"
            onClick={!hasBotToken ? onNavigateToBot : onNavigateToChannels}
            className="px-3.5 py-2 text-xs font-medium text-amber-950 bg-white border border-amber-300 rounded-lg hover:bg-amber-100 whitespace-nowrap shrink-0 self-start sm:self-auto"
          >
            {!hasBotToken ? 'Configure Bot Token' : 'Add Channel / Group'}
          </button>
        </div>
      )}

      <div className="grid grid-cols-1 xl:grid-cols-12 gap-6 items-start">
        {/* Left Composer Form */}
        <form onSubmit={handleSubmit} className="xl:col-span-7 bg-white border border-slate-200 rounded-xl p-5 space-y-5">
          <div className="flex items-center justify-between border-b border-slate-100 pb-3">
            <div>
              <h2 className="font-display text-base font-semibold text-slate-900">Post Composer</h2>
              <p className="text-xs text-slate-500">Send match alerts or custom promos with thumbnails and CTA buttons</p>
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1.5">Select Match or Custom Mode</label>
            <select
              value={selectedMatchId}
              onChange={(e) => handleSelectMatch(e.target.value)}
              className="w-full px-3 py-2.5 text-sm bg-slate-50 border border-slate-200 rounded-lg text-slate-900 focus:outline-none focus:border-teal-600"
            >
              {matches.map((m) => (
                <option key={m.id} value={m.id}>
                  [{m.status.toUpperCase()}] {m.title} — {m.tournament}
                </option>
              ))}
              <option value="custom">Custom Announcement / Promo Post</option>
            </select>
          </div>

          <div>
            <div className="flex items-center justify-between mb-1.5">
              <label className="text-xs font-medium text-slate-700">Target Channels & Groups</label>
              <div className="flex items-center gap-3 text-xs">
                <button
                  type="button"
                  onClick={() => setSelectedChannelIds(channels.map((c) => c.id))}
                  className="text-teal-700 hover:text-teal-900 font-medium"
                >
                  Select All
                </button>
                <button
                  type="button"
                  onClick={() => setSelectedChannelIds([])}
                  className="text-slate-500 hover:text-slate-800"
                >
                  Clear
                </button>
              </div>
            </div>

            {channels.length === 0 ? (
              <div className="p-4 border border-dashed border-slate-300 rounded-lg text-xs text-slate-500 flex items-center justify-between">
                <span>No channels or groups connected yet.</span>
                <button
                  type="button"
                  onClick={onNavigateToChannels}
                  className="text-teal-700 font-medium hover:underline"
                >
                  Add Channel
                </button>
              </div>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 max-h-44 overflow-y-auto p-0.5">
                {channels.map((ch) => {
                  const selected = selectedChannelIds.includes(ch.id);
                  return (
                    <button
                      key={ch.id}
                      type="button"
                      onClick={() => toggleChannel(ch.id)}
                      className={`flex items-center justify-between px-3 py-2 text-left rounded-lg border text-xs transition-colors ${
                        selected
                          ? 'bg-slate-900 text-white border-slate-900'
                          : 'bg-white text-slate-700 border-slate-200 hover:border-slate-300'
                      }`}
                    >
                      <span className="truncate pr-2">
                        <span className="font-medium block truncate">{ch.name}</span>
                        <span className={`font-mono text-[11px] ${selected ? 'text-slate-300' : 'text-slate-400'}`}>
                          {ch.chatId} · {ch.kind}
                        </span>
                      </span>
                      {selected && <Check className="w-4 h-4 text-teal-300 shrink-0" />}
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          <div>
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 mb-1.5">
              <label className="text-xs font-medium text-slate-700">Telegram HTML Caption</label>
              {activeMatch && (
                <div className="inline-flex items-center gap-1 p-0.5 bg-slate-100 rounded-md">
                  {(
                    [
                      { id: 'card', label: 'Broadcast Card' },
                      { id: 'compact', label: 'Compact' },
                      { id: 'hype', label: 'Matchday Hype' },
                    ] as const
                  ).map((preset) => (
                    <button
                      key={preset.id}
                      type="button"
                      onClick={() => {
                        setPostStyle(preset.id);
                        setMessageHtml(formatMatchMessage(activeMatch, growth, includeGrowthBtn, preset.id));
                      }}
                      className={`px-2.5 py-1 text-[11px] font-medium rounded transition-colors whitespace-nowrap ${
                        postStyle === preset.id
                          ? 'bg-white text-slate-900 shadow-xs'
                          : 'text-slate-600 hover:text-slate-900'
                      }`}
                    >
                      {preset.label}
                    </button>
                  ))}
                </div>
              )}
            </div>
            <textarea
              rows={8}
              required
              value={messageHtml}
              onChange={(e) => setMessageHtml(e.target.value)}
              className="w-full p-3 font-mono text-xs bg-slate-50 border border-slate-200 rounded-lg text-slate-900 focus:outline-none focus:border-teal-600"
            />
          </div>

          <div className="space-y-2.5">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
              <label className="block text-xs font-medium text-slate-700">Thumbnail Image URL or Local Asset</label>
              {activeMatch && (
                <label className="inline-flex items-center gap-2 text-xs font-medium text-teal-800 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={useWebviewCard}
                    onChange={(e) => setUseWebviewCard(e.target.checked)}
                    className="rounded border-slate-300 text-teal-700 focus:ring-teal-600"
                  />
                  Post as Webview Card Image (1200×675 PNG)
                </label>
              )}
            </div>
            <input
              type="text"
              value={imageUrl}
              onChange={(e) => setImageUrl(e.target.value)}
              placeholder="https://... or /src/assets/images/..."
              className="w-full px-3 py-2 font-mono text-xs bg-slate-50 border border-slate-200 rounded-lg"
            />
          </div>

          <div className="space-y-3 pt-2 border-t border-slate-100">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Primary Button Label</label>
                <input
                  type="text"
                  value={primaryBtnText}
                  onChange={(e) => setPrimaryBtnText(e.target.value)}
                  className="w-full px-3 py-2 text-xs border border-slate-200 rounded-lg"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Primary Button URL</label>
                <input
                  type="url"
                  value={primaryBtnUrl}
                  onChange={(e) => setPrimaryBtnUrl(e.target.value)}
                  className="w-full px-3 py-2 font-mono text-xs border border-slate-200 rounded-lg"
                />
              </div>
            </div>

            <div className="flex items-center justify-between pt-1">
              <label className="inline-flex items-center gap-2 text-xs font-medium text-slate-700 cursor-pointer">
                <input
                  type="checkbox"
                  checked={includeGrowthBtn}
                  onChange={(e) => setIncludeGrowthBtn(e.target.checked)}
                  className="rounded border-slate-300 text-teal-700 focus:ring-teal-600"
                />
                Attach Growth Channel / Group CTA Button
              </label>

              <label className="inline-flex items-center gap-2 text-xs font-medium text-slate-700 cursor-pointer">
                <input
                  type="checkbox"
                  checked={pinMessage}
                  onChange={(e) => setPinMessage(e.target.checked)}
                  className="rounded border-slate-300 text-teal-700 focus:ring-teal-600"
                />
                <Pin className="w-3.5 h-3.5 text-slate-400" />
                Pin after sending
              </label>
            </div>

            {includeGrowthBtn && (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-slate-700 mb-1">Growth CTA Button</label>
                  <input
                    type="text"
                    value={growthBtnText}
                    onChange={(e) => setGrowthBtnText(e.target.value)}
                    className="w-full px-3 py-2 text-xs border border-slate-200 rounded-lg"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-700 mb-1">Growth Group/Channel Link</label>
                  <input
                    type="url"
                    value={growthBtnUrl}
                    onChange={(e) => setGrowthBtnUrl(e.target.value)}
                    className="w-full px-3 py-2 font-mono text-xs border border-slate-200 rounded-lg"
                  />
                </div>
              </div>
            )}
          </div>

          {feedback && (
            <div
              className={`p-3 rounded-lg text-xs font-medium border ${
                feedback.ok
                  ? 'bg-emerald-50 text-emerald-800 border-emerald-200'
                  : 'bg-red-50 text-red-800 border-red-200'
              }`}
            >
              {feedback.text}
            </div>
          )}

          <div className="flex items-center justify-end gap-3 pt-2">
            <button
              type="submit"
              disabled={sending || !hasBotToken}
              className="inline-flex items-center gap-2 px-5 py-2.5 text-xs font-semibold text-white bg-teal-700 hover:bg-teal-800 disabled:opacity-50 rounded-lg transition-colors whitespace-nowrap shrink-0"
            >
              {sending ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Send className="w-3.5 h-3.5" />}
              {sending ? 'Rendering & Sending...' : `Send to ${selectedChannelIds.length} Channel(s)`}
            </button>
          </div>
        </form>

        {/* Right Telegram Preview + Recent Delivery Logs */}
        <div className="xl:col-span-5 space-y-6">
          <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 text-white space-y-4">
            <div className="flex items-center justify-between text-xs text-slate-400">
              <span className="font-medium text-slate-200">Telegram Message Preview</span>
              <span className="font-mono">
                {activeMatch && useWebviewCard ? 'Webview Card PNG + HTML' : 'HTML + Inline Keyboard'}
              </span>
            </div>

            <div className="bg-slate-800/90 border border-slate-700/80 rounded-xl overflow-hidden">
              {activeMatch && useWebviewCard ? (
                <MatchThumbnail
                  src={`/api/matches/${activeMatch.id}/card.png?v=${encodeURIComponent(activeMatch.status + activeMatch.bdtTime)}`}
                  alt="Webview Match Card Preview"
                  className="w-full aspect-video"
                />
              ) : (
                imageUrl && <MatchThumbnail src={imageUrl} alt="Telegram Post Thumbnail" className="w-full h-44" />
              )}
              <div className="p-4 space-y-1.5 text-xs leading-relaxed text-slate-100">
                {previewBlocks.map((block, i) =>
                  block.kind === 'blockquote' ? (
                    <div
                      key={i}
                      className="my-1.5 pl-3 pr-2.5 py-2 rounded-r-md bg-teal-950/45 border-l-2 border-teal-400 space-y-0.5 text-slate-200"
                    >
                      {block.lines.map((bqLine, j) => (
                        <p key={j}>{renderInlineFormatting(bqLine)}</p>
                      ))}
                    </div>
                  ) : (
                    <p key={i} className={block.lines[0]?.trim() === '' ? 'h-1.5' : ''}>
                      {renderInlineFormatting(block.lines[0] || '')}
                    </p>
                  )
                )}
              </div>
            </div>

            <div className="space-y-1.5">
              {primaryBtnText && primaryBtnUrl && (
                <div className="w-full py-2 px-3 bg-slate-800 border border-slate-700 rounded-lg text-center text-xs font-medium text-teal-300 flex items-center justify-center gap-1.5">
                  <span>{primaryBtnText}</span>
                  <ExternalLink className="w-3 h-3" />
                </div>
              )}
              {includeGrowthBtn && growthBtnText && growthBtnUrl && (
                <div className="w-full py-2 px-3 bg-slate-800 border border-slate-700 rounded-lg text-center text-xs font-medium text-sky-300 flex items-center justify-center gap-1.5">
                  <Sparkles className="w-3 h-3" />
                  <span>{growthBtnText}</span>
                </div>
              )}
            </div>
          </div>

          <div className="bg-white border border-slate-200 rounded-xl p-5 space-y-3">
            <h3 className="font-display text-sm font-semibold text-slate-900">Recent Delivery History</h3>
            {logs.length === 0 ? (
              <p className="text-xs text-slate-500">No broadcasts sent yet.</p>
            ) : (
              <div className="divide-y divide-slate-100 max-h-64 overflow-y-auto">
                {logs.slice(0, 12).map((log) => (
                  <div key={log.id} className="py-2.5 flex items-start justify-between gap-3 text-xs">
                    <div className="min-w-0">
                      <p className="font-medium text-slate-900 truncate">{log.title}</p>
                      <p className="text-slate-500 truncate">
                        {log.channelName} · <span className="font-mono">{log.timestamp}</span>
                      </p>
                      {log.error && <p className="text-red-600 mt-0.5">{log.error}</p>}
                    </div>
                    <span
                      className={`font-mono text-[11px] font-medium shrink-0 ${
                        log.status === 'sent' ? 'text-emerald-700' : 'text-red-600'
                      }`}
                    >
                      {log.status === 'sent' ? `Sent #${log.telegramMessageId || ''}` : 'Failed'}
                    </span>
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
