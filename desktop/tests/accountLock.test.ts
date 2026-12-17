import { test } from 'node:test'
import assert from 'node:assert/strict'
import { isConnectionLock, offlineBannerText, offlineLimitLabel, offlineUntil } from '../src/features/studio/accountLock.ts'

const NOW = Date.parse('2026-12-16T10:00:00Z')
const iso = (hours: number) => new Date(NOW + hours * 3_600_000).toISOString()
const plain = (value: string) => value.slice(0, 16)

test('only connection locks of an activated machine read as "reconnect"', () => {
  assert.equal(isConnectionLock({ state: 'locked', reason: 'OFFLINE_GRACE_EXPIRED', activated: true }), true)
  assert.equal(isConnectionLock({ state: 'locked', reason: 'LICENSE_UNCHECKED', activated: true }), true)
  assert.equal(isConnectionLock({ state: 'locked', reason: 'LICENSE_EXPIRED', activated: true }), false)
  assert.equal(isConnectionLock({ state: 'unactivated', reason: 'AGENT_REVOKED', activated: false }), false)
  assert.equal(isConnectionLock({ state: 'offline', reason: 'SERVER_UNREACHABLE', activated: true }), false)
})

test('offline limit in words', () => {
  assert.equal(offlineLimitLabel(72), '3 ngày')
  assert.equal(offlineLimitLabel(720), '30 ngày')
  assert.equal(offlineLimitLabel(36), '36 giờ')
  assert.equal(offlineLimitLabel(87600), 'đến ngày hết hạn license')
  assert.equal(offlineLimitLabel(undefined), null)
  assert.equal(offlineLimitLabel(0), null)
})

test('banner names the date and the limit, never a fixed 72 hours', () => {
  const text = offlineBannerText({ state: 'offline', grace_until: iso(500), grace_hours: 720 }, plain, NOW)
  assert.match(text, new RegExp(`đến ${plain(iso(500))} \\(dùng offline tối đa 30 ngày\\)`))
  assert.match(text, /không cần mã kích hoạt mới/)
  assert.doesNotMatch(text, /72 giờ/)
  assert.doesNotMatch(offlineBannerText({ state: 'offline', grace_until: iso(10), grace_hours: undefined }, plain, NOW), /tối đa/)
})

test('no date for "until expiry" on a license without an expiry date', () => {
  const account = { state: 'offline' as const, grace_until: iso(87_000), grace_hours: 87600 }
  assert.equal(offlineUntil(account, NOW), null)
  assert.match(offlineBannerText(account, plain, NOW), /vẫn dùng được bình thường/)
  assert.equal(offlineUntil({ state: 'active', grace_until: iso(10) }, NOW), null)
})
