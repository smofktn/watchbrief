#!/usr/bin/env python3
"""Target deletion verification, only in the disposable fictional project."""
from concurrent.futures import ThreadPoolExecutor
import json
import uuid


def verify(request, sql, token, other_token, login_id):
    fields = ('name', 'research_instruction', 'initial_lookback_mode', 'initial_lookback_days', 'version')
    history = ('generation_jobs', 'generation_attempts', 'reports', 'report_target_results', 'report_facts', 'report_sources', 'fact_sources', 'report_source_failures')
    tables = ('collections', 'watch_targets', 'information_sources', 'collection_schedules', 'collection_creation_requests', 'collection_update_requests') + history

    def state():
        return json.loads(sql('SELECT json_build_object(' + ','.join("'" + table + "',(SELECT coalesce(json_agg(t ORDER BY to_jsonb(t)::text),'[]') FROM app." + table + ' t)' for table in tables) + ')::text'))

    def detail(cid, owner=token):
        response = request('/api/collections/' + cid, owner)
        assert response[0] == 200
        return json.loads(response[2])

    def base(current):
        return {field: current[field] for field in fields}

    def patch(cid, body, key=None, owner=token, **kwargs):
        return request('/api/collections/' + cid, owner, body, method='PATCH', extra_headers={'Idempotency-Key': key or str(uuid.uuid4())}, **kwargs)

    def create(owner, name):
        response = request('/api/collections', owner, dict(name=name, research_instruction='', initial_lookback_mode='ai', initial_lookback_days=None), extra_headers={'Idempotency-Key': str(uuid.uuid4())})
        assert response[0] == 201
        return json.loads(response[2])['id']

    cid = create(token, '対象削除の架空設定')
    add_body = {**base(detail(cid)), 'targets': [dict(id=None, name='対象A', instruction=''), dict(id=None, name='対象B', instruction='')], 'schedule': dict(id=None, cron_expression='0 7 * * *')}
    add_key = str(uuid.uuid4())
    assert patch(cid, add_body, add_key)[0] == 200
    current = detail(cid)
    a, b = current['targets']
    edit_body = {**base(current), 'targets': [dict(id=a['id'], name='削除する対象A', instruction='履歴の架空指示'), dict(id=b['id'], name='残す対象B', instruction='', enabled=False)]}
    edit_key = str(uuid.uuid4())
    assert patch(cid, edit_body, edit_key)[0] == 200
    source_body = {**base(detail(cid)), 'sources': [dict(id=None, watch_target_id=parent, name=name, url='https://example.com/' + suffix, instruction='') for parent, name, suffix in ((a['id'], '履歴sourceA', 'target-a'), (a['id'], 'CASCADEsourceA', 'cascade-a'), (b['id'], '残すsourceB', 'target-b'))]}
    source_key = str(uuid.uuid4())
    assert patch(cid, source_body, source_key)[0] == 200
    current = detail(cid)
    a, b = current['targets']
    source_a = a['sources'][0]
    source_b = b['sources'][0]
    source_edit_body = {**base(current), 'sources': [{**source_a, 'watch_target_id': a['id'], 'name': '履歴に残るsource編集'}]}
    source_edit_key = str(uuid.uuid4())
    assert patch(cid, source_edit_body, source_edit_key)[0] == 200
    order_body = {**base(detail(cid)), 'target_order': [{'id': b['id']}, {'id': a['id']}]}
    order_key = str(uuid.uuid4())
    assert patch(cid, order_body, order_key)[0] == 200
    # The deleted maximum order must not block adding a new Target.
    sql("UPDATE app.watch_targets SET display_order=2147483647 WHERE id='" + a['id'] + "'")
    current = detail(cid)
    a = next(target for target in current['targets'] if target['id'] == a['id'])
    b = next(target for target in current['targets'] if target['id'] == b['id'])
    source_a = next(source for source in a['sources'] if source['id'] == source_a['id'])

    owner_id = sql("SELECT id FROM app.users WHERE login_id='" + login_id + "'")
    ids = [str(number).zfill(26) for number in (11201, 11202, 11203, 11212, 11213, 11221, 11231, 11241, 11242, 11243, 11244, 11245)]
    snapshot = "$snapshot$" + json.dumps({'schema_version': 1, 'targets': [a, b], 'schedule': current['schedule']}, ensure_ascii=False) + "$snapshot$::jsonb"
    inserts = []
    for index, status in enumerate(('queued', 'running', 'succeeded')):
        scheduled = f'2026-12-01T01:00:0{index}Z'
        inserts.append("INSERT INTO app.generation_jobs(id,user_id,collection_id,collection_name,input_snapshot,scheduled_at,queued_at,status) VALUES ('" + ids[index] + "','" + owner_id + "','" + cid + "','対象削除の架空履歴'," + snapshot + ",'" + scheduled + "','" + scheduled + "','" + status + "');")
    inserts.append("INSERT INTO app.generation_attempts(id,generation_job_id,attempt_number,started_at,heartbeat_at,finished_at,status) VALUES ('" + ids[3] + "','" + ids[1] + "',1,'2026-12-01T01:00:02Z','2026-12-01T01:00:03Z',NULL,'running'),('" + ids[4] + "','" + ids[2] + "',1,'2026-12-01T01:00:04Z','2026-12-01T01:00:05Z','2026-12-01T01:00:06Z','succeeded');")
    inserts.append("INSERT INTO app.reports(id,generation_attempt_id,body_markdown,summary_markdown,updates_started_at) VALUES ('" + ids[5] + "','" + ids[4] + "','# 対象削除の架空本文','架空summary','2026-12-01T01:00:00Z');")
    inserts.append("INSERT INTO app.report_target_results(id,report_id,target_id,target_name,display_order,status,ai_summary_markdown) VALUES ('" + ids[6] + "','" + ids[5] + "','" + a['id'] + "','" + a['name'] + "',0,'重要な変化あり','架空summary');")
    inserts.append("INSERT INTO app.report_sources(id,report_target_result_id,source_id,source_kind,source_name,source_url) VALUES ('" + ids[7] + "','" + ids[6] + "','" + source_a['id'] + "','registered','" + source_a['name'] + "','" + source_a['url'] + "');")
    inserts.append("INSERT INTO app.report_facts(id,report_target_result_id,fact_kind,content_markdown,display_order) VALUES ('" + ids[8] + "','" + ids[6] + "','current_state','架空の現在状態',0),('" + ids[10] + "','" + ids[6] + "','update','架空の更新',1);")
    inserts.append("INSERT INTO app.fact_sources(id,report_fact_id,report_source_id) VALUES ('" + ids[9] + "','" + ids[8] + "','" + ids[7] + "'),('" + ids[11] + "','" + ids[10] + "','" + ids[7] + "');")
    sql('BEGIN; ' + ' '.join(inserts) + ' COMMIT;')
    report_before = request('/api/reports/' + ids[5], token)
    assert report_before[0] == 200

    def foreign_target(owner, name):
        foreign_cid = create(owner, name)
        assert patch(foreign_cid, {**base(detail(foreign_cid, owner)), 'targets': [dict(id=None, name=name, instruction='')]}, owner=owner)[0] == 200
        return detail(foreign_cid, owner)['targets'][0]['id']

    hidden_ids = [foreign_target(token, '別Collection対象'), foreign_target(other_token, '他者対象'), '00000000000000000000112999']
    before = detail(cid)
    body = {**base(before), 'delete_target_ids': [a['id']]}
    stable = state()
    hidden = []
    for hidden_id in hidden_ids:
        rejected = patch(cid, {**body, 'delete_target_ids': [hidden_id]})
        assert rejected[0] == 404 and state() == stable
        hidden.append(rejected[2])
    assert len(set(hidden)) == 1
    assert patch(cid, body, owner=None)[0] == 401
    assert patch(cid, body, owner=other_token)[0] == 404
    for origin in ('', 'null', 'https://external.invalid'):
        assert patch(cid, body, supplied_origin=origin)[0] == 403
    for invalid in (None, '', [None], [1], ['bad'], [a['id'], a['id']], [a['id']] * 21):
        assert patch(cid, {**body, 'delete_target_ids': invalid})[0] == 400
    contradictions = [dict(targets=[dict(id=a['id'], name=a['name'], instruction=a['instruction'])]), dict(sources=[{**source_a, 'watch_target_id': a['id']}]), dict(target_order=[{'id': a['id']}, {'id': b['id']}])]
    for conflicting in contradictions:
        assert patch(cid, {**body, **conflicting})[0] == 400
    assert patch(cid, {**body, 'target_order': []})[0] == 409
    assert state() == stable

    sql("UPDATE app.collections SET enabled=true WHERE id='" + cid + "'")
    enabled_state = state()
    assert patch(cid, body)[0] == 409 and state() == enabled_state
    sql("UPDATE app.collections SET enabled=false WHERE id='" + cid + "'")
    assert state() == stable

    client_key = str(uuid.uuid4())
    body.update(name='対象削除と他設定の同時保存', targets=[dict(id=None, client_key=client_key, name='新規対象C', instruction=''), dict(id=b['id'], name='残す対象B編集', instruction='')], sources=[{**source_b, 'watch_target_id': b['id'], 'name': '残すsourceB編集'}], delete_source_ids=[source_a['id']], target_order=[{'client_key': client_key}, {'id': b['id']}])
    key = str(uuid.uuid4())
    sql("CREATE FUNCTION app.verify_target_delete_failure() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'fictional target deletion rollback'; END $$; CREATE TRIGGER verify_target_delete_failure BEFORE INSERT ON app.collection_update_requests FOR EACH ROW EXECUTE FUNCTION app.verify_target_delete_failure();")
    try:
        assert patch(cid, body, key)[0] == 500 and state() == stable
    finally:
        sql('DROP TRIGGER verify_target_delete_failure ON app.collection_update_requests; DROP FUNCTION app.verify_target_delete_failure();')
    with ThreadPoolExecutor(max_workers=8) as pool:
        replies = list(pool.map(lambda _: patch(cid, body, key), range(8)))
    assert all(reply[0] == 200 and reply[2] == replies[0][2] for reply in replies)
    saved = detail(cid)
    c, saved_b = saved['targets']
    assert c['name'] == '新規対象C' and c['enabled'] is True and c['display_order'] == 0
    assert saved_b['id'] == b['id'] and saved_b['enabled'] is False and saved_b['display_order'] == 1
    assert saved_b['sources'][0]['name'] == '残すsourceB編集'
    assert saved['version'] == str(int(before['version']) + 1) and saved['schedule'] == before['schedule'] and not saved['enabled']
    assert sql("SELECT count(*) FROM app.information_sources WHERE watch_target_id='" + a['id'] + "'") == '0'
    first = state()
    assert all(first[table] == stable[table] for table in history)
    for replay_key, replay_body in ((add_key, add_body), (edit_key, edit_body), (source_key, source_body), (source_edit_key, source_edit_body), (order_key, order_body)):
        assert patch(cid, replay_body, replay_key)[0] == 200 and state() == first

    last = {**base(saved), 'delete_target_ids': [c['id'], b['id']], 'target_order': []}
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda _: patch(cid, last), range(2)))
    assert sorted(reply[0] for reply in replies) == [200, 409]
    empty = detail(cid)
    assert empty['targets'] == [] and empty['schedule'] == before['schedule'] and not empty['enabled']
    final = state()
    assert all(final[table] == stable[table] for table in history)
    report_after = request('/api/reports/' + ids[5], token)
    assert report_after[0] == 200 and json.loads(report_after[2]) == json.loads(report_before[2])
    for replay_key, replay_body in ((add_key, add_body), (edit_key, edit_body), (source_key, source_body), (source_edit_key, source_edit_body), (order_key, order_body), (key, body)):
        assert patch(cid, replay_body, replay_key)[0] == 200 and state() == final
    print('Target delete API: scoped 404/auth/CSRF/type/overlap, remaining order and max-order removal/new append, mixed edits and explicit child delete/CASCADE, rollback, eight-way replay, final ON/OFF targets and sources removed with Collection/Schedule retained, distinct-key conflict, legacy target/source/order non-restoration and complete matched history/Report: passed', flush=True)
    browser_cid = create(token, 'ブラウザ対象削除専用')
    assert patch(browser_cid, {**base(detail(browser_cid)), 'targets': [dict(id=None, name='ブラウザ対象A', instruction=''), dict(id=None, name='ブラウザ対象B', instruction='')], 'schedule': dict(id=None, cron_expression='0 7 * * *')})[0] == 200
    browser = detail(browser_cid)
    browser_a, browser_b = browser['targets']
    assert patch(browser_cid, {**base(browser), 'sources': [dict(id=None, watch_target_id=target['id'], name='子source' + str(index), url='https://example.com/target-browser/' + str(index), instruction='') for index, target in enumerate(browser['targets'])]})[0] == 200
    return {'collection_id': browser_cid, 'target_a_id': browser_a['id'], 'target_b_id': browser_b['id']}
