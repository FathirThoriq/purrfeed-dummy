import importlib
import importlib.util
import json
import os
import sqlite3
import tempfile
import unittest
from datetime import date, datetime, timedelta

from flask import Flask

from purrfeed import db


class AssistantToolsTest(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory(dir=os.environ['TMPDIR'])
        self.addCleanup(self.scratch.cleanup)
        self.app = Flask(__name__)
        self.app.config.update(
            DATABASE=os.path.join(self.scratch.name, 'test.db'),
            SEED_DEVICES={'FEED-0001': 'kucing', 'FEED-0002': 'anjing'},
            TANK_CAPACITY_G=1000, PORTION_G=30,
        )
        db.init_app(self.app)
        self.context = self.app.app_context()
        self.context.push()
        self.addCleanup(self.context.pop)
        self.device = db.get_device('FEED-0001')

    def tools(self):
        self.assertIsNotNone(importlib.util.find_spec('purrfeed.assistant_tools'),
                             'The read-only tool module must exist')
        return importlib.import_module('purrfeed.assistant_tools')

    def event(self, ts, kind='beri', grams=30, mode: str | None = 'kucing', code='FEED-0001',
              label: str | None = 'kucing', confidence: float | None = 0.95, source='esp32cam'):
        cursor = db.get_db().execute(
            'INSERT INTO events(code, ts, kind, grams, mode, label, confidence, source, thumbnail) '
            'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
            (code, ts, kind, grams, mode, label, confidence, source, 'private-thumbnail'),
        )
        db.get_db().commit()
        return cursor.lastrowid

    def test_invalid_arguments_return_structured_errors(self):
        tools = self.tools()
        self.assertTrue(callable(getattr(tools, 'execute', None)), 'A validated executor is required')
        valid = {'start_date': '2024-02-01', 'end_date': '2024-02-29'}
        cases = [None, [], '', 42, {'start_date': '2024-02-01'},
                 dict(valid, extra=True), dict(valid, code='FEED-0002'),
                 dict(valid, start_date='20240201'), dict(valid, start_date='2024-2-01'),
                 dict(valid, start_date='2024-02-30'), dict(valid, start_date=12),
                 dict(valid, end_date='2024-01-31'),
                 dict(valid, end_date=(date.today() + timedelta(days=1)).isoformat()),
                 dict(valid, end_date='2024-05-03'),
                 dict(valid, slot=[]), dict(valid, slot='dini_hari'), dict(valid, slot=None),
                 dict(valid, kind={}), dict(valid, kind='delete'),
                 dict(valid, limit=True), dict(valid, limit=0), dict(valid, limit=31),
                 dict(valid, limit=2.0), dict(valid, limit='2')]
        for arguments in cases:
            with self.subTest(arguments=arguments):
                result = tools.execute(self.device, 'query_history', arguments)
                self.assertIn('error', result)
                json.dumps(result, allow_nan=False)
        for name in ('delete', None, []):
            self.assertIn('error', tools.execute(self.device, name, {}))
        self.assertIn('error', tools.execute(self.device, 'diagnose_feeder', {'limit': 1}))
        compare = dict(valid, previous_start_date='2024-01-01', previous_end_date='2024-01-31')
        for arguments in (valid, dict(compare, previous_end_date='2023-12-31'),
                          dict(compare, previous_end_date='2024-05-01'), dict(compare, limit=3)):
            self.assertIn('error', tools.execute(self.device, 'compare_periods', arguments))

    def test_history_aggregates_all_matches_but_bounds_private_details(self):
        tools = self.tools()
        self.assertTrue(callable(getattr(tools, 'execute', None)), 'A history executor is required')
        self.event('2024-01-31 23:59:59')
        for hour in range(12):
            self.event(f'2024-02-01 {hour:02d}:00:00', grams=2)
        self.event('2024-02-29 23:59:59', kind='tahan', grams=0, confidence=0.5)
        self.event('2024-02-10 12:00:00', kind='isi_ulang', grams=100,
                   mode=None, confidence=None, label=None, source='sistem')
        self.event('2024-02-10 12:00:00', mode='anjing', grams=900)
        self.event('2024-02-10 12:00:00', code='FEED-0002', grams=800)
        self.event('2024-03-01 00:00:00')
        result = tools.execute(self.device, 'query_history',
                               {'start_date': '2024-02-01', 'end_date': '2024-02-29'})
        self.assertNotIn('error', result)
        self.assertEqual(result['matched_count'], 14)
        self.assertEqual(result['returned_count'], 10)
        self.assertTrue(result['truncated'])
        self.assertEqual(result['summary']['fed_grams'], 24)
        self.assertEqual(result['summary']['feed_count'], 12)
        self.assertEqual(result['summary']['counts_by_kind']['tahan'], 1)
        self.assertEqual(result['summary']['grams_by_kind']['isi_ulang'], 100)
        self.assertEqual(result['events'][0]['ts'], '2024-02-29 23:59:59')
        self.assertEqual(result['coverage']['earliest_available_ts'], '2024-01-31 23:59:59')
        self.assertEqual(result['coverage']['latest_available_ts'], '2024-03-01 00:00:00')
        self.assertEqual(result['coverage']['completeness'], 'unknown')
        self.assertEqual(result['coverage']['available_count'], 16)
        self.assertEqual(result['server_today'], date.today().isoformat())
        self.assertIsNotNone(datetime.fromisoformat(result['generated_at']).tzinfo)
        self.assertTrue(result['simulated'])
        self.assertNotIn('thumbnail', json.dumps(result))
        json.dumps(result, allow_nan=False)

    def test_compare_periods_computes_recorded_deltas_and_scopes_both_windows(self):
        tools = self.tools()
        for day, grams in [('2024-01-01', 10), ('2024-02-01', 25), ('2024-02-29', 15)]:
            self.event(day + ' 04:59:59', grams=grams)
        self.event('2024-02-02 19:00:00', grams=20, mode=None)
        self.event('2024-02-03 05:00:00', grams=100)
        self.event('2024-02-03 21:00:00', kind='tahan', grams=0)
        for day in ('2024-01-01', '2024-02-01'):
            self.event(day + ' 23:00:00', code='FEED-0002', grams=900)
            self.event(day + ' 23:00:00', mode='anjing', grams=800)
        result = tools.execute(self.device, 'compare_periods', {
            'start_date': '2024-02-01', 'end_date': '2024-02-29',
            'previous_start_date': '2024-01-01', 'previous_end_date': '2024-01-31', 'slot': 'malam',
        })
        self.assertNotIn('error', result)
        self.assertEqual(result['current']['summary']['fed_grams'], 60)
        self.assertEqual(result['current']['summary']['feed_count'], 3)
        self.assertEqual(result['previous']['summary']['fed_grams'], 10)
        self.assertEqual(result['delta']['fed_grams'], 50)
        self.assertEqual(result['delta']['feed_count'], 2)
        self.assertEqual(result['delta']['fed_grams_percent'], 500)
        self.assertEqual(result['comparison_basis'], 'recorded_events_only')
        for period in ('current', 'previous'):
            self.assertEqual(result[period]['coverage']['completeness'], 'unknown')
        self.assertEqual(result['coverage']['completeness'], 'unknown')
        json.dumps(result, allow_nan=False)

    def test_empty_baseline_never_produces_percent_or_claims_telemetry_complete(self):
        tools = self.tools()
        self.event('2024-02-01 12:00:00', grams=12)
        result = tools.execute(self.device, 'compare_periods', {
            'start_date': '2024-02-01', 'end_date': '2024-02-01',
            'previous_start_date': '2024-01-01', 'previous_end_date': '2024-01-01',
        })
        self.assertEqual(result['delta']['fed_grams'], 12)
        self.assertIsNone(result['delta']['fed_grams_percent'])
        self.assertIsNone(result['delta']['feed_count_percent'])
        self.assertEqual(result['previous']['summary']['matched_count'], 0)
        self.assertIsNone(result['previous']['coverage']['earliest_matched_ts'])
        self.assertEqual(result['previous']['coverage']['completeness'], 'unknown')

    def test_diagnose_reports_scoped_evidence_not_unstored_historical_reasons(self):
        tools = self.tools()
        for hour in range(12):
            self.event(f'2024-02-01 {hour:02d}:00:00', kind='tahan', grams=0,
                       confidence=0.45 if hour % 2 else 0.99)
        self.event('2024-02-02 10:00:00', kind='tahan', grams=0, label='other')
        self.event('2024-02-03 10:00:00', kind='tahan', grams=0, mode=None)
        self.event('2024-02-04 10:00:00', kind='tahan', grams=0, mode='anjing')
        self.event('2024-02-04 10:00:00', kind='tahan', grams=0, code='FEED-0002')
        # The device row passed by the caller can predate a new stock reading.
        db.get_db().execute('UPDATE devices SET stock_g = 12 WHERE code = ?', (self.device['code'],))
        db.get_db().commit()
        result = tools.execute(self.device, 'diagnose_feeder', {}, camera={'umur_s': 123.5, 'n': 4})
        self.assertEqual(result['stock']['stock_g'], 12)
        self.assertEqual(result['stock']['portion_g'], 30)
        self.assertTrue(result['stock']['simulated'])
        self.assertEqual(len(result['last_classifications']), 5)
        self.assertEqual(result['last_classifications'][0]['ts'], '2024-02-03 10:00:00')
        self.assertEqual(result['held_evidence']['count'], 14)
        self.assertEqual(result['held_evidence']['target_label_count'], 13)
        self.assertEqual(len(result['held_evidence']['events']), 5)
        self.assertTrue(result['held_evidence']['truncated'])
        self.assertEqual(result['held_evidence']['historical_reason'], 'unknown')
        self.assertFalse(result['held_evidence']['reason_persisted'])
        self.assertFalse(result['held_evidence']['tau_persisted'])
        self.assertEqual(result['servo_acknowledgment'], 'unknown_not_persisted')
        self.assertEqual(result['camera']['status'], 'observed')
        self.assertEqual(result['camera']['age_seconds'], 123.5)
        self.assertEqual(result['camera']['frame_count'], 4)
        self.assertEqual(result['coverage']['available_count'], 14)
        self.assertNotIn('private-thumbnail', json.dumps(result))
        json.dumps(result, allow_nan=False)

    def test_diagnose_empty_history_camera_unknown_and_nonfinite_ages(self):
        tools = self.tools()
        for camera in (None, {}, {'umur_s': None}, {'umur_s': -1}, {'umur_s': float('nan')},
                       {'umur_s': float('inf')}, {'umur_s': True}, {'umur_s': '12'},
                       {'umur_s': 1, 'code': 'FEED-0002'}):
            with self.subTest(camera=camera):
                result = tools.execute(self.device, 'diagnose_feeder', {}, camera=camera)
                self.assertEqual(result['camera']['status'], 'unknown')
                self.assertIsNone(result['camera']['age_seconds'])
                self.assertEqual(result['last_classifications'], [])
                self.assertEqual(result['held_evidence']['count'], 0)
                self.assertEqual(result['coverage']['completeness'], 'unknown')
                self.assertIsNone(result['coverage']['earliest_available_ts'])
                json.dumps(result, allow_nan=False)
        result = tools.execute(self.device, 'diagnose_feeder', {}, camera={'umur_s': 0, 'n': 0})
        self.assertEqual(result['camera']['status'], 'observed')
        self.assertEqual(result['camera']['age_seconds'], 0)

    def test_history_confidence_daily_and_slot_aggregates_ignore_detail_limit(self):
        tools = self.tools()
        for _ in range(12):
            self.event('2024-02-01 04:00:00', grams=10, confidence=0.9)
        self.event('2024-02-01 05:00:00', kind='tahan', grams=0, confidence=0.5)
        self.event('2024-02-03 15:00:00', kind='buang', grams=5, confidence=None)
        result = tools.execute(self.device, 'query_history', {
            'start_date': '2024-02-01', 'end_date': '2024-02-03', 'limit': 1,
        })
        self.assertIn('classification_count', result['summary'])
        self.assertEqual(result['summary']['classification_count'], 13)
        self.assertAlmostEqual(result['summary']['average_confidence'], (12 * 0.9 + 0.5) / 13)
        self.assertEqual(result['summary']['minimum_confidence'], 0.5)
        self.assertEqual(result['summary']['maximum_confidence'], 0.9)
        self.assertEqual([row['day'] for row in result['daily']], ['2024-02-01', '2024-02-03'])
        self.assertEqual(result['daily'][0]['feed_count'], 12)
        self.assertEqual(result['daily'][0]['held_count'], 1)
        self.assertEqual(result['daily'][0]['fed_grams'], 120)
        self.assertEqual(result['daily'][1]['wasted_grams'], 5)
        by_slot = {row['slot']: row for row in result['slots']}
        self.assertEqual(by_slot['malam']['fed_grams'], 120)
        self.assertEqual(by_slot['pagi']['held_count'], 1)
        self.assertEqual(by_slot['sore']['wasted_grams'], 5)
        self.assertEqual(result['returned_count'], 1)

    def test_every_hour_matches_existing_slot_semantics_and_kind_filter(self):
        from purrfeed.insights import slot_of

        tools = self.tools()
        timestamps = [f'2024-02-01 {hour:02d}:00:00' for hour in range(24)]
        for ts in timestamps:
            self.event(ts, grams=1)
            self.event(ts, kind='buang', grams=2)
        for slot in ('pagi', 'siang', 'sore', 'malam'):
            with self.subTest(slot=slot):
                result = tools.execute(self.device, 'query_history', {
                    'start_date': '2024-02-01', 'end_date': '2024-02-01',
                    'slot': slot, 'kind': 'buang', 'limit': 30,
                })
                expected = sorted((ts for ts in timestamps if slot_of(ts) == slot), reverse=True)
                self.assertEqual([event['ts'] for event in result['events']], expected)
                self.assertEqual(result['matched_count'], len(expected))
                self.assertEqual(result['summary']['grams_by_kind']['buang'], 2 * len(expected))
                self.assertEqual(result['summary']['fed_grams'], 0)
                self.assertFalse(result['truncated'])

    def test_exact_92_day_window_maximum_details_and_deterministic_order(self):
        tools = self.tools()
        ids = [self.event('2024-04-01 23:59:59', grams=1) for _ in range(35)]
        result = tools.execute(self.device, 'query_history', {
            'start_date': '2024-01-01', 'end_date': '2024-04-01', 'limit': 30,
        })
        self.assertNotIn('error', result)
        self.assertEqual(result['matched_count'], 35)
        self.assertEqual(result['summary']['fed_grams'], 35)
        self.assertEqual(result['returned_count'], 30)
        self.assertTrue(result['truncated'])
        self.assertEqual([event['id'] for event in result['events']], list(reversed(ids))[:30])
        empty = tools.execute(self.device, 'query_history', {
            'start_date': '2024-02-01', 'end_date': '2024-02-01', 'limit': 1,
        })
        self.assertEqual(empty['matched_count'], 0)
        self.assertEqual(empty['events'], [])
        self.assertEqual(empty['summary']['feed_count'], 0)
        self.assertIsNone(empty['summary']['earliest_matched_ts'])
        self.assertFalse(empty['truncated'])
        self.assertEqual(empty['coverage']['completeness'], 'unknown')
        self.assertIn('error', tools.execute(self.device, 'query_history', {
            'start_date': '2024-01-01', 'end_date': '2024-04-02',
        }))

    def test_device_and_mode_scope_cannot_be_bypassed_with_sql_tokens(self):
        tools = self.tools()
        self.event('2024-02-01 12:00:00')
        arguments = {'start_date': '2024-02-01', 'end_date': '2024-02-01'}
        for key in ('code', 'mode'):
            device = dict(self.device)
            device[key] = "' OR 1=1 --"
            result = tools.execute(device, 'query_history', arguments)
            self.assertEqual(result['matched_count'], 0)
            self.assertEqual(result['coverage']['available_count'], 0)
            self.assertIn('error', tools.execute(device, 'diagnose_feeder', {}))
        for key in ('start_date', 'end_date', 'slot', 'kind'):
            self.assertIn('error', tools.execute(self.device, 'query_history',
                                                 dict(arguments, **{key: "' OR 1=1 --"})))

    def test_all_tools_are_select_only_and_leave_database_unchanged(self):
        tools = self.tools()
        self.event('2024-02-01 12:00:00')
        self.event('2024-02-01 13:00:00', kind='tahan', grams=0)
        conn = db.get_db()
        before = '\n'.join(conn.iterdump())
        changes = conn.total_changes
        statements = []

        def read_only(action, _arg1, _arg2, _database, _trigger):
            return sqlite3.SQLITE_OK if action in (
                sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION,
            ) else sqlite3.SQLITE_DENY

        conn.set_authorizer(read_only)
        conn.set_trace_callback(statements.append)
        try:
            arguments = {'start_date': '2024-02-01', 'end_date': '2024-02-01'}
            results = [tools.execute(self.device, 'query_history', arguments),
                       tools.execute(self.device, 'compare_periods', dict(
                           arguments, previous_start_date='2024-01-01', previous_end_date='2024-01-01')),
                       tools.execute(self.device, 'diagnose_feeder', {})]
        finally:
            conn.set_authorizer(None)
            conn.set_trace_callback(None)
        for result in results:
            self.assertNotIn('error', result)
            json.dumps(result, allow_nan=False)
        self.assertTrue(statements)
        for statement in statements:
            self.assertTrue(statement.lstrip().startswith('SELECT'))
            self.assertIn("code = 'FEED-0001'", statement)
            self.assertIn("mode = 'kucing'", statement)
        self.assertEqual(conn.total_changes, changes)
        self.assertEqual('\n'.join(conn.iterdump()), before)

    def test_openai_schemas_expose_only_three_read_only_tools(self):
        tools = self.tools().TOOLS
        self.assertIsInstance(tools, list)
        self.assertEqual({t['function']['name'] for t in tools},
                         {'query_history', 'compare_periods', 'diagnose_feeder'})
        for tool in tools:
            self.assertEqual(tool['type'], 'function')
            self.assertTrue(tool['function']['description'])
            params = tool['function']['parameters']
            self.assertEqual(params['type'], 'object')
            self.assertIs(params['additionalProperties'], False)
        history = tools[0]['function']['parameters']
        self.assertEqual(history['required'], ['start_date', 'end_date'])
        self.assertEqual(history['properties']['limit']['maximum'], 30)
        self.assertEqual(history['properties']['limit']['default'], 10)
        json.dumps(tools, allow_nan=False)


if __name__ == '__main__':
    unittest.main()
