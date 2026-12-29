/**
 * Typed client and public/server config checks for B03.
 *
 * The tests run against a real loopback HTTP server, so timeout, cancellation,
 * envelope parsing and non-JSON responses are exercised over the wire rather
 * than mocked away.
 */
import assert from 'node:assert/strict'
import http from 'node:http'
import test, { after, before } from 'node:test'
import { ApiClientError, createApiClient } from '../packages/contracts/src/client.ts'
import {
  assertLoopbackBaseUrl,
  publicApiConfig,
  serverApiBaseUrl,
  serverAuthorizationHeaders,
} from '../packages/contracts/src/config.ts'

let server
let base

before(async () => {
  server = http.createServer((request, response) => {
    const url = new URL(request.url ?? '/', 'http://127.0.0.1')
    const json = (status, payload, headers = {}) => {
      response.writeHead(status, { 'content-type': 'application/json', ...headers })
      response.end(JSON.stringify(payload))
    }
    if (url.pathname === '/internal/health/live') {
      return json(200, { status: 'ok', service: 'flowforge-api', version: '0.1.0', request_id: 'rid-ok-0001' }, { 'x-request-id': 'rid-ok-0001' })
    }
    if (url.pathname === '/down') {
      return json(503, { error: { code: 'database_unavailable', message: 'The local database is not reachable.', field_issues: [] }, request_id: 'rid-down-0001' }, { 'x-request-id': 'rid-down-0001' })
    }
    if (url.pathname === '/validation') {
      return json(422, { error: { code: 'validation_failed', message: 'Request validation failed.', field_issues: [{ field: 'message', code: 'string_too_short', message: 'String should have at least 1 character' }] }, request_id: 'rid-val-0001' })
    }
    if (url.pathname === '/slow') {
      setTimeout(() => json(200, { status: 'ready', database: 'ok', service: 'flowforge-api', version: '0.1.0', request_id: 'rid-slow-0001' }), 400)
      return
    }
    if (url.pathname === '/hang') return
    if (url.pathname === '/text') {
      response.writeHead(200, { 'content-type': 'text/plain' })
      response.end('hello')
      return
    }
    if (url.pathname === '/plain-error') {
      response.writeHead(500, { 'content-type': 'text/plain' })
      response.end('boom')
      return
    }
    response.writeHead(404)
    response.end()
  })
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))
  const address = server.address()
  if (address === null || typeof address === 'string') throw new Error('the test server did not bind a TCP port')
  base = `http://127.0.0.1:${address.port}`
})

after(() => new Promise((resolve) => server.close(resolve)))

test('live parses the typed success envelope', async () => {
  const client = createApiClient({ baseUrl: base, timeoutMs: 2000 })
  const live = await client.live()
  assert.equal(live.status, 'ok')
  assert.equal(live.service, 'flowforge-api')
  assert.equal(live.request_id, 'rid-ok-0001')
})

test('a non-2xx response becomes a typed error with envelope details', async () => {
  const client = createApiClient({ baseUrl: base, timeoutMs: 2000 })
  await assert.rejects(client.request('/down'), (error) => {
    assert.ok(error instanceof ApiClientError)
    assert.equal(error.code, 'database_unavailable')
    assert.equal(error.status, 503)
    assert.equal(error.requestId, 'rid-down-0001')
    return true
  })
})

test('field issues survive parsing', async () => {
  const client = createApiClient({ baseUrl: base, timeoutMs: 2000 })
  await assert.rejects(client.request('/validation'), (error) => {
    assert.ok(error instanceof ApiClientError)
    assert.equal(error.code, 'validation_failed')
    assert.equal(error.fieldIssues.length, 1)
    assert.equal(error.fieldIssues[0]?.field, 'message')
    return true
  })
})

test('a slow response is aborted as a timeout', async () => {
  const client = createApiClient({ baseUrl: base, timeoutMs: 100 })
  await assert.rejects(client.request('/slow'), (error) => {
    assert.ok(error instanceof ApiClientError)
    assert.equal(error.code, 'timeout')
    assert.equal(error.status, 0)
    return true
  })
})

test('a caller abort propagates unchanged', async () => {
  const client = createApiClient({ baseUrl: base, timeoutMs: 5000 })
  const controller = new AbortController()
  const pending = client.request('/hang', { signal: controller.signal })
  setTimeout(() => controller.abort(), 50)
  await assert.rejects(pending, (error) => {
    assert.ok(!(error instanceof ApiClientError), 'caller cancellation must not be rewritten')
    assert.equal(error.name, 'AbortError')
    return true
  })
})

test('a non-JSON success is an invalid response, not a crash', async () => {
  const client = createApiClient({ baseUrl: base, timeoutMs: 2000 })
  await assert.rejects(client.request('/text'), (error) => {
    assert.ok(error instanceof ApiClientError)
    assert.equal(error.code, 'invalid_response')
    return true
  })
})

test('a failure without an envelope is a plain http error', async () => {
  const client = createApiClient({ baseUrl: base, timeoutMs: 2000 })
  await assert.rejects(client.request('/plain-error'), (error) => {
    assert.ok(error instanceof ApiClientError)
    assert.equal(error.code, 'http_error')
    assert.equal(error.status, 500)
    return true
  })
})

test('public config reads only NEXT_PUBLIC variables', () => {
  const config = publicApiConfig({
    NEXT_PUBLIC_API_BASE_URL: 'http://127.0.0.1:9999',
    FF_API_DATABASE_URL: 'postgresql://postgres:db-secret@127.0.0.1:54322/postgres',
    FF_API_SERVICE_TOKEN: 'server-only-token',
  })
  assert.deepEqual(config, { baseUrl: 'http://127.0.0.1:9999', timeoutMs: 15000 })
  const serialized = JSON.stringify(config)
  assert.ok(!serialized.includes('db-secret'))
  assert.ok(!serialized.includes('server-only-token'))
})

test('a public host, path or credential in the base URL is refused', () => {
  assert.throws(() => assertLoopbackBaseUrl('http://example.com'), /127\.0\.0\.1/)
  assert.throws(() => assertLoopbackBaseUrl('http://127.0.0.1:8000/api'), /path, query or fragment/)
  assert.throws(() => assertLoopbackBaseUrl('http://user:pass@127.0.0.1:8000'), /credentials/)
  assert.throws(() => publicApiConfig({ NEXT_PUBLIC_API_TIMEOUT_MS: '5' }), /between 100 and 120000/)
})

test('server readers stay separate and refuse an empty token', () => {
  assert.equal(serverApiBaseUrl({ FF_API_BASE_URL: 'http://127.0.0.1:8123' }), 'http://127.0.0.1:8123')
  assert.throws(() => serverApiBaseUrl({ FF_API_BASE_URL: 'http://0.0.0.0:8123' }), /127\.0\.0\.1/)
  assert.deepEqual(serverAuthorizationHeaders({ bearerToken: 'abc' }), { authorization: 'Bearer abc' })
  assert.throws(() => serverAuthorizationHeaders({ bearerToken: '   ' }), /bearer token is required/)
})
