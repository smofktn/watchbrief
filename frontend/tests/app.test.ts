import { afterEach, describe, expect, test, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory } from 'vue-router'
import PrimeVue from 'primevue/config'
import App from '../src/App.vue'
import { createAppRouter } from '../src/router'

const id = '01ARZ3NDEKTSV4RRFFQ69G5FAV'
const otherId = '01ARZ3NDEKTSV4RRFFQ69G5FAW'
const collectionID2 = '01ARZ3NDEKTSV4RRFFQ69G5FAX'
const summary = { id, name: '架空の設定', enabled: false, display_order: 0 }
const collection = { ...summary, version: '1', research_instruction: '', initial_lookback_mode: 'ai', initial_lookback_days: null, schedule: null, targets: [] }
const report = { id, collection_name: '架空レポート', scheduled_at: '2026-01-02T00:00:00Z', generated_at: '2026-01-02T00:00:04Z', body_markdown: '<script>bad()</script><img src=x onerror=bad()>', summary_markdown: '', updates_started_at: '2026-01-01T00:00:00Z', updates_ended_at: '2026-01-02T00:00:02Z' }
const response = (body: unknown, status = 200) => new Response(status === 204 ? null : JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const zeroHomeCounts = { queued: 0, running: 0, succeeded: 0, failed: 0 }
const home = (collections: Array<{ id: string, name: string, latest_report_id: string | null, version?: string, today_job_counts?: typeof zeroHomeCounts }>, as_of_date = '2026-11-27') => response({
  as_of_date,
  collections: collections.map(collection => ({ today_job_counts: zeroHomeCounts, version: '1', ...collection })),
})
const unauthenticated = () => response({ error: { code: 'unauthenticated' } }, 401)
const me = () => response({ login_id: 'fictional_user' })
const deferred = <T>() => {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((done) => { resolve = done })
  return { promise, resolve }
}
let wrapper: VueWrapper | undefined
const start = async (path = '/me', responder: (path: string, options: RequestInit) => Response | Promise<Response> = () => me()) => {
  const fetch = vi.fn((path: string, options: RequestInit) => Promise.resolve(responder(path, options)))
  vi.stubGlobal('fetch', fetch)
  const router = createAppRouter(createMemoryHistory())
  await router.push(path)
  await router.isReady()
  wrapper = mount(App, { attachTo: document.body, global: { plugins: [router, [PrimeVue, { unstyled: true }]] } })
  await flushPromises()
  return { router, fetch, app: wrapper }
}
const click = async (label: string) => {
  const button = wrapper!.findAll('button').find((item) => item.text() === label)
  expect(button, label).toBeDefined()
  await button!.trigger('click')
  await flushPromises()
}
const fillAndSubmit = async () => {
  await wrapper!.get('#login-id').setValue('fictional_user')
  await wrapper!.get('#password').setValue('fictional-password')
  await wrapper!.get('form').trigger('submit')
  await flushPromises()
}
afterEach(() => {
  wrapper?.unmount()
  wrapper = undefined
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

describe('real router and login form', () => {
  test('protected home deep URL restores after login and remains a separate screen from /me', async () => {
    let authenticated = false
    const { app, router, fetch } = await start('/home', path => {
      if (path === '/api/me') { return authenticated ? me() : unauthenticated() }
      if (path === '/api/login') { authenticated = true; return response(null, 204) }
      if (path === '/api/home') { return home([]) }
      return response({ error: { code: 'not_found' } }, 404)
    })
    expect(router.currentRoute.value.fullPath).toBe('/login?return_to=%2Fhome')
    await fillAndSubmit()
    expect(router.currentRoute.value.path).toBe('/home')
    expect(app.text()).toContain('ホーム')
    expect(app.text()).toContain('fictional_user')
    await router.push('/me')
    await flushPromises()
    expect(router.currentRoute.value.path).toBe('/me')
    expect(app.text()).toContain('本人情報')
    expect(fetch.mock.calls.some(([path]) => path === '/api/home')).toBe(true)
  })

  test('protected direct URL logs in and returns to the same resource; all requests use private same-origin policy', async () => {
    let authenticated = false
    const { app, router, fetch } = await start(`/collections/${id}`, (path) => {
      if (path === '/api/me') { return authenticated ? me() : unauthenticated() }
      if (path === '/api/login') { authenticated = true; return response(null, 204) }
      return response(collection)
    })
    expect(router.currentRoute.value.fullPath).toBe(`/login?return_to=%2Fcollections%2F${id}`)
    await fillAndSubmit()
    expect(router.currentRoute.value.path).toBe(`/collections/${id}`)
    expect(app.text()).toContain('架空の設定')
    expect(app.find('#password').exists()).toBe(false)
    for (const [, options] of fetch.mock.calls) {
      expect(options.credentials).toBe('same-origin')
      expect(options.cache).toBe('no-store')
    }
    expect(JSON.parse(fetch.mock.calls.find(([path]) => path === '/api/login')![1].body as string)).toEqual({ login_id: 'fictional_user', password: 'fictional-password' })
  })
  test.each([
    [400, 'invalid_request', 'ログインIDは英数字'],
    [401, 'invalid_credentials', 'ログインIDまたはパスワードが違います'],
    [403, 'csrf_rejected', '送信元を確認できません'],
    [500, 'internal_error', '処理に失敗しました'],
    [200, '', '処理に失敗しました'],
  ])('login %s keeps anonymous form with appropriate feedback', async (status, code, text) => {
    const { app, router } = await start('/login', (path) => path === '/api/me' ? unauthenticated() : response({ error: { code } }, status))
    await fillAndSubmit()
    expect(app.text()).toContain(text)
    expect(router.currentRoute.value.path).toBe('/login')
    expect(app.get('button').attributes('disabled')).toBeUndefined()
  })
  test('network failure differs from credential refusal; duplicate submission is blocked', async () => {
    const pending = deferred<Response>()
    let calls = 0
    const { app } = await start('/login', (path) => {
      if (path === '/api/me') { return unauthenticated() }
      ++calls
      return pending.promise.then(() => { throw new Error('private internal error') })
    })
    await fillAndSubmit()
    await app.get('form').trigger('submit')
    expect(calls).toBe(1)
    expect(app.get('#password').attributes('disabled')).toBeDefined()
    pending.resolve(response(null, 204))
    await flushPromises()
    expect(app.text()).toContain('接続できません')
    expect(app.text()).not.toContain('private internal error')
  })
  test.each(['/missing', '/collections/invalid', '/reports/invalid', '/ME', '/me/'])('unknown route %s has no authentication fetch', async (path) => {
    const { app, fetch } = await start(path)
    expect(app.text()).toContain('ページが見つかりません。')
    expect(fetch).not.toHaveBeenCalled()
    await app.get('a').trigger('click')
    await flushPromises()
    expect(app.text()).toContain('fictional_user')
  })
  test('root canonicalizes; authenticated login return rejects unsafe destination', async () => {
    const { router, app } = await start('/')
    expect(router.currentRoute.value.path).toBe('/me')
    await router.push('/login?return_to=https://example.com&password=hidden#secret')
    await flushPromises()
    expect(router.currentRoute.value.fullPath).toBe('/me')
    expect(app.text()).toContain('fictional_user')
  })
  test('500 on me retains URL and retries; network and malformed success remain errors', async () => {
    let outcome = 0
    const { app, router } = await start('/reports', () => {
      ++outcome
      if (outcome === 1) { return response({}, 500) }
      if (outcome === 2) { throw new Error('network') }
      if (outcome === 3) { return response({ login_id: 'BAD ID' }) }
      return me()
    })
    expect(router.currentRoute.value.path).toBe('/reports')
    expect(app.text()).toContain('処理に失敗しました')
    await click('再試行')
    expect(app.text()).toContain('接続できません')
    await click('再試行')
    expect(app.text()).toContain('処理に失敗しました')
    await router.push('/me')
    await flushPromises()
    expect(app.text()).toContain('fictional_user')
  })
})

describe('home Collection report links', () => {
  test('shows current Collection names in order and links only saved successful Reports', async () => {
    const latestID = otherId
    const historyReport = { ...report, id: latestID, collection_name: '保存時の履歴名' }
    const collections = [
      { id, name: '現在の改名後Collection', latest_report_id: latestID, today_job_counts: { queued: 1, running: 1, succeeded: 2, failed: 1 } },
      { id: collectionID2, name: '未生成Collection', latest_report_id: null },
    ]
    const { app, router, fetch } = await start('/home', path => {
      if (path === '/api/me') { return me() }
      if (path === '/api/home') { return home(collections) }
      if (path === `/api/reports/${latestID}`) { return response(historyReport) }
      return response({ error: { code: 'not_found' } }, 404)
    })
    const homeLinks = app.findAll('main section[aria-labelledby="home-title"] li a')
    expect(app.text()).toContain('現在の改名後Collection')
    expect(app.text()).toContain('未生成Collection')
    expect(app.text()).toContain('まだレポートはありません')
    expect(app.text()).toContain('本日（2026-11-27 JST）：待機中 1件、実行中 1件、成功 2件、失敗 1件')
    expect(app.findAll('main section[aria-labelledby="home-title"] li .home-today-status')).toHaveLength(1)
    expect(app.findAll('main section[aria-labelledby="home-title"] li')[1]?.find('.home-today-status').exists()).toBe(false)
    expect(homeLinks).toHaveLength(1)
    expect(homeLinks[0]!.attributes('href')).toBe(`/reports/${latestID}`)
    await homeLinks[0]!.trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.path).toBe(`/reports/${latestID}`)
    expect(app.text()).toContain('保存時の履歴名')
    expect(fetch.mock.calls.map(([path]) => path)).toContain('/api/home')
  })

  test('updates from the first page and distinguishes an empty Collection list', async () => {
    let reads = 0
    const { app, fetch } = await start('/home', path => {
      if (path === '/api/me') { return me() }
      if (path === '/api/home') {
        reads++
        return home(reads === 1
          ? [{ id, name: '更新前', latest_report_id: otherId, today_job_counts: { queued: 1, running: 0, succeeded: 0, failed: 0 } }]
          : [{ id, name: '更新後', latest_report_id: null, today_job_counts: { queued: 0, running: 0, succeeded: 0, failed: 2 } }])
      }
      return response({ error: { code: 'not_found' } }, 404)
    })
    expect(app.text()).toContain('更新前')
    await click('更新')
    expect(app.text()).not.toContain('更新前')
    expect(app.text()).toContain('更新後')
    expect(app.text()).toContain('失敗 2件')
    expect(app.text()).toContain('まだレポートはありません')
    expect(app.findAll('main section[aria-labelledby="home-title"] a[href^="/reports/"]')).toHaveLength(0)
    expect(fetch.mock.calls.filter(([path]) => path === '/api/home')).toHaveLength(2)
  })

  test('empty Home and failed refresh do not keep old Collection or Report links', async () => {
    let reads = 0
    const { app } = await start('/home', path => {
      if (path === '/api/me') { return me() }
      if (path === '/api/home') {
        reads++
        return reads === 1 ? home([{ id, name: '古いCollection', latest_report_id: otherId }]) : response({ error: { code: 'internal_error' } }, 500)
      }
      return response({ error: { code: 'not_found' } }, 404)
    })
    expect(app.text()).toContain('古いCollection')
    await click('更新')
    expect(app.find('[role=alert]').exists()).toBe(true)
    expect(app.text()).not.toContain('古いCollection')
    expect(app.findAll('main section[aria-labelledby="home-title"] a[href^="/reports/"]')).toHaveLength(0)
  })

  test('empty Home shows a fixed empty Collection message', async () => {
    const { app } = await start('/home', path => path === '/api/me' ? me() : home([]))
    expect(app.text()).toContain('表示できるコレクションはありません')
  })

  test('a delayed old Home response cannot restore data after logout', async () => {
    const oldHome = deferred<Response>()
    const { app, router } = await start('/home', path => {
      if (path === '/api/me') { return me() }
      if (path === '/api/home') { return oldHome.promise }
      if (path === '/api/logout') { return response(null, 204) }
      return response({ error: { code: 'not_found' } }, 404)
    })
    await click('ログアウト')
    expect(router.currentRoute.value.path).toBe('/login')
    oldHome.resolve(home([{ id, name: 'logout後の古いCollection', latest_report_id: otherId }]))
    await flushPromises()
    expect(app.find('#password').exists()).toBe(true)
    expect(app.text()).not.toContain('logout後の古いCollection')
  })

  test('a delayed Home response cannot replace the new response after route and identity recheck', async () => {
    const firstHome = deferred<Response>()
    let homeReads = 0
    let identityReads = 0
    const { app, router } = await start('/home', path => {
      if (path === '/api/me') { identityReads++; return me() }
      if (path === '/api/home') {
        homeReads++
        return homeReads === 1 ? firstHome.promise : home([{ id: collectionID2, name: '新しいHome', latest_report_id: null }])
      }
      if (path === '/api/reports') { return response({ reports: [], next_cursor: null }) }
      return response({ error: { code: 'not_found' } }, 404)
    })
    await router.push('/reports')
    await flushPromises()
    await router.push('/home')
    await flushPromises()
    expect(identityReads).toBeGreaterThanOrEqual(3)
    expect(app.text()).toContain('新しいHome')
    firstHome.resolve(home([{ id, name: '古いHome', latest_report_id: otherId }]))
    await flushPromises()
    expect(app.text()).toContain('新しいHome')
    expect(app.text()).not.toContain('古いHome')
  })

  test('home reorder moves real rows, cancels safely, saves once, and is visible in settings and after reload', async () => {
    const key = '00112233-4455-4677-8899-aabbccddeeff'
    vi.stubGlobal('crypto', { randomUUID: () => key })
    const first = { id, name: 'Collection A', version: '1', latest_report_id: otherId }
    const second = { id: collectionID2, name: 'Collection B', version: '2', latest_report_id: null }
    let order = [first, second]
    const { app, router, fetch } = await start('/home', (path, options) => {
      if (path === '/api/me') { return me() }
      if (path === '/api/home') { return home(order) }
      if (path === '/api/collections/order') {
        const input = JSON.parse(options.body as string) as { expected: Array<{ id: string, version: string }>, ordered_ids: string[] }
        expect(input.expected).toEqual([{ id, version: '1' }, { id: collectionID2, version: '2' }])
        expect(input.ordered_ids).toEqual([collectionID2, id])
        expect(options.method).toBe('PUT')
        expect(new Headers(options.headers).get('Idempotency-Key')).toBe(key)
        order = [second, first]
        return response(null, 204)
      }
      if (path === '/api/collections') {
        return response({ collections: order.map((row, index) => ({ id: row.id, name: row.name, enabled: index === 0, display_order: index })) })
      }
      if (path === '/api/logout') { return response(null, 204) }
      return response({ error: { code: 'not_found' } }, 404)
    })
    const rowNames = () => app.findAll('.home-collection h3').map(row => row.text())
    expect(rowNames()).toEqual(['Collection A', 'Collection B'])
    await click('表示順を変更')
    expect(app.find('button[aria-label="Collection Aを上へ"]').attributes('disabled')).toBeDefined()
    expect(app.find('button[aria-label="Collection Bを下へ"]').attributes('disabled')).toBeDefined()
    await app.get('button[aria-label="Collection Aを下へ"]').trigger('click')
    expect(rowNames()).toEqual(['Collection B', 'Collection A'])
    await click('キャンセル')
    expect(rowNames()).toEqual(['Collection A', 'Collection B'])
    await click('表示順を変更')
    await app.get('button[aria-label="Collection Aを下へ"]').trigger('click')
    await click('順序を保存')
    expect(rowNames()).toEqual(['Collection B', 'Collection A'])
    expect(fetch.mock.calls.filter(([path]) => path === '/api/collections/order')).toHaveLength(1)
    await router.push('/collections')
    await flushPromises()
    expect(app.text().indexOf('Collection B')).toBeLessThan(app.text().indexOf('Collection A'))
    await router.push('/home')
    await flushPromises()
    expect(rowNames()).toEqual(['Collection B', 'Collection A'])
    await click('ログアウト')
    expect(router.currentRoute.value.path).toBe('/login')
  })

  test('a confirmed order conflict is inspected and explicitly rebased with a new request key', async () => {
    const firstKey = '00112233-4455-4677-8899-aabbccddeeff'
    const nextKey = '00112233-4455-4677-8899-aabbccddeef0'
    let keys: string[] = []
    let writes = 0
    const original = [
      { id, name: 'Collection A', version: '1', latest_report_id: null },
      { id: collectionID2, name: 'Collection B', version: '1', latest_report_id: null },
    ]
    vi.stubGlobal('crypto', { randomUUID: () => writes === 0 ? firstKey : nextKey })
    const { app, fetch } = await start('/home', (path, options) => {
      if (path === '/api/me') { return me() }
      if (path === '/api/home') { return home(original) }
      if (path === '/api/collections/order') {
        keys.push(new Headers(options.headers).get('Idempotency-Key') ?? '')
        writes++
        return writes === 1 ? response({ error: { code: 'order_conflict' } }, 409) : response(null, 204)
      }
      return response({ error: { code: 'not_found' } }, 404)
    })
    await click('表示順を変更')
    await app.get('button[aria-label="Collection Aを下へ"]').trigger('click')
    await click('順序を保存')
    expect(app.text()).toContain('下書きを残したまま最新状態を確認してください')
    expect(app.text()).not.toContain('同じ内容で再試行')
    await click('最新状態を確認')
    expect(app.text()).toContain('Collection A')
    await click('最新状態を確認して下書きを維持')
    expect(app.findAll('.home-collection h3').map(row => row.text())).toEqual(['Collection B', 'Collection A'])
    await click('順序を保存')
    expect(keys).toEqual([firstKey, nextKey])
    expect(fetch.mock.calls.filter(([path]) => path === '/api/collections/order')).toHaveLength(2)
  })

  test('latest conflict confirmation blocks duplicate reads, reports its timeout, and discards stale candidates', async () => {
    vi.useFakeTimers()
    const original = [{ id, name: 'Collection A', version: '1', latest_report_id: null }]
    let homeReads = 0
    const { app, fetch } = await start('/home', (path, options) => {
      if (path === '/api/me') { return me() }
      if (path === '/api/home') {
        homeReads++
        if (homeReads === 1) { return home(original) }
        if (homeReads === 2) {
          return new Promise((_resolve, reject) => {
            options.signal?.addEventListener('abort', () => reject(new Error('aborted')), { once: true })
          })
        }
        return home([{ ...original[0]!, name: '最新の架空Collection', version: '2' }])
      }
      if (path === '/api/collections/order') { return response({ error: { code: 'order_conflict' } }, 409) }
      return response({ error: { code: 'not_found' } }, 404)
    })
    await click('表示順を変更')
    await click('順序を保存')
    const refresh = app.find('button[aria-label="最新状態を確認"]')
    await refresh.trigger('click')
    await refresh.trigger('click')
    await flushPromises()
    expect(fetch.mock.calls.filter(([path]) => path === '/api/home')).toHaveLength(2)
    await vi.advanceTimersByTimeAsync(15_000)
    await flushPromises()
    expect(app.text()).toContain('接続できません')
    await click('最新状態を確認')
    expect(app.text()).toContain('最新の架空Collection')
    expect(app.text()).not.toContain('同じ内容で再試行')
  })

  test('latest conflict treats an HTTP server failure as a fixed application error', async () => {
    let reads = 0
    const { app } = await start('/home', path => {
      if (path === '/api/me') { return me() }
      if (path === '/api/home') { return ++reads === 1 ? home([{ id, name: 'Collection A', latest_report_id: null }]) : response({ error: { code: 'internal_error' } }, 500) }
      if (path === '/api/collections/order') { return response({ error: { code: 'order_conflict' } }, 409) }
      return response({ error: { code: 'not_found' } }, 404)
    })
    await click('表示順を変更')
    await click('順序を保存')
    await click('最新状態を確認')
    expect(app.text()).toContain('処理に失敗しました。時間をおいて再度お試しください')
    expect(app.text()).not.toContain('接続できません')
    expect(app.text()).not.toContain('最新状態を確認して下書きを維持')
  })

  test('an unknown save retries the exact same body/key; a malformed 401 remains visible and locked', async () => {
    const key = '00112233-4455-4677-8899-aabbccddeeff'
    vi.stubGlobal('crypto', { randomUUID: () => key })
    let failFirst = true
    const writes: Array<{ body: string, key: string }> = []
    const { app, router } = await start('/home', (path, options) => {
      if (path === '/api/me') { return me() }
      if (path === '/api/home') { return home([{ id, name: 'Collection A', version: '1', latest_report_id: null }]) }
      if (path === '/api/collections/order') {
        writes.push({ body: options.body as string, key: new Headers(options.headers).get('Idempotency-Key') ?? '' })
        if (failFirst) { failFirst = false; throw new Error('network down') }
        return response(null, 204)
      }
      if (path === '/api/logout') { return response(null, 204) }
      return response({ error: { code: 'not_found' } }, 404)
    })
    await click('表示順を変更')
    await click('順序を保存')
    expect(app.text()).toContain('保存結果が不明')
    await click('同じ内容で再試行')
    expect(writes).toHaveLength(2)
    expect(writes[0]).toEqual(writes[1])
    expect(router.currentRoute.value.path).toBe('/home')
  })

  test('a noncanonical delayed 401 is not silently treated as idle after logout', async () => {
    const saveResponse = deferred<Response>()
    const { app, router } = await start('/home', path => {
      if (path === '/api/me') { return me() }
      if (path === '/api/home') { return home([{ id, name: 'Collection A', version: '1', latest_report_id: null }]) }
      if (path === '/api/collections/order') { return saveResponse.promise }
      if (path === '/api/logout') { return response(null, 204) }
      return response({ error: { code: 'not_found' } }, 404)
    })
    await click('表示順を変更')
    await click('順序を保存')
    await click('ログアウト')
    saveResponse.resolve(response({ error: { code: 'unauthenticated' } }, 401))
    await flushPromises()
    expect(router.currentRoute.value.path).toBe('/login')
    expect(app.findAll('.home-collection')).toHaveLength(0)
    expect(app.text()).not.toContain('Collection A')
  })

  test('an invalid 401 does not silently unlock the order form', async () => {
    const { app, router } = await start('/home', path => {
      if (path === '/api/me') { return me() }
      if (path === '/api/home') { return home([{ id, name: 'Collection A', version: '1', latest_report_id: null }]) }
      if (path === '/api/collections/order') { return response({ error: { code: 'unexpected' } }, 401) }
      return response({ error: { code: 'not_found' } }, 404)
    })
    await click('表示順を変更')
    await click('順序を保存')
    expect(router.currentRoute.value.path).toBe('/home')
    expect(app.text()).toContain('認証応答を確認できません')
    expect(app.find('button').text()).not.toBe('順序を保存')
    expect(app.text()).toContain('同じ内容で再試行')
  })
})

describe('resources, retry, and rendering', () => {
  test.each([
    ['/collections', { collections: [] }, 'コレクションはありません。'],
    ['/reports', { reports: [], next_cursor: null }, '保存済みReportはありません。'],
    [`/collections/${id}`, collection, 'ウォッチ対象はありません。'],
  ])('renders %s empty states', async (path, body, text) => {
    const { app } = await start(path, (url) => url === '/api/me' ? me() : response(body))
    expect(app.text()).toContain(text)
  })
  test.each([
    ['/collections', { collections: [summary] }, '架空の設定', `/collections/${id}`, collection],
    ['/reports', { reports: [report], next_cursor: null }, '架空レポート', `/reports/${id}`, report],
  ])('list %s links to detail through router', async (path, list, text, target, detail) => {
    const { app, router } = await start(path, (url) => url === '/api/me' ? me() : response(url === `/api${path}` ? list : detail))
    await app.get(`a[href="${target}"]`).trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.path).toBe(target)
    expect(app.get('article').text()).toContain(text)
  })
  test('report HTML remains literal within sanitized Markdown', async () => {
    const { app } = await start(`/reports/${id}`, (url) => url === '/api/me' ? me() : response(report))
    expect(app.get('.report-body').text()).toBe(report.body_markdown)
    expect(app.find('.report-body script').exists()).toBe(false)
    expect(app.find('.report-body img').exists()).toBe(false)
  })
  test('collection renders nested data and optional settings as plain text', async () => {
    const rich = { ...collection, enabled: true, research_instruction: '<b>plain</b>', initial_lookback_mode: 'days', initial_lookback_days: 7, schedule: { id, cron_expression: '0 9 * * *' }, targets: [
      { id, name: '対象', enabled: true, instruction: '', display_order: 0, sources: [] },
      { id: otherId, name: '対象2', enabled: false, instruction: '補足', display_order: 1, sources: [{ id, name: '情報源', url: 'https://example.com', instruction: '<img>' }] },
    ] }
    const { app } = await start(`/collections/${id}`, (url) => url === '/api/me' ? me() : response(rich))
    expect(app.text()).toContain('7日前から')
    expect(app.text()).toContain('0 9 * * *')
    expect(app.text()).toContain('登録情報源はありません。')
    expect(app.text()).toContain('https://example.com')
    expect(app.find('article b').exists()).toBe(false)
  })
  test.each(['/collections', '/reports'])('%s errors, malformed 200, 404 and retry have distinct states', async (path) => {
    const outcomes = [response({}, 500), response({}), response({ error: { code: 'not_found' } }, 404)]
    const { app } = await start(path, (url) => url === '/api/me' ? me() : outcomes.shift()!)
    const label = path === '/reports' ? 'Reportを再試行' : '設定を再試行'
    expect(app.text()).toContain('処理に失敗しました')
    await click(label)
    expect(app.text()).toContain('処理に失敗しました')
    await click(label)
    expect(app.text()).toContain('見つかりません。')
    expect(app.find('article').exists()).toBe(false)
  })
  test('resource network error retries, 401 expires shared session and clears identity', async () => {
    let count = 0
    const { app, router } = await start('/collections', (url) => {
      if (url === '/api/me') { return me() }
      if (++count === 1) { throw new Error('network') }
      return unauthenticated()
    })
    expect(app.text()).toContain('接続できません')
    await click('設定を再試行')
    expect(router.currentRoute.value.fullPath).toBe('/login?return_to=%2Fcollections')
    expect(app.find('form').exists()).toBe(true)
    expect(app.text()).not.toContain('fictional_user')
  })
  test.each([`/collections/${id}`, `/reports/${id}`])('other user or missing detail %s returns only not-found', async (path) => {
    const { app } = await start(path, (url) => url === '/api/me' ? me() : response({ error: { code: 'not_found' } }, 404))
    expect(app.text()).toContain('見つかりません。')
    expect(app.find('article').exists()).toBe(false)
    expect(app.text()).not.toContain('架空の設定')
    expect(app.text()).not.toContain('架空レポート')
  })
  test('wrong detail ID in 200 is rejected', async () => {
    const { app } = await start(`/reports/${id}`, (url) => url === '/api/me' ? me() : response({ ...report, id: otherId }))
    expect(app.text()).toContain('処理に失敗しました')
    expect(app.find('.report-body').exists()).toBe(false)
  })
})

describe('logout and stale response isolation', () => {
  test('logout removes personal data immediately, confirms only 204 and focuses empty form', async () => {
    const pending = deferred<Response>()
    const { app } = await start('/me', (url) => url === '/api/logout' ? pending.promise : me())
    await click('ログアウト')
    expect(app.text()).toContain('ログアウトしています。')
    expect(app.text()).not.toContain('fictional_user')
    expect(document.activeElement?.textContent).toContain('ログアウトしています。')
    pending.resolve(response(null, 204))
    await flushPromises()
    expect(app.get('#login-id').element).toHaveProperty('value', '')
    expect(app.get('#password').element).toHaveProperty('value', '')
    expect(document.activeElement?.textContent).toBe('ログイン')
  })
  test('failed logout blocks route/history/BFCache identity reload until explicit logout retry', async () => {
    let logoutCalls = 0
    const { app, router, fetch } = await start('/me', (url) => {
      if (url === '/api/logout') { return response(null, ++logoutCalls === 1 ? 500 : 204) }
      return me()
    })
    await click('ログアウト')
    const initialCalls = fetch.mock.calls.length
    await router.push('/reports')
    await flushPromises()
    router.back()
    await flushPromises()
    window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }))
    await flushPromises()
    expect(fetch.mock.calls.length).toBe(initialCalls)
    expect(app.text()).not.toContain('fictional_user')
    expect(app.text()).toContain('ログアウトを確認できません')
    await click('再試行')
    expect(fetch.mock.calls.at(-1)![0]).toBe('/api/logout')
    expect(app.find('form').exists()).toBe(true)
  })
  test('logout timeout retains barrier and permits retry', async () => {
    const { app } = await start('/me', (url, options) => {
      if (url !== '/api/logout') { return me() }
      return new Promise((_resolve, reject) => options.signal!.addEventListener('abort', () => reject(new Error('abort'))))
    })
    vi.useFakeTimers()
    await click('ログアウト')
    await vi.advanceTimersByTimeAsync(15_000)
    await flushPromises()
    expect(app.text()).toContain('ログアウトを確認できません')
    expect(app.text()).not.toContain('fictional_user')
  })
  test('resource response after logout is discarded even if transport ignores abort', async () => {
    const pending = deferred<Response>()
    const { app, fetch } = await start('/reports', (url) => url === '/api/me' ? me() : url === '/api/logout' ? response(null, 204) : pending.promise)
    await click('ログアウト')
    expect(fetch.mock.calls.map(([path]) => path)).toEqual(['/api/me', '/api/reports', '/api/logout'])
    pending.resolve(response({ reports: [report], next_cursor: null }))
    await flushPromises()
    expect(app.text()).not.toContain('架空レポート')
    expect(app.find('form').exists()).toBe(true)
  })
  test('old resource after route change cannot replace new detail', async () => {
    const pending = deferred<Response>()
    const { app, router } = await start('/reports', (url) => url === '/api/me' ? me() : url === '/api/reports' ? pending.promise : response(collection))
    await router.push(`/collections/${id}`)
    await flushPromises()
    pending.resolve(response({ reports: [report], next_cursor: null }))
    await flushPromises()
    expect(app.text()).toContain('架空の設定')
    expect(app.text()).not.toContain('架空レポート')
  })
  test('late me response after route change and logout cannot restore identity', async () => {
    const pending = deferred<Response>()
    let meCalls = 0
    const { app, router } = await start('/me', (url) => url === '/api/logout' ? response(null, 204) : ++meCalls === 1 ? pending.promise : me())
    await router.push('/login')
    await flushPromises()
    await click('ログアウト')
    pending.resolve(me())
    await flushPromises()
    expect(app.find('form').exists()).toBe(true)
    expect(app.text()).not.toContain('fictional_user')
  })
  test('late login response after navigating away cannot authenticate new screen', async () => {
    const pending = deferred<Response>()
    const { app, router, fetch } = await start('/login', (url) => url === '/api/login' ? pending.promise : unauthenticated())
    await fillAndSubmit()
    await router.push('/missing')
    await flushPromises()
    const calls = fetch.mock.calls.length
    pending.resolve(response(null, 204))
    await flushPromises()
    expect(fetch.mock.calls.length).toBe(calls)
    expect(app.text()).toContain('ページが見つかりません。')
  })
  test('BFCache and history recheck identity and discard old data', async () => {
    let authenticated = true
    const { app, router } = await start('/me', () => authenticated ? me() : unauthenticated())
    await router.push('/collections')
    await flushPromises()
    authenticated = false
    router.back()
    await flushPromises()
    expect(app.find('form').exists()).toBe(true)
    authenticated = true
    window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }))
    await flushPromises()
    expect(app.text()).toContain('fictional_user')
  })
  test('changing detail ID clears old content and waits for identity before fetching the new resource', async () => {
    const identity = deferred<Response>()
    let identities = 0
    const { app, router, fetch } = await start(`/reports/${id}`, (url) => {
      if (url === '/api/me') { return ++identities === 1 ? me() : identity.promise }
      return response({ ...report, id: url.endsWith(otherId) ? otherId : id })
    })
    expect(app.get('.report-body').text()).toBe(report.body_markdown)
    await router.push(`/reports/${otherId}`)
    await flushPromises()
    expect(app.find('.report-body').exists()).toBe(false)
    expect(fetch.mock.calls.map(([path]) => path)).toEqual(['/api/me', `/api/reports/${id}`, '/api/me'])
    identity.resolve(me())
    await flushPromises()
    expect(fetch.mock.calls.at(-1)![0]).toBe(`/api/reports/${otherId}`)
    expect(app.find('.report-body').exists()).toBe(true)
  })
  test('external navigation crossing an internal authentication redirect invalidates late identity', async () => {
    const identity = deferred<Response>()
    const redirect = deferred<void>()
    const { app, router, fetch } = await start('/me', () => identity.promise)
    router.beforeEach((to) => to.path === '/login' ? redirect.promise : undefined)
    identity.resolve(unauthenticated())
    await flushPromises()
    await router.push('/missing')
    await flushPromises()
    redirect.resolve()
    await flushPromises()
    expect(router.currentRoute.value.path).toBe('/missing')
    expect(app.text()).toContain('ページが見つかりません。')
    expect(fetch.mock.calls.length).toBe(1)
  })
  test('resource timeout shows network feedback and retry succeeds', async () => {
    let calls = 0
    const { app } = await start('/collections', (url, options) => {
      if (url === '/api/me') { return me() }
      if (++calls === 1) {
        return response({}, 500)
      }
      if (calls === 2) {
        return new Promise((_resolve, reject) => options.signal!.addEventListener('abort', () => reject(new Error('timeout'))))
      }
      return response({ collections: [] })
    })
    vi.useFakeTimers()
    await click('設定を再試行')
    await vi.advanceTimersByTimeAsync(15_000)
    await flushPromises()
    expect(app.text()).toContain('接続できません')
    await click('設定を再試行')
    expect(app.text()).toContain('コレクションはありません。')
  })
  test('logout transport failure remains blocked and nonpersisted pageshow has no effect', async () => {
    const { app, fetch } = await start('/me', (url) => {
      if (url === '/api/logout') { throw new Error('network') }
      return me()
    })
    window.dispatchEvent(new PageTransitionEvent('pageshow'))
    await flushPromises()
    expect(fetch.mock.calls.length).toBe(1)
    await click('ログアウト')
    expect(app.text()).toContain('ログアウトを確認できません')
    expect(app.find('form').exists()).toBe(false)
  })
  test('malformed JSON success is not treated as authenticated', async () => {
    const { app } = await start('/me', () => new Response('invalid json', { status: 200 }))
    expect(app.text()).toContain('処理に失敗しました')
    expect(app.text()).not.toContain('ログインID：')
  })
  test('unmount aborts resource transport and removes pageshow listener', async () => {
    const pending = deferred<Response>()
    let signal: AbortSignal | undefined
    const { app, fetch } = await start('/reports', (url, options) => {
      if (url === '/api/me') { return me() }
      signal = options.signal as AbortSignal
      return pending.promise
    })
    app.unmount()
    wrapper = undefined
    expect(signal?.aborted).toBe(true)
    const calls = fetch.mock.calls.length
    window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }))
    pending.resolve(response({ reports: [report], next_cursor: null }))
    await flushPromises()
    expect(fetch.mock.calls.length).toBe(calls)
  })
})

