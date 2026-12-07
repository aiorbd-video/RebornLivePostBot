import { useMemo, useState } from 'react';
import {
  CheckCircle2,
  Clock,
  ExternalLink,
  FileCode2,
  Loader2,
  Plus,
  Radio,
  RefreshCw,
  Search,
  Send,
  Trash2,
  X,
} from 'lucide-react';
import type { FeedDiagnostic, MatchItem, MatchStatus } from '../types';
import { MatchThumbnail } from './MatchThumbnail';

interface MatchExplorerProps {
  matches: MatchItem[];
  diagnostics: FeedDiagnostic[];
  lastSyncAt?: string;
  lastSyncMessage?: string;
  lastSyncStatus?: 'ok' | 'html_fallback' | 'error';
  syncing: boolean;
  onSyncRss: () => Promise<void>;
  onPostMatch: (match: MatchItem) => void;
  onUpdateMatchStatus: (id: string, status: MatchStatus) => Promise<void>;
  onDeleteMatch: (id: string) => Promise<void>;
  onCreateMatch: (payload: {
    title: string;
    tournament: string;
    category: string;
    status: MatchStatus;
    link: string;
    thumbnail: string;
    description: string;
  }) => Promise<void>;
  onImportXml: (xml: string) => Promise<void>;
  onResetSample: () => Promise<void>;
}

