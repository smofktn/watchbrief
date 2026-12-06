#!/usr/bin/env python3
"""Schedule deletion checks invoked only in a disposable fictional project."""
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

    def add_schedule(cid, owner=token):
        body = {**base(detail(cid, owner)), 'schedule': dict(id=None, cron_expression='0 7 * * *')}
        key = str(uuid.uuid4())
        assert patch(cid, body, key, owner)[0] == 200
        return detail(cid, owner)['schedule'], key, body

    cid = create(token, 'Schedule削除の架空設定')
    schedule, add_key, add_body = add_schedule(cid)
    edit_body = {**base(detail(cid)), 'schedule': {**schedule, 'cron_expression': '0 8 * * *'}}
    edit_key = str(uuid.uuid4())
    assert patch(cid, edit_body, edit_key)[0] == 200
    assert patch(cid, {**base(detail(cid)), 'targets': [dict(id=None, name='削除後も残る対象', instruction='')]})[0] == 200
    target = detail(cid)['targets'][0]
    assert patch(cid, {**base(detail(cid)), 'sources': [dict(id=None, watch_target_id=target['id'], name='削除後も残る情報源', url='https://example.com/schedule-delete', instruction='')]})[0] == 200
    source = detail(cid)['targets'][0]['sources'][0]

    # All generation consistency constraints remain enabled. Matching history is
    # inserted atomically, including its running Attempt and successful Report.
    schedule = detail(cid)['schedule']
    owner_id = sql("SELECT id FROM app.users WHERE login_id='" + login_id + "'")
    ids = [str(number).zfill(26) for number in (10901, 10902, 10903, 10912, 10913, 10921)]
    snapshot = "$snapshot$" + json.dumps({'schema_version': 1, 'schedule': schedule, 'targets': [{'id': target['id'], 'sources': [source]}]}, ensure_ascii=False) + "$snapshot$::jsonb"
    inserts = []
    for index, status in enumerate(('queued', 'running', 'succeeded')):
        scheduled = f'2026-12-01T00:00:0{index}Z'
        inserts.append("INSERT INTO app.generation_jobs(id,user_id,collection_id,collection_name,input_snapshot,scheduled_at,queued_at,status) VALUES ('" + ids[index] + "','" + owner_id + "','" + cid + "','Schedule削除の架空履歴'," + snapshot + ",'" + scheduled + "','" + scheduled + "','" + status + "');")
    inserts.append("INSERT INTO app.generation_attempts(id,generation_job_id,attempt_number,started_at,heartbeat_at,finished_at,status) VALUES ('" + ids[3] + "','" + ids[1] + "',1,'2026-12-01T00:00:02Z','2026-12-01T00:00:03Z',NULL,'running'),('" + ids[4] + "','" + ids[2] + "',1,'2026-12-01T00:00:04Z','2026-12-01T00:00:05Z','2026-12-01T00:00:06Z','succeeded');")
    inserts.append("INSERT INTO app.reports(id,generation_attempt_id,body_markdown,summary_markdown,updates_started_at) VALUES ('" + ids[5] + "','" + ids[4] + "','# Schedule削除の架空本文','架空summary','2026-12-01T00:00:00Z');")
    sql('BEGIN; ' + ' '.join(inserts) + ' COMMIT;')
    report_before = request('/api/reports/' + ids[5], token)
    assert report_before[0] == 200

    other_cid = create(token, '別CollectionのSchedule')
    other_schedule, _, _ = add_schedule(other_cid)
    foreign_cid = create(other_token, '別UserのSchedule')
    foreign_schedule, _, _ = add_schedule(foreign_cid, other_token)
    before = detail(cid)
    body = {**base(before), 'delete_schedule_id': schedule['id']}
    stable = state()
    hidden = []
    for hidden_id in (other_schedule['id'], foreign_schedule['id'], '00000000000000000000109999'):
        rejected = patch(cid, {**body, 'delete_schedule_id': hidden_id})
        assert rejected[0] == 404 and state() == stable
        hidden.append(rejected[2])
    assert len(set(hidden)) == 1
    assert patch(cid, body, owner=None)[0] == 401
    assert patch(cid, body, owner=other_token)[0] == 404
    for origin in ('', 'null', 'https://external.invalid'):
        assert patch(cid, body, supplied_origin=origin)[0] == 403
    for invalid in (None, '', 'bad', [], True, 123):
        assert patch(cid, {**body, 'delete_schedule_id': invalid})[0] == 400
    for conflicting in (dict(id=None, cron_expression='0 9 * * *'), dict(id=schedule['id'], cron_expression='0 9 * * *')):
        assert patch(cid, {**body, 'schedule': conflicting})[0] == 400
    assert state() == stable
    sql("UPDATE app.collections SET enabled=true WHERE id='" + cid + "'")
    enabled_state = state()
    assert patch(cid, body)[0] == 409 and state() == enabled_state
    sql("UPDATE app.collections SET enabled=false WHERE id='" + cid + "'")
    assert state() == stable

    # Exercise deletion with other explicit edits, then fail at request recording.
    body.update(name='Schedule削除と本体同時保存', sources=[{**source, 'watch_target_id': target['id'], 'name': '同時編集の情報源'}])
    key = str(uuid.uuid4())
    sql("CREATE FUNCTION app.verify_schedule_delete_failure() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'fictional deletion rollback'; END $$; CREATE TRIGGER verify_schedule_delete_failure BEFORE INSERT ON app.collection_update_requests FOR EACH ROW EXECUTE FUNCTION app.verify_schedule_delete_failure();")
    try:
        assert patch(cid, body, key)[0] == 500 and state() == stable
    finally:
        sql('DROP TRIGGER verify_schedule_delete_failure ON app.collection_update_requests; DROP FUNCTION app.verify_schedule_delete_failure();')
    with ThreadPoolExecutor(max_workers=8) as pool:
        replies = list(pool.map(lambda _: patch(cid, body, key), range(8)))
    assert all(reply[0] == 200 and reply[2] == replies[0][2] for reply in replies)
    saved = detail(cid)
    assert saved['schedule'] is None and not saved['enabled'] and saved['version'] == str(int(before['version']) + 1)
    assert saved['targets'][0]['id'] == target['id'] and saved['targets'][0]['sources'][0]['name'] == '同時編集の情報源'
    final = state()
    assert all(final[table] == stable[table] for table in history)
    assert patch(cid, add_body, add_key)[0] == patch(cid, edit_body, edit_key)[0] == 200
    assert state() == final
    report_after = request('/api/reports/' + ids[5], token)
    assert report_after[0] == 200 and json.loads(report_after[2]) == json.loads(report_before[2])

    # Distinct keys at the same version produce one success and one conflict.
    current = detail(other_cid)
    race_body = {**base(current), 'delete_schedule_id': other_schedule['id']}
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda _: patch(other_cid, race_body), range(2)))
    assert sorted(reply[0] for reply in replies) == [200, 409]

    browser_cid = create(token, 'ブラウザSchedule削除専用')
    browser_schedule, _, _ = add_schedule(browser_cid)
    retry_cid = create(token, 'ブラウザSchedule削除再試行専用')
    retry_schedule, _, _ = add_schedule(retry_cid)
    print('Schedule delete API: matching queued/running/succeeded snapshots, 404/401/CSRF/type/overlap/stopped guards, mixed edits, rollback, eight-way exact replay, distinct-key conflict, legacy non-restoration and unchanged full history/Report: passed', flush=True)
    return {'collection_id': browser_cid, 'schedule_id': browser_schedule['id'], 'retry_collection_id': retry_cid, 'retry_schedule_id': retry_schedule['id']}