describe('new stopped Collection creation', () => {
  const fill = async () => {
    await wrapper!.get('#collection-name').setValue('新しい架空Collection')
    await wrapper!.get('#collection-instruction').setValue('架空の調査方針')
  }
  test('protected create URL returns after login; save opens persisted detail then list', async () => {
    let authenticated = false
    let saved = false
    let input: unknown
    const { router, fetch, app } = await start('/collections/new', (path, options) => {
      if (path === '/api/me') { return authenticated ? me() : unauthenticated() }
      if (path === '/api/login') { authenticated = true; return response(null, 204) }
      if (options.method === 'POST') { saved = true; input = JSON.parse(String(options.body)); return response({ id }, 201) }
      if (path === '/api/collections') { return response({ collections: saved ? [summary] : [] }) }
      return response({ ...collection, name: '新しい架空Collection' })
    })
    expect(router.currentRoute.value.fullPath).toBe('/login?return_to=%2Fcollections%2Fnew')
    await fillAndSubmit()
    await fill()
    await click('保存')
    expect(input).toEqual({ name: '新しい架空Collection', research_instruction: '架空の調査方針', initial_lookback_mode: 'ai', initial_lookback_days: null })
    expect(router.currentRoute.value.path).toBe(`/collections/${id}`)
    expect(app.text()).toContain('状態：OFF')
    expect(app.text()).toContain('ウォッチ対象はありません')
    const options = fetch.mock.calls.find(([, options]) => options.method === 'POST' && String(options.body).includes('research_instruction'))![1]
    expect((options.headers as Record<string,string>)['Idempotency-Key']).toMatch(/^[0-9a-f-]{36}$/)
    await router.push('/collections')
    await flushPromises()
    expect(app.text()).toContain('架空の設定')
  })
  test('local input errors stop HTTP and focus the invalid field; days are sent as an integer', async () => {
    const { fetch } = await start('/collections/new', (path, options) => {
      if (options.method === 'POST') { return response({ error: { code: 'invalid_request' } }, 400) }
      return me()
    })
    await click('保存')
    expect(document.activeElement?.id).toBe('collection-name')
    expect(fetch.mock.calls.filter(([, o]) => o.method === 'POST')).toHaveLength(0)
    await fill()
    await wrapper!.get('#collection-mode').setValue('days')
    await wrapper!.get('#collection-days').setValue('366')
    await click('保存')
    expect(document.activeElement?.id).toBe('collection-days')
    await wrapper!.get('#collection-days').setValue('30')
    await click('保存')
    const sent = fetch.mock.calls.find(([, o]) => o.method === 'POST')![1]
    expect(JSON.parse(String(sent.body)).initial_lookback_days).toBe(30)
    expect((wrapper!.get('#collection-name').element as HTMLInputElement).value).toBe('新しい架空Collection')
    expect((wrapper!.get('fieldset').element as HTMLFieldSetElement).disabled).toBe(false)
  })
  test.each(['network', '500', 'invalid-success'])('ambiguous %s retains exact payload/key, freezes edits, and safely retries', async (failure) => {
    const attempts: RequestInit[] = []
    const { router, app } = await start('/collections/new', (path, options) => {
      if (options.method === 'POST') {
        attempts.push(options)
        if (attempts.length === 1) {
          if (failure === 'network') { throw new Error('lost response') }
          return failure === '500' ? response({ error: { code: 'internal_error' } }, 500) : response({ id: 'invalid' }, 201)
        }
        return response({ id }, 200)
      }
      return path === '/api/me' ? me() : response(collection)
    })
    await fill()
    await click('保存')
    expect(app.text()).toContain('保存結果を確認できません')
    expect((app.get('fieldset').element as HTMLFieldSetElement).disabled).toBe(true)
    await click('同じ内容で再試行')
    expect(attempts).toHaveLength(2)
    expect(attempts[1].body).toBe(attempts[0].body)
    expect(attempts[1].headers).toEqual(attempts[0].headers)
    expect(router.currentRoute.value.path).toBe(`/collections/${id}`)
  })
  test('double submit is blocked; logout clears the draft and ignores a delayed successful save', async () => {
    const pending = deferred<Response>()
    const { app, router, fetch } = await start('/collections/new', (path, options) => {
      if (path === '/api/logout') { return response(null, 204) }
      if (options.method === 'POST') { return pending.promise }
      return path === '/api/me' ? me() : response(collection)
    })
    await fill()
    await app.get('form').trigger('submit')
    await app.get('form').trigger('submit')
    expect(fetch.mock.calls.filter(([path, o]) => path === '/api/collections' && o.method === 'POST')).toHaveLength(1)
    await click('ログアウト')
    pending.resolve(response({ id }, 201))
    await flushPromises()
    expect(router.currentRoute.value.path).toBe('/login')
    expect(app.text()).not.toContain('新しい架空Collection')
    expect(app.find('#collection-name').exists()).toBe(false)
  })
  test.each([[401, 'unauthenticated'], [403, 'csrf_rejected'], [409, 'creation_conflict']])('save %s handles expiry or refusal without losing classification', async (status, code) => {
    const { app, router } = await start('/collections/new', (_path, options) => options.method === 'POST' ? response({ error: { code } }, Number(status)) : me())
    await fill()
    await click('保存')
    if (status === 401) {
      expect(router.currentRoute.value.fullPath).toBe('/login?return_to=%2Fcollections%2Fnew')
      expect(app.find('#collection-name').exists()).toBe(false)
    } else if (status === 403) {
      expect(app.text()).toContain('送信元を確認できません')
      expect((app.get('fieldset').element as HTMLFieldSetElement).disabled).toBe(false)
    } else {
      expect(app.text()).toContain('一覧で保存結果を確認してください')
      expect(app.findAll('button').find(b => b.text() === '同じ内容で再試行')!.attributes('disabled')).toBeDefined()
    }
  })
})

