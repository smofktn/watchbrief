#!/usr/bin/env python3
"""WatchTarget order/replay/atomicity checks inside the disposable Issue 17 runner."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import uuid


def verify(request, sql, owner_token, other_token, login_id, include_toggle=False):
    owner = sql("SELECT id FROM app.users WHERE login_id='" + login_id + "'")
    history_tables = ('generation_jobs', 'generation_attempts', 'reports', 'report_target_results',
                      'report_facts', 'report_sources', 'fact_sources', 'report_source_failures')
    history_before = {table: sql('SELECT coalesce(json_agg(t ORDER BY to_jsonb(t)::text)::text,\'[]\') FROM app.' + table + ' t') for table in history_tables}
    create_body = {'name': '順序保存の架空Collection', 'research_instruction': '隔離検証だけ',
                   'initial_lookback_mode': 'ai', 'initial_lookback_days': None}
    create_key = '10000000-0000-4000-8000-000000000001'
    created = request('/api/collections', owner_token, create_body,
                      extra_headers={'Idempotency-Key': create_key})
    assert created[0] == 201
    cid = json.loads(created[2])['id']

    def detail(token=owner_token, collection_id=cid):
        status, _, body = request('/api/collections/' + collection_id, token)
        assert status == 200
        return json.loads(body)

    def fields(collection):
        return {name: collection[name] for name in ('name', 'research_instruction', 'initial_lookback_mode',
                                                     'initial_lookback_days', 'version')}

    def patch(body, key=None, token=owner_token, collection_id=cid, **options):
        return request('/api/collections/' + collection_id, token, body, method='PATCH',
                       extra_headers={'Idempotency-Key': key or str(uuid.uuid4())}, **options)

    initial = detail()
    assert not initial['enabled'] and initial['targets'] == []
    assert patch({**fields(initial), 'targets': [], 'target_order': []}, '10000000-0000-4000-8000-000000000002')[0] == 200
    assert detail()['targets'] == []
    assert patch({**fields(detail()), 'targets': [dict(id=None, name='順序A', instruction='架空の補足')]},
                 '10000000-0000-4000-8000-000000000008')[0] == 200
    initial = detail()
    single_snapshot = sql("SELECT to_jsonb(t)::text FROM app.watch_targets t WHERE collection_id='" + cid + "'")
    assert patch({**fields(initial), 'targets': [], 'target_order': [{'id': initial['targets'][0]['id']}]},
                 '10000000-0000-4000-8000-000000000009')[0] == 200
    assert sql("SELECT to_jsonb(t)::text FROM app.watch_targets t WHERE collection_id='" + cid + "'") == single_snapshot
    assert patch({**fields(detail()), 'targets': [dict(id=None, name='順序B', instruction='架空の補足'),
                                                    dict(id=None, name='順序C', instruction='架空の補足')]},
                 '10000000-0000-4000-8000-00000000000a')[0] == 200
    initial = detail()
    assert [row['name'] for row in initial['targets']] == ['順序A', '順序B', '順序C']
    ids = [row['id'] for row in initial['targets']]
    assert all(row['enabled'] for row in initial['targets'])
    sql("UPDATE app.watch_targets SET enabled=false WHERE id='" + ids[1] + "'")
    enabled_before = {row['id']: row['enabled'] for row in detail()['targets']}

    # The canonical pre-#100 request remains byte-for-byte identical when marshalled.
    legacy = fields(initial)
    legacy_key = '10000000-0000-4000-8000-000000000003'
    expected_digest_body = {'id': cid, **legacy}
    expected_digest = hashlib.sha256(json.dumps(expected_digest_body, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()
    assert patch(legacy, legacy_key)[0] == 200
    saved_digest = sql("SELECT encode(input_digest,'hex') FROM app.collection_update_requests WHERE user_id='" + owner + "' AND request_key='" + legacy_key + "'")
    assert saved_digest == expected_digest, 'legacy CollectionUpdate digest differs from known canonical fixture'

    # Sparse/tied orders are legitimate. An unchanged final ID sequence must not touch target rows.
    tied_ids = sorted(ids[:2])
    sql("UPDATE app.watch_targets SET display_order=CASE id WHEN '" + tied_ids[0] + "' THEN 7 WHEN '" + tied_ids[1] + "' THEN 7 ELSE 9 END, updated_at='2026-11-01T00:00:00Z' WHERE collection_id='" + cid + "'")

    def target_rows():
        return json.loads(sql("SELECT coalesce(json_agg(to_jsonb(t) ORDER BY t.display_order,t.id)::text,'[]') FROM app.watch_targets t WHERE collection_id='" + cid + "'"))

    def write_state():
        return {
            'collection': sql("SELECT to_jsonb(c)::text FROM app.collections c WHERE id='" + cid + "'"),
            'targets': sql("SELECT coalesce(json_agg(to_jsonb(t) ORDER BY id)::text,'[]') FROM app.watch_targets t WHERE collection_id='" + cid + "'"),
            'requests': sql("SELECT coalesce(json_agg(to_jsonb(r) ORDER BY request_key)::text,'[]') FROM app.collection_update_requests r WHERE user_id='" + owner + "' AND collection_id='" + cid + "'"),
        }

    def ordered_ids():
        return [row['id'] for row in target_rows()]

    tied = detail()
    same_order = [{'id': target_id} for target_id in ordered_ids()]
    stable_targets = target_rows()
    no_op = patch({**fields(tied), 'targets': [], 'target_order': same_order}, '10000000-0000-4000-8000-000000000004')
    assert no_op[0] == 200 and target_rows() == stable_targets
    assert patch({**fields(tied), 'targets': [], 'target_order': same_order}, '10000000-0000-4000-8000-000000000004')[0] == 200
    assert target_rows() == stable_targets

    # Append-only with sparse/tied rows preserves their values and uses max+1 when safe.
    tied = detail()
    append_key = str(uuid.uuid4())
    append_target = {'id': None, 'client_key': append_key, 'name': '末尾の新規対象', 'instruction': '末尾だけ'}
    appended = patch({**fields(tied), 'targets': [append_target],
                      'target_order': same_order + [{'client_key': append_key}]})
    assert appended[0] == 200
    sparse_rows = target_rows()
    assert [row['display_order'] for row in sparse_rows] == [7, 7, 9, 10]
    assert [row['id'] for row in sparse_rows[:3]] == tied_ids + [ids[2]]
    appended_id = sparse_rows[-1]['id']

    # Include MaxInt32 in the current ordering; new rows at the head and middle force a safe full reorder.
    sql("UPDATE app.watch_targets SET display_order=CASE id WHEN '" + tied_ids[0] + "' THEN 7 WHEN '" + tied_ids[1] + "' THEN 7 WHEN '" + ids[2] + "' THEN 2147483647 ELSE 10 END WHERE collection_id='" + cid + "'")
    before_mixed = detail()
    max_append_key = str(uuid.uuid4())
    max_append = {'id': None, 'client_key': max_append_key, 'name': '上限末尾の新規対象', 'instruction': '上限回避'}
    current_saved_order = [row['id'] for row in before_mixed['targets']]
    assert patch({**fields(before_mixed), 'targets': [max_append],
                  'target_order': [{'id': item} for item in current_saved_order] + [{'client_key': max_append_key}]})[0] == 200
    before_mixed = detail()
    assert [row['display_order'] for row in before_mixed['targets']] == list(range(5))
    assert before_mixed['targets'][-1]['name'] == '上限末尾の新規対象' and before_mixed['targets'][-1]['enabled']
    current_saved_order = [row['id'] for row in before_mixed['targets']]
    first_key, middle_key = str(uuid.uuid4()), str(uuid.uuid4())
    additions = [
        {'id': None, 'client_key': first_key, 'name': '先頭の新規対象', 'instruction': '先頭'},
        {'id': None, 'client_key': middle_key, 'name': '途中の新規対象', 'instruction': '途中'},
    ]
    wanted = [{'client_key': first_key}, {'id': ids[0]}, {'client_key': middle_key},
              {'id': ids[1]}, {'id': appended_id}, {'id': current_saved_order[-1]}, {'id': ids[2]}]
    mixed = patch({**fields(before_mixed), 'targets': additions, 'target_order': wanted})
    assert mixed[0] == 200
    after_mixed = detail()
    assert [row['name'] for row in after_mixed['targets']] == ['先頭の新規対象', '順序A', '途中の新規対象', '順序B', '末尾の新規対象', '上限末尾の新規対象', '順序C']
    assert [row['display_order'] for row in after_mixed['targets']] == list(range(7))
    assert all(row['enabled'] == enabled_before[row['id']] for row in after_mixed['targets'] if row['id'] in enabled_before)
    assert all(row['enabled'] for row in after_mixed['targets'] if row['id'] not in enabled_before)
    first_id, middle_id = after_mixed['targets'][0]['id'], after_mixed['targets'][2]['id']

    # Malformed sequence shape is 400; well-formed membership/version conflicts are 409.
    current = detail()
    current_ids = [row['id'] for row in current['targets']]
    duplicate = [{'id': item} for item in current_ids]
    duplicate[-1] = duplicate[0]
    assert patch({**fields(current), 'targets': [], 'target_order': duplicate})[0] == 400
    assert patch({**fields(current), 'targets': [], 'target_order': [{'id': item} for item in current_ids[:-1]]})[0] == 409
    assert patch({**fields(current), 'targets': [], 'target_order': [{'id': item} for item in current_ids] + [{'id': '00000000000000000000000000'}]})[0] == 409
    assert patch({**fields(current), 'targets': [], 'target_order': [{'id': current_ids[0], 'client_key': str(uuid.uuid4())}]})[0] == 400
    assert patch({**fields(current), 'targets': [], 'target_order': [{'id': item} for item in current_ids]}, token=None)[0] == 401
    assert patch({**fields(current), 'targets': [], 'target_order': [{'id': item} for item in current_ids]}, supplied_origin='https://external.invalid')[0] == 403
    other = json.loads(request('/api/collections', other_token)[2])['collections'][0]['id']
    foreign = detail(other_token, other)['targets'][0]['id']
    foreign_order = [{'id': foreign}] + [{'id': item} for item in current_ids[1:]]
    assert patch({**fields(current), 'targets': [], 'target_order': foreign_order})[0] == 409
    assert detail()['targets'] == current['targets']

    # Existing request replay wins before stale version/order checks and never restores old order.
    before_replay = target_rows()
    current_collection = sql("SELECT to_jsonb(c)::text FROM app.collections c WHERE id='" + cid + "'")
    assert patch(legacy, legacy_key)[0] == 200
    assert target_rows() == before_replay
    assert sql("SELECT to_jsonb(c)::text FROM app.collections c WHERE id='" + cid + "'") == current_collection
    create_replay_state = write_state()
    assert request('/api/collections', owner_token, create_body,
                   extra_headers={'Idempotency-Key': create_key})[0] == 200
    assert write_state() == create_replay_state

    # Deliberate state changes get their own baseline; order-only work below
    # must preserve the resulting state rather than the pre-toggle fixture.
    if include_toggle:
        current = detail()
        source_target = next(row for row in current['targets'] if row['enabled'])
        source_create = {**fields(current), 'sources': [{'id': None, 'watch_target_id': source_target['id'], 'name': 'ON/OFF後も残す情報源',
                                                        'url': 'https://example.com/toggle', 'instruction': '架空の既存指示'}]}
        assert patch(source_create)[0] == 200
        current = detail()
        source_target = next(row for row in current['targets'] if row['id'] == source_target['id'])
        source = source_target['sources'][0]
        state_key = str(uuid.uuid4())
        switched_off = {**fields(current), 'targets': [{'id': source_target['id'], 'name': source_target['name'],
                                                         'instruction': source_target['instruction'], 'enabled': False}],
                        'sources': [{'id': source['id'], 'watch_target_id': source_target['id'], 'name': '明示編集した情報源',
                                     'url': source['url'], 'instruction': source['instruction']}],
                        'target_order': [{'id': row['id']} for row in current['targets']]}
        assert patch(switched_off, state_key)[0] == 200
        after_off = detail()
        off_target = next(row for row in after_off['targets'] if row['id'] == source_target['id'])
        assert off_target['enabled'] is False and off_target['sources'][0]['name'] == '明示編集した情報源'
        assert after_off['enabled'] is False
        # A prior success with no enabled value remains a replay and must not turn the row back on.
        assert patch(legacy, legacy_key)[0] == 200
        after_legacy_replay = detail()
        replay_target = next(row for row in after_legacy_replay['targets'] if row['id'] == source_target['id'])
        assert replay_target['enabled'] is False and replay_target['sources'] == off_target['sources']

        # Malformed types and enabled on a new id:null row are rejected without writes.
        current = detail()
        stable = write_state()
        for invalid_enabled in (None, 'false', 0):
            bad = {**fields(current), 'targets': [{'id': source_target['id'], 'name': source_target['name'],
                                                   'instruction': source_target['instruction'], 'enabled': invalid_enabled}],
                   'target_order': [{'id': row['id']} for row in current['targets']]}
            assert patch(bad)[0] == 400 and write_state() == stable
        for value in (True, False):
            client_key = str(uuid.uuid4())
            bad = {**fields(current), 'targets': [{'id': None, 'client_key': client_key, 'name': 'ON固定の架空行',
                                                    'instruction': '', 'enabled': value}],
                   'target_order': [{'id': row['id']} for row in current['targets']] + [{'client_key': client_key}]}
            assert patch(bad)[0] == 400 and write_state() == stable

        # The complete collection may be OFF while stopped; then an explicit ON resumes it.
        current = detail()
        off_rows = [dict(id=row['id'], name=row['name'], instruction=row['instruction'], enabled=False)
                    for row in current['targets'] if row['enabled']]
        all_off = {**fields(current), 'targets': off_rows, 'target_order': [{'id': row['id']} for row in current['targets']]}
        assert len(current['targets']) > 1 and patch(all_off)[0] == 200
        all_off_state = detail()
        assert all(not row['enabled'] for row in all_off_state['targets']) and not all_off_state['enabled']
        assert next(row for row in all_off_state['targets'] if row['id'] == source_target['id'])['sources'][0]['name'] == '明示編集した情報源'
        on_target = all_off_state['targets'][0]
        on_body = {**fields(all_off_state), 'targets': [{'id': on_target['id'], 'name': on_target['name'],
                                                         'instruction': on_target['instruction'], 'enabled': True}],
                   'target_order': [{'id': row['id']} for row in all_off_state['targets']]}
        assert patch(on_body)[0] == 200
        after_on = detail()
        assert next(row for row in after_on['targets'] if row['id'] == on_target['id'])['enabled'] is True

        # State changes also work for a single saved target; the zero-target
        # no-op path was exercised before the main fixture rows were created.
        single_created = request('/api/collections', owner_token,
                                 {'name': '1件状態変更の架空Collection', 'research_instruction': '隔離だけ',
                                  'initial_lookback_mode': 'ai', 'initial_lookback_days': None},
                                 extra_headers={'Idempotency-Key': str(uuid.uuid4())})
        assert single_created[0] == 201
        single_id = json.loads(single_created[2])['id']
        single = detail(collection_id=single_id)
        assert patch({**fields(single), 'targets': [{'id': None, 'name': '単独対象', 'instruction': ''}]},
                     collection_id=single_id)[0] == 200
        single = detail(collection_id=single_id)
        assert len(single['targets']) == 1 and single['targets'][0]['enabled']
        single_row = single['targets'][0]
        for enabled in (False, True):
            single_body = {**fields(single), 'targets': [{'id': single_row['id'], 'name': single_row['name'],
                                                           'instruction': single_row['instruction'], 'enabled': enabled}],
                           'target_order': [{'id': single_row['id']}]}
            assert patch(single_body, collection_id=single_id)[0] == 200
            single = detail(collection_id=single_id)
            assert len(single['targets']) == 1 and single['targets'][0]['enabled'] is enabled
            assert not single['enabled']

        # Same-key concurrency is one state change; distinct stale writes conflict on Collection version.
        current = detail()
        toggle_target = next(row for row in current['targets'] if row['enabled'])
        shared_body = {**fields(current), 'targets': [{'id': toggle_target['id'], 'name': toggle_target['name'],
                                                        'instruction': toggle_target['instruction'], 'enabled': False}],
                       'target_order': [{'id': row['id']} for row in current['targets']]}
        shared_key = str(uuid.uuid4())
        with ThreadPoolExecutor(max_workers=8) as executor:
            replies = list(executor.map(lambda _: patch(shared_body, shared_key), range(8)))
        assert all(reply[0] == 200 and reply[2] == replies[0][2] for reply in replies)
        current = detail()
        changeable = next(row for row in current['targets'] if row['id'] != toggle_target['id'])
        candidates = []
        for value in (True, False):
            candidates.append({**fields(current), 'targets': [{'id': changeable['id'], 'name': changeable['name'],
                                                               'instruction': changeable['instruction'], 'enabled': value}],
                              'target_order': [{'id': row['id']} for row in current['targets']]})
        with ThreadPoolExecutor(max_workers=2) as executor:
            replies = list(executor.map(lambda body: patch(body), candidates))
        assert sorted(reply[0] for reply in replies) == [200, 409]
        winner_index = next(index for index, reply in enumerate(replies) if reply[0] == 200)
        winning_enabled = candidates[winner_index]['targets'][0]['enabled']
        actual_changeable = next(row for row in detail()['targets'] if row['id'] == changeable['id'])
        assert actual_changeable['enabled'] is winning_enabled

        # A failure after status/content/order writes rolls all of them back; the same key then recovers.
        current = detail()
        rollback_target = current['targets'][0]
        fail_key = str(uuid.uuid4())
        fail_body = {**fields(current), 'name': 'rollback state only',
                     'targets': [{'id': rollback_target['id'], 'name': 'rollback target', 'instruction': rollback_target['instruction'],
                                  'enabled': not rollback_target['enabled']}],
                     'target_order': [{'id': row['id']} for row in reversed(current['targets'])]}
        stable = write_state()
        sql("CREATE FUNCTION app.verify_target_toggle_failure() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'fictional target toggle failure'; END $$; CREATE TRIGGER verify_target_toggle_failure BEFORE INSERT ON app.collection_update_requests FOR EACH ROW EXECUTE FUNCTION app.verify_target_toggle_failure();")
        try:
            assert patch(fail_body, fail_key)[0] == 500 and write_state() == stable
        finally:
            sql('DROP TRIGGER verify_target_toggle_failure ON app.collection_update_requests; DROP FUNCTION app.verify_target_toggle_failure();')
        assert patch(fail_body, fail_key)[0] == 200
        recovered = write_state()
        assert patch(fail_body, fail_key)[0] == 200 and write_state() == recovered
        print('WatchTarget enabled API: omitted state/legacy replay, false/true, new-row denial, source preservation plus explicit edit, all-OFF stopped Collection, same-key/concurrent conflict and rollback/retry: passed', flush=True)

    # Competing distinct whole-order writes using one version yield one winner and one conflict.
    order_enabled_baseline = {row['id']: row['enabled'] for row in detail()['targets']}
    current = detail()
    ids_now = [row['id'] for row in current['targets']]
    candidates = [ids_now, list(reversed(ids_now))]
    bodies = [{**fields(current), 'targets': [], 'target_order': [{'id': item} for item in candidate]} for candidate in candidates]
    with ThreadPoolExecutor(max_workers=2) as executor:
        replies = list(executor.map(lambda index: patch(bodies[index]), range(2)))
    assert sorted(reply[0] for reply in replies) == [200, 409]
    settled = detail()
    assert [row['id'] for row in settled['targets']] in candidates
    assert settled['version'] == str(int(current['version']) + 1)

    current = detail()
    same_key_body = {**fields(current), 'targets': [], 'target_order': [{'id': row['id']} for row in reversed(current['targets'])]}
    same_key = str(uuid.uuid4())
    with ThreadPoolExecutor(max_workers=8) as executor:
        same_key_replies = list(executor.map(lambda _: patch(same_key_body, same_key), range(8)))
    assert all(reply[0] == 200 and reply[2] == same_key_replies[0][2] for reply in same_key_replies)
    same_key_state = (target_rows(), sql("SELECT to_jsonb(c)::text FROM app.collections c WHERE id='" + cid + "'"),
                      sql("SELECT count(*) FROM app.collection_update_requests WHERE user_id='" + owner + "' AND request_key='" + same_key + "'"))
    assert patch(same_key_body, same_key)[0] == 200
    assert (target_rows(), sql("SELECT to_jsonb(c)::text FROM app.collections c WHERE id='" + cid + "'"),
            sql("SELECT count(*) FROM app.collection_update_requests WHERE user_id='" + owner + "' AND request_key='" + same_key + "'")) == same_key_state

    # Fail after body/target/order writes; every table write must roll back, then the same key succeeds.
    current = detail()
    ids_now = [row['id'] for row in current['targets']]
    new_key, failure_key = str(uuid.uuid4()), str(uuid.uuid4())
    failing = {**fields(current), 'name': 'rollback only',
               'targets': [{'id': ids_now[0], 'name': 'rollback target', 'instruction': 'rollback'},
                           {'id': None, 'client_key': new_key, 'name': 'rollback new', 'instruction': ''}],
               'target_order': [{'client_key': new_key}] + [{'id': item} for item in ids_now[1:]] + [{'id': ids_now[0]}]}

    stable = write_state()
    sql("CREATE FUNCTION app.verify_target_order_failure() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'fictional target order failure'; END $$; CREATE TRIGGER verify_target_order_failure BEFORE INSERT ON app.collection_update_requests FOR EACH ROW EXECUTE FUNCTION app.verify_target_order_failure();")
    try:
        assert patch(failing, failure_key)[0] == 500 and write_state() == stable
    finally:
        sql('DROP TRIGGER verify_target_order_failure ON app.collection_update_requests; DROP FUNCTION app.verify_target_order_failure();')
    assert patch(failing, failure_key)[0] == 200
    after_recovery = write_state()
    assert patch(failing, failure_key)[0] == 200 and write_state() == after_recovery

    # The 20-row content-edit bound is independent of the complete order length.
    many_created = request('/api/collections', owner_token,
                           {'name': '20変更確認用の架空Collection', 'research_instruction': '隔離だけ',
                            'initial_lookback_mode': 'ai', 'initial_lookback_days': None},
                           extra_headers={'Idempotency-Key': str(uuid.uuid4())})
    assert many_created[0] == 201
    many_id = json.loads(many_created[2])['id']
    many = detail(collection_id=many_id)
    twenty = [dict(id=None, name='変更前' + str(index), instruction='') for index in range(20)]
    assert patch({**fields(many), 'targets': twenty}, collection_id=many_id)[0] == 200
    many = detail(collection_id=many_id)
    assert patch({**fields(many), 'targets': [dict(id=None, name='追加の21件目', instruction='')]}, collection_id=many_id)[0] == 200
    many = detail(collection_id=many_id)
    all_many_ids = [row['id'] for row in many['targets']]
    edits = [dict(id=row['id'], name='変更済' + str(index), instruction='') for index, row in enumerate(many['targets'][:20])]
    large_order_body = {**fields(many), 'targets': edits, 'target_order': [{'id': target_id} for target_id in all_many_ids]}
    assert patch(large_order_body, collection_id=many_id)[0] == 200
    many = detail(collection_id=many_id)
    stable_many = sql("SELECT coalesce(json_agg(to_jsonb(t) ORDER BY id)::text,'[]') FROM app.watch_targets t WHERE collection_id='" + many_id + "'")
    too_many = {**fields(many), 'targets': [dict(id=row['id'], name='変更' + str(index), instruction='') for index, row in enumerate(many['targets'])],
                'target_order': [{'id': target_id} for target_id in [row['id'] for row in many['targets']]]}
    assert patch(too_many, collection_id=many_id)[0] == 400
    assert sql("SELECT coalesce(json_agg(to_jsonb(t) ORDER BY id)::text,'[]') FROM app.watch_targets t WHERE collection_id='" + many_id + "'") == stable_many

    # Target order never edits existing saved report history.
    final = detail()
    assert not final['enabled'] and all(row['enabled'] == order_enabled_baseline[row['id']] for row in final['targets'] if row['id'] in order_enabled_baseline)
    assert all(row['enabled'] for row in final['targets'] if row['id'] not in order_enabled_baseline)
    assert all(sql('SELECT coalesce(json_agg(t ORDER BY to_jsonb(t)::text)::text,\'[]\') FROM app.' + table + ' t') == value for table, value in history_before.items())
    print('WatchTarget order API: old digest/replay, 0/1/mixed rows, sparse/tied no-op, safe and MaxInt32 append, full reorder, independent 20-edit bound, 400/409/401/CSRF/owner, same-key replay/competing-version conflict, rollback/retry and history/enabled invariance: passed', flush=True)
    return {'collection_id': cid, 'first_id': first_id, 'middle_id': middle_id}
