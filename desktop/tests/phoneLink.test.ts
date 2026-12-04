import { test } from 'node:test'
import assert from 'node:assert/strict'
import { countdown, healthLabel, lastSeenLabel, linkAddress, secondsLeft, statusError } from '../src/features/studio/phoneLink.ts'

test('health from the phone reads as a short label, as a string or {state}', () => {
  assert.deepEqual(healthLabel('healthy'), ['Ổn định', 'success'])
  assert.deepEqual(healthLabel({ state: 'degraded' }), ['Chạy chưa ổn', 'warning'])
  assert.deepEqual(healthLabel('ERROR'), ['Có lỗi', 'danger'])
  assert.deepEqual(healthLabel(null), ['Chưa rõ', 'neutral'])
})

test('last seen is relative, then a date', () => {
  const now = Date.parse('2026-12-04T10:00:00Z')
  assert.equal(lastSeenLabel(null, now), 'chưa thấy')
  assert.equal(lastSeenLabel('nope', now), 'chưa thấy')
  assert.equal(lastSeenLabel('2026-12-04T09:59:30Z', now), 'vừa xong')
  assert.equal(lastSeenLabel('2026-12-04T09:55:00Z', now), '5 phút trước')
  assert.equal(lastSeenLabel('2026-12-04T07:00:00Z', now), '3 giờ trước')
  assert.match(lastSeenLabel('2026-11-01T10:00:00Z', now), /^\d+\/11\/2026$/)
})

test('invite countdown never goes below zero', () => {
  const now = Date.parse('2026-12-04T10:00:00Z')
  assert.equal(secondsLeft('2026-12-04T10:02:05Z', now), 125)
  assert.equal(countdown(125), '2:05')
  assert.equal(secondsLeft('2026-12-04T09:00:00Z', now), 0)
  assert.equal(secondsLeft('bad', now), 0)
  assert.equal(countdown(-3), '0:00')
})

test('server error and link address for the page', () => {
  assert.equal(statusError(null), '')
  assert.equal(statusError('Cổng 8453 đang bận'), 'Cổng 8453 đang bận')
  assert.equal(statusError({ code: 'port_in_use', message: 'Cổng đang bận' }), 'Cổng đang bận')
  assert.equal(statusError({ code: 'port_in_use' }), 'port_in_use')
  assert.equal(linkAddress('wss://192.168.1.5:8453/studio-link/v1'), '192.168.1.5:8453')
  assert.equal(linkAddress(null), '')
})
