import assert from 'node:assert/strict'

export const verifyCollectionDelete = async ({ checkpoint, call, evaluate, waitFor, navigate, click, submit, fixture, stopDB, startDB, token }) => {
  const data = fixture.collection_delete
  const path = '/collections/' + data.collection_id
  const ready = "[...document.querySelectorAll('button')].some(b=>b.textContent==='コレクションを削除')"
  const recorder = `window.deleteBase=window.fetch.bind(window);window.deleteCalls=[];window.fetch=async(u,o={})=>{if(o.method==='DELETE'){window.deleteCalls.push({url:String(u),key:o.headers['Idempotency-Key'],body:o.body});const r=await window.deleteBase(u,o);if(window.loseDelete&&r.status===204){window.loseDelete=false;throw new Error('fictional response loss')}return r}return window.deleteBase(u,o)}`
  const enter = async (url) => {
    await navigate(url)
    await waitFor(`(${ready})||document.querySelector('#password')!==null`)
    if (await evaluate("document.querySelector('#password')!==null")) { await submit(); await waitFor(ready) }
  }
  checkpoint('cancel-and-native-dialog')
  await enter(path)
  await evaluate(recorder)
  await click('コレクションを削除')
  await waitFor("document.querySelector('dialog')?.open")
  assert(await evaluate("document.querySelector('dialog').textContent.includes('完了済みの生成履歴と保存済みレポートは残ります') && document.querySelector('dialog').contains(document.activeElement)"))
  await call('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  assert(await evaluate('document.documentElement.scrollWidth<=innerWidth'))
  await call('Emulation.clearDeviceMetricsOverride')
  await call('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 })
  await call('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 })
  await waitFor("document.querySelector('dialog')===null")
  assert.equal(await evaluate('window.deleteCalls.length'), 0)
  assert(await evaluate("document.activeElement.textContent==='コレクションを削除'"))
  await click('コレクションを削除')
  await click('削除をやめる')
  assert.equal(await evaluate('window.deleteCalls.length'), 0)
  await click('コレクションを削除')
  await click('削除する')
  await waitFor("location.pathname==='/collections' && document.querySelector('main').textContent.includes('新規作成')")
  assert(await evaluate(`(async()=>{const c=await(await fetch('/api/collections')).json();return !c.collections.some(c=>c.id===${JSON.stringify(data.collection_id)})})()`))

  checkpoint('active-job-and-version-reconfirmation')
  await enter('/collections/' + data.active_id)
  await click('コレクションを削除'); await click('削除する')
  await waitFor("document.querySelector('dialog').textContent.includes('生成完了後に再度削除')")
  await click('閉じて最新値を確認')
  await waitFor(ready)
  assert(await evaluate("document.activeElement.id==='collection-delete'"))
  await enter('/collections/' + data.retry_id)
  await click('コレクションを削除')
  assert(await evaluate(`(async()=>{const r=await fetch('/api/collections/${data.retry_id}',{method:'PATCH',headers:{'Content-Type':'application/json','Idempotency-Key':crypto.randomUUID()},body:JSON.stringify({version:'1',enabled:false})});return r.status===200})()`))
  await click('削除する')
  await waitFor("document.querySelector('dialog').textContent.includes('別の更新が保存')")
  await click('閉じて最新値を確認'); await waitFor(ready)
  assert(await evaluate("document.activeElement.id==='collection-delete'"))

  checkpoint('outage-and-exact-retry')
  await evaluate(recorder)
  await click('コレクションを削除')
  await stopDB()
  try {
    await click('削除する')
    await waitFor("[...document.querySelectorAll('button')].some(b=>b.textContent==='同じ削除要求で再試行'&&!b.disabled)")
  } finally { await startDB() }
  await evaluate('window.loseDelete=true')
  await click('同じ削除要求で再試行')
  await waitFor("document.querySelector('dialog')?.textContent.includes('接続できず削除結果') && [...document.querySelectorAll('button')].some(b=>b.textContent==='同じ削除要求で再試行'&&!b.disabled)")
  await click('同じ削除要求で再試行')
  await waitFor("location.pathname==='/collections'")
  const calls = await evaluate('window.deleteCalls')
  assert.equal(calls.length, 3)
  assert(calls.every(c => c.key === calls[0].key && c.body === calls[0].body))
  assert.equal(JSON.parse(calls[0].body).version, '2')

  checkpoint('retained-report-and-auth-clear')
  await navigate('/reports/' + data.report_id)
  await waitFor("document.querySelector('main').textContent.includes('削除後も残る架空本文')")
  await enter('/collections/' + data.active_id)
  const issuedToken = await token()
  assert(await evaluate("(async()=>{const r=await fetch('/api/logout',{method:'POST',headers:{'X-WatchBrief-CSRF':'1'}});return r.status===204})()"))
  await click('コレクションを削除'); await click('削除する')
  await waitFor("location.pathname==='/login' && document.querySelector('#password')!==null")
  assert(await evaluate("document.querySelector('dialog')===null && !document.querySelector('main').textContent.includes('待機中または実行中')"))
  console.log('Chromium Collection deletion: native confirmation/cancel/Escape/focus/mobile, current removal, active Job rejection, version re-confirmation, dedicated DB outage and committed-response-loss exact retry, retained Report/actual session expiry clear: passed')
  return issuedToken
}
