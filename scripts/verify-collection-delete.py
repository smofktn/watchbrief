#!/usr/bin/env python3
"""Current Collection deletion; disposable fictional project only."""
from concurrent.futures import ThreadPoolExecutor
import json
import time
import uuid


def verify(request, sql, token, other_token, login_id):
    history = ('generation_jobs', 'generation_attempts', 'reports', 'report_target_results', 'report_facts', 'report_sources', 'fact_sources', 'report_source_failures')
    owner = sql("SELECT id FROM app.users WHERE login_id='" + login_id + "'")

    def snapshot():
        tables = ('collections', 'watch_targets', 'information_sources', 'collection_schedules', 'collection_delete_requests', 'collection_creation_requests', 'collection_update_requests', 'collection_order_requests') + history
        return {table: json.loads(sql("SELECT coalesce(json_agg(t ORDER BY to_jsonb(t)::text)::text,'[]') FROM app." + table + ' t')) for table in tables}

    def create(name):
        key = str(uuid.uuid4())
        body = dict(name=name, research_instruction='', initial_lookback_mode='ai', initial_lookback_days=None)
        response = request('/api/collections', token, body, extra_headers={'Idempotency-Key': key})
        assert response[0] == 201
        return json.loads(response[2])['id'], key, body

    def detail(cid):
        response = request('/api/collections/' + cid, token)
        assert response[0] == 200
        return json.loads(response[2])

    def delete(cid, version='1', key=None, user=token, **kwargs):
        return request('/api/collections/' + cid, user, dict(version=version), method='DELETE', extra_headers={'Idempotency-Key': key or str(uuid.uuid4())}, **kwargs)

    cid, create_key, create_body = create('削除と履歴保持の架空設定')
    current = detail(cid)
    config = {field: current[field] for field in ('name', 'research_instruction', 'initial_lookback_mode', 'initial_lookback_days', 'version')}
    config.update(targets=[dict(id=None, name='削除対象', instruction='')], schedule=dict(id=None, cron_expression='0 7 * * *'))
    update_key = str(uuid.uuid4())
    assert request('/api/collections/' + cid, token, config, method='PATCH', extra_headers={'Idempotency-Key': update_key})[0] == 200
    # ON is deliberately allowed to be deleted when no Job is active.
    state_body = dict(version='2', enabled=True)
    state_key = str(uuid.uuid4())
    assert request('/api/collections/' + cid, token, state_body, method='PATCH', extra_headers={'Idempotency-Key': state_key})[0] == 200
    ids = [str(n).zfill(26) for n in (11801, 11802, 11803)]
    current = detail(cid)
    target_id = current['targets'][0]['id']
    source_id = str(11804).zfill(26)
    sql("INSERT INTO app.information_sources(id,watch_target_id,name,url) VALUES ('" + source_id + "','" + target_id + "','削除される現在情報源','https://example.com/deletion');")
    current = detail(cid)
    input_snapshot = "$snapshot$" + json.dumps(dict(schema_version=1, targets=current['targets'], schedule=current['schedule']), ensure_ascii=False) + "$snapshot$::jsonb"
    sql("BEGIN; INSERT INTO app.generation_jobs(id,user_id,collection_id,collection_name,input_snapshot,scheduled_at,queued_at,status) VALUES ('" + ids[0] + "','" + owner + "','" + cid + "','削除後も残る名前'," + input_snapshot + ",'2026-12-02T01:00:00Z','2026-12-02T01:00:00Z','succeeded'); INSERT INTO app.generation_attempts(id,generation_job_id,attempt_number,started_at,heartbeat_at,finished_at,status) VALUES ('" + ids[1] + "','" + ids[0] + "',1,'2026-12-02T01:00:01Z','2026-12-02T01:00:02Z','2026-12-02T01:00:03Z','succeeded'); INSERT INTO app.reports(id,generation_attempt_id,body_markdown,summary_markdown,updates_started_at) VALUES ('" + ids[2] + "','" + ids[1] + "','# 削除後も残る架空本文','保存済み概要','2026-12-01T00:00:00Z'); COMMIT;")
    # Preserve concrete target/source IDs and failed as well as succeeded history.
    sql("BEGIN; INSERT INTO app.report_target_results(id,report_id,target_id,target_name,display_order,status,ai_summary_markdown) VALUES ('" + str(11805).zfill(26) + "','" + ids[2] + "','" + target_id + "','保存対象名',0,'succeeded','保存対象概要'); INSERT INTO app.report_sources(id,report_target_result_id,source_id,source_kind,source_name,source_url) VALUES ('" + str(11806).zfill(26) + "','" + str(11805).zfill(26) + "','" + source_id + "','registered','保存情報源名','https://example.com/deletion'); INSERT INTO app.generation_jobs(id,user_id,collection_id,collection_name,input_snapshot,scheduled_at,queued_at,status) VALUES ('" + str(11807).zfill(26) + "','" + owner + "','" + cid + "','削除後も残る失敗'," + input_snapshot + ",'2026-12-02T01:01:00Z','2026-12-02T01:01:00Z','failed'); INSERT INTO app.generation_attempts(id,generation_job_id,attempt_number,started_at,heartbeat_at,finished_at,status,failure_type) VALUES ('" + str(11808).zfill(26) + "','" + str(11807).zfill(26) + "',1,'2026-12-02T01:01:01Z','2026-12-02T01:01:02Z','2026-12-02T01:01:03Z','failed','unexpected_error'); COMMIT;")
    ordered = json.loads(request('/api/home', token)[2])['collections']
    order_body = dict(expected=[dict(id=c['id'], version=c['version']) for c in ordered], ordered_ids=[c['id'] for c in ordered])
    order_key = str(uuid.uuid4())
    assert request('/api/collections/order', token, order_body, method='PUT', extra_headers={'Idempotency-Key': order_key})[0] == 204
    report = request('/api/reports/' + ids[2], token)
    assert report[0] == 200
    stable = snapshot()
    assert delete(cid, '3', user=None)[0] == 401
    foreign = delete(cid, '3', user=other_token)
    missing = delete('00000000000000000000118999', '3', user=other_token)
    assert foreign[0] == missing[0] == 404 and foreign[2] == missing[2]
    for origin in ('', 'null', 'https://external.invalid'):
        assert delete(cid, '3', supplied_origin=origin)[0] == 403
    assert delete(cid, '2')[0] == 409 and snapshot() == stable
    for raw in (b'{"version":null}', b'{"version":1}', b'{"version":"3","version":"3"}', b'{"version":"3","owner":"x"}', b'{"version":"3"}{}', b'{"version":"\\ud800"}', b'{"version":"3"}'+b' ' * 1048576):
        assert request('/api/collections/' + cid, token, method='DELETE', raw_body=raw, extra_headers={'Idempotency-Key': str(uuid.uuid4())})[0] == 400
        assert snapshot() == stable
    key = str(uuid.uuid4())
    sql("CREATE FUNCTION app.verify_collection_delete_failure() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'fictional deletion rollback'; END $$; CREATE TRIGGER verify_collection_delete_failure BEFORE DELETE ON app.collections FOR EACH ROW EXECUTE FUNCTION app.verify_collection_delete_failure();")
    try:
        assert delete(cid, '3', key)[0] == 500 and snapshot() == stable
    finally:
        sql('DROP TRIGGER verify_collection_delete_failure ON app.collections; DROP FUNCTION app.verify_collection_delete_failure();')
    with ThreadPoolExecutor(max_workers=8) as pool:
        replies = list(pool.map(lambda _: delete(cid, '3', key), range(8)))
    assert all(reply[0] == 204 and reply[2] == b'' for reply in replies)
    after = snapshot()
    for table in history:
        expected = stable[table]
        if table == 'generation_jobs':
            expected = [{**row, 'collection_id': None} if row['collection_id'] == cid else row for row in expected]
        assert sorted(after[table], key=lambda row: json.dumps(row, sort_keys=True)) == sorted(expected, key=lambda row: json.dumps(row, sort_keys=True))
    assert request('/api/reports/' + ids[2], token)[2] == report[2]
    assert request('/api/collections/' + cid, token)[0] == 404
    assert request('/api/collections/' + cid + '/generation-jobs', token)[0] == 404
    assert all(row['id'] != cid for row in json.loads(request('/api/collections', token)[2])['collections'])
    assert all(row['id'] != cid for row in json.loads(request('/api/home', token)[2])['collections'])
    assert sql("SELECT count(*) FROM app.watch_targets WHERE collection_id='" + cid + "'") == '0'
    assert sql("SELECT count(*) FROM app.collection_schedules WHERE collection_id='" + cid + "'") == '0'
    assert sql("SELECT count(*) FROM app.information_sources WHERE id='" + source_id + "'") == '0'
    assert request('/api/collections/order', token, order_body, method='PUT', extra_headers={'Idempotency-Key': order_key})[0] == 204
    assert request('/api/collections/order', token, order_body, method='PUT', extra_headers={'Idempotency-Key': str(uuid.uuid4())})[0] == 409
    assert delete(cid, '3', key)[0] == 204
    assert delete(cid, '2', key)[0] == 409
    assert delete(cid, '3')[0] == 404
    assert request('/api/collections', token, create_body, extra_headers={'Idempotency-Key': create_key})[0] == 409
    for old_key, body in ((update_key, config), (state_key, state_body)):
        assert request('/api/collections/' + cid, token, body, method='PATCH', extra_headers={'Idempotency-Key': old_key})[0] == 404
    assert snapshot() == after
    daily = json.loads(request('/api/generation-jobs', token)[2])['generation_jobs']
    assert any(row['id'] == ids[0] and row['report_id'] == ids[2] for row in daily)
    assert any(row['id'] == str(11807).zfill(26) and row['status'] == 'failed' for row in daily)
    assert request('/api/reports/' + ids[2], other_token)[0] == 404
    print('Collection deletion API: owner/CSRF/version, ON deletion, 8 concurrent exact retries, rollback, CASCADE, retained completed history except FK NULL, old requests non-restoring: passed', flush=True)

    def job_insert(collection_id, job_id):
        return "INSERT INTO app.generation_jobs(id,user_id,collection_id,collection_name,input_snapshot,scheduled_at,queued_at,status) VALUES ('" + job_id + "','" + owner + "','" + collection_id + "','架空の競合','{}','2026-12-02T02:00:00Z','2026-12-02T02:00:00Z','queued');"

    def wait_lock(marker):
        for _ in range(60):
            if sql("SELECT count(*) FROM pg_locks WHERE locktype='advisory' AND classid=0 AND objid=" + str(marker) + ' AND granted') == '1':
                return
            time.sleep(.05)
        raise AssertionError('dedicated concurrency marker not acquired')

    blocked, _, _ = create('Job作成が先の架空設定')
    with ThreadPoolExecutor(max_workers=2) as pool:
        job = pool.submit(sql, 'BEGIN; ' + job_insert(blocked, str(11811).zfill(26)) + ' SELECT pg_advisory_xact_lock(118001); SELECT pg_sleep(2); COMMIT;')
        wait_lock(118001)
        rejected = delete(blocked)
        job.result()
    assert rejected[0] == 409 and json.loads(rejected[2])['error']['code'] == 'collection_has_active_jobs'
    assert detail(blocked)['version'] == '1'
    # A running Job also rejects deletion, without changing any history.
    sql("BEGIN; INSERT INTO app.generation_attempts(id,generation_job_id,attempt_number,started_at,heartbeat_at,status) VALUES ('" + str(11812).zfill(26) + "','" + str(11811).zfill(26) + "',1,'2026-12-02T02:00:01Z','2026-12-02T02:00:02Z','running'); UPDATE app.generation_jobs SET status='running' WHERE id='" + str(11811).zfill(26) + "'; COMMIT;")
    stable = snapshot()
    assert delete(blocked)[0] == 409 and snapshot() == stable

    first, _, _ = create('削除が先の架空設定')
    sql("CREATE FUNCTION app.verify_delete_first() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.collection_id='" + first + "' THEN PERFORM pg_advisory_xact_lock(118002); PERFORM pg_sleep(2); END IF; RETURN NEW; END $$; CREATE TRIGGER verify_delete_first BEFORE INSERT ON app.collection_delete_requests FOR EACH ROW EXECUTE FUNCTION app.verify_delete_first();")
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            deletion = pool.submit(delete, first)
            wait_lock(118002)
            # Accept only the intended FK denial, never an unrelated SQL failure.
            sql("DO $$ DECLARE failed_constraint text; BEGIN BEGIN " + job_insert(first, str(11813).zfill(26)) + " RAISE EXCEPTION 'job unexpectedly created'; EXCEPTION WHEN foreign_key_violation THEN GET STACKED DIAGNOSTICS failed_constraint=CONSTRAINT_NAME; IF failed_constraint='generation_jobs_collection_id_fkey' AND NOT EXISTS(SELECT 1 FROM app.collections WHERE id='" + first + "') THEN NULL; ELSE RAISE; END IF; END; END $$;")
            assert deletion.result()[0] == 204
    finally:
        sql('DROP TRIGGER verify_delete_first ON app.collection_delete_requests; DROP FUNCTION app.verify_delete_first();')
    assert sql("SELECT count(*) FROM app.generation_jobs WHERE id='" + str(11813).zfill(26) + "'") == '0'
    print('Collection deletion API: actual Job FK lock first rejects deletion; deletion row lock first prevents Job creation; queued/running unchanged: passed', flush=True)
    race_id, _, _ = create('状態と削除の競合')
    with ThreadPoolExecutor(max_workers=2) as pool:
        deletion = pool.submit(delete, race_id)
        state = pool.submit(request, '/api/collections/' + race_id, token, dict(version='1', enabled=False), method='PATCH', extra_headers={'Idempotency-Key': str(uuid.uuid4())})
        result, updated = deletion.result(), state.result()
    assert (result[0], updated[0]) in ((204, 404), (409, 200))
    race_id, _, _ = create('順序と削除の競合')
    ordered = json.loads(request('/api/home', token)[2])['collections']
    reordered = dict(expected=[dict(id=c['id'], version=c['version']) for c in ordered], ordered_ids=[c['id'] for c in reversed(ordered)])
    with ThreadPoolExecutor(max_workers=2) as pool:
        deletion = pool.submit(delete, race_id)
        order = pool.submit(request, '/api/collections/order', token, reordered, method='PUT', extra_headers={'Idempotency-Key': str(uuid.uuid4())})
        result, moved = deletion.result(), order.result()
    assert (result[0], moved[0]) in ((204, 409), (409, 204))
    print('Collection deletion API: state/order owner-lock races and previous order replay never restore deleted settings: passed', flush=True)
    browser, _, _ = create('削除確認のブラウザ設定')
    outage, _, _ = create('結果不明再送のブラウザ設定')
    return dict(collection_id=browser, retry_id=outage, active_id=blocked, report_id=ids[2])