describe('creation retry boundaries after an ambiguous result', () => {
  test.each([[400, 'invalid_request'], [403, 'csrf_rejected']])('later %s never discards the original request', async (status, code) => {
    const attempts: RequestInit[] = []
    const { app, router } = await start('/collections/new', (path, options) => {
      if (options.method === 'POST') {
        attempts.push(options)
        if (attempts.length === 1) { throw new Error('response lost after commit') }
        if (attempts.length === 2) { return response({ error: { code } }, Number(status)) }
        return response({ id }, 200)
      }
      return path === '/api/me' ? me() : response(collection)
    })
    await app.get('#collection-name').setValue('架空の下書き')
    await click('保存')
    await click('同じ内容で再試行')
    expect((app.get('fieldset').element as HTMLFieldSetElement).disabled).toBe(true)
    await click('同じ内容で再試行')
    expect(attempts).toHaveLength(3)
    expect(new Set(attempts.map(a => a.body)).size).toBe(1)
    expect(new Set(attempts.map(a => (a.headers as Record<string, string>)['Idempotency-Key'])).size).toBe(1)
    expect(router.currentRoute.value.path).toBe(`/collections/${id}`)
  })
  test('save timeout retains input and the original request for a retry', async () => {
    const attempts: RequestInit[] = []
    const { app, router } = await start('/collections/new', (path, options) => {
      if (options.method === 'POST') {
        attempts.push(options)
        if (attempts.length === 1) {
          return new Promise((_resolve, reject) => options.signal!.addEventListener('abort', () => reject(new Error('timeout'))))
        }
        return response({ id }, 200)
      }
      return path === '/api/me' ? me() : response(collection)
    })
    await app.get('#collection-name').setValue('架空の下書き')
    vi.useFakeTimers()
    await click('保存')
    await vi.advanceTimersByTimeAsync(15_000)
    await flushPromises()
    expect(app.text()).toContain('保存結果を確認できません')
    expect((app.get('#collection-name').element as HTMLInputElement).value).toBe('架空の下書き')
    await click('同じ内容で再試行')
    expect(attempts[1].headers).toEqual(attempts[0].headers)
    expect(router.currentRoute.value.path).toBe(`/collections/${id}`)
  })
  test('navigation aborts the request and ignores a late successful result', async () => {
    const pending = deferred<Response>()
    let signal: AbortSignal | null | undefined
    const { app, router } = await start('/collections/new', (path, options) => {
      if (options.method === 'POST') { signal = options.signal; return pending.promise }
      return path === '/api/me' ? me() : response({ collections: [] })
    })
    await app.get('#collection-name').setValue('移動で消す架空の下書き')
    await app.get('form').trigger('submit')
    await router.push('/collections')
    await flushPromises()
    expect(signal?.aborted).toBe(true)
    pending.resolve(response({ id }, 201))
    await flushPromises()
    expect(router.currentRoute.value.path).toBe('/collections')
    await router.push('/collections/new')
    await flushPromises()
    expect((app.get('#collection-name').element as HTMLInputElement).value).toBe('')
  })
})

test('Collection names containing only Unicode whitespace are rejected before saving', async () => {
  const { app, fetch } = await start('/collections/new', () => me())
  await app.get('#collection-name').setValue('\u0085\u3000')
  await click('保存')
  expect(app.find('#collection-name-error').exists()).toBe(true)
  expect(fetch.mock.calls.filter(([, options]) => options.method === 'POST')).toHaveLength(0)
})

describe('Collection body editing', () => {
  test('starts from fetched settings, validates, saves with version/key and reloads detail/list', async () => {
    let current = { ...collection }
    let sent: RequestInit | undefined
    const { app, router } = await start(`/collections/${id}`, (path, options) => {
      if (path === '/api/me') { return me() }
      if (options.method === 'PATCH') {
        sent = options
        const body = JSON.parse(options.body as string)
        current = { ...current, ...body, version: '2' }
        return response({ id, version: '2' })
      }
      return path === '/api/collections' ? response({ collections: [current] }) : response(current)
    })
    await click('編集')
    expect((app.get('#collection-name').element as HTMLInputElement).value).toBe(collection.name)
    await app.get('#collection-name').setValue('　')
    await click('保存')
    expect(app.find('#collection-name-error').exists()).toBe(true)
    expect(sent).toBeUndefined()
    await app.get('#collection-name').setValue('編集後')
    await app.get('#collection-mode').setValue('days')
    await app.get('#collection-days').setValue('365')
    await click('保存')
    expect(app.find('#edit-title').exists()).toBe(false)
    expect(app.text()).toContain('編集後')
    expect(app.text()).toContain('365日前から')
    expect(JSON.parse(sent!.body as string)).toEqual({ name: '編集後', research_instruction: '', initial_lookback_mode: 'days', initial_lookback_days: 365, version: '1', target_order: [] })
    expect((sent!.headers as Record<string, string>)['Idempotency-Key']).toMatch(/^[0-9a-f-]{36}$/)
    await router.push('/collections')
    await flushPromises()
    expect(app.text()).toContain('編集後')
  })
  test('conflict retains draft, latest failure is retryable, explicit restart adopts latest version', async () => {
    let attempts = 0
    let reads = 0
    const payloads: { version: string; name: string }[] = []
    const latest = { ...collection, version: '2', name: '別タブの名前' }
    const { app } = await start(`/collections/${id}`, (path, options) => {
      if (path === '/api/me') { return me() }
      if (options.method === 'PATCH') {
        payloads.push(JSON.parse(options.body as string))
        return ++attempts === 1 ? response({ error: { code: 'update_conflict' } }, 409) : response({ id, version: '3' })
      }
      ++reads
      if (reads === 2) { throw new Error('network') }
      return response(reads === 1 ? collection : latest)
    })
    await click('編集')
    await app.get('#collection-name').setValue('自分の下書き')
    await click('保存')
    expect((app.get('#collection-name').element as HTMLInputElement).value).toBe('自分の下書き')
    await click('最新値を確認')
    expect(app.text()).toContain('最新値を取得できません')
    await click('最新値を確認')
    expect(app.get('.latest-settings').text()).toContain('別タブの名前')
    expect((app.get('#collection-name').element as HTMLInputElement).value).toBe('自分の下書き')
    await click('最新値で編集し直す')
    expect((app.get('#collection-name').element as HTMLInputElement).value).toBe('別タブの名前')
    await app.get('#collection-instruction').setValue('手動で変更')
    await click('保存')
    expect(payloads.map(p => p.version)).toEqual(['1', '2'])
  })
  test('unknown result locks input; rejected retry retains exact request until successful replay', async () => {
    const attempts: RequestInit[] = []
    const { app } = await start(`/collections/${id}`, (path, options) => {
      if (path === '/api/me') { return me() }
      if (options.method !== 'PATCH') { return response(collection) }
      attempts.push(options)
      if (attempts.length === 1) { throw new Error('lost response') }
      return attempts.length === 2 ? response({ error: { code: 'invalid_request' } }, 400) : response({ id, version: '2' })
    })
    await click('編集')
    await app.get('#collection-name').setValue('保持')
    await click('保存')
    expect(app.get('fieldset').attributes('disabled')).toBeDefined()
    await click('同じ内容で再試行')
    expect(app.text()).toContain('最初の保存結果は未確認')
    expect(app.get('fieldset').attributes('disabled')).toBeDefined()
    await click('同じ内容で再試行')
    expect(attempts.map(a => a.body)).toEqual([attempts[0].body, attempts[0].body, attempts[0].body])
    expect(attempts.map(a => a.headers)).toEqual([attempts[0].headers, attempts[0].headers, attempts[0].headers])
    expect(app.find('#edit-title').exists()).toBe(false)
  })
  test.each([[400, 'invalid_request', false], [403, 'csrf_rejected', false], [500, 'internal_error', true], [200, '', true], [404, 'not_found', true], [409, 'update_request_conflict', true]])('save %s preserves input with correct edit lock', async (status, code, locked) => {
    const { app } = await start(`/collections/${id}`, (path, options) => path === '/api/me' ? me() : options.method === 'PATCH' ? response({ error: { code } }, status) : response(collection))
    await click('編集')
    await app.get('#collection-name').setValue('保持する入力')
    await click('保存')
    expect((app.get('#collection-name').element as HTMLInputElement).value).toBe('保持する入力')
    expect(app.get('fieldset').attributes('disabled') !== undefined).toBe(locked)
  })
  test('expired save clears draft and returns to same detail after login', async () => {
    const { app, router } = await start(`/collections/${id}`, (path, options) => path === '/api/me' ? me() : options.method === 'PATCH' ? unauthenticated() : response(collection))
    await click('編集')
    await app.get('#collection-name').setValue('消去する入力')
    await click('保存')
    expect(router.currentRoute.value.fullPath).toBe(`/login?return_to=%2Fcollections%2F${id}`)
    expect(app.find('#collection-name').exists()).toBe(false)
    expect(app.text()).not.toContain('消去する入力')
  })
  test.each(['logout', 'navigate', 'cancel'])('%s discards pending save and late success', async (action) => {
    const pending = deferred<Response>()
    let signal: AbortSignal | null | undefined
    let writes = 0
    const { app, router } = await start(`/collections/${id}`, (path, options) => {
      if (path === '/api/me') { return me() }
      if (options.method === 'PATCH') { ++writes; signal = options.signal; return pending.promise }
      if (path === '/api/logout') { return response(null, 204) }
      return path === '/api/collections' ? response({ collections: [] }) : response(collection)
    })
    await click('編集')
    await app.get('#collection-name').setValue('遅い応答の入力')
    await click('対象を追加')
    await app.get('#target-name-0').setValue('遅い対象の下書き')
    await app.get('form').trigger('submit')
    await app.get('form').trigger('submit')
    expect(writes).toBe(1)
    if (action === 'logout') { await click('ログアウト') }
    else if (action === 'cancel') { await click('詳細へ戻る') }
    else { await router.push('/collections'); await flushPromises() }
    expect(signal?.aborted).toBe(true)
    pending.resolve(response({ id, version: '2' }))
    await flushPromises()
    expect(app.find('#edit-title').exists()).toBe(false)
    expect(app.text()).not.toContain('遅い応答の入力')
    expect(app.find('#target-name-0').exists()).toBe(false)
    expect(app.text()).not.toContain('遅い対象の下書き')
    expect(localStorage.length + sessionStorage.length).toBe(0)
  })
  test('enabled collection exposes state-only editing while ordinary fields stay disabled', async () => {
    const { app } = await start(`/collections/${id}`, path => path === '/api/me' ? me() : response({ ...collection, enabled: true }))
    await click('編集')
    expect((app.get('#collection-name').element.closest('fieldset') as HTMLFieldSetElement).disabled).toBe(true)
    expect((app.get('#collection-enabled').element as HTMLInputElement).disabled).toBe(false)
    expect(app.text()).toContain('まずOFFを保存してから設定を編集してください')
  })
})

test('editing timeout aborts only its request and preserves the exact retry; inconsistent success is uncertain', async () => {
  const attempts: RequestInit[] = []
  const { app } = await start(`/collections/${id}`, (path, options) => {
    if (path === '/api/me') { return me() }
    if (options.method !== 'PATCH') { return response(collection) }
    attempts.push(options)
    if (attempts.length > 1) { return response({ id, version: '1' }) }
    return new Promise<Response>((_, reject) => { options.signal?.addEventListener('abort', () => reject(new Error('timeout')), { once: true }) })
  })
  await click('編集')
  vi.useFakeTimers()
  await app.get('form').trigger('submit')
  await vi.advanceTimersByTimeAsync(15_000)
  await flushPromises()
  expect(attempts[0].signal?.aborted).toBe(true)
  expect(app.get('fieldset').attributes('disabled')).toBeDefined()
  await click('同じ内容で再試行')
  expect(attempts[1].body).toBe(attempts[0].body)
  expect(attempts[1].headers).toEqual(attempts[0].headers)
  expect(app.find('#edit-title').exists()).toBe(true)
  expect(app.text()).toContain('保存結果を確認できません')
})

