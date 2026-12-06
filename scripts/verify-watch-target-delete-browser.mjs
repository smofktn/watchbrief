// Uses only the disposable project's private fixture and existing CDP driver.
import assert from 'node:assert/strict'

export const verifyTargetDelete = async ({ checkpoint, evaluate, waitFor, navigate, click, submit, fixture, token }) => {
  const data = fixture.target_delete
  const path = '/collections/' + data.collection_id
  const editing = "[...document.querySelectorAll('button')].some(button=>button.textContent==='編集')"
  const recorder = "window.targetDeleteBase=window.fetch.bind(window);window.targetDeleteRequests=[];window.fetch=async(...args)=>{if(args[1]?.method==='PATCH'){window.targetDeleteRequests.push({body:args[1].body,key:args[1].headers['Idempotency-Key']})}return window.targetDeleteBase(...args)}"
  const enter = async () => {
    await navigate(path)
    await waitFor("document.querySelector('#password')!==null || " + editing)
    if (await evaluate("document.querySelector('#password')!==null")) {
      await submit()
      await waitFor(editing)
    }
    await evaluate(recorder)
  }
  const set = async (selector, value) => evaluate(`{const input=document.querySelector(${JSON.stringify(selector)});input.value=${JSON.stringify(value)};input.dispatchEvent(new Event('input',{bubbles:true}))}`)

  checkpoint('pending-child-draft-undo-cancel')
  await enter()
  await click('編集')
  await set('#target-name-0', '未保存の対象名')
  await set('input[id^=source-name-]', '未保存の子情報源')
  await click('対象を削除')
  assert.equal(await evaluate('document.activeElement.id'), 'targets-title')
  assert(await evaluate("document.querySelector('main').textContent.includes('未保存の対象名（配下の情報源 1件）')"))
  assert.equal(await evaluate('window.targetDeleteRequests.length'), 0)
  await click('対象の削除予定を取り消す')
  assert.equal(await evaluate("document.querySelector('#target-name-0').value"), '未保存の対象名')
  assert.equal(await evaluate("document.querySelector('input[id^=source-name-]').value"), '未保存の子情報源')
  await click('対象を削除')
  await click('詳細へ戻る')
  await waitFor(editing)
  assert.equal(await evaluate('window.targetDeleteRequests.length'), 0)
  assert(await evaluate(`(async()=>{const c=await(await window.targetDeleteBase('/api${path}')).json();return c.targets.some(t=>t.id===${JSON.stringify(data.target_a_id)}&&t.name==='ブラウザ対象A')})()`))

  checkpoint('logout-clears-pending')
  await click('編集')
  await click('対象を削除')
  await click('ログアウト')
  await waitFor("document.querySelector('#password')!==null")
  assert(await evaluate("document.querySelector('#target-name-0')===null && !document.querySelector('main').textContent.includes('未保存の対象名') && localStorage.length===0 && sessionStorage.length===0"))
  await enter()

  checkpoint('concurrent-deletion-and-latest-rebase')
  await click('編集')
  await click('対象を削除')
  assert.equal(await evaluate(`(async()=>{const c=await(await window.targetDeleteBase('/api${path}')).json();return(await window.targetDeleteBase('/api${path}',{method:'PATCH',headers:{'Content-Type':'application/json','Idempotency-Key':crypto.randomUUID()},body:JSON.stringify({name:c.name,research_instruction:c.research_instruction,initial_lookback_mode:c.initial_lookback_mode,initial_lookback_days:c.initial_lookback_days,version:c.version,delete_target_ids:[${JSON.stringify(data.target_a_id)}],target_order:[{id:${JSON.stringify(data.target_b_id)}}]})})).status})()`), 200)
  await click('保存')
  await waitFor("[...document.querySelectorAll('button')].some(button=>button.textContent==='最新値を確認')")
  assert(await evaluate("document.querySelector('main').textContent.includes('削除予定')"))
  await click('最新値を確認')
  await waitFor("document.querySelector('.latest-settings')?.textContent.includes('ブラウザ対象B')")
  assert(await evaluate("!document.querySelector('.latest-settings').textContent.includes('ブラウザ対象A')"))
  await click('最新値で編集し直す')
  assert.equal(await evaluate("document.querySelector('#target-name-0').value"), 'ブラウザ対象B')
  assert(await evaluate("!document.querySelector('main').textContent.includes('削除予定')"))
  await evaluate('window.targetDeleteRequests=[]')
  await click('保存')
  await waitFor(editing)
  const rebased = await evaluate('window.targetDeleteRequests')
  assert.equal(rebased.length, 1)
  assert(!JSON.parse(rebased[0].body).delete_target_ids)
  assert.deepEqual(JSON.parse(rebased[0].body).target_order, [{ id: data.target_b_id }])

  checkpoint('last-target-cascade-response-loss-and-retry')
  await click('編集')
  await click('対象を削除')
  await evaluate("window.targetDeleteRequests=[];window.targetDeleteDrop=true;window.fetch=async(...args)=>{if(args[1]?.method==='PATCH'){window.targetDeleteRequests.push({body:args[1].body,key:args[1].headers['Idempotency-Key']});const response=await window.targetDeleteBase(...args);if(window.targetDeleteDrop){window.targetDeleteDrop=false;await response.text();throw new TypeError('fictional response loss')}return response}return window.targetDeleteBase(...args)}")
  await click('保存')
  await waitFor("document.querySelector('form [role=alert]')?.textContent.includes('接続できず保存結果')")
  assert(await evaluate("[...document.querySelectorAll('form fieldset')].every(field=>field.disabled)"))
  await click('同じ内容で再試行')
  await waitFor(editing)
  const retries = await evaluate('window.targetDeleteRequests')
  assert.equal(retries.length, 2)
  assert.equal(retries[0].body, retries[1].body)
  assert.equal(retries[0].key, retries[1].key)
  assert.deepEqual(JSON.parse(retries[0].body).delete_target_ids, [data.target_b_id])
  assert.deepEqual(JSON.parse(retries[0].body).target_order, [])
  assert(!JSON.parse(retries[0].body).sources)
  assert(!JSON.parse(retries[0].body).delete_source_ids)
  await navigate(path)
  await waitFor(editing)
  assert(await evaluate(`(async()=>{const c=await(await fetch('/api${path}')).json();return !c.enabled&&c.targets.length===0&&c.schedule.cron_expression==='0 7 * * *'})()`))
  console.log('Target delete browser: child drafts/undo/cancel/focus, logout, concurrent deletion/latest rebase without stale target IDs, final target and child CASCADE with Collection/Schedule retained, committed response loss/exact retry/reload: passed')
  return await token()
}
