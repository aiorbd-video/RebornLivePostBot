export type MatchStatus = 'live' | 'upcoming' | 'ended';

export type SportCategory = 'cricket' | 'football' | 'basketball' | 'tennis' | 'motorsport' | 'other';

export interface MatchItem {
  id: string;
  guid: string;
  title: string;
  tournament: string;
  teams: string[];
  category: SportCategory | string;
  status: MatchStatus;
  bdtTime: string;
  isoTime: string;
  thumbnail: string;
  link: string;
  description?: string;
  sourceFeed: string;
  lastSeenAt: string;
  postedAsUpcoming?: boolean;
  postedAsLive?: boolean;
}

export type ChannelRole = 'source' | 'growth_target' | 'both';
export type ChatKind = 'channel' | 'group' | 'supergroup';
export type FeedFilterMode = 'all' | 'live' | 'upcoming';

export interface ChannelConfig {
  id: string;
  name: string;
  chatId: string; // e.g. @rebornlive_main or -1001234567890
  inviteLink: string;
  kind: ChatKind;
  role: ChannelRole;
  enabled: boolean;
  autoPost: boolean;
  feedFilter: FeedFilterMode;
  categoryFilter: string; // 'all' | 'cricket' | 'football' | ...
  attachGrowthPromo: boolean;
  growthTargetChannelId?: string;
  customCtaLabel?: string;
  customCtaUrl?: string;
  memberCount: number;
  initialMemberCount: number;
  lastVerifiedAt?: string;
  verifiedTitle?: string;
  postsSent: number;
  autoDetected?: boolean;
  adminStatus?: 'admin' | 'removed' | 'unknown';
}

export interface GrowthSettings {
  globalPromoEnabled: boolean;
  targetChannelName: string;
  targetInviteLink: string;
  promoButtonLabel: string;
  promoFooterHtml: string;
}

export interface BotSettings {
  hasToken: boolean;
  maskedToken: string;
  botUsername: string;
  botName: string;
  adminChatIds: string;
  rssBaseUrl: string;
  rssAllUrl: string;
  rssLiveUrl: string;
  rssUpcomingUrl: string;
  pollIntervalSec: number;
  autoPostEnabled: boolean;
  useWebviewCard?: boolean;
  postTemplate: string;
  lastSyncAt?: string;
  lastSyncStatus?: 'ok' | 'html_fallback' | 'error';
  lastSyncMessage?: string;
}

export interface PostLogEntry {
  id: string;
  timestamp: string;
  channelId: string;
  channelName: string;
  chatId: string;
  matchId?: string;
  title: string;
  kind: 'match_auto' | 'match_manual' | 'growth_promo' | 'custom_broadcast';
  status: 'sent' | 'failed';
  telegramMessageId?: number;
  error?: string;
}

export interface GrowthCampaign {
  id: string;
  name: string;
  targetChannelName: string;
  targetInviteLink: string;
  buttonLabel: string;
  messageHtml: string;
  imageUrl?: string;
  sourceChannelIds: string[];
  pinMessage: boolean;
  createdAt: string;
  lastRunAt?: string;
  totalDeliveries: number;
}

export interface FeedDiagnostic {
  url: string;
  label: string;
  ok: boolean;
  contentType: string;
  itemCount: number;
  statusCode: number;
  warning?: string;
  checkedAt: string;
}

export interface DashboardSnapshot {
  bot: BotSettings;
  growth: GrowthSettings;
  matches: MatchItem[];
  channels: ChannelConfig[];
  campaigns: GrowthCampaign[];
  logs: PostLogEntry[];
  diagnostics: FeedDiagnostic[];
}