describe('Collection and target atomic editing', () => {
  const existing = { id: otherId, name: '既存対象', instruction: '既存指示', enabled: false, display_order: 9, sources: [] }
  test('target deletion preserves child drafts on undo and excludes them from atomic deletion', async () => {
    const source = { id: collectionID2, watch_target_id: otherId, name: '子の情報源', url: 'https://example.com/source', instruction: '' }
    const target = { ...existing, sources: [source] }
    const remaining = { ...existing, id, name: '残す対象', sources: [] }
    const attempts: RequestInit[] = []
    let deleted = false
    const { app } = await start(`/collections/${id}`, (path, options) => {
      if (path === '/api/me') { return me() }
      if (options.method === 'PATCH') { attempts.push(options); deleted = true; return response({ id, version: '2' }) }
      return response({ ...collection, version: deleted ? '2' : '1', targets: deleted ? [remaining] : [target, remaining] })
    })
    await click('編集')
    await app.get('input[id^="source-name-"]').setValue('')
    await click('対象を削除')
    expect(document.activeElement?.id).toBe('targets-title')
    expect(app.text()).toContain('既存対象（配下の情報源 1件）')
    expect(app.find('input[id^="source-name-"]').exists()).toBe(false)
    expect(attempts).toHaveLength(0)
    await click('対象の削除予定を取り消す')
    expect((app.get('input[id^="source-name-"]').element as HTMLInputElement).value).toBe('')
    await click('対象を削除')
    await click('保存')
    const body = JSON.parse(attempts[0]!.body as string)
    expect(body.delete_target_ids).toEqual([otherId])
    expect(body.target_order).toEqual([{ id }])
    expect(body.sources).toBeUndefined()
    expect(body.delete_source_ids).toBeUndefined()
    expect(app.text()).not.toContain('子の情報源')
    expect(app.text()).toContain('残す対象')
  })
  test('moving active targets skips pending deletions and retries the exact final order and IDs', async () => {
    const attempts: RequestInit[] = []
    const { app } = await start(`/collections/${id}`, (path, options) => {
      if (path === '/api/me') { return me() }
      if (options.method === 'PATCH') { attempts.push(options); return response({}, 500) }
      return response({ ...collection, targets: [{ ...existing, id, name: '残す対象' }, existing] })
    })
    await click('編集')
    await app.findAll('section[aria-labelledby="targets-title"] > fieldset')[1]!.get('button[aria-label="対象を削除"]').trigger('click')
    await flushPromises()
    await click('対象を追加')
    await app.get('#target-name-2').setValue('新規対象')
    await click('対象 3を上へ')
    await click('保存')
    const body = JSON.parse(attempts[0]!.body as string)
    expect(body.delete_target_ids).toEqual([otherId])
    expect(body.target_order).toEqual([{ client_key: body.targets[0].client_key }, { id }])
    expect(app.findAll('fieldset').every(field => field.attributes('disabled') !== undefined)).toBe(true)
    await click('同じ内容で再試行')
    expect(attempts[1]!.body).toBe(attempts[0]!.body)
    expect(attempts[1]!.headers).toEqual(attempts[0]!.headers)
  })
  test('target deletion rebase clears already deleted Targets and pending IDs', async () => {
    const attempts: RequestInit[] = []
    const { app } = await start(`/collections/${id}`, (path, options) => {
      if (path === '/api/me') { return me() }
      if (options.method === 'PATCH') { attempts.push(options); return response({ error: { code: 'update_conflict' } }, 409) }
      return response({ ...collection, version: attempts.length ? '2' : '1', targets: attempts.length ? [] : [existing] })
    })
    await click('編集')
    await click('対象を削除')
    await click('保存')
    expect(app.text()).toContain('削除予定')
    await click('最新値を確認')
    await click('最新値で編集し直す')
    expect(app.find('#target-name-0').exists()).toBe(false)
    expect(app.text()).not.toContain('削除予定')
    await click('保存')
    expect(JSON.parse(attempts[1]!.body as string).delete_target_ids).toBeUndefined()
    expect(JSON.parse(attempts[1]!.body as string).target_order).toEqual([])
  })
  test('target edits replaced by deletion share the 20-change budget without capping stored targets', async () => {
    const targets = Array.from({ length: 21 }, (_, index) => ({ ...existing, id: `01ARZ3NDEKTSV4RRFFQ69G5${index.toString(16).toUpperCase().padStart(3, '0')}`, name: `対象${index}` }))
    const { app } = await start(`/collections/${id}`, path => path === '/api/me' ? me() : response({ ...collection, targets }))
    await click('編集')
    for (const input of app.findAll('input[id^="target-name-"]').slice(0, 20)) { await input.setValue('編集済み') }
    const rows = app.findAll('section[aria-labelledby="targets-title"] > fieldset')
    await rows[0]!.get('button[aria-label="対象を削除"]').trigger('click')
    await flushPromises()
    expect(rows[0]!.text()).toContain('削除予定')
    await rows[20]!.get('button[aria-label="対象を削除"]').trigger('click')
    await flushPromises()
    expect(app.text()).toContain('対象の追加・編集・削除は20行まで')
    expect(rows[20]!.text()).not.toContain('削除予定')
  })
  test('validates targets, omits untouched rows, cancels only new drafts and submits one combined request', async () => {
    const attempts: RequestInit[] = []
    const { app } = await start(`/collections/${id}`, (path, options) => {
      if (path === '/api/me') { return me() }
      if (options.method === 'PATCH') { attempts.push(options); return response({ id, version: '2' }) }
      return response({ ...collection, targets: [existing] })
    })
    await click('編集')
    await click('対象を追加')
    await click('保存')
    expect(attempts).toHaveLength(0)
    expect(document.activeElement?.id).toBe('target-name-1')
    await click('追加を取り消す')
    expect(app.findAll('button').filter(b => b.text() === '追加を取り消す')).toHaveLength(0)
    await app.get('#collection-name').setValue('本体も変更')
    await app.get('#target-instruction-0').setValue('変更指示')
    await click('対象を追加')
    await app.get('#target-name-1').setValue('新規対象')
    await click('保存')
    expect(attempts).toHaveLength(1)
    expect(JSON.parse(attempts[0].body as string)).toMatchObject({ name: '本体も変更', version: '1', targets: [{ id: otherId, name: '既存対象', instruction: '変更指示' }, { id: null, name: '新規対象', instruction: '' }] })
    expect(app.find('#edit-title').exists()).toBe(false)
  })
  test('moves saved and new rows together, keeps a source with its target, and submits the complete order', async () => {
    const source = { id: collectionID2, watch_target_id: otherId, name: 'B情報源', url: 'https://example.com/b', instruction: 'Bの情報源指示' }
    const targetA = { ...existing, id, name: '対象A', display_order: 4, sources: [] }
    const targetB = { ...existing, id: otherId, name: '対象B', display_order: 4, sources: [source] }
    let current = { ...collection, targets: [targetA, targetB] }
    let sent: RequestInit | undefined
    const { app, router } = await start(`/collections/${id}`, (path, options) => {
      if (path === '/api/me') { return me() }
      if (options.method === 'PATCH') {
        sent = options
        const body = JSON.parse(options.body as string)
        const newTarget = body.targets.find((target: { id: string | null }) => target.id === null)
        const persistedNew = { id: collectionID2, name: newTarget.name, instruction: newTarget.instruction, enabled: true, display_order: 0, sources: [] }
        current = {
          ...current,
          version: '2',
          targets: body.target_order.map((entry: { id?: string, client_key?: string }, index: number) => {
            const target = entry.id === id ? targetA : entry.id === otherId ? targetB : persistedNew
            const changedSource = body.sources?.find((item: { watch_target_id: string }) => item.watch_target_id === target.id)
            return { ...target, ...body.targets.find((item: { id: string | null }) => item.id === target.id), display_order: index, sources: changedSource ? [{ ...source, ...changedSource }] : target.sources }
          }),
        }
        return response({ id, version: '2' })
      }
      return response(current)
    })
    await click('編集')
    await click('対象 2を上へ')
    expect(app.findAll('section[aria-labelledby="targets-title"] > fieldset').map(row => (row.get('input').element as HTMLInputElement).value)).toEqual(['対象B', '対象A'])
    await click('対象を追加')
    await app.get('#target-name-2').setValue('取り消す行')
    await click('追加を取り消す')
    await click('対象を追加')
    await app.get('#target-name-2').setValue('新規対象')
    await click('対象 3を上へ')
    expect(app.findAll('section[aria-labelledby="targets-title"] > fieldset').map(row => (row.get('input').element as HTMLInputElement).value)).toEqual(['対象B', '新規対象', '対象A'])
    expect(app.find('button[aria-label="対象 1を上へ"]').attributes('disabled')).toBeDefined()
    expect(app.find('button[aria-label="対象 3を下へ"]').attributes('disabled')).toBeDefined()
    const sourceInput = app.findAll('input').find(input => input.attributes('id')?.startsWith('source-name-'))!
    await sourceInput.setValue('変更したB情報源')
    await click('保存')
    const payload = JSON.parse(sent!.body as string)
    expect(payload.target_order).toHaveLength(3)
    expect(payload.target_order[0]).toEqual({ id: otherId })
    expect(payload.target_order[1]).toEqual({ client_key: payload.targets.find((target: { id: string | null }) => target.id === null).client_key })
    expect(payload.target_order[2]).toEqual({ id })
    expect(payload.targets).toHaveLength(1)
    expect(payload.sources).toMatchObject([{ watch_target_id: otherId, name: '変更したB情報源' }])
    expect(app.find('#edit-title').exists()).toBe(false)
    expect(app.findAll('.collection-settings article section h4').map(node => node.text())).toEqual(['対象B（OFF）', '新規対象（ON）', '対象A（OFF）'])
    await router.push('/collections')
    await flushPromises()
    await router.push(`/collections/${id}`)
    await flushPromises()
    expect(app.findAll('.collection-settings article section h4').map(node => node.text())).toEqual(['対象B（OFF）', '新規対象（ON）', '対象A（OFF）'])
  })
  test('toggles saved target states in the draft and persists them with the same ordered/source update', async () => {
    const source = { id: collectionID2, watch_target_id: otherId, name: 'B情報源', url: 'https://example.com/b', instruction: 'Bの情報源指示' }
    const newTargetID = '01ARZ3NDEKTSV4RRFFQ69G5FAY'
    const targetA = { ...existing, id, name: '対象A', enabled: true, display_order: 0, sources: [] }
    const targetB = { ...existing, id: otherId, name: '対象B', enabled: false, display_order: 1, sources: [source] }
    let current = { ...collection, targets: [targetA, targetB] }
    let sent: RequestInit | undefined
    const { app } = await start(`/collections/${id}`, (path, options) => {
      if (path === '/api/me') { return me() }
      if (options.method === 'PATCH') {
        sent = options
        const body = JSON.parse(options.body as string)
        const newChange = body.targets?.find((change: { id: string | null }) => change.id === null)
        const persistedNew = { id: newTargetID, name: newChange?.name ?? '新規', instruction: newChange?.instruction ?? '', enabled: true, display_order: 0, sources: [] }
        current = {
          ...current,
          version: '2',
          targets: body.target_order.map((entry: { id?: string, client_key?: string }, index: number) => {
            const target = entry.id === id ? targetA : entry.id === otherId ? targetB : persistedNew
            const changed = entry.id === undefined
              ? newChange && { name: newChange.name, instruction: newChange.instruction }
              : body.targets?.find((change: { id: string | null }) => change.id === entry.id)
            return { ...target, ...changed, display_order: index, sources: target.id === otherId && body.sources ? [{ ...source, ...body.sources[0] }] : target.sources }
          }),
        }
        return response({ id, version: '2' })
      }
      return response(current)
    })
    await click('編集')
    expect(app.text()).toContain('保存する状態：ON')
    await click('対象 1をOFFにする')
    await click('対象 2をONにする')
    expect(app.find('#edit-title').exists()).toBe(true)
    expect(app.find('button[aria-label="対象 1をONにする"]').exists()).toBe(true)
    expect(app.find('button[aria-label="対象 2をOFFにする"]').exists()).toBe(true)
    await click('対象 2を上へ')
    expect(app.findAll('section[aria-labelledby="targets-title"] > fieldset').map(row => row.text().match(/保存する状態：(?:ON|OFF)/)?.[0])).toEqual(['保存する状態：ON', '保存する状態：OFF'])
    await click('対象を追加')
    await app.get('#target-name-2').setValue('ON固定の新規')
    const targetRows = app.findAll('section[aria-labelledby="targets-title"] > fieldset')
    expect(targetRows[2].text()).toContain('保存する状態：ON（保存後もON）')
    expect(targetRows[2].findAll('button[aria-label]').filter(button => /を(?:ON|OFF)にする$/.test(button.attributes('aria-label') ?? '')).length).toBe(0)
    const sourceInput = app.findAll('input').find(input => input.attributes('id')?.startsWith('source-name-'))!
    await sourceInput.setValue('明示変更したB情報源')
    await click('保存')
    const payload = JSON.parse(sent!.body as string)
    expect(payload.targets).toMatchObject([
      { id: otherId, enabled: true },
      { id, enabled: false },
      { id: null, name: 'ON固定の新規' },
    ])
    expect(payload.targets[2]).not.toHaveProperty('enabled')
    expect(payload.sources).toMatchObject([{ watch_target_id: otherId, name: '明示変更したB情報源' }])
    expect(app.find('#edit-title').exists()).toBe(false)
    expect(app.findAll('.collection-settings article section h4').map(node => node.text())).toEqual(['対象B（ON）', '対象A（OFF）', 'ON固定の新規（ON）'])
  })

  test('deletes a saved source only on the combined save and preserves the Target when it becomes empty', async () => {
    const source = { id: collectionID2, watch_target_id: otherId, name: '削除するsource', url: 'https://example.com/source', instruction: '' }
    const target = { ...existing, id: otherId, name: 'sourceを持つ対象', sources: [source] }
    let current = { ...collection, targets: [target] }
    let sent: RequestInit | undefined
    const { app } = await start(`/collections/${id}`, (path, options) => {
      if (path === '/api/me') { return me() }
      if (options.method === 'PATCH') {
        sent = options
        const body = JSON.parse(options.body as string)
        current = { ...current, version: '2', targets: [{ ...target, sources: target.sources.filter(item => !body.delete_source_ids?.includes(item.id)) }] }
        return response({ id, version: '2' })
      }
      return response(current)
    })
    await click('編集')
    await click('情報源を削除')
    expect(app.text()).toContain('削除予定')
    expect(app.text()).toContain('削除するsource：https://example.com/source')
    expect(app.text()).toContain('保存完了まで変わりません')
    await click('削除予定を取り消す')
    expect(app.find('button[aria-label="情報源を削除"]').exists()).toBe(true)
    await click('情報源を削除')
    await click('保存')
    const payload = JSON.parse(sent!.body as string)
    expect(payload.delete_source_ids).toEqual([source.id])
    expect(payload.sources).toBeUndefined()
    expect(current.targets).toHaveLength(1)
    expect(current.targets[0].sources).toHaveLength(0)
    expect(app.text()).toContain('登録情報源はありません。')
    expect(app.text()).toContain('sourceを持つ対象')
  })

  test('rebasing source deletion onto latest values drops already deleted IDs and pending deletions', async () => {
    const source = { id: collectionID2, watch_target_id: otherId, name: '別タブで削除されるsource', url: 'https://example.com/source', instruction: '' }
    const target = { ...existing, id: otherId, name: '対象', sources: [source] }
    const latest = { ...collection, version: '2', targets: [{ ...target, sources: [] }] }
    let sent: RequestInit | undefined
    let patchCount = 0
    const { app } = await start(`/collections/${id}`, (path, options) => {
      if (path === '/api/me') { return me() }
      if (options.method === 'PATCH') {
        sent = options
        patchCount += 1
        return patchCount === 1 ? response({ error: { code: 'update_conflict' } }, 409) : response({ id, version: '3' })
      }
      if (path === `/api/collections/${id}` && patchCount > 0) { return response(latest) }
      return response({ ...collection, targets: [target] })
    })
    await click('編集')
    await click('情報源を削除')
    await click('保存')
    await click('最新値を確認')
    await flushPromises()
    expect(app.text()).toContain('登録情報源はありません。')
    await click('最新値で編集し直す')
    expect(app.findAll('input[id^="source-name-"]')).toHaveLength(0)
    expect(app.text()).not.toContain('別タブで削除されるsource')
    await app.get('#collection-name').setValue('最新値からの編集')
    await click('保存')
    const payload = JSON.parse(sent!.body as string)
    expect(payload.delete_source_ids).toBeUndefined()
    expect(payload.sources).toBeUndefined()
  })

  test('source edit replacement by deletion keeps the 20-row budget while a 21st source deletion is blocked', async () => {
    const sources = Array.from({ length: 21 }, (_, index) => ({ id: `01ARZ3NDEKTSV4RRFFQ69G5${index.toString(16).toUpperCase().padStart(3, '0')}`, watch_target_id: otherId, name: `情報源${index}`, url: `https://example.com/${index}`, instruction: '' }))
    const target = { ...existing, id: otherId, sources }
    const { app } = await start(`/collections/${id}`, path => path === '/api/me' ? me() : response({ ...collection, targets: [target] }))
    await click('編集')
    const nameInputs = app.findAll('input[id^="source-name-"]')
    for (const input of nameInputs.slice(0, 20)) {
      await input.setValue(`${(input.element as HTMLInputElement).value}編集`)
    }
    const sourceRows = app.findAll('section[aria-labelledby^="sources-title-"] > fieldset')
    await sourceRows[0]!.find('button[aria-label="情報源を削除"]').trigger('click')
    await flushPromises()
    expect(sourceRows[0]!.text()).toContain('削除予定')
    await sourceRows[20]!.find('button[aria-label="情報源を削除"]').trigger('click')
    await flushPromises()
    expect(app.text()).toContain('追加・編集・削除は合計20行まで')
    expect(sourceRows[20]!.text()).not.toContain('削除予定')
  })
  test('target retry retains exact payload and key; all fields freeze; conflict compares and resets whole draft', async () => {
    const attempts: RequestInit[] = []
    let reads = 0
    const { app } = await start(`/collections/${id}`, (path, options) => {
      if (path === '/api/me') { return me() }
      if (options.method === 'PATCH') {
        attempts.push(options)
        if (attempts.length === 1) { throw new Error('lost response') }
        return response({ error: { code: 'update_conflict' } }, 409)
      }
      return response({ ...collection, version: ++reads === 1 ? '1' : '2', targets: [{ ...existing, name: reads === 1 ? existing.name : '他タブの対象' }] })
    })
    await click('編集')
    await click('対象を追加')
    await app.get('#target-name-1').setValue('保持する下書き')
    await click('保存')
    expect(app.findAll('fieldset').every(field => field.attributes('disabled') !== undefined)).toBe(true)
    await click('同じ内容で再試行')
    expect(attempts[1].body).toBe(attempts[0].body)
    expect(attempts[1].headers).toEqual(attempts[0].headers)
    await click('最新値を確認')
    expect(app.get('.latest-settings').text()).toContain('他タブの対象')
    expect((app.get('#target-name-1').element as HTMLInputElement).value).toBe('保持する下書き')
    await click('最新値で編集し直す')
    expect(app.find('#target-name-1').exists()).toBe(false)
    expect((app.get('#target-name-0').element as HTMLInputElement).value).toBe('他タブの対象')
  })
  test('twenty changes is a per-request limit, and unchanged rows are not sent', async () => {
    const targets = Array.from({ length: 21 }, (_, i) => ({ ...existing, id: `000000000000000000000000${String(i).padStart(2, '0')}` }))
    const { app, fetch } = await start(`/collections/${id}`, path => path === '/api/me' ? me() : response({ ...collection, targets }))
    await click('編集')
    for (let i = 0; i < 21; i++) { await app.get(`#target-name-${i}`).setValue(`変更${i}`) }
    await click('保存')
    expect(app.text()).toContain('変更を減らして保存')
    expect(fetch.mock.calls.filter(([, opts]) => opts.method === 'PATCH')).toHaveLength(0)
    await app.get('#target-name-20').setValue(existing.name)
    await click('保存')
    const sent = fetch.mock.calls.filter(([, opts]) => opts.method === 'PATCH')
    expect(JSON.parse(sent[0][1].body as string).targets).toHaveLength(20)
  })
})

