import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from flask import Flask
from werkzeug.security import check_password_hash

from purrfeed import db, routes
from purrfeed.config import Config


class DeviceLoginTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR'))
        self.addCleanup(folder.cleanup)
        self.app = Flask(__name__)
        self.app.config.from_object(Config)
        self.app.config.update(TESTING=True, DATABASE=Path(folder.name) / 'test.db')
        self.app.extensions['models'] = SimpleNamespace(
            modes=('kucing', 'anjing'), available=lambda _mode: True, rejected={})
        db.init_app(self.app)
        self.app.register_blueprint(routes.api)
        self.client = self.app.test_client()

    def claim(self, **payload):
        return self.client.post('/api/devices/claim', json=payload)

    def stored(self, code):
        with self.app.app_context():
            return db.get_db().execute(
                'SELECT password_hash FROM devices WHERE code = ?', (code,)).fetchone()['password_hash']

    def test_new_id_enters_directly_and_is_registered_without_password(self):
        response = self.claim(code='BARU-0001', mode='kucing')
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(self.stored('BARU-0001'))

    def test_existing_id_asks_for_password_then_stores_it_hashed(self):
        response = self.claim(code='FEED-0001', mode='kucing')
        self.assertEqual(response.status_code, 401)
        self.assertTrue(response.get_json()['password_required'])
        self.assertTrue(response.get_json()['password_unset'])

        response = self.claim(code='FEED-0001', mode='kucing', password='rahasia')
        self.assertEqual(response.status_code, 200)
        stored = self.stored('FEED-0001')
        self.assertNotEqual(stored, 'rahasia')
        self.assertTrue(check_password_hash(stored, 'rahasia'))

    def test_existing_id_rejects_wrong_password_and_accepts_correct_one(self):
        self.assertEqual(self.claim(code='FEED-0002', mode='anjing', password='kucingku').status_code, 200)

        response = self.claim(code='FEED-0002', mode='anjing')
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.get_json()['error'], 'Masukkan password untuk ID alat ini.')

        response = self.claim(code='FEED-0002', mode='anjing', password='salah')
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.get_json()['error'], 'Password salah.')

        response = self.claim(code='FEED-0002', mode='anjing', password='kucingku')
        self.assertEqual(response.status_code, 200)

    def test_settings_change_mode_and_set_first_password(self):
        self.assertEqual(self.claim(code='BARU-0002', mode='kucing').status_code, 200)

        response = self.client.post('/api/devices/settings', json={
            'code': 'BARU-0002', 'mode': 'anjing', 'new_password': 'baru123'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['device']['mode'], 'anjing')
        self.assertTrue(check_password_hash(self.stored('BARU-0002'), 'baru123'))

    def test_settings_password_change_requires_correct_old_password(self):
        self.claim(code='FEED-0003', mode='kucing', password='lama123')

        response = self.client.post('/api/devices/settings', json={
            'code': 'FEED-0003', 'mode': 'kucing', 'old_password': 'salah', 'new_password': 'baru123'})
        self.assertEqual(response.status_code, 401)
        self.assertTrue(check_password_hash(self.stored('FEED-0003'), 'lama123'))

        response = self.client.post('/api/devices/settings', json={
            'code': 'FEED-0003', 'mode': 'anjing', 'old_password': 'lama123', 'new_password': 'baru123'})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(check_password_hash(self.stored('FEED-0003'), 'baru123'))

    def test_settings_mode_change_without_password_leaves_hash_untouched(self):
        self.claim(code='FEED-0002', mode='kucing', password='tetap123')
        before = self.stored('FEED-0002')

        response = self.client.post('/api/devices/settings', json={'code': 'FEED-0002', 'mode': 'anjing'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['device']['punya_password'], True)
        self.assertEqual(self.stored('FEED-0002'), before)


if __name__ == '__main__':
    unittest.main()
