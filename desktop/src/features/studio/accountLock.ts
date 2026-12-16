// Plain texts for the license lock screen and the offline banner. No React, so tests run in node.
import type { AccountStatus } from '../../services/studio'

/** What the server sends as grace_hours for "until the license expiry date" (backend identity.py). */
export const UNTIL_EXPIRY_HOURS = 87600

/** Locks that only need the server to be reachable again: the Core retries by itself and the app reopens. */
const CONNECTION_REASONS = new Set(['OFFLINE_GRACE_EXPIRED', 'LICENSE_UNCHECKED'])

export function isConnectionLock(account: Pick<AccountStatus, 'state' | 'reason' | 'activated'>): boolean {
  return account.state === 'locked' && account.activated && CONNECTION_REASONS.has(account.reason ?? '')
}

/** The customer's offline limit as words ("3 ngày", "36 giờ", "đến ngày hết hạn license"), or null if unknown. */
export function offlineLimitLabel(hours: number | null | undefined): string | null {
  if (typeof hours !== 'number' || !Number.isFinite(hours) || hours <= 0) return null
  if (hours >= UNTIL_EXPIRY_HOURS) return 'đến ngày hết hạn license'
  const whole = Math.floor(hours)
  return whole % 24 === 0 ? `${whole / 24} ngày` : `${whole} giờ`
}

/** While offline: the time the app stays open until, or null when there is no date worth showing
 * (offline "until expiry" on a license without an expiry date is ten years away). */
export function offlineUntil(account: Pick<AccountStatus, 'state' | 'grace_until'>, now = Date.now()): string | null {
  if (account.state !== 'offline' || !account.grace_until) return null
  const until = Date.parse(account.grace_until)
  if (Number.isNaN(until) || until - now > 5 * 365 * 86_400_000) return null
  return account.grace_until
}

/** Body of the "not connected to the Sarae server" banner. */
export function offlineBannerText(account: Pick<AccountStatus, 'state' | 'grace_until' | 'grace_hours'>,
  formatDateTime: (value: string) => string, now = Date.now()): string {
  const until = offlineUntil(account, now)
  const limit = offlineLimitLabel(account.grace_hours)
  const live = 'Phiên LIVE đang phát không bị cắt.'
  if (!until) return `Studio vẫn dùng được bình thường; kết nối mạng lại khi có thể. ${live}`
  return `Studio vẫn dùng được đến ${formatDateTime(until)}${limit ? ` (dùng offline tối đa ${limit})` : ''}. `
    + `Quá thời điểm đó Studio tạm khóa cho đến khi kết nối lại, không cần mã kích hoạt mới. ${live}`
}
