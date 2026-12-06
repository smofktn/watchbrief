// Browser checks for saved-source deletion in the disposable project only.
import assert from 'node:assert/strict'

export const verifySourceDelete = async ({ checkpoint, evaluate, waitFor, navigate, click, submit, fixture, token }) => {
  const data = fixture.source_delete
  const path = '/collections/' + data.browser_collection_id
  const sourceAID = data.browser_source_a_id
  const sourceBID = data.browser_source_b_id
  const sourceA = '削除前に編集した履歴source'
  const sourceB = '削除と同時に編集したsource'
  checkpoint('login-and-cancel')
  await navigate(path)
  await waitFor("document.querySelector('#password')!==null")
  await submit()
  await waitFor("[...document.querySelectorAll('button')].some(button=>button.textContent==='編集')")
  await evaluate("window.sourceDeleteFetch=window.fetch.bind(window);window.sourceDeleteRequests=[];window.fetch=async(...args)=>{if(args[1]?.method==='PATCH'){window.sourceDeleteRequests.push({body:args[1].body,key:args[1].headers['Idempotency-Key']})}return window.sourceDeleteFetch(...args)}")
  await click('編集')
  await click('情報源を削除')
  assert(await evaluate(`document.querySelector('main').textContent.includes(${JSON.stringify(sourceA + '：' + data.browser_source_a_url)})`))
  assert(await evaluate("[...document.querySelectorAll('fieldset')].some(row=>row.textContent.includes('削除予定'))"))
  assert.equal(await evaluate('window.sourceDeleteRequests.length'), 0)
  await click('削除予定を取り消す')
  await click('情報源を削除')
  await click('詳細へ戻る')
  await waitFor("document.querySelector('#edit-title')===null")
  assert.equal(await evaluate('window.sourceDeleteRequests.length'), 0)
  assert(await evaluate(`(async()=>{const c=await(await window.sourceDeleteFetch('/api${path}')).json();return c.targets.flatMap(t=>t.sources).some(s=>s.id===${JSON.stringify(sourceAID)})})()`))

  checkpoint('logout-clears-pending')
  await click('編集')
  await click('情報源を削除')
  await click('ログアウト')
  await waitFor("document.querySelector('#password')!==null")
  assert.equal(await evaluate("document.querySelector('input[id^=source-name-]')===null"), true)
  assert.equal(await evaluate('window.sourceDeleteRequests.length'), 0)
  // Explicit logout returns to /login without a protected return destination.
  // Re-enter the protected URL before logging in, then reinstall the recorder
  // because a full navigation creates a new document.
  await navigate(path)
  await waitFor("document.querySelector('#password')!==null")
  await submit()
  await waitFor("[...document.querySelectorAll('button')].some(button=>button.textContent==='編集')")
  await evaluate("window.sourceDeleteFetch=window.fetch.bind(window);window.sourceDeleteRequests=[];window.fetch=async(...args)=>{if(args[1]?.method==='PATCH'){window.sourceDeleteRequests.push({body:args[1].body,key:args[1].headers['Idempotency-Key']})}return window.sourceDeleteFetch(...args)}")

  checkpoint('concurrent-delete-and-rebase')
  await click('編集')
  await click('情報源を削除')
  assert.equal(await evaluate(`(async()=>{const c=await(await window.sourceDeleteFetch('/api${path}')).json();return(await window.sourceDeleteFetch('/api${path}',{method:'PATCH',headers:{'Content-Type':'application/json','Idempotency-Key':crypto.randomUUID()},body:JSON.stringify({name:c.name,research_instruction:c.research_instruction,initial_lookback_mode:c.initial_lookback_mode,initial_lookback_days:c.initial_lookback_days,version:c.version,delete_source_ids:[${JSON.stringify(sourceAID)}]})})).status})()`), 200)
  await click('保存')
  await waitFor("[...document.querySelectorAll('button')].some(button=>button.textContent==='最新値を確認')")
  await click('最新値を確認')
  await waitFor("document.querySelector('.latest-settings')?.textContent.includes('" + sourceB + "')")
  const latestText = await evaluate("document.querySelector('.latest-settings')?.textContent ?? ''")
  assert(!latestText.includes(sourceA))
  assert(latestText.includes(sourceB))
  await click('最新値で編集し直す')
  assert(await evaluate("![...document.querySelectorAll('fieldset')].some(row=>row.textContent.includes('削除予定'))"))
  assert.equal(await evaluate(`JSON.stringify([...document.querySelectorAll('input[id^=source-name-]')].map(input=>input.value))`), JSON.stringify([sourceB]))
  await evaluate('window.sourceDeleteRequests=[]')
  await evaluate(`{const e=document.querySelector('#collection-name');e.value='最新値から再編集';e.dispatchEvent(new Event('input',{bubbles:true}))}`)
  await click('保存')
  await waitFor("document.querySelector('#edit-title')===null")
  const requestsAfterRebase = await evaluate('window.sourceDeleteRequests.slice()')
  assert.equal(requestsAfterRebase.length, 1)
  assert(!JSON.parse(requestsAfterRebase[0].body).delete_source_ids)
  await evaluate('window.fetch=window.sourceDeleteFetch')

  checkpoint('last-source-response-loss-and-retry')
  await click('編集')
  await click('情報源を削除')
  await evaluate("window.sourceDeleteRequests=[];window.sourceDeleteDrop=true;window.fetch=async(...args)=>{if(args[1]?.method==='PATCH'){window.sourceDeleteRequests.push({body:args[1].body,key:args[1].headers['Idempotency-Key']});const response=await window.sourceDeleteFetch(...args);if(window.sourceDeleteDrop){window.sourceDeleteDrop=false;await response.text();throw new TypeError('fictional source delete response loss')}return response}return window.sourceDeleteFetch(...args)}")
  await click('保存')
  await waitFor("document.querySelector('form [role=alert]')?.textContent.includes('接続できず保存結果')")
  await click('同じ内容で再試行')
  await waitFor("document.querySelector('#edit-title')===null")
  const retries = await evaluate('window.sourceDeleteRequests.slice()')
  assert.equal(retries.length, 2)
  assert.equal(retries[0].body, retries[1].body)
  assert.equal(retries[0].key, retries[1].key)
  assert.deepEqual(JSON.parse(retries[0].body).delete_source_ids, [sourceBID])
  await evaluate('window.fetch=window.sourceDeleteFetch')
  await navigate(path)
  await waitFor("document.querySelector('main').textContent.includes('登録情報源はありません。')")
  assert(await evaluate(`(async()=>{const c=await(await fetch('/api${path}')).json();return c.targets.length===1&&c.targets[0].id===${JSON.stringify(data.browser_target_id)}&&c.targets[0].sources.length===0})()`))
  console.log('Source deletion browser: pending deletion is cancelable and non-persistent, logout clears it, concurrent deletion rebases to the latest source set without stale IDs, final source deletion retains Target, committed response loss retries exact body/key: passed')
  return await token()
}