describe('Collection source atomic editing', () => {
  const source = { id, name: '<b>既存情報源</b>', url: 'https://EXAMPLE.com/Original', instruction: '' }
  const target = { id: otherId, name: '保存済み対象', instruction: '', enabled: true, display_order: 0, sources: [source] }
  test('submits only changed sources with body/target; preserves raw URL and freezes exact retry', async () => {
    const attempts: RequestInit[] = []
    const { app } = await start(`/collections/${id}`, (path, options) => {
      if (path === '/api/me') { return me() }
      if (options.method === 'PATCH') { attempts.push(options); return response({}, 500) }
      return response({ ...collection, targets: [target] })
    })
    expect(app.find('b').exists()).toBe(false)
    expect(app.find('a[href^="https:"]').exists()).toBe(false)
    await click('編集')
    await app.get('#collection-name').setValue('本体変更')
    await app.get('#target-name-0').setValue('対象変更')
    await click('情報源を追加')
    const names = app.findAll('input[id^="source-name-"]')
    const urls = app.findAll('input[id^="source-url-"]')
    await names[1].setValue('新規情報源')
    await urls[1].setValue('https://EXAMPLE.com/New?q=日本語')
    await click('保存')
    const body = JSON.parse(attempts[0].body as string)
    expect(body).toMatchObject({ name: '本体変更', targets: [{ id: otherId, name: '対象変更' }], sources: [{ id: null, watch_target_id: otherId, name: '新規情報源', url: 'https://EXAMPLE.com/New?q=日本語', instruction: '' }] })
    expect(body.sources).toHaveLength(1)
    expect(app.findAll('fieldset').every(field => (field.element as HTMLFieldSetElement).disabled)).toBe(true)
    await click('同じ内容で再試行')
    expect(attempts[1].body).toBe(attempts[0].body)
    expect(attempts[1].headers).toEqual(attempts[0].headers)
  })
  test('validates URL, cancels only new sources, and keeps new target restriction visible', async () => {
    const { app, fetch } = await start(`/collections/${id}`, path => path === '/api/me' ? me() : response({ ...collection, targets: [target] }))
    await click('編集')
    expect(app.findAll('button').some(b => b.text() === '情報源の追加を取り消す')).toBe(false)
    await app.get('input[id^="source-url-"]').setValue('https://user:pass@example.com')
    await click('保存')
    expect(app.text()).toContain('認証情報')
    expect(document.activeElement?.id).toMatch(/^source-url-/)
    expect(fetch.mock.calls.filter(([,o]) => o.method === 'PATCH')).toHaveLength(0)
    await click('情報源を追加')
    await click('情報源の追加を取り消す')
    expect(app.findAll('input[id^="source-name-"]')).toHaveLength(1)
    await click('対象を追加')
    expect(app.text()).toContain('対象を保存してから情報源を追加')
  })
  test('conflict preserves sources and compares latest values; explicit restart drops all new drafts', async () => {
    let reads = 0
    const { app } = await start(`/collections/${id}`, (path, options) => {
      if (path === '/api/me') { return me() }
      if (options.method === 'PATCH') { return response({ error: { code: 'update_conflict' } }, 409) }
      return response({ ...collection, version: ++reads === 1 ? '1' : '2', targets: [{ ...target, sources: [{ ...source, name: reads === 1 ? source.name : '先行情報源', url: 'https://example.com/latest' }] }] })
    })
    await click('編集')
    await app.get('input[id^="source-name-"]').setValue('保持する編集')
    await click('情報源を追加')
    await app.findAll('input[id^="source-name-"]')[1].setValue('保持する新規')
    await app.findAll('input[id^="source-url-"]')[1].setValue('https://example.com/new')
    await click('保存')
    await click('最新値を確認')
    expect(app.get('.latest-settings').text()).toContain('先行情報源')
    expect(app.get('.latest-settings').text()).toContain('https://example.com/latest')
    expect((app.get('input[id^="source-name-"]').element as HTMLInputElement).value).toBe('保持する編集')
    expect(app.findAll('input[id^="source-name-"]')).toHaveLength(2)
    await click('最新値で編集し直す')
    expect(app.findAll('input[id^="source-name-"]')).toHaveLength(1)
    expect((app.get('input[id^="source-name-"]').element as HTMLInputElement).value).toBe('先行情報源')
  })
  test.each(['route', 'cancel', 'logout'])('clears source drafts on %s and discards delayed save', async action => {
    const pending = deferred<Response>()
    const { app, router } = await start(`/collections/${id}`, (path, options) => {
      if (path === '/api/me') { return me() }
      if (path === '/api/logout') { return response(null, 204) }
      if (options.method === 'PATCH') { return pending.promise }
      return response({ ...collection, targets: [target] })
    })
    await click('編集')
    await app.get('input[id^="source-name-"]').setValue('遅い情報源下書き')
    await app.get('form').trigger('submit')
    await flushPromises()
    if (action === 'route') { await router.push('/me') } else { await click(action === 'cancel' ? '詳細へ戻る' : 'ログアウト') }
    await flushPromises()
    pending.resolve(response({ id, version: '2' }))
    await flushPromises()
    expect(app.find('input[id^="source-name-"]').exists()).toBe(false)
    expect(app.text()).not.toContain('遅い情報源下書き')
  })
})

test('untouched legacy source values do not block body/target edits or get resubmitted', async () => {
  const legacy = { id, name: '旧情報源', url: 'legacy-url-value', instruction: '' }
  const target = { id: otherId, name: '旧対象', instruction: '', enabled: false, display_order: 0, sources: [legacy] }
  const attempts: RequestInit[] = []
  const { app } = await start(`/collections/${id}`, (path, options) => {
    if (path === '/api/me') { return me() }
    if (options.method === 'PATCH') { attempts.push(options); return response({}, 500) }
    return response({ ...collection, targets: [target] })
  })
  await click('編集')
  await app.get('#collection-name').setValue('旧情報源を維持して本体編集')
  await app.get('#target-name-0').setValue('対象も編集')
  await click('保存')
  expect(attempts).toHaveLength(1)
  expect(JSON.parse(attempts[0].body as string).sources).toBeUndefined()
})

test('source change count spans all targets and does not cap registration count', async () => {
  const sources = Array.from({ length: 21 }, (_, i) => ({ id: `000000000000000000000000${String(i).padStart(2, '0')}`, name: '情報源', url: 'https://example.com', instruction: '' }))
  const target = { id: otherId, name: '対象', instruction: '', enabled: true, display_order: 0, sources }
  const attempts: RequestInit[] = []
  const { app } = await start(`/collections/${id}`, (path, options) => {
    if (path === '/api/me') { return me() }
    if (options.method === 'PATCH') { attempts.push(options); return response({}, 500) }
    return response({ ...collection, targets: [target] })
  })
  await click('編集')
  expect(app.findAll('input[id^="source-name-"]')).toHaveLength(21)
  for (const name of app.findAll('input[id^="source-name-"]')) { await name.setValue('変更') }
  await click('保存')
  expect(attempts).toHaveLength(0)
  expect(app.text()).toContain('情報源の追加・編集・削除は合計20行まで')
  await app.findAll('input[id^="source-name-"]')[20].setValue('情報源')
  await click('保存')
  expect(JSON.parse(attempts[0].body as string).sources).toHaveLength(20)
  expect(JSON.parse(attempts[0].body as string).targets).toBeUndefined()
})

describe('Schedule integrated Collection editing', () => {
  test.each([null, { id: otherId, cron_expression: 'legacy-unparsed-expression' }])('omits unchanged unset or legacy Schedule', async schedule => {
    const attempts: RequestInit[] = []
    const { app } = await start(`/collections/${id}`, (path, options) => {
      if (path === '/api/me') { return me() }
      if (options.method === 'PATCH') { attempts.push(options); return response({}, 500) }
      return response({ ...collection, schedule })
    })
    await click('編集')
    await app.get('#collection-name').setValue('本体だけ変更')
    await click('保存')
    expect(attempts).toHaveLength(1)
    expect(JSON.parse(attempts[0].body as string).schedule).toBeUndefined()
  })
  test.each([null, { id: otherId, cron_expression: '0 7 * * *' }])('adds/edits Schedule with exact uncertain retry and input locking', async schedule => {
    const attempts: RequestInit[] = []
    const { app } = await start(`/collections/${id}`, (path, options) => {
      if (path === '/api/me') { return me() }
      if (options.method === 'PATCH') { attempts.push(options); return response({}, 500) }
      return response({ ...collection, schedule })
    })
    await click('編集')
    await app.get('#schedule-cron').setValue('0 25 * * *')
    await click('保存')
    expect(attempts).toHaveLength(0)
    expect(document.activeElement?.id).toBe('schedule-cron')
    await app.get('#schedule-cron').setValue(' 0 7,19 * * * ')
    await app.get('#collection-name').setValue('本体も同時に')
    await click('保存')
    expect(JSON.parse(attempts[0].body as string)).toMatchObject({ name: '本体も同時に', schedule: { id: schedule?.id ?? null, cron_expression: ' 0 7,19 * * * ' } })
    expect(app.findAll('fieldset').every(field => field.attributes('disabled') !== undefined)).toBe(true)
    await click('同じ内容で再試行')
    expect(attempts[1].body).toBe(attempts[0].body)
    expect(attempts[1].headers).toEqual(attempts[0].headers)
  })
  test('drafts Schedule deletion, restores the edited expression on undo, and deletes only on the combined save', async () => {
    const schedule = { id: otherId, cron_expression: '0 7 * * *' }
    let current: Omit<typeof collection, 'schedule'> & { schedule: typeof schedule | null } = { ...collection, schedule }
    const attempts: RequestInit[] = []
    const { app } = await start(`/collections/${id}`, (path, options) => {
      if (path === '/api/me') { return me() }
      if (options.method === 'PATCH') { attempts.push(options); current = { ...current, version: '2', schedule: null }; return response({ id, version: '2' }) }
      return response(current)
    })
    await click('編集')
    await app.get('#schedule-cron').setValue('invalid draft')
    await click('スケジュールを削除')
    expect(app.text()).toContain('スケジュール削除予定（日本時間）：0 7 * * *')
    expect(document.activeElement?.id).toBe('schedule-delete-undo')
    expect(app.find('#schedule-cron').exists()).toBe(false)
    expect(attempts).toHaveLength(0)
    await click('スケジュールの削除予定を取り消す')
    expect((app.get('#schedule-cron').element as HTMLInputElement).value).toBe('invalid draft')
    expect(document.activeElement?.id).toBe('schedule-cron')
    await click('スケジュールを削除')
    await app.get('#collection-name').setValue('削除と同時に本体を保存')
    await click('保存')
    expect(JSON.parse(attempts[0]!.body as string)).toMatchObject({ name: '削除と同時に本体を保存', delete_schedule_id: otherId })
    expect(JSON.parse(attempts[0]!.body as string).schedule).toBeUndefined()
    expect(app.find('#edit-title').exists()).toBe(false)
  })
  test('Schedule deletion retry freezes and preserves the exact body and key, and logout clears it', async () => {
    const attempts: RequestInit[] = []
    const { app } = await start(`/collections/${id}`, (path, options) => {
      if (path === '/api/me') { return me() }
      if (path === '/api/logout') { return response(null, 204) }
      if (options.method === 'PATCH') { attempts.push(options); return response({}, 500) }
      return response({ ...collection, schedule: { id: otherId, cron_expression: '0 7 * * *' } })
    })
    await click('編集')
    await click('スケジュールを削除')
    await click('保存')
    expect(app.findAll('fieldset').every(field => field.attributes('disabled') !== undefined)).toBe(true)
    expect(app.text()).toContain('スケジュール削除予定')
    await click('同じ内容で再試行')
    expect(attempts).toHaveLength(2)
    expect(attempts[1]!.body).toBe(attempts[0]!.body)
    expect(attempts[1]!.headers).toEqual(attempts[0]!.headers)
    await click('ログアウト')
    expect(app.text()).not.toContain('スケジュール削除予定')
  })
  test('Schedule deletion conflict preserves the draft then rebases to no Schedule without stale deletion IDs', async () => {
    const attempts: RequestInit[] = []
    const { app } = await start(`/collections/${id}`, (path, options) => {
      if (path === '/api/me') { return me() }
      if (options.method === 'PATCH') { attempts.push(options); return response({ error: { code: 'update_conflict' } }, 409) }
      return response({ ...collection, version: attempts.length ? '2' : '1', schedule: attempts.length ? null : { id: otherId, cron_expression: '0 7 * * *' } })
    })
    await click('編集')
    await click('スケジュールを削除')
    await click('保存')
    expect(app.text()).toContain('スケジュール削除予定')
    await click('最新値を確認')
    await click('最新値で編集し直す')
    expect(app.text()).not.toContain('スケジュール削除予定')
    expect((app.get('#schedule-cron').element as HTMLInputElement).value).toBe('')
    await click('保存')
    expect(JSON.parse(attempts[1]!.body as string).delete_schedule_id).toBeUndefined()
    expect(JSON.parse(attempts[1]!.body as string).schedule).toBeUndefined()
  })
  test('rejects empty existing Schedule and allows correction after definite 400', async () => {
    let calls = 0
    const { app } = await start(`/collections/${id}`, (path, options) => {
      if (path === '/api/me') { return me() }
      if (options.method === 'PATCH') { ++calls; return response({ error: { code: 'invalid_request' } }, 400) }
      return response({ ...collection, schedule: { id: otherId, cron_expression: '0 7 * * *' } })
    })
    await click('編集')
    await app.get('#schedule-cron').setValue('')
    await click('保存')
    expect(calls).toBe(0)
    expect(app.get('#schedule-error').text()).toContain('空にできません')
    await app.get('#schedule-cron').setValue('0 8 * * *')
    await click('保存')
    expect(calls).toBe(1)
    expect(app.findAll('fieldset').every(field => field.attributes('disabled') === undefined)).toBe(true)
    expect((app.get('#schedule-cron').element as HTMLInputElement).value).toBe('0 8 * * *')
  })
  test('compares new server Schedule while preserving the whole draft and restarts explicitly', async () => {
    let reads = 0
    const { app } = await start(`/collections/${id}`, (path, options) => {
      if (path === '/api/me') { return me() }
      if (options.method === 'PATCH') { return response({ error: { code: 'update_conflict' } }, 409) }
      return response({ ...collection, version: ++reads === 1 ? '1' : '2', schedule: reads === 1 ? null : { id: otherId, cron_expression: '0 9 * * *' } })
    })
    await click('編集')
    await app.get('#schedule-cron').setValue('0 8 * * *')
    await app.get('#collection-name').setValue('保持する本体')
    await click('対象を追加')
    await app.get('#target-name-0').setValue('保持する新規対象')
    await click('保存')
    await click('最新値を確認')
    expect(app.get('.latest-settings').text()).toContain('0 9 * * *')
    expect((app.get('#schedule-cron').element as HTMLInputElement).value).toBe('0 8 * * *')
    expect((app.get('#collection-name').element as HTMLInputElement).value).toBe('保持する本体')
    expect(app.find('#target-name-0').exists()).toBe(true)
    await click('最新値で編集し直す')
    expect((app.get('#schedule-cron').element as HTMLInputElement).value).toBe('0 9 * * *')
    expect((app.get('#collection-name').element as HTMLInputElement).value).toBe(collection.name)
    expect(app.find('#target-name-0').exists()).toBe(false)
    expect(app.text()).toContain('登録済みの式を空欄にして削除することはできません')
  })
  test.each(['route', 'cancel', 'logout', 'expire'])('clears Schedule on %s and discards late save', async action => {
    const pending = deferred<Response>()
    let patches = 0
    const { app, router } = await start(`/collections/${id}`, (path, options) => {
      if (path === '/api/me') { return me() }
      if (path === '/api/logout') { return response(null, 204) }
      if (options.method === 'PATCH') { ++patches; return pending.promise }
      return response(collection)
    })
    await click('編集')
    await app.get('#schedule-cron').setValue('0 11 * * *')
    await app.get('form').trigger('submit')
    await flushPromises()
    if (action === 'route') { await router.push('/me') }
    else if (action !== 'expire') { await click(action === 'cancel' ? '詳細へ戻る' : 'ログアウト') }
    pending.resolve(action === 'expire' ? unauthenticated() : response({ id, version: '2' }))
    await flushPromises()
    expect(patches).toBe(1)
    expect(app.find('#schedule-cron').exists()).toBe(false)
    expect(app.text()).not.toContain('0 11 * * *')
  })
})

