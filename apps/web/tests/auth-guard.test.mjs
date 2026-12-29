import test from 'node:test'
import assert from 'node:assert/strict'

import { DEFAULT_RETURN_PATH, safeReturnPath } from '../src/lib/auth/return-path.ts'
import { isEmailShaped, signInFailureMessage } from '../app/sign-in/form-state.ts'
import { DESTINATIONS, filterDestinations, isCurrent } from '../src/components/shell/destinations.ts'
import { SESSION_CHANNEL_KEY, sessionSignalOf } from '../src/components/shell/session-channel.ts'

test('the return path allowlist keeps only implemented destinations', () => {
  assert.equal(safeReturnPath('/workspace'), '/workspace')
  assert.equal(safeReturnPath('/workspace?tab=recent'), '/workspace?tab=recent')
  assert.equal(safeReturnPath('/workspace/'), '/workspace/')
  assert.equal(safeReturnPath('  /workspace  '), '/workspace')
  assert.equal(safeReturnPath('/workspace#top'), '/workspace#top')
})

test('open-redirect and traversal inputs fall back to the default', () => {
  const rejected = [
    'https://example.test/workspace',
    'http://127.0.0.1:3000/workspace',
    '//example.test/workspace',
    '/\\example.test',
    'javascript:alert(1)',
    'workspace',
    '',
    '   ',
    '/sign-in',
    '/gallery',
    '/workspace/../../sign-in',
    '/workspace/./admin',
    '/workspace%2f..%2fadmin',
    '/workspace%00',
    '/workspace\r\nLocation: https://example.test',
    'user@example.test/workspace',
    `/workspace${'a'.repeat(220)}`,
  ]
  for (const candidate of rejected) {
    assert.equal(safeReturnPath(candidate), DEFAULT_RETURN_PATH, `accepted ${JSON.stringify(candidate)}`)
  }
  assert.equal(safeReturnPath(undefined), DEFAULT_RETURN_PATH)
  assert.equal(safeReturnPath(null), DEFAULT_RETURN_PATH)
})

test('auth failures never enumerate accounts and stay actionable', () => {
  assert.equal(signInFailureMessage('invalid_credentials', 400), 'Email or password is incorrect.')
  assert.equal(signInFailureMessage('user_not_found', 400), 'Email or password is incorrect.')
  assert.match(signInFailureMessage('over_request_rate_limit', 429), /Wait a moment/)
  assert.match(signInFailureMessage(undefined, 0), /unavailable/)
  assert.match(signInFailureMessage('email_not_confirmed', 400), /not confirmed/)
  assert.match(signInFailureMessage(undefined, undefined), /did not complete/)
  assert.equal(isEmailShaped('builder@example.test'), true)
  assert.equal(isEmailShaped('builder@'), false)
  assert.equal(isEmailShaped(`${'a'.repeat(250)}@example.test`), false)
})

test('the command list contains only implemented destinations', () => {
  assert.deepEqual(
    DESTINATIONS.map((destination) => destination.href),
    ['/workspace', '/workspace/import'],
  )
  assert.equal(filterDestinations('workspace').length, 1)
  assert.equal(filterDestinations('work').length, 1)
  assert.equal(filterDestinations('import').length, 1)
  assert.equal(filterDestinations('billing').length, 0)
  assert.equal(filterDestinations('   ').length, DESTINATIONS.length)
  assert.equal(isCurrent('/workspace', '/workspace'), true)
  assert.equal(isCurrent('/workspace', '/workspace/settings'), true)
  assert.equal(isCurrent('/workspace', '/sign-in'), false)
  assert.equal(isCurrent('/workspace', null), false)
})

test('the cross-tab session signal carries no identity', () => {
  assert.equal(SESSION_CHANNEL_KEY, 'flowforge.session')
  assert.deepEqual(sessionSignalOf(JSON.stringify({ type: 'signed-out', at: 10 })), {
    type: 'signed-out',
    at: 10,
  })
  assert.equal(sessionSignalOf(JSON.stringify({ type: 'signed-out' })), null)
  assert.equal(sessionSignalOf(JSON.stringify({ type: 'signed-in', at: 10 })), null)
  assert.equal(sessionSignalOf('not json'), null)
  assert.equal(sessionSignalOf(null), null)
  assert.doesNotMatch(JSON.stringify(sessionSignalOf(JSON.stringify({ type: 'signed-out', at: 1 }))), /token|email|user/i)
})
