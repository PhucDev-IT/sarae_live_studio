// Plain labels for the "Điện thoại" page (Android Live Studio phones over Studio Link). No React, so tests run in node.

export type Tone = 'success' | 'warning' | 'danger' | 'neutral'

/** The phone's health (`healthy` | `degraded` | `error`, or `{state}`) as a short label and tag tone. */
export function healthLabel(health: string | { state?: string } | null | undefined): [string, Tone] {
  const state = (typeof health === 'string' ? health : health?.state ?? '').toLowerCase()
  if (state === 'healthy') return ['Ổn định', 'success']
  if (state === 'degraded') return ['Chạy chưa ổn', 'warning']
  if (state === 'error') return ['Có lỗi', 'danger']
  return ['Chưa rõ', 'neutral']
}

/** "vừa xong", "5 phút trước", "2 giờ trước", or the date. */
export function lastSeenLabel(iso: string | null | undefined, now = Date.now()): string {
  if (!iso) return 'chưa thấy'
  const time = Date.parse(iso)
  if (Number.isNaN(time)) return 'chưa thấy'
  const seconds = Math.max(0, Math.round((now - time) / 1000))
  if (seconds < 60) return 'vừa xong'
  if (seconds < 3600) return `${Math.floor(seconds / 60)} phút trước`
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} giờ trước`
  const date = new Date(time)
  return `${date.getDate()}/${date.getMonth() + 1}/${date.getFullYear()}`
}

/** Seconds left until an invite expires (never below 0). */
export function secondsLeft(expiresAt: string, now = Date.now()): number {
  const time = Date.parse(expiresAt)
  return Number.isNaN(time) ? 0 : Math.max(0, Math.ceil((time - now) / 1000))
}

/** 125 → "2:05". */
export function countdown(seconds: number): string {
  const safe = Math.max(0, Math.floor(seconds))
  return `${Math.floor(safe / 60)}:${String(safe % 60).padStart(2, '0')}`
}

/** The server's error in status, which may be a plain message or `{code, message}`. */
export function statusError(error: string | { code?: string; message?: string } | null | undefined): string {
  if (!error) return ''
  return typeof error === 'string' ? error : error.message || error.code || ''
}

/** The address phones connect to, e.g. "192.168.1.5:8453" from "wss://192.168.1.5:8453/studio-link/v1". */
export function linkAddress(url: string | null | undefined): string {
  if (!url) return ''
  try { return new URL(url).host } catch { return url }
}