describe('derived Report Markdown follows resource and authentication clearing', () => {
  const richReport = { ...report, body_markdown: '# 非公開本文\n\n**強調** [出典](https://example.com)' }
  test('logout start clears generated HTML even while logout fails, and it does not reappear', async () => {
    const logout = deferred<Response>()
    const { app } = await start(`/reports/${id}`, (path) => path === '/api/me' ? me() : path === '/api/logout' ? logout.promise : response(richReport))
    expect(app.get('.report-body h1').text()).toBe('非公開本文')
    expect(app.get('.report-body strong').text()).toBe('強調')
    await click('ログアウト')
    expect(app.find('.report-body').exists()).toBe(false)
    logout.resolve(response({}, 500))
    await flushPromises()
    expect(app.find('.report-body').exists()).toBe(false)
    expect(app.text()).not.toContain('非公開本文')
  })
  test('identity recheck clears old HTML; a 401 from Report read erases it and safely redirects', async () => {
    let reads = 0
    const delayed = deferred<Response>()
    const { app, router } = await start(`/reports/${id}`, path => path === '/api/me' ? me() : ++reads === 1 ? response(richReport) : delayed.promise)
    expect(app.find('.report-body a').exists()).toBe(true)
    window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }))
    await flushPromises()
    expect(app.find('.report-body').exists()).toBe(false)
    delayed.resolve(unauthenticated())
    await flushPromises()
    expect(app.find('.report-body').exists()).toBe(false)
    expect(router.currentRoute.value.fullPath).toBe('/login?return_to='+encodeURIComponent(`/reports/${id}`))
    expect(app.text()).not.toContain('非公開本文')
  })
  test.each(['route', 'logout'])('late Report response after %s cannot create derived HTML', async action => {
    const delayed = deferred<Response>()
    const { app, router } = await start(`/reports/${id}`, path => path === '/api/me' ? me() : path === '/api/logout' ? response(null, 204) : delayed.promise)
    if (action === 'route') { await router.push('/me') } else { await click('ログアウト') }
    delayed.resolve(response(richReport))
    await flushPromises()
    expect(app.find('.report-body').exists()).toBe(false)
    expect(app.text()).not.toContain('非公開本文')
  })
})

describe('Report cursor continuation', () => {
  // Distinct PG microseconds inside one millisecond, with the opposite ID order.
  const rows = Array.from({ length: 35 }, (_, i) => ({ ...report, id: String(i).padStart(26, '0'), collection_name: '架空ページ'+i, scheduled_at: '2026-04-01T00:00:00.'+String(35-i).padStart(6, '0')+'Z' }))
  const first = { reports: rows.slice(0, 30), next_cursor: 'opaque_cursor_A' }
  const last = { reports: rows.slice(30), next_cursor: null }
  const count = () => wrapper!.findAll('a[href^="/reports/"]').filter(a => a.attributes('href') !== '/reports/daily' && !a.attributes('href')!.startsWith('/reports/collections')).length
  test('30 then 5 without duplicates; leaving and returning resets the first page', async () => {
    const { app, router, fetch } = await start('/reports', (path) => path === '/api/me' ? me() : path.includes('?cursor=') ? response(last) : path === '/api/reports' ? response(first) : response({ ...report, id: rows[0].id }))
    expect(count()).toBe(30)
    await click('もっと読む')
    expect(count()).toBe(35)
    expect(app.text()).toContain('すべての保存済みReportを表示しました')
    expect(fetch.mock.calls.map(([path]) => path)).toContain('/api/reports?cursor=opaque_cursor_A')
    await router.push('/reports/'+rows[0].id)
    await flushPromises()
    expect(app.find('.report-body').exists()).toBe(true)
    await router.push('/reports')
    await flushPromises()
    expect(count()).toBe(30)
    expect(app.find('.report-body').exists()).toBe(false)
  })
  test.each([
    response({}, 500), response({}), response({ reports: [rows[0]], next_cursor: null }),
    response({ reports: [...last.reports].reverse(), next_cursor: null }),
    response({ reports: last.reports, next_cursor: 'unexpected_cursor' }),
    response({ reports: last.reports }),
    response({ reports: first.reports, next_cursor: first.next_cursor }),
  ])('failed/malformed/overlapping/reversed continuation keeps old items and cursor for retry', async bad => {
    let attempts = 0
    const { app, fetch } = await start('/reports', path => path === '/api/me' ? me() : path.includes('?') ? ++attempts === 1 ? bad : response(last) : response(first))
    await click('もっと読む')
    expect(count()).toBe(30)
    expect(app.text()).toContain('同じ続きから再試行')
    await click('もっと読む')
    expect(count()).toBe(35)
    expect(fetch.mock.calls.filter(([path]) => path.includes('?')).map(([path]) => path)).toEqual(['/api/reports?cursor=opaque_cursor_A', '/api/reports?cursor=opaque_cursor_A'])
  })
  const older = (day: string, start: number) => Array.from({ length: 30 }, (_, i) => ({ ...report, id: String(start+i).padStart(26, '0'), collection_name: '追加ページ'+(start+i), scheduled_at: day+'T00:00:00.'+String(999999-i).padStart(6, '0')+'Z' }))
  test.each([
    { reports: [rows[30], rows[30]], next_cursor: null },
    { reports: [{ ...rows[0], id: '00000000000000000000000999' }], next_cursor: null },
    { reports: older('2026-03-31',100), next_cursor: first.next_cursor },
  ])('loadMore rejects duplicate IDs, new-ID cross-page reversal and repeated cursor without consuming the boundary', async bad => {
    let attempts = 0
    const { app, fetch } = await start('/reports', path => path === '/api/me' ? me() : path.includes('?') ? ++attempts === 1 ? response(bad) : response(last) : response(first))
    await click('もっと読む')
    expect(count()).toBe(30)
    expect(app.text()).toContain('同じ続きから再試行')
    await click('もっと読む')
    expect(count()).toBe(35)
    expect(fetch.mock.calls.filter(([path]) => path.includes('?')).map(([path]) => path)).toEqual(['/api/reports?cursor=opaque_cursor_A','/api/reports?cursor=opaque_cursor_A'])
  })
  test('loadMore rejects an older page whose next cursor cycles to a previously consumed cursor, then retries B', async () => {
    const second = { reports: older('2026-03-31',100), next_cursor: 'opaque_cursor_B' }
    const third = older('2026-03-30',200)
    let attempts = 0
    const { app, fetch } = await start('/reports', path => path === '/api/me' ? me() : !path.includes('?') ? response(first) : response(++attempts === 1 ? second : attempts === 2 ? { reports: third, next_cursor: 'opaque_cursor_A' } : { reports: third, next_cursor: null }))
    await click('もっと読む')
    expect(count()).toBe(60)
    await click('もっと読む')
    expect(count()).toBe(60)
    expect(app.text()).toContain('同じ続きから再試行')
    await click('もっと読む')
    expect(count()).toBe(90)
    expect(app.text()).toContain('すべての保存済みReportを表示しました')
    expect(fetch.mock.calls.filter(([path]) => path.includes('?')).map(([path]) => path)).toEqual(['/api/reports?cursor=opaque_cursor_A','/api/reports?cursor=opaque_cursor_B','/api/reports?cursor=opaque_cursor_B'])
  })
  test('double operation starts one continuation, with an unchanged opaque cursor', async () => {
    const pending = deferred<Response>()
    const { app, fetch } = await start('/reports', path => path === '/api/me' ? me() : path.includes('?') ? pending.promise : response(first))
    await click('もっと読む')
    await click('もっと読む')
    expect(fetch.mock.calls.filter(([path]) => path.includes('?'))).toHaveLength(1)
    expect(count()).toBe(30)
    expect(app.text()).toContain('続きを読み込んでいます')
    pending.resolve(response(last)); await flushPromises()
    expect(count()).toBe(35)
  })
  test('continuation 401 clears all rows/cursor and returns to /reports after login', async () => {
    const { app, router } = await start('/reports', path => path === '/api/me' ? me() : path.includes('?') ? unauthenticated() : response(first))
    await click('もっと読む')
    expect(count()).toBe(0)
    expect(app.text()).not.toContain('架空ページ')
    expect(router.currentRoute.value.fullPath).toBe('/login?return_to=%2Freports')
    expect(app.findAll('button').some(button => button.text() === 'もっと読む')).toBe(false)
  })
  test.each(['route', 'logout', 'identity'])('late continuation after %s does not resurrect rows or cursor', async action => {
    const pending = deferred<Response>()
    const { app, router } = await start('/reports', path => path === '/api/me' ? me() : path === '/api/logout' ? response(null, 204) : path.includes('?') ? pending.promise : response(first))
    await click('もっと読む')
    if (action === 'route') { await router.push('/me') }
    else if (action === 'logout') { await click('ログアウト') }
    else { window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true })) }
    await flushPromises()
    pending.resolve(response(last)); await flushPromises()
    expect(count()).toBe(action === 'identity' ? 30 : 0)
    expect(app.text()).not.toContain('架空ページ34')
  })
  test('timeout keeps already shown rows and retries the same cursor', async () => {
    let attempts = 0
    const { app, fetch } = await start('/reports', (path, options) => {
      if (path === '/api/me') { return me() }
      if (!path.includes('?')) { return response(first) }
      if (++attempts > 1) { return response(last) }
      return new Promise<Response>((_, reject) => options.signal?.addEventListener('abort', () => reject(new Error('timeout'))))
    })
    vi.useFakeTimers()
    await click('もっと読む')
    await vi.advanceTimersByTimeAsync(15001)
    await flushPromises()
    expect(count()).toBe(30)
    expect(app.text()).toContain('同じ続きから再試行')
    await click('もっと読む')
    expect(count()).toBe(35)
    expect(fetch.mock.calls.filter(([path]) => path.includes('?')).map(([path]) => path)).toEqual(['/api/reports?cursor=opaque_cursor_A', '/api/reports?cursor=opaque_cursor_A'])
  })
})

describe('daily Job cursor continuation', () => {
  // Distinct PG microseconds inside one millisecond, with the opposite ID order.
  const rows = Array.from({ length: 35 }, (_, i) => ({ ...report, status: 'succeeded', report_id: id, id: String(i).padStart(26, '0'), collection_name: '架空ページ'+i, scheduled_at: '2026-04-01T00:00:00.'+String(35-i).padStart(6, '0')+'Z' }))
  const first = { generation_jobs: rows.slice(0, 30), next_cursor: 'opaque_cursor_A' }
  const last = { generation_jobs: rows.slice(30), next_cursor: null }
  const count = () => wrapper!.findAll('.daily-job').length
  test('30 then 5 without duplicates; leaving and returning resets the first page', async () => {
    const { app, router, fetch } = await start('/reports/daily', (path) => path === '/api/me' ? me() : path.includes('?cursor=') ? response(last) : path === '/api/generation-jobs' ? response(first) : response({ ...report, status: 'succeeded', report_id: id, id: rows[0].id }))
    expect(count()).toBe(30)
    await click('もっと読む')
    expect(count()).toBe(35)
    expect(app.text()).toContain('すべての保存済み予定・結果を表示しました')
    expect(fetch.mock.calls.map(([path]) => path)).toContain('/api/generation-jobs?cursor=opaque_cursor_A')
    await router.push('/reports/'+rows[0].id)
    await flushPromises()
    expect(app.find('.report-body').exists()).toBe(true)
    await router.push('/reports/daily')
    await flushPromises()
    expect(count()).toBe(30)
    expect(app.find('.report-body').exists()).toBe(false)
  })
  test.each([
    response({}, 500), response({}), response({ generation_jobs: [rows[0]], next_cursor: null }),
    response({ generation_jobs: [...last.generation_jobs].reverse(), next_cursor: null }),
    response({ generation_jobs: last.generation_jobs, next_cursor: 'unexpected_cursor' }),
    response({ generation_jobs: last.generation_jobs }),
    response({ generation_jobs: first.generation_jobs, next_cursor: first.next_cursor }),
  ])('failed/malformed/overlapping/reversed continuation keeps old items and cursor for retry', async bad => {
    let attempts = 0
    const { app, fetch } = await start('/reports/daily', path => path === '/api/me' ? me() : path.includes('?') ? ++attempts === 1 ? bad : response(last) : response(first))
    await click('もっと読む')
    expect(count()).toBe(30)
    expect(app.text()).toContain('同じ続きから再試行')
    await click('もっと読む')
    expect(count()).toBe(35)
    expect(fetch.mock.calls.filter(([path]) => path.includes('?')).map(([path]) => path)).toEqual(['/api/generation-jobs?cursor=opaque_cursor_A', '/api/generation-jobs?cursor=opaque_cursor_A'])
  })
  const older = (day: string, start: number) => Array.from({ length: 30 }, (_, i) => ({ ...report, status: 'succeeded', report_id: id, id: String(start+i).padStart(26, '0'), collection_name: '追加ページ'+(start+i), scheduled_at: day+'T00:00:00.'+String(999999-i).padStart(6, '0')+'Z' }))
  test.each([
    { generation_jobs: [rows[30], rows[30]], next_cursor: null },
    { generation_jobs: [{ ...rows[0], id: '00000000000000000000000999' }], next_cursor: null },
    { generation_jobs: older('2026-03-31',100), next_cursor: first.next_cursor },
  ])('loadMore rejects duplicate IDs, new-ID cross-page reversal and repeated cursor without consuming the boundary', async bad => {
    let attempts = 0
    const { app, fetch } = await start('/reports/daily', path => path === '/api/me' ? me() : path.includes('?') ? ++attempts === 1 ? response(bad) : response(last) : response(first))
    await click('もっと読む')
    expect(count()).toBe(30)
    expect(app.text()).toContain('同じ続きから再試行')
    await click('もっと読む')
    expect(count()).toBe(35)
    expect(fetch.mock.calls.filter(([path]) => path.includes('?')).map(([path]) => path)).toEqual(['/api/generation-jobs?cursor=opaque_cursor_A','/api/generation-jobs?cursor=opaque_cursor_A'])
  })
  test('loadMore rejects an older page whose next cursor cycles to a previously consumed cursor, then retries B', async () => {
    const second = { generation_jobs: older('2026-03-31',100), next_cursor: 'opaque_cursor_B' }
    const third = older('2026-03-30',200)
    let attempts = 0
    const { app, fetch } = await start('/reports/daily', path => path === '/api/me' ? me() : !path.includes('?') ? response(first) : response(++attempts === 1 ? second : attempts === 2 ? { generation_jobs: third, next_cursor: 'opaque_cursor_A' } : { generation_jobs: third, next_cursor: null }))
    await click('もっと読む')
    expect(count()).toBe(60)
    await click('もっと読む')
    expect(count()).toBe(60)
    expect(app.text()).toContain('同じ続きから再試行')
    await click('もっと読む')
    expect(count()).toBe(90)
    expect(app.text()).toContain('すべての保存済み予定・結果を表示しました')
    expect(fetch.mock.calls.filter(([path]) => path.includes('?')).map(([path]) => path)).toEqual(['/api/generation-jobs?cursor=opaque_cursor_A','/api/generation-jobs?cursor=opaque_cursor_B','/api/generation-jobs?cursor=opaque_cursor_B'])
  })
  test('double operation starts one continuation, with an unchanged opaque cursor', async () => {
    const pending = deferred<Response>()
    const { app, fetch } = await start('/reports/daily', path => path === '/api/me' ? me() : path.includes('?') ? pending.promise : response(first))
    await click('もっと読む')
    await click('もっと読む')
    expect(fetch.mock.calls.filter(([path]) => path.includes('?'))).toHaveLength(1)
    expect(count()).toBe(30)
    expect(app.text()).toContain('続きを読み込んでいます')
    pending.resolve(response(last)); await flushPromises()
    expect(count()).toBe(35)
  })
  test('continuation 401 clears all rows/cursor and returns to /reports after login', async () => {
    const { app, router } = await start('/reports/daily', path => path === '/api/me' ? me() : path.includes('?') ? unauthenticated() : response(first))
    await click('もっと読む')
    expect(count()).toBe(0)
    expect(app.text()).not.toContain('架空ページ')
    expect(router.currentRoute.value.fullPath).toBe('/login?return_to=%2Freports%2Fdaily')
    expect(app.findAll('button').some(button => button.text() === 'もっと読む')).toBe(false)
  })
  test.each(['route', 'logout', 'identity'])('late continuation after %s does not resurrect rows or cursor', async action => {
    const pending = deferred<Response>()
    const { app, router } = await start('/reports/daily', path => path === '/api/me' ? me() : path === '/api/logout' ? response(null, 204) : path.includes('?') ? pending.promise : response(first))
    await click('もっと読む')
    if (action === 'route') { await router.push('/me') }
    else if (action === 'logout') { await click('ログアウト') }
    else { window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true })) }
    await flushPromises()
    pending.resolve(response(last)); await flushPromises()
    expect(count()).toBe(action === 'identity' ? 30 : 0)
    expect(app.text()).not.toContain('架空ページ34')
  })
  test('timeout keeps already shown rows and retries the same cursor', async () => {
    let attempts = 0
    const { app, fetch } = await start('/reports/daily', (path, options) => {
      if (path === '/api/me') { return me() }
      if (!path.includes('?')) { return response(first) }
      if (++attempts > 1) { return response(last) }
      return new Promise<Response>((_, reject) => options.signal?.addEventListener('abort', () => reject(new Error('timeout'))))
    })
    vi.useFakeTimers()
    await click('もっと読む')
    await vi.advanceTimersByTimeAsync(15001)
    await flushPromises()
    expect(count()).toBe(30)
    expect(app.text()).toContain('同じ続きから再試行')
    await click('もっと読む')
    expect(count()).toBe(35)
    expect(fetch.mock.calls.filter(([path]) => path.includes('?')).map(([path]) => path)).toEqual(['/api/generation-jobs?cursor=opaque_cursor_A', '/api/generation-jobs?cursor=opaque_cursor_A'])
  })
})

