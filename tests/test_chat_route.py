import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask

from purrfeed import db, routes
from purrfeed.config import Config
from test_llm import config, gateway


class ChatRouteTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=os.environ['TMPDIR'])
        self.addCleanup(folder.cleanup)
        self.app = Flask(__name__)
        self.app.config.from_object(Config)
        self.app.config.update(TESTING=True, DATABASE=Path(folder.name) / 'test.db')
        db.init_app(self.app)
        self.app.register_blueprint(routes.api)
        self.client = self.app.test_client()
        self.addCleanup(routes.LATEST.clear)

    def test_camera_metadata_is_server_side_and_question_is_not_silently_cut(self):
        routes.LATEST['FEED-0001'] = {'t': time.time() - 15, 'n': 3}
        question = 'Jelaskan perbandingan riwayat. ' * 20
        with patch.object(routes.assistant, 'reply', return_value={'teks': 'Uji', 'sumber': 'llm'}) as reply:
            response = self.client.post('/api/chat', json={'code': 'FEED-0001', 'pesan': question,
                                                          'camera': {'umur_s': 999}})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(reply.call_args.args[1], question.strip())
        self.assertAlmostEqual(reply.call_args.kwargs['camera']['umur_s'], 15, delta=2)
        self.assertEqual(reply.call_args.kwargs['camera']['n'], 3)

    def test_invalid_payload_and_non_string_question_are_rejected(self):
        for payload in ([1], {'code': 'FEED-0001', 'pesan': {'text': 'hi'}},
                        {'code': 'FEED-0001', 'pesan': 'x' * 2001}):
            with self.subTest(payload_type=type(payload).__name__):
                response = self.client.post('/api/chat', json=payload)
                self.assertEqual(response.status_code, 400)

    def test_complete_http_chat_reads_real_fixture_database_without_device_actions(self):
        from datetime import date

        today = date.today().isoformat()
        with self.app.app_context():
            conn = db.get_db()
            db.record_event(conn, 'FEED-0001', 'beri', grams=30, mode='kucing', label='kucing', confidence=0.95)
            db.record_event(conn, 'FEED-0001', 'tahan', mode='kucing', label='kucing', confidence=0.5)
            db.record_event(conn, 'FEED-0002', 'beri', grams=999, mode='anjing', label='anjing', confidence=0.99)
            conn.commit()
            before = '\n'.join(conn.iterdump())
        calls = [
            {'id': 'history', 'type': 'function', 'function': {
                'name': 'query_history', 'arguments': json.dumps({'start_date': today, 'end_date': today})}},
            {'id': 'diagnosis', 'type': 'function', 'function': {'name': 'diagnose_feeder', 'arguments': '{}'}},
        ]
        routes.LATEST['FEED-0001'] = {'t': time.time() - 45, 'n': 2}
        fixture_answer = 'Catatan uji memuat 30 g keluar dan satu kejadian ditahan; gerakan servo belum terkonfirmasi.'
        with gateway([(200, {'choices': [{'message': {'tool_calls': calls}}]}),
                      (200, {'choices': [{'message': {'content': json.dumps({'teks': fixture_answer})}}]})]) as (url, requests):
            self.app.config.update(config(url), LLM_KEY='fixture-only-key')
            response = self.client.post('/api/chat', json={'code': 'FEED-0001',
                                                          'pesan': 'Kenapa pakan tidak keluar hari ini?'})
        self.assertEqual(response.status_code, 200)
        result = response.get_json()
        self.assertEqual(result['sumber'], 'llm')
        self.assertEqual(result['teks'], fixture_answer)
        evidence = {item['fungsi']: item['data'] for item in result['bukti']}
        self.assertEqual(evidence['query_history']['summary']['fed_grams'], 30)
        self.assertEqual(evidence['query_history']['matched_count'], 2)
        self.assertEqual(evidence['diagnose_feeder']['held_evidence']['count'], 1)
        self.assertEqual(evidence['diagnose_feeder']['servo_acknowledgment'], 'unknown_not_persisted')
        self.assertEqual(evidence['diagnose_feeder']['camera']['frame_count'], 2)
        self.assertEqual([m['tool_call_id'] for m in requests[1]['messages'] if m['role'] == 'tool'],
                         ['history', 'diagnosis'])
        with self.app.app_context():
            self.assertEqual('\n'.join(db.get_db().iterdump()), before)
        self.assertEqual(routes.SERVO_COMMANDS, {})


if __name__ == '__main__':
    unittest.main()
