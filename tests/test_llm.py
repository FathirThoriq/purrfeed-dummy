import json
import threading
import unittest
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from purrfeed import llm


@contextmanager
def gateway(responses):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
            status, body = responses.pop(0)
            payload = json.dumps(body).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f'http://127.0.0.1:{server.server_port}', requests
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def config(url):
    return {'LLM_URL': url, 'LLM_MODEL': 'deepseek-flash', 'LLM_PROVIDER': 'deepseek',
            'LLM_KEY': '', 'LLM_HEADERS': {}, 'LLM_SYSTEM_AS_USER': False,
            'LLM_TEMPERATURE': 0.4, 'LLM_MAX_TOKENS': 1200, 'LLM_TIMEOUT_S': 2}


class LLMTests(unittest.TestCase):
    def test_unconfigured_deepseek_does_not_call_with_an_empty_key(self):
        self.assertFalse(llm.configured(config('https://api.deepseek.com')))
        cfg = config('https://api.deepseek.com')
        cfg['LLM_KEY'] = 'test-key'
        self.assertTrue(llm.configured(cfg))

    def test_malformed_api_messages_are_normalized_to_llm_error(self):
        bodies = [None, {}, {'choices': [None]}, {'choices': [{'message': []}]},
                  {'choices': [{'message': {'content': ''}}]},
                  {'choices': [{'message': {'content': 'unfinished'}, 'finish_reason': 'length'}]},
                  {'choices': [{'message': {'tool_calls': [{'id': 'x'}]}}]}]
        for body in bodies:
            with self.subTest(body=body):
                with gateway([(200, body)]) as (url, _):
                    with self.assertRaises(llm.LLMError):
                        llm.complete_message(config(url), [{'role': 'user', 'content': 'test'}])

    def test_http_error_is_normalized(self):
        with gateway([(401, {'error': 'test invalid key'})]) as (url, _):
            with self.assertRaisesRegex(llm.LLMError, 'HTTP 401'):
                llm.complete_message(config(url), [{'role': 'user', 'content': 'test'}])

    def test_generic_provider_keeps_legacy_system_folding_without_deepseek_flags(self):
        with gateway([(200, {'choices': [{'message': {'content': 'jawaban'}}]})]) as (url, requests):
            cfg = config(url)
            cfg.update(LLM_PROVIDER='openai-compatible', LLM_SYSTEM_AS_USER=True)
            self.assertEqual(llm.complete(cfg, [{'role': 'system', 'content': 'persona'},
                                                {'role': 'user', 'content': 'pesan'}]), 'jawaban')
        self.assertNotIn('thinking', requests[0])
        self.assertEqual(requests[0]['messages'][0]['role'], 'user')
        self.assertIn('persona', requests[0]['messages'][0]['content'])

    def test_native_tool_call_roundtrip_uses_non_thinking_mode(self):
        call = {'id': 'call_1', 'type': 'function',
                'function': {'name': 'diagnose_feeder', 'arguments': '{}'}}
        tools = [{'type': 'function', 'function': {'name': 'diagnose_feeder',
                  'description': 'Read device evidence', 'parameters': {'type': 'object', 'properties': {}}}}]
        with gateway([(200, {'choices': [{'message': {'role': 'assistant', 'content': None,
                                                     'tool_calls': [call]}}]})]) as (url, requests):
            message = llm.complete_message(config(url), [{'role': 'system', 'content': 'Purr'},
                                                        {'role': 'user', 'content': 'Kenapa ditahan?'}], tools)
        self.assertEqual(message['tool_calls'], [call])
        self.assertEqual(requests[0]['tools'], tools)
        self.assertEqual(requests[0]['thinking'], {'type': 'disabled'})
        self.assertEqual(requests[0]['messages'][0]['role'], 'system')
        self.assertFalse(requests[0]['stream'])


if __name__ == '__main__':
    unittest.main()
