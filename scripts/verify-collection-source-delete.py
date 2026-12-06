#!/usr/bin/env python3
"""Source deletion API verification; only invoked in a disposable fictional project."""
import json
from concurrent.futures import ThreadPoolExecutor
import uuid


def verify(request, sql, owner_token, other_token, login_id):
    owner = sql("SELECT id FROM app.users WHERE login_id='" + login_id + "'")
    fields = ('name', 'research_instruction', 'initial_lookback_mode', 'initial_lookback_days', 'version')

    def create_collection(token, name):
        created = request('/api/collections', token, {
            'name': name, 'research_instruction': '', 'initial_lookback_mode': 'ai', 'initial_lookback_days': None,
        }, extra_headers={'Idempotency-Key': str(uuid.uuid4())})
        assert created[0] == 201
        return json.loads(created[2])['id']

    def detail(cid, token=owner_token):
        status, _, body = request('/api/collections/' + cid, token)
        assert status == 200
        return json.loads(body)

    def patch(cid, body, key=None, token=owner_token):
        return request('/api/collections/' + cid, token, body, method='PATCH', extra_headers={'Idempotency-Key': key or str(uuid.uuid4())})

    def save_targets(cid, targets, token=owner_token):
        current = detail(cid, token)
        result = patch(cid, {**{field: current[field] for field in fields}, 'targets': targets}, token=token)
        assert result[0] == 200
        return detail(cid, token)

    def make_source_collection(token, label):
        cid = create_collection(token, label)
        current = detail(cid, token)
        first = save_targets(cid, [dict(id=None, name=label + '対象', instruction='')], token)
        target_id = first['targets'][0]['id']
        current = detail(cid, token)
        source = dict(id=None, watch_target_id=target_id, name=label + 'source', url='https://example.com/' + label, instruction='')
        assert patch(cid, {**{field: current[field] for field in fields}, 'sources': [source]}, token=token)[0] == 200
        saved = detail(cid, token)
        return cid, target_id, saved['targets'][0]['sources'][0]['id']

    cid = create_collection(owner_token, '情報源削除の架空Collection')
    current = save_targets(cid, [
        dict(id=None, name='履歴source対象A', instruction=''),
        dict(id=None, name='最後のsource対象B', instruction=''),
    ])
    target_a, target_b = current['targets']
    current = detail(cid)
    source_a = dict(id=None, watch_target_id=target_a['id'], name='削除後も履歴に残すsource', url='https://example.com/history-source', instruction='')
    source_b = dict(id=None, watch_target_id=target_b['id'], name='混在編集するsource', url='https://example.com/edit-source', instruction='')
    add_body = {**{field: current[field] for field in fields}, 'sources': [source_a, source_b]}
    add_key = str(uuid.uuid4())
    assert patch(cid, add_body, add_key)[0] == 200
    current = detail(cid)
    source_a_saved = next(source for target in current['targets'] for source in target['sources'] if source['name'] == source_a['name'])
    source_b_saved = next(source for target in current['targets'] for source in target['sources'] if source['name'] == source_b['name'])

    # A successful old source-edit request must replay after its row has been deleted.
    edit_a_body = {**{field: current[field] for field in fields}, 'sources': [{**source_a_saved, 'watch_target_id': target_a['id'], 'name': '削除前に編集した履歴source'}]}
    edit_a_key = str(uuid.uuid4())
    assert patch(cid, edit_a_body, edit_a_key)[0] == 200
    current = detail(cid)
    source_a_saved = next(source for target in current['targets'] for source in target['sources'] if source['id'] == source_a_saved['id'])
    source_b_saved = next(source for target in current['targets'] for source in target['sources'] if source['id'] == source_b_saved['id'])

    fixture_id = lambda number: str(number).zfill(26)
    history_job_ids = tuple(fixture_id(number) for number in (10601, 10602, 10603))
    attempt_ids = tuple(fixture_id(number) for number in (10611, 10612, 10613))
    report_id = fixture_id(10621)
    target_result_id = fixture_id(10631)
    report_source_id = fixture_id(10641)
    current_fact_id = fixture_id(10642)
    update_fact_id = fixture_id(10643)
    current_fact_source_id = fixture_id(10644)
    update_fact_source_id = fixture_id(10645)
    snapshot_json = json.dumps({'schema_version': 1, 'targets': [
        {'id': target_a['id'], 'sources': [{'id': source_a_saved['id'], 'name': source_a_saved['name'], 'url': source_a_saved['url']}]},
        {'id': target_b['id'], 'sources': [{'id': source_b_saved['id'], 'name': source_b_saved['name'], 'url': source_b_saved['url']}]},
    ]}, ensure_ascii=False, separators=(',', ':'))
    snapshot_literal = "$snapshot$" + snapshot_json + "$snapshot$::jsonb"
    history_inserts = [
        "INSERT INTO app.generation_jobs(id,user_id,collection_id,collection_name,input_snapshot,scheduled_at,queued_at,status) VALUES "
        "('" + history_job_ids[0] + "','" + owner + "','" + cid + "','架空queue履歴'," + snapshot_literal + ",'2026-11-28T00:00:00Z','2026-11-28T00:00:00Z','queued'),"
        "('" + history_job_ids[1] + "','" + owner + "','" + cid + "','架空running履歴'," + snapshot_literal + ",'2026-11-28T01:00:00Z','2026-11-28T01:00:00Z','running'),"
        "('" + history_job_ids[2] + "','" + owner + "','" + cid + "','架空Report履歴'," + snapshot_literal + ",'2026-11-28T02:00:00Z','2026-11-28T02:00:00Z','succeeded');",
        "INSERT INTO app.generation_attempts(id,generation_job_id,attempt_number,started_at,heartbeat_at,finished_at,status) VALUES "
        "('" + attempt_ids[1] + "','" + history_job_ids[1] + "',1,'2026-11-28T01:00:01Z','2026-11-28T01:00:02Z',NULL,'running'),"
        "('" + attempt_ids[2] + "','" + history_job_ids[2] + "',1,'2026-11-28T02:00:01Z','2026-11-28T02:00:02Z','2026-11-28T02:00:04Z','succeeded');",
        "INSERT INTO app.reports(id,generation_attempt_id,body_markdown,summary_markdown,updates_started_at) VALUES ('" + report_id + "','" + attempt_ids[2] + "','# 架空のsource削除後Report','履歴の架空summary','2026-11-28T02:00:00Z');",
        "INSERT INTO app.report_target_results(id,report_id,target_id,target_name,display_order,status,ai_summary_markdown) VALUES ('" + target_result_id + "','" + report_id + "','" + target_a['id'] + "','履歴対象A',0,'重要な変化あり','架空情報の整理。');",
        "INSERT INTO app.report_facts(id,report_target_result_id,fact_kind,content_markdown,display_order) VALUES "
        "('" + current_fact_id + "','" + target_result_id + "','current_state','架空の現在状態',0),('" + update_fact_id + "','" + target_result_id + "','update','架空の更新事実',1);",
        "INSERT INTO app.report_sources(id,report_target_result_id,source_id,source_kind,source_name,source_url) VALUES ('" + report_source_id + "','" + target_result_id + "','" + source_a_saved['id'] + "','registered','" + source_a_saved['name'] + "','" + source_a_saved['url'] + "');",
        "INSERT INTO app.fact_sources(id,report_fact_id,report_source_id) VALUES "
        "('" + current_fact_source_id + "','" + current_fact_id + "','" + report_source_id + "'),('" + update_fact_source_id + "','" + update_fact_id + "','" + report_source_id + "');",
    ]
    sql('BEGIN; ' + ' '.join(history_inserts) + ' COMMIT;')

    history_tables = ('generation_jobs','generation_attempts','reports','report_target_results','report_facts','report_sources','fact_sources','report_source_failures')
    config_tables = ('collections','watch_targets','information_sources','collection_update_requests')
    def state():
        return {table: sql("SELECT coalesce(json_agg(t ORDER BY to_jsonb(t)::text)::text,'[]') FROM app." + table + ' t') for table in config_tables + history_tables}
    assert sql("SELECT string_agg(status,',' ORDER BY status) FROM app.generation_jobs WHERE collection_id='" + cid + "'") == 'queued,running,succeeded'
    assert sql("SELECT count(*) FROM app.report_sources WHERE source_id='" + source_a_saved['id'] + "'") == '1'
    assert sql("SELECT count(*) FROM app.generation_jobs WHERE collection_id='" + cid + "' AND input_snapshot::text LIKE '%" + source_a_saved['id'] + "%'") == '3'

    # A source ID is resolved from the path Collection; callers do not submit a parent Target ID.
    other_collection_id, _, other_collection_source = make_source_collection(owner_token, '別Collectionsource')
    other_user_collection_id, _, other_user_source = make_source_collection(other_token, '別Usersource')
    missing_source = fixture_id(10651)
    hidden_responses = []
    for hidden_id in (missing_source, other_collection_source, other_user_source):
        before = state()
        rejected = patch(cid, {**{field: current[field] for field in fields}, 'name': '拒否後に残す本体', 'delete_source_ids': [hidden_id]})
        assert rejected[0] == 404 and json.loads(rejected[2])['error']['code'] == 'not_found' and state() == before
        hidden_responses.append(rejected[2])
    assert len(set(hidden_responses)) == 1
    assert other_collection_id != cid and other_user_collection_id != cid
    initial = state()

    delete_request = {**{field: current[field] for field in fields}, 'delete_source_ids': [source_a_saved['id']]}
    assert patch(cid, delete_request, token=None)[0] == 401
    assert patch(cid, delete_request, token=other_token)[0] == 404
    for supplied_origin in ('', 'null', 'https://external.invalid'):
        assert request('/api/collections/' + cid, owner_token, delete_request, method='PATCH',
                       supplied_origin=supplied_origin, extra_headers={'Idempotency-Key': str(uuid.uuid4())})[0] == 403
    for invalid_ids in (None, 'invalid', [None], [1]):
        assert patch(cid, {**delete_request, 'delete_source_ids': invalid_ids})[0] == 400
    assert state() == initial

    duplicate = patch(cid, {**{field: current[field] for field in fields}, 'delete_source_ids': [source_a_saved['id'], source_a_saved['id']]})
    overlap = patch(cid, {**{field: current[field] for field in fields}, 'sources': [{**source_a_saved, 'watch_target_id': target_a['id']}], 'delete_source_ids': [source_a_saved['id']]})
    malformed = patch(cid, {**{field: current[field] for field in fields}, 'delete_source_ids': ['bad']})
    assert duplicate[0] == overlap[0] == malformed[0] == 400 and state() == initial

    before = detail(cid)
    report_before = request('/api/reports/' + report_id, owner_token)
    assert report_before[0] == 200
    delete_body = {**{field: before[field] for field in fields},
        'targets': [{'id': target_b['id'], 'name': target_b['name'], 'instruction': target_b['instruction'], 'enabled': False}],
        'sources': [{**source_b_saved, 'watch_target_id': target_b['id'], 'name': '削除と同時に編集したsource'}],
        'delete_source_ids': [source_a_saved['id']]}
    delete_key = str(uuid.uuid4())
    # A failure after DELETE must roll the source, source edit, collection revision, and request row back.
    sql("CREATE FUNCTION app.verify_source_delete_failure() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'fictional source delete rollback'; END $$; CREATE TRIGGER verify_source_delete_failure BEFORE INSERT ON app.collection_update_requests FOR EACH ROW EXECUTE FUNCTION app.verify_source_delete_failure();")
    try:
        failed = patch(cid, delete_body, delete_key)
        assert failed[0] == 500 and state() == initial
    finally:
        sql('DROP TRIGGER verify_source_delete_failure ON app.collection_update_requests; DROP FUNCTION app.verify_source_delete_failure();')
    with ThreadPoolExecutor(max_workers=8) as pool:
        replays = list(pool.map(lambda _: patch(cid, delete_body, delete_key), range(8)))
    assert all(response[0] == 200 for response in replays)
    assert len({response[2] for response in replays}) == 1
    saved = detail(cid)
    assert saved['version'] == str(int(before['version']) + 1)
    assert all(source['id'] != source_a_saved['id'] for target in saved['targets'] for source in target['sources'])
    edited_b = next(source for target in saved['targets'] for source in target['sources'] if source['id'] == source_b_saved['id'])
    assert edited_b['name'] == '削除と同時に編集したsource'
    target_b_after = next(target for target in saved['targets'] if target['id'] == target_b['id'])
    assert target_b_after['enabled'] is False
    after_first = state()
    assert all(after_first[table] == initial[table] for table in history_tables)
    assert sql("SELECT count(*) FROM app.watch_targets WHERE collection_id='" + cid + "'") == '2'
    assert sql("SELECT enabled::text FROM app.collections WHERE id='" + cid + "'") == 'false'
    report_after_first = request('/api/reports/' + report_id, owner_token)
    assert report_after_first[0] == 200 and json.loads(report_after_first[2]) == json.loads(report_before[2])

    # Legacy successful add/edit replays are looked up before deleted-source membership and do not restore it.
    assert patch(cid, add_body, add_key)[0] == 200 and state() == after_first
    assert patch(cid, edit_a_body, edit_a_key)[0] == 200 and state() == after_first
    current = detail(cid)
    last_delete = {**{field: current[field] for field in fields}, 'delete_source_ids': [source_b_saved['id']]}
    competing_delete = str(uuid.uuid4())
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda key: patch(cid, last_delete, key), (str(uuid.uuid4()), competing_delete)))
    assert sorted(response[0] for response in outcomes) == [200, 409]
    empty = detail(cid)
    assert empty['targets'] and all(not target['sources'] for target in empty['targets'])
    target_b_empty = next(target for target in empty['targets'] if target['id'] == target_b['id'])
    assert target_b_empty['enabled'] is False
    final = state()
    assert all(final[table] == initial[table] for table in history_tables)
    report_after = request('/api/reports/' + report_id, owner_token)
    assert report_after[0] == 200 and json.loads(report_after[2]) == json.loads(report_before[2])
    assert patch(cid, add_body, add_key)[0] == 200 and state() == final
    assert patch(cid, edit_a_body, edit_a_key)[0] == 200 and state() == final
    # The API fixture above has been fully deleted. Browser checks use a separate fixture.
    browser_cid, browser_target, browser_source = make_source_collection(owner_token, 'ブラウザ削除専用')
    browser_source_b = dict(id=None, watch_target_id=browser_target, name='最後のsource', url='https://example.com/browser-source-b', instruction='')
    browser_current = detail(browser_cid)
    assert patch(browser_cid, {**{field: browser_current[field] for field in fields}, 'sources': [browser_source_b]})[0] == 200
    browser_saved = detail(browser_cid)
    current = detail(browser_cid)
    browser_first = next(source for source in current['targets'][0]['sources'] if source['id'] == browser_source)
    browser_second = next(source for source in current['targets'][0]['sources'] if source['name'] == '最後のsource')
    assert patch(browser_cid, {**{field: current[field] for field in fields}, 'sources': [
        {**browser_first, 'watch_target_id': browser_target, 'name': '削除前に編集した履歴source'},
        {**browser_second, 'watch_target_id': browser_target, 'name': '削除と同時に編集したsource'},
    ]})[0] == 200
    browser_saved = detail(browser_cid)
    browser_source_a_id = next(source['id'] for source in browser_saved['targets'][0]['sources'] if source['name'] == '削除前に編集した履歴source')
    browser_source_b_id = next(source['id'] for source in browser_saved['targets'][0]['sources'] if source['name'] == '削除と同時に編集したsource')
    print('Source delete API: same-Collection source resolution across targets, indistinguishable 404, duplicate/overlap/type rejection, stopped Collection with queued/running/succeeded history, mixed edit/delete and Target OFF, injected rollback plus eight-way same-key replay, last source removal with OFF Target retained and competing 200/409, legacy add/edit replay, full history snapshots and unchanged Report detail; distinct browser fixture created: passed', flush=True)
    return {
        'collection_id': cid, 'source_a_id': source_a_saved['id'], 'source_b_id': source_b_saved['id'], 'report_id': report_id,
        'browser_collection_id': browser_cid, 'browser_target_id': browser_target,
        'browser_source_a_id': browser_source_a_id, 'browser_source_b_id': browser_source_b_id,
        'browser_source_a_url': next(source['url'] for source in browser_saved['targets'][0]['sources'] if source['id'] == browser_source_a_id),
    }