describe('daily Job display and refresh', () => {
  const statuses = ['queued', 'running', 'succeeded', 'failed'] as const
  const rows = statuses.map((status, i) => ({ id: String(4-i).padStart(26,'0'), collection_name: '予定'+status, scheduled_at: i < 2 ? '2026-04-01T15:00:00Z' : '2026-04-01T14:59:59Z', status, report_id: status === 'succeeded' ? id : null }))
  test('four Japanese states, only success linked and JST dates cross UTC midnight correctly', async () => {
    const { app } = await start('/reports/daily', path => path === '/api/me' ? me() : response({ generation_jobs: rows, next_cursor: null }))
    expect(app.findAll('.daily-job')).toHaveLength(4)
    expect(app.findAll('.daily-job a')).toHaveLength(1)
    expect(app.get('.daily-job a').attributes('href')).toBe('/reports/'+id)
    expect(app.findAll('.job-day h3').map(x => x.text())).toEqual(['2026/04/02','2026/04/01'])
    expect(app.findAll('time').map(x => x.text())).toEqual(['00:00:00','00:00:00','23:59:59','23:59:59'])
    expect(app.findAll('.job-status').map(x => x.text())).toEqual(['待機中','実行中','成功','失敗'])
  })
  test('refresh clears continuation, reads current state from first page and discards old continuation', async () => {
    const pending = deferred<Response>()
    const firstRows = Array.from({ length: 30 }, (_,i) => ({ ...rows[0], id: String(100-i).padStart(26,'0') }))
    let reads = 0
    const { app } = await start('/reports/daily', path => path === '/api/me' ? me() : path.includes('?') ? pending.promise : response(++reads === 1 ? { generation_jobs: firstRows, next_cursor: 'opaque' } : { generation_jobs: [{ ...rows[0], status: 'running' }], next_cursor: null }))
    await click('もっと読む')
    await click('更新')
    pending.resolve(response({ generation_jobs: [rows[3]], next_cursor: null }))
    await flushPromises()
    expect(app.findAll('.daily-job')).toHaveLength(1)
    expect(app.get('.job-status').text()).toBe('実行中')
    expect(app.text()).not.toContain('予定failed')
  })
  test('deep daily URL survives login, empty and malformed first page retry', async () => {
    let authenticated = false
    let reads = 0
    const { app, router } = await start('/reports/daily', path => {
      if (path === '/api/me') { return authenticated ? me() : unauthenticated() }
      if (path === '/api/login') { authenticated = true; return response(null,204) }
      return response(++reads === 1 ? {} : { generation_jobs: [], next_cursor: null })
    })
    expect(router.currentRoute.value.fullPath).toBe('/login?return_to=%2Freports%2Fdaily')
    await fillAndSubmit()
    expect(router.currentRoute.value.path).toBe('/reports/daily')
    expect(app.find('[role="alert"]').exists()).toBe(true)
    await click('予定・結果を再試行')
    expect(app.text()).toContain('保存済みの予定・結果はありません。')
  })
})

describe('daily route integration', () => {
  test('existing Report screen opens daily view without adding a primary navigation', async () => {
    const { app, router } = await start('/reports', path => path === '/api/me' ? me() : path === '/api/reports' ? response({ reports: [], next_cursor: null }) : response({ generation_jobs: [], next_cursor: null }))
    expect(app.findAll('nav a')).toHaveLength(3)
    await app.get('a[href="/reports/daily"]').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.path).toBe('/reports/daily')
    expect(app.text()).toContain('保存済みの予定・結果はありません。')
    expect(app.findAll('nav a')).toHaveLength(3)
  })
  test.each(['route', 'logout'])('late first Job response after %s cannot restore data', async action => {
    const pending = deferred<Response>()
    const { app, router } = await start('/reports/daily', path => path === '/api/me' ? me() : path === '/api/logout' ? response(null,204) : pending.promise)
    if (action === 'route') { await router.push('/me') } else { await click('ログアウト') }
    await flushPromises()
    pending.resolve(response({ generation_jobs:[{ id, collection_name:'遅延した非公開予定', scheduled_at:'2026-04-01T00:00:00Z',status:'queued',report_id:null }], next_cursor:null }))
    await flushPromises()
    expect(app.findAll('.daily-job')).toHaveLength(0)
    expect(app.text()).not.toContain('遅延した非公開予定')
  })
})

describe('Collection history route and selection', () => {
  const collections = [summary, { ...summary, id: collectionID2, name: '別の架空の設定', display_order: 1 }]
  const jobs = [
    { id, collection_name: '保存済み名', scheduled_at: '2026-11-27T03:04:05.123456Z', status: 'queued', report_id: null },
    { id: otherId, collection_name: '保存済み名', scheduled_at: '2026-11-27T03:04:04.123456Z', status: 'running', report_id: null },
    { id: collectionID2, collection_name: '保存済み名', scheduled_at: '2026-11-27T03:04:03.123456Z', status: 'succeeded', report_id: id },
    { id: '01ARZ3NDEKTSV4RRFFQ69G5FAY', collection_name: '保存済み名', scheduled_at: '2026-11-27T03:04:02.123456Z', status: 'failed', report_id: null },
  ]
  const page = (start: number, count: number, date = '2026-11-27') => Array.from({ length: count }, (_, offset) => {
    const index = start + offset
    const seconds = start === 0 ? 59 - offset : start < 60 ? 29 - offset : 59 - offset
    const day = start < 60 ? date : '2026-11-26'
    const time = start < 60 ? `00:00:${String(seconds).padStart(2, '0')}` : `23:59:${String(seconds).padStart(2, '0')}`
    return { ...jobs[0]!, id: '01ARZ3NDEKTSV4RRFFQ69G5F' + index.toString(16).toUpperCase().padStart(2, '0'), collection_name: `ページ${start}`, scheduled_at: `${day}T${time}.123456Z` }
  })
  const firstPage = { generation_jobs: page(0, 30), next_cursor: 'collection_cursor_A' }

  test('Report screen opens the selector without changing primary navigation', async () => {
    const { app, router } = await start('/reports', path => path === '/api/me' ? me() : path === '/api/reports' ? response({ reports: [], next_cursor: null }) : response({ collections }))
    expect(app.findAll('nav a')).toHaveLength(3)
    await app.get('a[href="/reports/collections"]').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.path).toBe('/reports/collections')
    expect(app.text()).toContain('架空の設定')
    expect(app.findAll('nav a')).toHaveLength(3)
  })

  test('deep selected URL survives login and shows all four states with only success linked', async () => {
    let authenticated = false
    const { app, router, fetch } = await start(`/reports/collections/${id}`, path => {
      if (path === '/api/me') { return authenticated ? me() : unauthenticated() }
      if (path === '/api/login') { authenticated = true; return response(null, 204) }
      if (path === '/api/collections') { return response({ collections }) }
      if (path === `/api/collections/${id}/generation-jobs`) { return response({ generation_jobs: jobs, next_cursor: null }) }
      return response({ error: { code: 'not_found' } }, 404)
    })
    expect(router.currentRoute.value.fullPath).toBe(`/login?return_to=%2Freports%2Fcollections%2F${id}`)
    await fillAndSubmit()
    expect(router.currentRoute.value.path).toBe(`/reports/collections/${id}`)
    expect(app.findAll('.collection-job')).toHaveLength(4)
    expect(app.findAll('.collection-job a')).toHaveLength(1)
    expect(app.get('.collection-job a').attributes('href')).toBe('/reports/' + id)
    expect(app.findAll('.collection-job span').map(node => node.text())).toEqual(['待機中', '実行中', '成功', '失敗'])
    expect(app.findAll('time')[0]!.text()).toBe('2026/11/27 12:04:05')
    const calls = fetch.mock.calls.map(([path]) => path)
    expect(calls.indexOf('/api/collections')).toBeLessThan(calls.indexOf(`/api/collections/${id}/generation-jobs`))
  })

  test('empty history differs from no current Collection and selection switches deep URLs', async () => {
    let candidates = collections
    const { app, router, fetch } = await start('/reports/collections', path => {
      if (path === '/api/me') { return me() }
      if (path === '/api/collections') { return response({ collections: candidates }) }
      if (path === `/api/collections/${collectionID2}/generation-jobs`) { return response({ generation_jobs: [], next_cursor: null }) }
      return response({ error: { code: 'not_found' } }, 404)
    })
    await app.get('#collection-jobs-choice').setValue(collectionID2)
    await flushPromises()
    expect(router.currentRoute.value.path).toBe(`/reports/collections/${collectionID2}`)
    expect(app.text()).toContain('まだレポートはありません')
    expect(fetch.mock.calls.map(([path]) => path)).toContain(`/api/collections/${collectionID2}/generation-jobs`)
    candidates = []
    await click('更新')
    expect(app.text()).toContain('見つかりません。')
    expect(app.findAll('#collection-jobs-choice option').map(option => option.text())).not.toContain('別の架空の設定')
    expect(fetch.mock.calls.filter(([path]) => path === `/api/collections/${collectionID2}/generation-jobs`)).toHaveLength(1)
  })

  test.each(['failed refresh', 'removed selection'])('clears stale options after %s', async outcome => {
    let listReads = 0
    const { app, fetch } = await start(`/reports/collections/${id}`, path => {
      if (path === '/api/me') { return me() }
      if (path === '/api/collections') {
        listReads++
        return outcome === 'failed refresh' && listReads > 1
          ? response({ error: { code: 'internal_error' } }, 500)
          : response({ collections: outcome === 'removed selection' && listReads > 1 ? [] : collections })
      }
      return response({ generation_jobs: [jobs[0]], next_cursor: null })
    })
    expect(app.findAll('#collection-jobs-choice option').map(option => option.text())).toContain('架空の設定')
    await click('更新')
    if (outcome === 'failed refresh') {
      expect(app.find('[role=alert]').exists()).toBe(true)
    } else {
      expect(app.text()).toContain('見つかりません。')
    }
    const options = app.findAll('#collection-jobs-choice option')
    expect(options.map(option => option.text())).not.toContain('架空の設定')
    expect(options.map(option => option.text())).not.toContain('別の架空の設定')
    expect(options.some(option => option.attributes('value') === id)).toBe(false)
    expect(fetch.mock.calls.filter(([path]) => path === `/api/collections/${id}/generation-jobs`)).toHaveLength(1)
  })

  test('no Collection candidate never calls the history API', async () => {
    const { app, fetch } = await start('/reports/collections', path => path === '/api/me' ? me() : response({ collections: [] }))
    expect(app.text()).toContain('表示できるCollectionはありません。')
    expect(fetch.mock.calls.map(([path]) => path)).toEqual(['/api/me', '/api/collections'])
  })

  test('switching selected Collection discards a delayed older response', async () => {
    const delayed = deferred<Response>()
    const firstPage = [{ ...jobs[0]!, id: '01ARZ3NDEKTSV4RRFFQ69G5FAY' }]
    const secondPage = [{ ...jobs[1]!, id: '01ARZ3NDEKTSV4RRFFQ69G5FAZ' }]
    const { app, router } = await start(`/reports/collections/${id}`, path => {
      if (path === '/api/me') { return me() }
      if (path === '/api/collections') { return response({ collections }) }
      if (path === `/api/collections/${id}/generation-jobs`) { return delayed.promise }
      return response({ generation_jobs: secondPage, next_cursor: null })
    })
    await router.push(`/reports/collections/${collectionID2}`)
    await flushPromises()
    expect(app.findAll('.collection-job')).toHaveLength(1)
    expect(app.text()).toContain('実行中')
    delayed.resolve(response({ generation_jobs: firstPage, next_cursor: null }))
    await flushPromises()
    expect(app.findAll('.collection-job')).toHaveLength(1)
    expect(app.text()).not.toContain('待機中')
  })

  test('a held Collection continuation cannot mix into the next Collection route', async () => {
    const continuation = deferred<Response>()
    const { app, router } = await start(`/reports/collections/${id}`, path => {
      if (path === '/api/me') { return me() }
      if (path === '/api/collections') { return response({ collections }) }
      if (path === `/api/collections/${id}/generation-jobs`) { return response(firstPage) }
      if (path.includes('/generation-jobs?cursor=collection_cursor_A')) { return continuation.promise }
      return response({ generation_jobs: [{ ...jobs[1]!, collection_name: '次Collection専用履歴' }], next_cursor: null })
    })
    await click('もっと読む')
    await router.push(`/reports/collections/${collectionID2}`)
    await flushPromises()
    expect(router.currentRoute.value.path).toBe(`/reports/collections/${collectionID2}`)
    expect(app.findAll('.collection-job')).toHaveLength(1)
    expect(app.text()).toContain('次Collection専用履歴')
    continuation.resolve(response({ generation_jobs: page(30, 5), next_cursor: null }))
    await flushPromises()
    expect(app.findAll('.collection-job')).toHaveLength(1)
    expect(app.text()).toContain('次Collection専用履歴')
    expect(app.text()).not.toContain('ページ30')
  })

  test('logout while a Collection continuation is pending cannot restore rows or candidate names', async () => {
    const continuation = deferred<Response>()
    const { app } = await start(`/reports/collections/${id}`, path => {
      if (path === '/api/me') { return me() }
      if (path === '/api/collections') { return response({ collections }) }
      if (path === `/api/collections/${id}/generation-jobs`) { return response(firstPage) }
      if (path.includes('cursor=collection_cursor_A')) { return continuation.promise }
      if (path === '/api/logout') { return response(null, 204) }
      return response({ generation_jobs: [], next_cursor: null })
    })
    await click('もっと読む')
    await click('ログアウト')
    expect(app.find('#password').exists()).toBe(true)
    continuation.resolve(response({ generation_jobs: page(30, 5), next_cursor: null }))
    await flushPromises()
    expect(app.findAll('.collection-job')).toHaveLength(0)
    expect(app.text()).not.toContain('架空の設定')
    expect(app.text()).not.toContain('ページ30')
  })

  test('a delayed Collection candidate response cannot restore options after a route switch', async () => {
    const oldCandidates = deferred<Response>()
    const freshCandidates = deferred<Response>()
    let listReads = 0
    const { app, router, fetch } = await start('/reports/collections', path => {
      if (path === '/api/me') { return me() }
      if (path === '/api/collections') { return ++listReads === 1 ? oldCandidates.promise : freshCandidates.promise }
      return response({ error: { code: 'not_found' } }, 404)
    })
    expect(app.find('#collection-jobs-choice').attributes('disabled')).toBeDefined()
    await router.push(`/reports/collections/${id}`)
    await flushPromises()
    expect(listReads).toBe(2)
    freshCandidates.resolve(response({ collections: [] }))
    await flushPromises()
    oldCandidates.resolve(response({ collections }))
    await flushPromises()
    expect(app.text()).toContain('見つかりません。')
    expect(app.findAll('#collection-jobs-choice option').map(option => option.text())).not.toContain('架空の設定')
    expect(app.findAll('#collection-jobs-choice option').map(option => option.text())).not.toContain('別の架空の設定')
    expect(fetch.mock.calls.map(([path]) => path).filter(path => path.includes('/generation-jobs'))).toEqual([])
  })

  test('a delayed Collection candidate response cannot restore options after logout', async () => {
    const candidates = deferred<Response>()
    const { app } = await start('/reports/collections', path => {
      if (path === '/api/me') { return me() }
      if (path === '/api/collections') { return candidates.promise }
      if (path === '/api/logout') { return response(null, 204) }
      return response({ error: { code: 'not_found' } }, 404)
    })
    await click('ログアウト')
    expect(app.find('#password').exists()).toBe(true)
    candidates.resolve(response({ collections }))
    await flushPromises()
    expect(app.findAll('#collection-jobs-choice option').map(option => option.text())).toEqual([])
    expect(app.text()).not.toContain('架空の設定')
    expect(app.text()).not.toContain('別の架空の設定')
  })

  test('a failed selected-history refresh clears newly verified candidate options', async () => {
    let historyReads = 0
    const { app } = await start(`/reports/collections/${id}`, path => {
      if (path === '/api/me') { return me() }
      if (path === '/api/collections') { return response({ collections }) }
      if (path === `/api/collections/${id}/generation-jobs`) {
        historyReads++
        return historyReads === 1
          ? response({ generation_jobs: [jobs[0]], next_cursor: null })
          : response({ error: { code: 'internal_error' } }, 500)
      }
      return response({ generation_jobs: [], next_cursor: null })
    })
    expect(app.findAll('#collection-jobs-choice option').map(option => option.text())).toContain('架空の設定')
    await click('更新')
    expect(app.find('[role=alert]').exists()).toBe(true)
    expect(app.findAll('#collection-jobs-choice option').map(option => option.text())).not.toContain('架空の設定')
    expect(app.findAll('#collection-jobs-choice option').map(option => option.text())).not.toContain('別の架空の設定')
  })

  test('a timed out Collection continuation retains rows and retries the same cursor once', async () => {
    let attempts = 0
    const { app, fetch } = await start(`/reports/collections/${id}`, (path, options) => {
      if (path === '/api/me') { return me() }
      if (path === '/api/collections') { return response({ collections }) }
      if (path === `/api/collections/${id}/generation-jobs`) { return response(firstPage) }
      if (path.includes('cursor=collection_cursor_A')) {
        attempts++
        if (attempts === 1) {
          return new Promise((_resolve, reject) => options.signal?.addEventListener('abort', () => reject(new Error('timeout'))))
        }
        return response({ generation_jobs: page(30, 5), next_cursor: null })
      }
      return response({ generation_jobs: [], next_cursor: null })
    })
    vi.useFakeTimers()
    await click('もっと読む')
    await click('もっと読む')
    expect(fetch.mock.calls.filter(([path]) => path.includes('cursor=')).length).toBe(1)
    expect(app.findAll('.collection-job')).toHaveLength(30)
    await vi.advanceTimersByTimeAsync(15_000)
    await flushPromises()
    expect(app.findAll('.collection-job')).toHaveLength(30)
    expect(app.text()).toContain('同じ続きから再試行')
    await click('もっと読む')
    expect(app.findAll('.collection-job')).toHaveLength(35)
    expect(fetch.mock.calls.filter(([path]) => path.includes('cursor=')).map(([path]) => path)).toEqual([
      `/api/collections/${id}/generation-jobs?cursor=collection_cursor_A`,
      `/api/collections/${id}/generation-jobs?cursor=collection_cursor_A`,
    ])
  })

  test('Collection continuation rejects reverse ordering and a cursor cycle across pages', async () => {
    let attempts = 0
    const second = page(30, 30)
    const third = page(60, 30)
    const { app } = await start(`/reports/collections/${id}`, path => {
      if (path === '/api/me') { return me() }
      if (path === '/api/collections') { return response({ collections }) }
      if (path === `/api/collections/${id}/generation-jobs`) { return response(firstPage) }
      if (path.endsWith('cursor=collection_cursor_A')) {
        attempts++
        return response(attempts === 1
          ? { generation_jobs: [...second].reverse(), next_cursor: null }
          : { generation_jobs: second, next_cursor: 'collection_cursor_B' })
      }
      if (path.endsWith('cursor=collection_cursor_B')) { return response({ generation_jobs: third, next_cursor: 'collection_cursor_A' }) }
      return response({ generation_jobs: [], next_cursor: null })
    })
    await click('もっと読む')
    expect(app.findAll('.collection-job')).toHaveLength(30)
    expect(app.text()).toContain('同じ続きから再試行')
    await click('もっと読む')
    expect(app.findAll('.collection-job')).toHaveLength(60)
    await click('もっと読む')
    expect(app.findAll('.collection-job')).toHaveLength(60)
    expect(app.text()).toContain('同じ続きから再試行')
  })

  test('a delayed continuation cannot restore old rows or options across an identity recheck', async () => {
    const continuation = deferred<Response>()
    const refreshedCandidates = deferred<Response>()
    const refreshedCandidatesMe = deferred<Response>()
    let meReads = 0
    let collectionReads = 0
    const { app, router } = await start(`/reports/collections/${id}`, path => {
      if (path === '/api/me') { return ++meReads === 1 ? me() : refreshedCandidatesMe.promise }
      if (path === '/api/collections') { return ++collectionReads === 1 ? response({ collections }) : refreshedCandidates.promise }
      if (path === `/api/collections/${id}/generation-jobs`) { return response(firstPage) }
      if (path.includes('cursor=collection_cursor_A')) { return continuation.promise }
      return response({ generation_jobs: [], next_cursor: null })
    })
    expect(app.findAll('.collection-job')).toHaveLength(30)
    await click('もっと読む')
    await router.push('/reports/collections')
    await flushPromises()
    expect(meReads).toBe(2)
    expect(app.findAll('.collection-job')).toHaveLength(0)
    expect(app.findAll('#collection-jobs-choice option').map(option => option.text())).not.toContain('架空の設定')
    continuation.resolve(response({ generation_jobs: page(30, 5), next_cursor: null }))
    await flushPromises()
    expect(app.findAll('.collection-job')).toHaveLength(0)
    expect(app.findAll('#collection-jobs-choice option').map(option => option.text())).not.toContain('架空の設定')
    refreshedCandidatesMe.resolve(me())
    await flushPromises()
    expect(collectionReads).toBe(2)
    expect(app.findAll('#collection-jobs-choice option').map(option => option.text())).toEqual(['選択してください'])
    refreshedCandidates.resolve(response({ collections: [] }))
    await flushPromises()
    expect(app.text()).toContain('表示できるCollectionはありません。')
    expect(app.findAll('#collection-jobs-choice option').map(option => option.text())).toEqual(['選択してください'])
  })

  test('refresh rechecks candidates and reads a changed status from the first page', async () => {
    let reads = 0
    const { app, fetch } = await start(`/reports/collections/${id}`, path => {
      if (path === '/api/me') { return me() }
      if (path === '/api/collections') { return response({ collections }) }
      return response({ generation_jobs: [{ ...jobs[0]!, status: ++reads === 1 ? 'running' : 'failed' }], next_cursor: null })
    })
    expect(app.get('.collection-job span').text()).toBe('実行中')
    await click('更新')
    expect(app.get('.collection-job span').text()).toBe('失敗')
    expect(fetch.mock.calls.filter(([path]) => path === '/api/collections')).toHaveLength(2)
  })

  test('continuation rejects malformed pages, preserves cursor and retries the same collection cursor', async () => {
    const prefix = '01ARZ3NDEKTSV4RRFFQ69G5F'
    const items = Array.from({ length: 35 }, (_, index) => ({ ...jobs[0]!, id: prefix + index.toString(16).toUpperCase().padStart(2,'0'), scheduled_at: `2026-11-27T03:04:${String(35-index).padStart(2,'0')}.123456Z` }))
    const first = { generation_jobs: items.slice(0, 30), next_cursor: 'collection_cursor_A' }
    const last = { generation_jobs: items.slice(30), next_cursor: null }
    let attempts = 0
    const { app, fetch } = await start(`/reports/collections/${id}`, path => {
      if (path === '/api/me') { return me() }
      if (path === '/api/collections') { return response({ collections }) }
      if (path.endsWith('/generation-jobs?cursor=collection_cursor_A')) { return response(++attempts === 1 ? { generation_jobs: [items[30], items[30]], next_cursor: null } : last) }
      return response(first)
    })
    expect(app.findAll('.collection-job')).toHaveLength(30)
    await click('もっと読む')
    expect(app.findAll('.collection-job')).toHaveLength(30)
    expect(app.text()).toContain('同じ続きから再試行')
    await click('もっと読む')
    expect(app.findAll('.collection-job')).toHaveLength(35)
    expect(fetch.mock.calls.filter(([path]) => path.includes('cursor=')).map(([path]) => path)).toEqual([
      `/api/collections/${id}/generation-jobs?cursor=collection_cursor_A`,
      `/api/collections/${id}/generation-jobs?cursor=collection_cursor_A`,
    ])
  })

  test('continuation 401 clears rows and returns to the selected deep URL login', async () => {
    const prefix = '01ARZ3NDEKTSV4RRFFQ69G5F'
    const first = { generation_jobs: Array.from({ length: 30 }, (_, i) => ({ ...jobs[0]!, id: prefix + i.toString(16).toUpperCase().padStart(2,'0'), scheduled_at: `2026-11-27T03:04:${String(35-i).padStart(2,'0')}.123456Z` })), next_cursor: 'collection_cursor_A' }
    const { app, router } = await start(`/reports/collections/${id}`, path => path === '/api/me' ? me() : path === '/api/collections' ? response({ collections }) : path.includes('cursor=') ? unauthenticated() : response(first))
    await click('もっと読む')
    expect(router.currentRoute.value.fullPath).toBe(`/login?return_to=%2Freports%2Fcollections%2F${id}`)
    expect(app.findAll('.collection-job')).toHaveLength(0)
  })
})

