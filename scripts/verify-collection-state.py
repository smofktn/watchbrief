#!/usr/bin/env python3
"""Collection state checks in a disposable fictional project only."""
from concurrent.futures import ThreadPoolExecutor
import json
import uuid


def verify(request, sql, token, other_token, login_id):
    fields = ('name', 'research_instruction', 'initial_lookback_mode', 'initial_lookback_days', 'version')
    history = ('generation_jobs', 'generation_attempts', 'reports', 'report_target_results', 'report_facts', 'report_sources', 'fact_sources', 'report_source_failures')
    tables = ('collections', 'watch_targets', 'information_sources', 'collection_schedules', 'collection_creation_requests', 'collection_update_requests', 'collection_order_requests') + history

    def state():
        return json.loads(sql('SELECT json_build_object(' + ','.join("'" + table + "',(SELECT coalesce(json_agg(t ORDER BY to_jsonb(t)::text),'[]') FROM app." + table + ' t)' for table in tables) + ')::text'))

    def config(snapshot):
        return {'collections': [{k: v for k, v in row.items() if k not in ('enabled', 'version', 'updated_at')} for row in snapshot['collections']], **{table: snapshot[table] for table in ('watch_targets', 'information_sources', 'collection_schedules')}}

    def detail(cid, owner=token):
        response = request('/api/collections/' + cid, owner)
        assert response[0] == 200
        return json.loads(response[2])

    def base(current):
        return {field: current[field] for field in fields}

    def patch(cid, body, key=None, owner=token, **kwargs):
        return request('/api/collections/' + cid, owner, body, method='PATCH', extra_headers={'Idempotency-Key': key or str(uuid.uuid4())}, **kwargs)

    def create(name):
        body = dict(name=name, research_instruction='', initial_lookback_mode='ai', initial_lookback_days=None)
        key = str(uuid.uuid4())
        response = request('/api/collections', token, body, extra_headers={'Idempotency-Key': key})
        assert response[0] == 201
        return json.loads(response[2])['id'], key, body

    cid, creation_key, creation_body = create('状態切替の架空設定')
    current = detail(cid)
    stable = state()
    insufficient = [dict(version=current['version'], enabled=True), {**base(current), 'name': '拒否時の本体', 'targets': [dict(id=None, name='ON対象', instruction='')], 'enabled': True}, {**base(current), 'name': '拒否時の本体', 'schedule': dict(id=None, cron_expression='0 7 * * *'), 'enabled': True}]
    for body in insufficient:
        rejected = patch(cid, body)
        assert rejected[0] == 409 and json.loads(rejected[2])['error']['code'] == 'collection_not_ready' and state() == stable
    for enabled in (None, 'true', 1, [], {}):
        assert patch(cid, dict(version=current['version'], enabled=enabled))[0] == 400
    assert patch(cid, dict(version=current['version'], enabled=False, state_only=True))[0] == 400
    assert patch(cid, dict(version=current['version'], enabled=False, name='partial'))[0] == 400
    state_body = dict(version=current['version'], enabled=False)
    assert patch(cid, state_body, owner=None)[0] == 401
    foreign = patch(cid, state_body, owner=other_token)
    missing = patch('00000000000000000000115999', state_body, owner=other_token)
    assert foreign[0] == missing[0] == 404 and foreign[2] == missing[2]
    for origin in ('', 'null', 'https://external.invalid'):
        assert patch(cid, state_body, supplied_origin=origin)[0] == 403
    assert state() == stable

    ready_body = {**base(current), 'targets': [dict(id=None, name='状態切替対象', instruction='')], 'schedule': dict(id=None, cron_expression='0 7 * * *')}
    ready_key = str(uuid.uuid4())
    assert patch(cid, ready_body, ready_key)[0] == 200
    current = detail(cid)
    target = current['targets'][0]
    source_body = {**base(current), 'sources': [dict(id=None, watch_target_id=target['id'], name='状態切替情報源', url='https://example.com/state', instruction='')]}
    source_key = str(uuid.uuid4())
    assert patch(cid, source_body, source_key)[0] == 200
    current = detail(cid)
    source = current['targets'][0]['sources'][0]

    owner_id = sql("SELECT id FROM app.users WHERE login_id='" + login_id + "'")
    ids = [str(number).zfill(26) for number in (11501, 11502, 11503, 11512, 11513, 11521)]
    snapshot = "$snapshot$" + json.dumps({'schema_version': 1, 'targets': current['targets'], 'schedule': current['schedule']}, ensure_ascii=False) + "$snapshot$::jsonb"
    inserts = []
    for index, status in enumerate(('queued', 'running', 'succeeded')):
        scheduled = f'2026-12-01T02:00:0{index}Z'
        inserts.append("INSERT INTO app.generation_jobs(id,user_id,collection_id,collection_name,input_snapshot,scheduled_at,queued_at,status) VALUES ('" + ids[index] + "','" + owner_id + "','" + cid + "','状態切替の架空履歴'," + snapshot + ",'" + scheduled + "','" + scheduled + "','" + status + "');")
    inserts.append("INSERT INTO app.generation_attempts(id,generation_job_id,attempt_number,started_at,heartbeat_at,finished_at,status) VALUES ('" + ids[3] + "','" + ids[1] + "',1,'2026-12-01T02:00:02Z','2026-12-01T02:00:03Z',NULL,'running'),('" + ids[4] + "','" + ids[2] + "',1,'2026-12-01T02:00:04Z','2026-12-01T02:00:05Z','2026-12-01T02:00:06Z','succeeded');")
    inserts.append("INSERT INTO app.reports(id,generation_attempt_id,body_markdown,summary_markdown,updates_started_at) VALUES ('" + ids[5] + "','" + ids[4] + "','# 状態切替の架空本文','架空summary','2026-12-01T02:00:00Z');")
    sql('BEGIN; ' + ' '.join(inserts) + ' COMMIT;')
    history_before = state()
    report_before = request('/api/reports/' + ids[5], token)
    assert report_before[0] == 200

    # Enable only after all configuration changes, with one revision increment.
    before = detail(cid)
    enable_body = {**base(before), 'name': '本体とONを一括保存', 'sources': [{**source, 'watch_target_id': target['id'], 'name': '状態と同時編集の情報源'}], 'enabled': True}
    enable_key = str(uuid.uuid4())
    stable = state()
    sql("CREATE FUNCTION app.verify_collection_state_failure() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'fictional state rollback'; END $$; CREATE TRIGGER verify_collection_state_failure BEFORE INSERT ON app.collection_update_requests FOR EACH ROW EXECUTE FUNCTION app.verify_collection_state_failure();")
    try:
        assert patch(cid, enable_body, enable_key)[0] == 500 and state() == stable
    finally:
        sql('DROP TRIGGER verify_collection_state_failure ON app.collection_update_requests; DROP FUNCTION app.verify_collection_state_failure();')
    with ThreadPoolExecutor(max_workers=8) as pool:
        replies = list(pool.map(lambda _: patch(cid, enable_body, enable_key), range(8)))
    assert all(reply[0] == 200 and reply[2] == replies[0][2] for reply in replies)
    enabled = detail(cid)
    assert enabled['enabled'] is True and enabled['version'] == str(int(before['version']) + 1) and enabled['name'] == enable_body['name']
    assert enabled['targets'][0]['sources'][0]['name'] == '状態と同時編集の情報源'
    stable = state()
    assert patch(cid, {**base(enabled), 'enabled': False})[0] == 409 and state() == stable
    assert patch(cid, {**base(enabled), 'delete_schedule_id': enabled['schedule']['id']})[0] == 409 and state() == stable
    for key, body in ((ready_key, ready_body), (source_key, source_body)):
        assert patch(cid, body, key)[0] == 200 and state() == stable
    assert request('/api/collections', token, creation_body, extra_headers={'Idempotency-Key': creation_key})[0] == 200 and state() == stable

    stop_body = dict(version=enabled['version'], enabled=False)
    stop_key = str(uuid.uuid4())
    with ThreadPoolExecutor(max_workers=8) as pool:
        replies = list(pool.map(lambda _: patch(cid, stop_body, stop_key), range(8)))
    assert all(reply[0] == 200 and reply[2] == replies[0][2] for reply in replies)
    stopped = detail(cid)
    after_stop = state()
    assert not stopped['enabled'] and stopped['version'] == str(int(enabled['version']) + 1)
    assert config(after_stop) == config(stable)
    assert patch(cid, {**stop_body, 'enabled': True}, stop_key)[0] == 409 and state() == after_stop
    assert patch(cid, enable_body, enable_key)[0] == 200 and state() == after_stop

    # State and regular configuration edits use the same whole-Collection revision.
    current = detail(cid)
    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(patch, cid, dict(version=current['version'], enabled=True))
        b = pool.submit(patch, cid, {**base(current), 'name': '並行した本体更新'})
        assert sorted((a.result()[0], b.result()[0])) == [200, 409]
    assert patch(cid, dict(version=detail(cid)['version'], enabled=False))[0] == 200

    def order_body(home):
        rows = home['collections']
        return {'expected': [{'id': row['id'], 'version': row['version']} for row in rows], 'ordered_ids': [cid] + [row['id'] for row in rows if row['id'] != cid]}

    home = json.loads(request('/api/home', token)[2])
    ordering = order_body(home)
    order_key = str(uuid.uuid4())
    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(patch, cid, dict(version=detail(cid)['version'], enabled=True))
        b = pool.submit(request, '/api/collections/order', token, ordering, method='PUT', extra_headers={'Idempotency-Key': order_key})
        result = (a.result()[0], b.result()[0])
        assert result in ((200, 409), (409, 204)), result
    home = json.loads(request('/api/home', token)[2])
    old_order = {'expected': [{'id': row['id'], 'version': row['version']} for row in home['collections']], 'ordered_ids': list(reversed([row['id'] for row in home['collections']]))}
    old_order_key = str(uuid.uuid4())
    assert request('/api/collections/order', token, old_order, method='PUT', extra_headers={'Idempotency-Key': old_order_key})[0] == 204
    assert patch(cid, dict(version=detail(cid)['version'], enabled=True))[0] == 200
    stable = state()
    assert request('/api/collections/order', token, old_order, method='PUT', extra_headers={'Idempotency-Key': old_order_key})[0] == 204 and state() == stable
    home_row = next(row for row in json.loads(request('/api/home', token)[2])['collections'] if row['id'] == cid)
    assert detail(cid)['enabled'] is True and home_row['version'] == detail(cid)['version'] and home_row['latest_report_id'] == ids[5]
    assert patch(cid, dict(version=detail(cid)['version'], enabled=False))[0] == 200

    current = detail(cid)
    stable = state()
    # Losing an ON condition late in a normal update rolls back all earlier DML.
    for changes in ({'delete_target_ids': [target['id']], 'target_order': []}, {'delete_schedule_id': current['schedule']['id']}, {'targets': [dict(id=target['id'], name=target['name'], instruction=target['instruction'], enabled=False)]}):
        rejected = patch(cid, {**base(current), 'name': '条件不足で巻き戻す本体', 'enabled': True, **changes})
        assert rejected[0] == 409 and json.loads(rejected[2])['error']['code'] == 'collection_not_ready' and state() == stable
    # Missing targets/Schedule and invalid legacy text must never prevent stopping.
    legacy_cid, _, _ = create('旧設定の停止専用')
    sql("UPDATE app.collections SET enabled=true,name='　' WHERE id='" + legacy_cid + "'")
    legacy = detail(legacy_cid)
    stable = state()
    assert patch(legacy_cid, dict(version=legacy['version'], enabled=False))[0] == 200
    assert config(state()) == config(stable)
    final = state()
    assert all(final[table] == history_before[table] for table in history)
    report_after = request('/api/reports/' + ids[5], token)
    assert report_after[0] == 200 and json.loads(report_after[2]) == json.loads(report_before[2])
    print('Collection state API: strict shapes/auth/CSRF/owner, missing ON conditions and late-condition rollback, full config+ON and state-only OFF eight-way replay with one revision, legacy create/config/source/order/state replay without reversal, config/order concurrency, legacy-data stopping, no Jobs and complete history/Report preserved: passed', flush=True)

    browser_cid, _, _ = create('ブラウザ状態切替専用')
    return {'collection_id': browser_cid}
