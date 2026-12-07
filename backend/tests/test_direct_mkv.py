import asyncio
import os
import sys
import unittest
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from app import providers


class DirectMKV(unittest.TestCase):
    url = 'https://media.example.com/sample.mkv?signature=example'

    def test_detection(self):
        self.assertEqual(providers.detect_provider(self.url), 'mkv')

    def probe(self, content_type, data, url=None):
        url = url or self.url
        response = SimpleNamespace(status_code=206, headers={'content-type': content_type})
        with patch.object(providers, 'safe_request', AsyncMock(return_value=(response, data, url))):
            return asyncio.run(providers._probe(url))

    def test_aliases(self):
        for mime in ('video/x-matroska', 'video/matroska'):
            self.assertEqual(self.probe(mime, b''), ('mkv', 'native', self.url))

    def test_ebml_doctype(self):
        self.assertEqual(self.probe('application/octet-stream', b'\x1a\x45\xdf\xa3\x42\x82\x88matroska')[0], 'mkv')
        self.assertEqual(self.probe('application/octet-stream', b'\x1a\x45\xdf\xa3\x42\x82\x84webm')[0], 'webm')

    def test_html_rejected(self):
        with self.assertRaises(providers.ResolveError):
            self.probe('text/html', b'<html>player</html>')

    def test_expired_or_forbidden(self):
        for code in (403, 410):
            response = SimpleNamespace(status_code=code, headers={})
            with patch.object(providers, 'safe_request', AsyncMock(return_value=(response, b'', self.url))):
                with self.assertRaises(providers.ResolveError):
                    asyncio.run(providers._probe(self.url))


if __name__ == '__main__':
    unittest.main()
