import {
  Activity,
  Bot,
  Menu,
  Radio,
  Send,
  TrendingUp,
  Tv,
  X,
} from 'lucide-react';

export type NavTab = 'matches' | 'composer' | 'channels' | 'growth' | 'bot';

interface SidebarProps {
  activeTab: NavTab;
  onSelectTab: (tab: NavTab) => void;
  counts: {
    live: number;
    upcoming: number;
    channels: number;
    campaigns: number;
  };
  botConnected: boolean;
  botUsername: string;
  autoPostEnabled: boolean;
  mobileOpen: boolean;
  onCloseMobile: () => void;
}

const NAV_ITEMS: Array<{ id: NavTab; label: string; icon: typeof Radio }> = [
  { id: 'matches', label: 'Matches & Search', icon: Activity },
  { id: 'composer', label: 'Post to Channel', icon: Send },
  { id: 'channels', label: 'Channels & Groups', icon: Tv },
  { id: 'growth', label: 'Growth Engine', icon: TrendingUp },
  { id: 'bot', label: 'Bot & Requirements', icon: Bot },
];

export function Sidebar({
  activeTab,
  onSelectTab,
  counts,
  botConnected,
  botUsername,
  autoPostEnabled,
  mobileOpen,
  onCloseMobile,
}: SidebarProps) {
  const navContent = (
    <div className="flex flex-col h-full bg-white border-r border-slate-200 w-64">
      <div className="h-16 px-5 flex items-center justify-between border-b border-slate-200 shrink-0">
        <span className="font-display text-lg font-bold tracking-tight text-slate-900 whitespace-nowrap">
          RebornLive Console
        </span>
        <button
          type="button"
          onClick={onCloseMobile}
          aria-label="Close navigation"
          className="lg:hidden p-1.5 text-slate-500 hover:text-slate-900 rounded-md"
        >
          <X className="w-5 h-5" />
        </button>
      </div>

      <nav className="flex-1 px-3 py-4 space-y-1 overflow-y-auto" aria-label="Main navigation">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const active = activeTab === item.id;
          let countText = '';
          if (item.id === 'matches') countText = `${counts.live}/${counts.upcoming}`;
          if (item.id === 'channels') countText = `${counts.channels}`;
          if (item.id === 'growth') countText = `${counts.campaigns}`;

          return (
            <button
              key={item.id}
              type="button"
              onClick={() => {
                onSelectTab(item.id);
                onCloseMobile();
              }}
              className={`w-full flex items-center justify-between px-3 py-2.5 text-sm font-medium rounded-lg transition-colors whitespace-nowrap shrink-0 ${
                active
                  ? 'bg-slate-900 text-white'
                  : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
              }`}
            >
              <span className="flex items-center gap-2.5 truncate">
                <Icon className={`w-4 h-4 shrink-0 ${active ? 'text-teal-300' : 'text-slate-400'}`} />
                <span className="truncate">{item.label}</span>
              </span>
              {countText && (
                <span
                  className={`font-mono text-xs tabular-nums ${
                    active ? 'text-slate-300' : 'text-slate-400'
                  }`}
                >
                  {countText}
                </span>
              )}
            </button>
          );
        })}
      </nav>

      <div className="p-4 border-t border-slate-200 space-y-2 text-xs text-slate-600">
        <div className="flex items-center justify-between">
          <span className="text-slate-500">Telegram Bot</span>
          <span className={`font-medium ${botConnected ? 'text-emerald-700' : 'text-amber-700'}`}>
            {botConnected ? `@${botUsername || 'Connected'}` : 'Not configured'}
          </span>
        </div>
        <div className="flex items-center justify-between">
          <span className="text-slate-500">Auto-Poster</span>
          <span className={`font-mono tabular-nums ${autoPostEnabled ? 'text-teal-700 font-medium' : 'text-slate-500'}`}>
            {autoPostEnabled ? 'Enabled' : 'Paused'}
          </span>
        </div>
      </div>
    </div>
  );

  return (
    <>
      <aside className="hidden lg:block shrink-0">{navContent}</aside>
      {mobileOpen && (
        <div className="fixed inset-0 z-40 lg:hidden flex">
          <div className="fixed inset-0 bg-slate-900/40" onClick={onCloseMobile} />
          <div className="relative z-50">{navContent}</div>
        </div>
      )}
    </>
  );
}

export function MobileMenuButton({ onClick }: { onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label="Open navigation"
      className="lg:hidden p-2 -ml-1 text-slate-600 hover:text-slate-900 rounded-md"
    >
      <Menu className="w-5 h-5" />
    </button>
  );
}
