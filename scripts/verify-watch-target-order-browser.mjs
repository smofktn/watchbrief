// Real Chromium flow against the runner's private disposable DB and fictional account.
import assert from 'node:assert/strict'

export const verifyWatchTargetOrder = async ({ checkpoint, evaluate, waitFor, navigate, reload, click, submit, fixture, token }) => {
  checkpoint('login')
  await navigate('/collections')
  await waitFor("document.querySelector('#password')!==null")
  await submit()
  await waitFor("document.querySelector('nav a[href=\"/collections\"]')!==null")
  const sessionToken = await token()
  assert(sessionToken)
  checkpoint('fixture')
  const fixtureData = await evaluate(`(async()=>{
    const key=crypto.randomUUID();
    const created=await fetch('/api/collections',{method:'POST',headers:{'Content-Type':'application/json','Idempotency-Key':key},body:JSON.stringify({name:'Target順序Chromium確認',research_instruction:'架空fixture',initial_lookback_mode:'ai',initial_lookback_days:null})});
    if(created.status!==201)throw Error('create');
    const id=(await created.json()).id;
    let c=await(await fetch('/api/collections/'+id)).json();
    const added=await fetch('/api/collections/'+id,{method:'PATCH',headers:{'Content-Type':'application/json','Idempotency-Key':crypto.randomUUID()},body:JSON.stringify({name:c.name,research_instruction:c.research_instruction,initial_lookback_mode:c.initial_lookback_mode,initial_lookback_days:c.initial_lookback_days,version:c.version,targets:[{id:null,name:'保存済みA',instruction:'A指示'},{id:null,name:'保存済みB',instruction:'B指示'}]})});
    if(added.status!==200)throw Error('targets');
    c=await(await fetch('/api/collections/'+id)).json();
    const targetB=c.targets.find(t=>t.name==='保存済みB');
    const source=await fetch('/api/collections/'+id,{method:'PATCH',headers:{'Content-Type':'application/json','Idempotency-Key':crypto.randomUUID()},body:JSON.stringify({name:c.name,research_instruction:c.research_instruction,initial_lookback_mode:c.initial_lookback_mode,initial_lookback_days:c.initial_lookback_days,version:c.version,sources:[{id:null,watch_target_id:targetB.id,name:'B情報源',url:'https://example.com/b',instruction:'B情報源指示'}]})});
    if(source.status!==200)throw Error('source');
    return {id, targetA:c.targets.find(t=>t.name==='保存済みA').id, targetB:targetB.id};
  })()`)
  const path = '/collections/' + fixtureData.id
  if (fixture.verify_target_toggle) {
    checkpoint('toggle-roundtrip')
    const savedStatus = async (name, enabled) => evaluate(`(async()=>{const c=await(await fetch('/api/collections/${fixtureData.id}')).json();return c.targets.find(t=>t.name===${JSON.stringify(name)})?.enabled===${enabled}})()`)
    const draftStatus = (index, enabled) => `document.querySelectorAll('section[aria-labelledby="targets-title"] > fieldset')[${index}]?.textContent.includes(${JSON.stringify('保存する状態：' + (enabled ? 'ON' : 'OFF'))})`
    await navigate(path)
    await waitFor("[...document.querySelectorAll('button')].some(b=>b.textContent==='編集')")
    await click('編集')
    await waitFor(draftStatus(0, true))
    await click('対象 1をOFFにする')
    await waitFor(draftStatus(0, false))
    await click('保存')
    await waitFor("document.querySelector('#edit-title')===null && document.querySelector('.collection-settings')?.textContent.includes('保存済みA（OFF）')")
    assert(await savedStatus('保存済みA', false))
    await reload()
    await waitFor("document.querySelector('.collection-settings')?.textContent.includes('保存済みA（OFF）')")
    await click('編集')
    await waitFor(draftStatus(0, false))
    await click('対象 1をONにする')
    await waitFor(draftStatus(0, true))
    await click('保存')
    await waitFor("document.querySelector('#edit-title')===null && document.querySelector('.collection-settings')?.textContent.includes('保存済みA（ON）')")
    assert(await savedStatus('保存済みA', true))
    await reload()
    await waitFor("document.querySelector('.collection-settings')?.textContent.includes('保存済みA（ON）')")

    // Cancel discards an unsaved status change, then persist B as OFF so
    // reordering below can prove its source and status stay with the same ID.
    await click('編集')
    await waitFor(draftStatus(0, true))
    await click('対象 1をOFFにする')
    await click('詳細へ戻る')
    await waitFor("document.querySelector('#edit-title')===null && document.querySelector('.collection-settings')?.textContent.includes('保存済みA（ON）')")
    assert(await savedStatus('保存済みA', true))
    await click('編集')
    await waitFor(draftStatus(1, true))
    await click('対象 2をOFFにする')
    await waitFor(draftStatus(1, false))
    await click('保存')
    await waitFor("document.querySelector('#edit-title')===null && document.querySelector('.collection-settings')?.textContent.includes('保存済みB（OFF）')")
    assert(await savedStatus('保存済みB', false))
    await reload()
    await waitFor("document.querySelector('.collection-settings')?.textContent.includes('保存済みB（OFF）')")
  }
  const rows = ` [...document.querySelectorAll('section[aria-labelledby="targets-title"]>fieldset')].map(f=>f.querySelector('input[id^="target-name-"]').value)`
  const set = async (id, value) => evaluate(`{const e=document.getElementById(${JSON.stringify(id)});e.value=${JSON.stringify(value)};e.dispatchEvent(new Event('input',{bubbles:true}));}`)
  const rowNames = async () => evaluate(rows)
  await navigate(path)
  await waitFor("[...document.querySelectorAll('button')].some(b=>b.textContent==='編集')")
  await click('編集')
  await click('対象 2を上へ')
  assert.deepEqual(await rowNames(), ['保存済みB', '保存済みA'])
  await click('対象を追加')
  await set('target-name-2', '取り消す行')
  await click('追加を取り消す')
  await click('対象を追加')
  await set('target-name-2', '新規の途中行')
  await click('対象 3を上へ')
  assert.deepEqual(await rowNames(), ['保存済みB', '新規の途中行', '保存済みA'])
  if (fixture.verify_target_toggle) {
    await click('対象 3をOFFにする')
    await waitFor("document.querySelectorAll('section[aria-labelledby=\"targets-title\"] > fieldset')[2]?.textContent.includes('保存する状態：OFF')")
  }
  const sourceInputID = await evaluate("document.querySelector('input[id^=\\\"source-name-\\\"]')?.id")
  assert(sourceInputID)
  await set(sourceInputID, '編集済みB情報源')
  await evaluate(`window.watchOrderBaseFetch=window.fetch.bind(window);window.watchOrderCalls=[];window.watchOrderDrop=true;window.fetch=async(...args)=>{if(args[1]?.method==='PATCH'&&new URL(args[0],location.href).pathname===${JSON.stringify('/api/collections/' + fixtureData.id)}){const key=new Headers(args[1].headers).get('Idempotency-Key');window.watchOrderCalls.push({body:args[1].body,key});const response=await window.watchOrderBaseFetch(...args);if(window.watchOrderDrop){window.watchOrderDrop=false;await response.text();throw new TypeError('fictional lost response')}return response}return window.watchOrderBaseFetch(...args)}`)
  checkpoint('lost-response')
  await click('保存')
  await waitFor("document.querySelector('form [role=alert]')?.textContent.includes('保存結果を確認できません')")
  assert.deepEqual(await rowNames(), ['保存済みB', '新規の途中行', '保存済みA'])
  await click('同じ内容で再試行')
  await waitFor("document.querySelector('#edit-title')===null && document.querySelector('main').textContent.includes('新規の途中行')")
  const calls = await evaluate('window.watchOrderCalls')
  assert.equal(calls.length, 2)
  assert.equal(calls[0].body, calls[1].body)
  assert.equal(calls[0].key, calls[1].key)
  const payload = JSON.parse(calls[0].body)
  assert.deepEqual(payload.target_order, [{id:fixtureData.targetB},{client_key:payload.targets.find(t=>t.id===null).client_key},{id:fixtureData.targetA}])
  assert.equal(payload.targets.length, fixture.verify_target_toggle ? 2 : 1)
  if (fixture.verify_target_toggle) {
    const switchedTarget = payload.targets.find(target => target.id === fixtureData.targetA)
    assert.equal(switchedTarget?.enabled, false, 'Lost-response request did not include the enabled change')
    assert(!('enabled' in payload.targets.find(target => target.id === null)), 'New targets must keep the default ON state')
  }
  assert.deepEqual(payload.sources.map(source => source.watch_target_id), [fixtureData.targetB])
  assert(await evaluate(`(async()=>{const c=await(await fetch('/api${path}')).json();const b=c.targets.find(t=>t.id===${JSON.stringify(fixtureData.targetB)});const a=c.targets.find(t=>t.id===${JSON.stringify(fixtureData.targetA)});return !c.enabled&&c.targets.map(t=>t.name).join('|')==='保存済みB|新規の途中行|保存済みA'&&b.enabled===${fixture.verify_target_toggle ? 'false' : 'true'}&&a.enabled===${fixture.verify_target_toggle ? 'false' : 'true'}&&b.sources[0].name==='編集済みB情報源'})()`))
  await navigate(path)
  await waitFor("document.querySelector('main').textContent.includes('編集済みB情報源')")
  const expectedTargetBLabel = `保存済みB（${fixture.verify_target_toggle ? 'OFF' : 'ON'}）`
  const expectedTargetALabel = `保存済みA（${fixture.verify_target_toggle ? 'OFF' : 'ON'}）`
  assert.deepEqual(await evaluate(`[...document.querySelectorAll('.collection-settings article section h4')].map(e=>e.textContent)`), [expectedTargetBLabel,'新規の途中行（ON）',expectedTargetALabel])
  await navigate('/collections')
  await waitFor(`document.querySelector('main').textContent.includes('Target順序Chromium確認')`)
  await navigate(path)
  await waitFor("[...document.querySelectorAll('button')].some(b=>b.textContent==='編集')")

  checkpoint('conflict-draft')
  await click('編集')
  await set('target-name-0', '競合下書きのB')
  await click('対象 1を下へ')
  const conflictStatus = await evaluate(`(async()=>{const c=await(await fetch('/api${path}')).json();return(await fetch('/api${path}',{method:'PATCH',headers:{'Content-Type':'application/json','Idempotency-Key':crypto.randomUUID()},body:JSON.stringify({name:'先行更新のCollection',research_instruction:c.research_instruction,initial_lookback_mode:c.initial_lookback_mode,initial_lookback_days:c.initial_lookback_days,version:c.version})})).status})()`)
  assert.equal(conflictStatus, 200)
  await click('保存')
  await waitFor("[...document.querySelectorAll('button')].some(b=>b.textContent==='最新値を確認')")
  assert.deepEqual(await rowNames(), ['新規の途中行','競合下書きのB','保存済みA'])
  await click('最新値を確認')
  await waitFor("document.querySelector('.latest-settings')!==null")
  assert.deepEqual(await rowNames(), ['新規の途中行','競合下書きのB','保存済みA'])
  await click('詳細へ戻る')
  await waitFor("document.querySelector('#edit-title')===null")

  // A real 401 is held after the server invalidates the cookie; route change clears the draft first.
  checkpoint('logout-delayed-401')
  await click('編集')
  await click('対象を追加')
  await set('target-name-3', '遅延401で消す下書き')
  assert.equal(await evaluate("(async()=> (await fetch('/api/logout',{method:'POST'})).status)()"), 204)
  await evaluate(`window.watchOrder401Base=window.fetch.bind(window);window.watchOrder401Release=null;window.fetch=async(...args)=>{const response=await window.watchOrder401Base(...args);if(args[1]?.method==='PATCH'&&new URL(args[0],location.href).pathname===${JSON.stringify('/api/collections/' + fixtureData.id)}&&response.status===401){return await new Promise(resolve=>window.watchOrder401Release=()=>resolve(response))}return response}`)
  await click('保存')
  await waitFor("typeof window.watchOrder401Release==='function'")
  await evaluate("document.querySelector('nav a[href=\"/home\"]').click()")
  await waitFor("location.pathname==='/login' && new URLSearchParams(location.search).get('return_to')==='/home' && document.querySelector('#password')!==null")
  assert(await evaluate("!document.querySelector('main').textContent.includes('遅延401で消す下書き')"))
  await evaluate('window.watchOrder401Release();window.watchOrder401Release=null')
  await new Promise(resolve => setTimeout(resolve, 50))
  assert(await evaluate("location.pathname==='/login' && new URLSearchParams(location.search).get('return_to')==='/home' && !document.querySelector('main').textContent.includes('遅延401で消す下書き')"))
  await navigate('/collections')
  await waitFor("document.querySelector('#password')!==null")
  assert(await evaluate("!document.querySelector('main').textContent.includes('遅延401で消す下書き')&&localStorage.length===0&&sessionStorage.length===0"))
  console.log('WatchTarget order browser: actual DOM movement, saved/new mixed order, source association, canceled client key exclusion, response-loss same-key retry, persisted reload/list, version conflict draft retention, and delayed 401/logout clearing: passed')
  return sessionToken
}