export function MatchExplorer({
  matches,
  diagnostics,
  lastSyncAt,
  lastSyncMessage,
  lastSyncStatus,
  syncing,
  onSyncRss,
  onPostMatch,
  onUpdateMatchStatus,
  onDeleteMatch,
  onCreateMatch,
  onImportXml,
  onResetSample,
}: MatchExplorerProps) {
  const [searchQuery, setSearchQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<'all' | MatchStatus>('all');
  const [categoryFilter, setCategoryFilter] = useState<string>('all');
  const [showAddModal, setShowAddModal] = useState(false);
  const [showXmlModal, setShowXmlModal] = useState(false);
  const [xmlDraft, setXmlDraft] = useState('');
  const [xmlError, setXmlError] = useState('');
  const [busyMatchId, setBusyMatchId] = useState<string | null>(null);
  const [savingMatch, setSavingMatch] = useState(false);
  const [importingXml, setImportingXml] = useState(false);
  const [resettingSample, setResettingSample] = useState(false);

  const [newTitle, setNewTitle] = useState('');
  const [newTournament, setNewTournament] = useState('');
  const [newCategory, setNewCategory] = useState('cricket');
  const [newStatus, setNewStatus] = useState<MatchStatus>('live');
  const [newLink, setNewLink] = useState('https://rebornlive.pages.dev/');
  const [newThumbnail, setNewThumbnail] = useState('');
  const [newDescription, setNewDescription] = useState('');

  const categories = useMemo(() => {
    const set = new Set<string>(['cricket', 'football']);
    matches.forEach((m) => {
      if (m.category) set.add(m.category.toLowerCase());
    });
    return Array.from(set);
  }, [matches]);

  const counts = useMemo(() => {
    return {
      all: matches.length,
      live: matches.filter((m) => m.status === 'live').length,
      upcoming: matches.filter((m) => m.status === 'upcoming').length,
      ended: matches.filter((m) => m.status === 'ended').length,
    };
  }, [matches]);

  const filteredMatches = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return matches.filter((m) => {
      if (statusFilter !== 'all' && m.status !== statusFilter) return false;
      if (categoryFilter !== 'all' && m.category.toLowerCase() !== categoryFilter.toLowerCase()) return false;
      if (!q) return true;
      return (
        m.title.toLowerCase().includes(q) ||
        m.tournament.toLowerCase().includes(q) ||
        m.category.toLowerCase().includes(q) ||
        m.teams.some((t) => t.toLowerCase().includes(q)) ||
        (m.description || '').toLowerCase().includes(q)
      );
    });
  }, [matches, searchQuery, statusFilter, categoryFilter]);

  const handleAddSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newTitle.trim() || savingMatch) return;
    setSavingMatch(true);
    try {
      await onCreateMatch({
        title: newTitle,
        tournament: newTournament || 'International Series',
        category: newCategory,
        status: newStatus,
        link: newLink,
        thumbnail: newThumbnail,
        description: newDescription,
      });
      setNewTitle('');
      setNewTournament('');
      setNewDescription('');
      setShowAddModal(false);
    } finally {
      setSavingMatch(false);
    }
  };

  const handleXmlSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (importingXml) return;
    setXmlError('');
    setImportingXml(true);
    try {
      await onImportXml(xmlDraft);
      setXmlDraft('');
      setShowXmlModal(false);
    } catch (err) {
      setXmlError(err instanceof Error ? err.message : 'Failed to parse XML');
    } finally {
      setImportingXml(false);
    }
  };

  const handleStatusChange = async (id: string, status: MatchStatus) => {
    setBusyMatchId(id);
    try {
      await onUpdateMatchStatus(id, status);
    } finally {
      setBusyMatchId(null);
    }
  };

  const handleDelete = async (id: string) => {
    setBusyMatchId(id);
    try {
      await onDeleteMatch(id);
    } finally {
      setBusyMatchId(null);
    }
  };

  const handleReset = async () => {
    setResettingSample(true);
    try {
      await onResetSample();
    } finally {
      setResettingSample(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* Top Action & Search Controls */}
      <div className="bg-white border border-slate-200 rounded-xl p-5 space-y-4">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
          <div className="relative flex-1 max-w-xl">
            <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search any match, team name, or tournament (e.g. Bangladesh, Real Madrid, IPL)..."
              className="w-full pl-10 pr-9 py-2.5 text-sm bg-slate-50 border border-slate-200 rounded-lg text-slate-900 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-teal-600/20 focus:border-teal-600"
            />
            {searchQuery && (
              <button
                type="button"
                onClick={() => setSearchQuery('')}
                aria-label="Clear search"
                className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-700 p-1"
              >
                <X className="w-4 h-4" />
              </button>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <button
              type="button"
              onClick={() => setShowXmlModal(true)}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-medium text-slate-700 bg-white border border-slate-200 rounded-lg hover:bg-slate-50 transition-colors whitespace-nowrap shrink-0"
            >
              <FileCode2 className="w-3.5 h-3.5 text-slate-500" />
              Import RSS XML
            </button>
            <button
              type="button"
              onClick={() => setShowAddModal(true)}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-medium text-slate-700 bg-white border border-slate-200 rounded-lg hover:bg-slate-50 transition-colors whitespace-nowrap shrink-0"
            >
              <Plus className="w-3.5 h-3.5 text-slate-500" />
              Add Match
            </button>
            <button
              type="button"
              onClick={onSyncRss}
              disabled={syncing}
              className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-medium text-white bg-slate-900 rounded-lg hover:bg-slate-800 disabled:opacity-60 transition-colors whitespace-nowrap shrink-0"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${syncing ? 'animate-spin' : ''}`} />
              {syncing ? 'Syncing Feeds...' : 'Sync RSS Feeds'}
            </button>
          </div>
        </div>

        {/* Filter Segmented Controls */}
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-3 pt-2 border-t border-slate-100">
          <div className="inline-flex items-center gap-1 p-1 bg-slate-100 rounded-lg self-start overflow-x-auto max-w-full">
            {(
              [
                { id: 'all', label: 'All Matches', count: counts.all },
                { id: 'live', label: 'Live Now', count: counts.live },
                { id: 'upcoming', label: 'Upcoming', count: counts.upcoming },
                { id: 'ended', label: 'Ended', count: counts.ended },
              ] as const
            ).map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => setStatusFilter(tab.id)}
                className={`px-3 py-1.5 text-xs font-medium rounded-md transition-colors whitespace-nowrap shrink-0 ${
                  statusFilter === tab.id
                    ? 'bg-white text-slate-900 shadow-xs'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                {tab.label}{' '}
                <span className="font-mono tabular-nums text-slate-400 ml-1">{tab.count}</span>
              </button>
            ))}
          </div>

          <div className="inline-flex items-center gap-1 p-1 bg-slate-100 rounded-lg self-start overflow-x-auto max-w-full">
            <button
              type="button"
              onClick={() => setCategoryFilter('all')}
              className={`px-3 py-1.5 text-xs font-medium rounded-md transition-colors whitespace-nowrap shrink-0 ${
                categoryFilter === 'all'
                  ? 'bg-white text-slate-900 shadow-xs'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              All Sports
            </button>
            {categories.map((cat) => (
              <button
                key={cat}
                type="button"
                onClick={() => setCategoryFilter(cat)}
                className={`px-3 py-1.5 text-xs font-medium rounded-md capitalize transition-colors whitespace-nowrap shrink-0 ${
                  categoryFilter === cat
                    ? 'bg-white text-slate-900 shadow-xs'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                {cat}
              </button>
            ))}
          </div>
        </div>

        {/* Feed Sync Notice (only when synced or diagnostic exists) */}
        {(lastSyncMessage || diagnostics.length > 0) && (
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 pt-3 border-t border-slate-100 text-xs text-slate-600">
            <div>
              <span className="font-medium text-slate-800">
                {lastSyncStatus === 'ok' ? 'RSS XML Synced' : 'RSS Feed Notice'}:
              </span>{' '}
              <span>{lastSyncMessage}</span>
              {lastSyncAt && (
                <span className="text-slate-400 ml-2 font-mono tabular-nums">({lastSyncAt})</span>
              )}
            </div>
            <button
              type="button"
              onClick={handleReset}
              disabled={resettingSample}
              className="inline-flex items-center gap-1 text-xs font-medium text-teal-700 hover:text-teal-900 underline underline-offset-2 disabled:opacity-50 whitespace-nowrap shrink-0 self-start sm:self-auto"
            >
              {resettingSample && <Loader2 className="w-3 h-3 animate-spin" />}
              {resettingSample ? 'Loading Sample...' : 'Load Sample Schedule'}
            </button>
          </div>
        )}
      </div>

      {/* Match Results Grid */}
      {filteredMatches.length === 0 ? (
        <div className="bg-white border border-slate-200 rounded-xl p-12 text-center space-y-3">
          <p className="text-base font-semibold text-slate-900">No matching fixtures found</p>
          <p className="text-sm text-slate-500 max-w-md mx-auto">
            Try clearing your team or tournament search filter, switching status tabs, or syncing your RSS feeds.
          </p>
          <div className="pt-2 flex items-center justify-center gap-3">
            <button
              type="button"
              onClick={() => {
                setSearchQuery('');
                setStatusFilter('all');
                setCategoryFilter('all');
              }}
              className="px-4 py-2 text-xs font-medium text-slate-700 bg-white border border-slate-200 rounded-lg hover:bg-slate-50"
            >
              Reset Filters
            </button>
            <button
              type="button"
              onClick={() => setShowAddModal(true)}
              className="px-4 py-2 text-xs font-medium text-white bg-slate-900 rounded-lg hover:bg-slate-800"
            >
              Add Match Manually
            </button>
          </div>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-5">
          {filteredMatches.map((match) => {
            const isLive = match.status === 'live';
            const isUpcoming = match.status === 'upcoming';
            const statusText = isLive ? 'LIVE NOW' : isUpcoming ? 'UPCOMING' : 'ENDED';
            const statusColor = isLive
              ? 'text-red-700'
              : isUpcoming
                ? 'text-amber-700'
                : 'text-slate-500';

            return (
              <article
                key={match.id}
                className="bg-white border border-slate-200 rounded-xl overflow-hidden flex flex-col justify-between transition-colors hover:border-slate-300"
              >
                <div>
                  <div className="relative">
                    <MatchThumbnail
                      src={match.thumbnail}
                      alt={match.title}
                      category={match.category}
                      className="w-full h-44"
                    />
                  </div>

                  <div className="p-4 space-y-2.5">
                    {/* Unboxed Metadata with typographic separators (Zero-Pill Discipline) */}
                    <div className="flex items-center flex-wrap gap-1.5 text-xs">
                      <span className={`inline-flex items-center gap-1 font-semibold ${statusColor}`}>
                        {isLive && <Radio className="w-3.5 h-3.5" />}
                        {isUpcoming && <Clock className="w-3.5 h-3.5" />}
                        {!isLive && !isUpcoming && <CheckCircle2 className="w-3.5 h-3.5" />}
                        {statusText}
                      </span>
                      <span aria-hidden="true" className="text-slate-300">·</span>
                      <span className="capitalize text-slate-600 font-medium">{match.category}</span>
                      <span aria-hidden="true" className="text-slate-300">·</span>
                      <span className="text-slate-500 truncate max-w-[180px]">{match.tournament}</span>
                    </div>

                    <h3 className="font-display text-base font-semibold text-slate-900 leading-snug">
                      {match.title}
                    </h3>

                    <p className="font-mono text-xs text-slate-500 tabular-nums">{match.bdtTime}</p>

                    {match.description && (
                      <p className="text-xs text-slate-600 line-clamp-2 leading-relaxed">
                        {match.description}
                      </p>
                    )}
                  </div>
                </div>

                <div className="px-4 py-3 bg-slate-50/70 border-t border-slate-100 flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5">
                    <select
                      aria-label={`Change status for ${match.title}`}
                      value={match.status}
                      disabled={busyMatchId === match.id}
                      onChange={(e) => handleStatusChange(match.id, e.target.value as MatchStatus)}
                      className="text-xs bg-white border border-slate-200 rounded-md px-2 py-1.5 text-slate-700 focus:outline-none focus:border-teal-600 disabled:opacity-50"
                    >
                      <option value="live">Live</option>
                      <option value="upcoming">Upcoming</option>
                      <option value="ended">Ended</option>
                    </select>
                    <a
                      href={match.link}
                      target="_blank"
                      rel="noreferrer"
                      aria-label="Open match link"
                      className="p-1.5 text-slate-500 hover:text-slate-900 bg-white border border-slate-200 rounded-md"
                    >
                      <ExternalLink className="w-3.5 h-3.5" />
                    </a>
                    <button
                      type="button"
                      onClick={() => handleDelete(match.id)}
                      disabled={busyMatchId === match.id}
                      aria-label="Delete match"
                      className="p-1.5 text-slate-400 hover:text-red-600 bg-white border border-slate-200 rounded-md disabled:opacity-50"
                    >
                      {busyMatchId === match.id ? (
                        <Loader2 className="w-3.5 h-3.5 animate-spin text-teal-700" />
                      ) : (
                        <Trash2 className="w-3.5 h-3.5" />
                      )}
                    </button>
                  </div>

                  <button
                    type="button"
                    onClick={() => onPostMatch(match)}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium text-white bg-teal-700 hover:bg-teal-800 rounded-md transition-colors whitespace-nowrap shrink-0"
                  >
                    <Send className="w-3.5 h-3.5" />
                    Post to Channel
                  </button>
                </div>
              </article>
            );
          })}
        </div>
      )}

      {/* Add Match Modal */}
      {showAddModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4">
          <div className="bg-white border border-slate-200 rounded-xl w-full max-w-lg p-6 space-y-4 shadow-lg">
            <div className="flex items-center justify-between">
              <h3 className="font-display text-lg font-semibold text-slate-900">Add Match Entry</h3>
              <button type="button" onClick={() => setShowAddModal(false)} className="text-slate-400 hover:text-slate-700">
                <X className="w-5 h-5" />
              </button>
            </div>
            <form onSubmit={handleAddSubmit} className="space-y-3.5">
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Match Title</label>
                <input
                  type="text"
                  required
                  value={newTitle}
                  onChange={(e) => setNewTitle(e.target.value)}
                  placeholder="Bangladesh vs Sri Lanka — 1st ODI"
                  className="w-full px-3 py-2 text-sm border border-slate-200 rounded-lg focus:outline-none focus:border-teal-600"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-slate-700 mb-1">Tournament</label>
                  <input
                    type="text"
                    value={newTournament}
                    onChange={(e) => setNewTournament(e.target.value)}
                    placeholder="Asia Cup 2026"
                    className="w-full px-3 py-2 text-sm border border-slate-200 rounded-lg focus:outline-none focus:border-teal-600"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-700 mb-1">Sport Category</label>
                  <select
                    value={newCategory}
                    onChange={(e) => setNewCategory(e.target.value)}
                    className="w-full px-3 py-2 text-sm border border-slate-200 rounded-lg bg-white"
                  >
                    <option value="cricket">Cricket</option>
                    <option value="football">Football</option>
                    <option value="basketball">Basketball</option>
                    <option value="tennis">Tennis</option>
                    <option value="motorsport">Motorsport</option>
                  </select>
                </div>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-slate-700 mb-1">Match Status</label>
                  <select
                    value={newStatus}
                    onChange={(e) => setNewStatus(e.target.value as MatchStatus)}
                    className="w-full px-3 py-2 text-sm border border-slate-200 rounded-lg bg-white"
                  >
                    <option value="live">Live Now</option>
                    <option value="upcoming">Upcoming</option>
                    <option value="ended">Ended</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-700 mb-1">Match Link</label>
                  <input
                    type="url"
                    value={newLink}
                    onChange={(e) => setNewLink(e.target.value)}
                    className="w-full px-3 py-2 text-sm border border-slate-200 rounded-lg"
                  />
                </div>
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Thumbnail Image URL (Optional)</label>
                <input
                  type="text"
                  value={newThumbnail}
                  onChange={(e) => setNewThumbnail(e.target.value)}
                  placeholder="https://... (leave blank for sport backdrop)"
                  className="w-full px-3 py-2 text-sm border border-slate-200 rounded-lg"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Notes / Stream Info</label>
                <textarea
                  rows={2}
                  value={newDescription}
                  onChange={(e) => setNewDescription(e.target.value)}
                  className="w-full px-3 py-2 text-sm border border-slate-200 rounded-lg"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setShowAddModal(false)}
                  className="px-4 py-2 text-xs font-medium text-slate-700 border border-slate-200 rounded-lg hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={savingMatch}
                  className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-medium text-white bg-slate-900 rounded-lg hover:bg-slate-800 disabled:opacity-60"
                >
                  {savingMatch && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                  {savingMatch ? 'Saving...' : 'Save Match'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Import Raw RSS XML Modal */}
      {showXmlModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45 p-4">
          <div className="bg-white border border-slate-200 rounded-xl w-full max-w-xl p-6 space-y-4 shadow-lg">
            <div className="flex items-center justify-between">
              <h3 className="font-display text-lg font-semibold text-slate-900">Import RSS 2.0 XML</h3>
              <button type="button" onClick={() => setShowXmlModal(false)} className="text-slate-400 hover:text-slate-700">
                <X className="w-5 h-5" />
              </button>
            </div>
            <p className="text-xs text-slate-600">
              Paste raw XML output from your local dev server or Cloudflare Pages RSS endpoint to parse matches immediately.
            </p>
            <form onSubmit={handleXmlSubmit} className="space-y-3">
              <textarea
                rows={8}
                required
                value={xmlDraft}
                onChange={(e) => setXmlDraft(e.target.value)}
                placeholder="<?xml version=&quot;1.0&quot; encoding=&quot;UTF-8&quot;?><rss version=&quot;2.0&quot;>...</rss>"
                className="w-full p-3 font-mono text-xs border border-slate-200 rounded-lg bg-slate-50 focus:outline-none focus:border-teal-600"
              />
              {xmlError && <p className="text-xs text-red-600">{xmlError}</p>}
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setShowXmlModal(false)}
                  className="px-4 py-2 text-xs font-medium text-slate-700 border border-slate-200 rounded-lg"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={importingXml}
                  className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-medium text-white bg-slate-900 rounded-lg hover:bg-slate-800 disabled:opacity-60"
                >
                  {importingXml && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                  {importingXml ? 'Importing...' : 'Parse & Import'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