describe('Collection state editing', () => {
  const target = { id: otherId, name: 'ON対象', instruction: '', enabled: true, display_order: 0, sources: [] }
  const ready = { ...collection, targets: [target], schedule: { id: collectionID2, cron_expression: '0 7 * * *' } }
  test('disables ON until a target and Schedule exist, atomically saves config and ON, then stops with only state and version', async () => {
    const attempts: RequestInit[] = []
    let current = { ...collection, enabled: false, targets: [] as typeof target[], schedule: null as typeof ready.schedule | null }
    const { app } = await start(`/collections/${id}`, (path, options) => {
      if (path === '/api/me') { return me() }
      if (options.method === 'PATCH') {
        attempts.push(options)
        const body = JSON.parse(options.body as string)
        current = { ...current, enabled: body.enabled, version: String(Number(current.version) + 1), targets: [target], schedule: ready.schedule }
        return response({ id, version: current.version })
      }
      return response(current)
    })
    await click('編集')
    expect((app.get('#collection-enabled').element as HTMLInputElement).disabled).toBe(true)
    expect(app.text()).toContain('ONのウォッチ対象を1件以上登録')
    expect(app.text()).toContain('生成スケジュールを登録')
    await click('対象を追加')
    await app.get('#target-name-0').setValue('新しいON対象')
    expect((app.get('#collection-enabled').element as HTMLInputElement).disabled).toBe(true)
    await app.get('#schedule-cron').setValue('0 7 * * *')
    expect((app.get('#collection-enabled').element as HTMLInputElement).disabled).toBe(false)
    await app.get('#collection-enabled').setValue(true)
    await click('保存')
    expect(JSON.parse(attempts[0]!.body as string)).toMatchObject({ enabled: true, version: '1', schedule: { id: null, cron_expression: '0 7 * * *' } })
    expect(current.enabled).toBe(true)
    await click('編集')
    expect((app.get('#target-name-0').element.closest('fieldset') as HTMLFieldSetElement).disabled).toBe(true)
    await app.get('#collection-enabled').setValue(false)
    await click('保存')
    expect(JSON.parse(attempts[1]!.body as string)).toEqual({ version: '2', enabled: false })
    expect(current.enabled).toBe(false)
    expect(current.targets).toHaveLength(1)
    expect(current.schedule).toEqual(ready.schedule)
  })
  test('losing ON conditions preserves the chosen state but stops save until corrected or turned OFF', async () => {
    const attempts: RequestInit[] = []
    const { app } = await start(`/collections/${id}`, (path, options) => {
      if (path === '/api/me') { return me() }
      if (options.method === 'PATCH') { attempts.push(options); return response({}, 500) }
      return response(ready)
    })
    await click('編集')
    await app.get('#collection-enabled').setValue(true)
    await click('スケジュールを削除')
    await click('保存')
    expect(attempts).toHaveLength(0)
    expect((app.get('#collection-enabled').element as HTMLInputElement).checked).toBe(true)
    expect((app.get('#collection-enabled').element as HTMLInputElement).disabled).toBe(false)
    expect(app.text()).toContain('ONにする条件が不足')
    await app.get('#collection-enabled').setValue(false)
    await click('保存')
    expect(JSON.parse(attempts[0]!.body as string).enabled).toBeUndefined()
    expect(JSON.parse(attempts[0]!.body as string).delete_schedule_id).toBe(collectionID2)
  })
  test('readiness rejection preserves editable state/config drafts and creates a fresh request on correction', async () => {
    const attempts: RequestInit[] = []
    const { app } = await start(`/collections/${id}`, (path, options) => {
      if (path === '/api/me') { return me() }
      if (options.method === 'PATCH') { attempts.push(options); return response({ error: { code: 'collection_not_ready' } }, 409) }
      return response(ready)
    })
    await click('編集')
    await app.get('#collection-enabled').setValue(true)
    await app.get('#collection-name').setValue('保持する本体')
    await click('保存')
    expect((app.get('#collection-enabled').element as HTMLInputElement).checked).toBe(true)
    expect((app.get('#collection-name').element as HTMLInputElement).value).toBe('保持する本体')
    expect((app.get('#collection-name').element.closest('fieldset') as HTMLFieldSetElement).disabled).toBe(false)
    await app.get('#collection-name').setValue('修正した本体')
    await click('保存')
    expect(attempts).toHaveLength(2)
    expect(attempts[1]!.headers).not.toEqual(attempts[0]!.headers)
    expect(JSON.parse(attempts[1]!.body as string)).toMatchObject({ enabled: true, name: '修正した本体' })
  })
  test('latest ON can be restarted for state-only OFF instead of restoring stale config', async () => {
    const attempts: RequestInit[] = []
    const { app } = await start(`/collections/${id}`, (path, options) => {
      if (path === '/api/me') { return me() }
      if (options.method === 'PATCH') { attempts.push(options); return attempts.length === 1 ? response({ error: { code: 'update_conflict' } }, 409) : response({ id, version: '3' }) }
      return response(attempts.length ? { ...ready, enabled: true, version: '2', name: '別タブでON' } : ready)
    })
    await click('編集')
    await app.get('#collection-name').setValue('破棄する旧下書き')
    await click('保存')
    await click('最新値を確認')
    await click('最新値で編集し直す')
    expect((app.get('#collection-name').element as HTMLInputElement).value).toBe('別タブでON')
    expect((app.get('#collection-name').element.closest('fieldset') as HTMLFieldSetElement).disabled).toBe(true)
    await app.get('#collection-enabled').setValue(false)
    await click('保存')
    expect(JSON.parse(attempts[1]!.body as string)).toEqual({ version: '2', enabled: false })
  })
  test('state-only uncertain retry preserves exact payload/key and a late success cannot undo logout', async () => {
    const attempts: RequestInit[] = []
    const pending = deferred<Response>()
    const { app } = await start(`/collections/${id}`, (path, options) => {
      if (path === '/api/me') { return me() }
      if (path === '/api/logout') { return response(null, 204) }
      if (options.method === 'PATCH') { attempts.push(options); return attempts.length === 1 ? response({}, 500) : pending.promise }
      return response({ ...ready, enabled: true })
    })
    await click('編集')
    await app.get('#collection-enabled').setValue(false)
    await click('保存')
    expect(app.findAll('fieldset').every(field => field.attributes('disabled') !== undefined)).toBe(true)
    await click('同じ内容で再試行')
    expect(attempts[1]!.body).toBe(attempts[0]!.body)
    expect(attempts[1]!.headers).toEqual(attempts[0]!.headers)
    await click('ログアウト')
    pending.resolve(response({ id, version: '2' }))
    await flushPromises()
    expect(app.find('#collection-enabled').exists()).toBe(false)
    expect(app.find('#edit-title').exists()).toBe(false)
    expect(localStorage.length + sessionStorage.length).toBe(0)
  })
})

describe('Collection deletion confirmation', () => {
  const originalShowModal = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'showModal')
  const originalClose = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'close')
  afterEach(() => {
    // Dispose the component while its native-dialog test doubles still exist.
    wrapper?.unmount()
    wrapper = undefined
    for (const [name, descriptor] of [['showModal', originalShowModal], ['close', originalClose]] as const) {
      if (descriptor) { Object.defineProperty(HTMLDialogElement.prototype, name, descriptor) } else { Reflect.deleteProperty(HTMLDialogElement.prototype, name) }
    }
  })
  const modal = () => {
    Object.defineProperty(HTMLDialogElement.prototype, 'showModal', { configurable: true, value: () => { document.querySelector('dialog')?.setAttribute('open', '') } })
    Object.defineProperty(HTMLDialogElement.prototype, 'close', { configurable: true, value: () => { document.querySelector('dialog')?.removeAttribute('open') } })
  }
  const serve = (remove: (options: RequestInit) => Response | Promise<Response>) => (path: string, options: RequestInit) => {
    if (options.method === 'DELETE') { return remove(options) }
    if (path === '/api/collections/' + id) { return response(collection) }
    if (path === '/api/collections') { return response({ collections: [] }) }
    return me()
  }
  test('cancel and Escape send nothing; confirm removes then returns to list', async () => {
    modal()
    const remove = vi.fn((_options: RequestInit) => response(null, 204))
    const { router } = await start('/collections/' + id, serve(remove))
    await click('コレクションを削除')
    expect(wrapper!.get('dialog').text()).toContain('完了済みの生成履歴と保存済みレポートは残ります')
    await click('削除をやめる')
    expect(remove).not.toHaveBeenCalled()
    await click('コレクションを削除')
    await wrapper!.get('dialog').trigger('cancel')
    expect(wrapper!.find('dialog').exists()).toBe(false)
    expect(remove).not.toHaveBeenCalled()
    await click('コレクションを削除'); await click('削除する')
    expect(router.currentRoute.value.path).toBe('/collections')
    expect(remove).toHaveBeenCalledTimes(1)
    expect(JSON.parse(String(remove.mock.calls[0]![0].body))).toEqual({ version: '1' })
  })
  test('ambiguous response retries the same key/body and disables duplicate submission', async () => {
    modal()
    const pending = deferred<Response>()
    const seen: RequestInit[] = []
    await start('/collections/' + id, serve((options) => { seen.push(options); return seen.length === 1 ? pending.promise : response(null, 204) }))
    await click('コレクションを削除'); await click('削除する')
    expect(wrapper!.get('dialog').findAll('button').every(b => b.attributes('disabled') !== undefined)).toBe(true)
    pending.resolve(response({ error: { code: 'internal_error' } }, 500)); await flushPromises()
    await click('同じ削除要求で再試行')
    expect(seen).toHaveLength(2)
    expect(seen[0]!.headers).toEqual(seen[1]!.headers)
    expect(seen[0]!.body).toEqual(seen[1]!.body)
  })
  test.each([['delete_conflict', '別の更新が保存'], ['collection_has_active_jobs', '生成完了後に再度削除']])('definite %s requires fresh confirmation', async (code, message) => {
    modal()
    const remove = vi.fn(() => response({ error: { code } }, 409))
    await start('/collections/' + id, serve(remove))
    await click('コレクションを削除'); await click('削除する')
    expect(wrapper!.get('dialog').text()).toContain(message)
    expect(wrapper!.findAll('button').some(b => b.text() === '削除する')).toBe(false)
    await click('閉じて最新値を確認')
    expect(wrapper!.find('dialog').exists()).toBe(false)
    expect(document.activeElement).toBe(wrapper!.findAll('button').find(button => button.text() === 'コレクションを削除')!.element)
    await click('コレクションを削除')
    expect(remove).toHaveBeenCalledTimes(1)
  })
  test('missing Collection after confirmation reload focuses the settings heading', async () => {
    modal()
    let reads = 0
    await start('/collections/' + id, (path, options) => {
      if (options.method === 'DELETE') { return response({ error: { code: 'not_found' } }, 404) }
      if (path === '/api/collections/' + id) { return ++reads === 1 ? response(collection) : response({ error: { code: 'not_found' } }, 404) }
      return me()
    })
    await click('コレクションを削除'); await click('削除する')
    await click('閉じて最新値を確認')
    expect(wrapper!.text()).toContain('見つかりません。')
    expect(document.activeElement).toBe(wrapper!.get('#settings-title').element)
  })
  test('late confirmation reload never takes focus from another Collection', async () => {
    modal()
    const pending = deferred<Response>()
    let reads = 0
    const { router } = await start('/collections/' + id, (path, options) => {
      if (options.method === 'DELETE') { return response({ error: { code: 'delete_conflict' } }, 409) }
      if (path === '/api/collections/' + id) { return ++reads === 1 ? response(collection) : pending.promise }
      if (path === '/api/collections/' + otherId) { return response({ ...collection, id: otherId }) }
      return me()
    })
    await click('コレクションを削除'); await click('削除する')
    await click('閉じて最新値を確認')
    await router.push('/collections/' + otherId); await flushPromises()
    const chosen = wrapper!.findAll('button').find(button => button.text() === '編集')!.element
    chosen.focus()
    pending.resolve(response(collection)); await flushPromises()
    expect(router.currentRoute.value.path).toBe('/collections/' + otherId)
    expect(document.activeElement).toBe(chosen)
  })
  test('late success after navigation never redirects back or retains dialog', async () => {
    modal()
    const pending = deferred<Response>()
    const { router } = await start('/collections/' + id, serve(() => pending.promise))
    await click('コレクションを削除'); await click('削除する')
    await router.push('/me'); await flushPromises()
    pending.resolve(response(null, 204)); await flushPromises()
    expect(router.currentRoute.value.path).toBe('/me')
    expect(wrapper!.find('dialog').exists()).toBe(false)
  })
  test('401 clears confirmation and returns to protected login', async () => {
    modal()
    const { router } = await start('/collections/' + id, serve(() => response({ error: { code: 'unauthenticated' } }, 401)))
    await click('コレクションを削除'); await click('削除する')
    expect(router.currentRoute.value.path).toBe('/login')
    expect(wrapper!.find('dialog').exists()).toBe(false)
  })
})
