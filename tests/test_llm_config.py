import importlib.util
import os
import unittest
from pathlib import Path
from unittest.mock import patch


CONFIG = Path(__file__).resolve().parents[1] / 'purrfeed' / 'config.py'


def load_config(env):
    spec = importlib.util.spec_from_file_location('isolated_config', CONFIG)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, env, clear=True), patch.object(Path, 'read_text', return_value=''):
        spec.loader.exec_module(module)
    return module.Config


class ConfigTests(unittest.TestCase):
    def test_deepseek_defaults_never_reuse_legacy_gateway_key_or_headers(self):
        cfg = load_config({'PURRFEED_LLM_URL': 'https://old.invalid/v1',
                           'PURRFEED_LLM_MODEL': 'old-model', 'PURRFEED_LLM_KEY': 'test-old-key',
                           'PURRFEED_LLM_HEADERS': '{"Authorization":"test-old-header"}'})
        self.assertEqual(cfg.LLM_PROVIDER, 'deepseek')
        self.assertEqual(cfg.LLM_MODEL, 'deepseek-flash')
        self.assertEqual(cfg.LLM_URL, 'https://api.deepseek.com')
        self.assertEqual(cfg.LLM_KEY, '')
        self.assertEqual(cfg.LLM_HEADERS, {})
        self.assertFalse(cfg.LLM_SYSTEM_AS_USER)
        self.assertGreaterEqual(cfg.LLM_MAX_TOKENS, 1200)

    def test_explicit_generic_provider_retains_legacy_settings(self):
        cfg = load_config({'PURRFEED_LLM_PROVIDER': 'openai-compatible',
                           'PURRFEED_LLM_URL': 'http://127.0.0.1/v1',
                           'PURRFEED_LLM_MODEL': 'fixture-model', 'PURRFEED_LLM_KEY': 'fixture-key'})
        self.assertEqual(cfg.LLM_MODEL, 'fixture-model')
        self.assertEqual(cfg.LLM_KEY, 'fixture-key')
        self.assertTrue(cfg.LLM_SYSTEM_AS_USER)

    def test_deepseek_overrides_use_provider_specific_settings(self):
        cfg = load_config({'DEEPSEEK_API_KEY': 'fixture-key', 'DEEPSEEK_MODEL': 'fixture-model',
                           'DEEPSEEK_BASE_URL': 'http://127.0.0.1/v1'})
        self.assertEqual(cfg.LLM_KEY, 'fixture-key')
        self.assertEqual(cfg.LLM_MODEL, 'fixture-model')
        self.assertEqual(cfg.LLM_URL, 'http://127.0.0.1/v1')

    def test_unknown_provider_is_not_silently_routed_to_a_different_service(self):
        with self.assertRaises(ValueError):
            load_config({'PURRFEED_LLM_PROVIDER': 'typo'})


if __name__ == '__main__':
    unittest.main()
