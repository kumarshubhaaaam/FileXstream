import asyncio
import os
import sys
import unittest
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from app import external_embed, providers


class ExternalEmbedTests(unittest.TestCase):
    def setUp(self):
        p = patch.object(external_embed, 'settings', SimpleNamespace(external_embed_origins=[
            'https://player.example.com', 'https://evil.example.com;script-src', 'http://bad.example.com',
            'https://*.example.com', 'https://player.example.com/path', 'https://localhost']))
        p.start()
        self.addCleanup(p.stop)

    def test_exact_origin(self):
        self.assertEqual(external_embed.allowed_origins(), ('https://player.example.com',))
        self.assertTrue(external_embed.is_allowed('https://player.example.com/embed?token=test'))
        for url in ('http://player.example.com', 'https://player.example.com.evil.test',
                    'https://player.example.com@evil.test', 'https://player.example.com:8443',
                    'https://player.example.com\\@evil.test', 'https://other.example.com'):
            self.assertFalse(external_embed.is_allowed(url), url)

    def test_resolve_preserves_query_and_no_probe(self):
        url = 'https://player.example.com/embed?token=a%2Bb%3D&title=Sample'
        with patch.object(providers, 'validate_url', AsyncMock(return_value=(url, 'player.example.com', ['8.8.8.8']))), patch.object(providers, '_probe', AsyncMock()) as probe:
            pb = asyncio.run(providers.resolve(url, {}))
            self.assertEqual((pb.provider, pb.kind, pb.src, pb.source_url), ('external_embed', 'embed', url, url))
            probe.assert_not_called()
            with self.assertRaises(providers.ResolveError):
                asyncio.run(providers.resolve(url, {'external_embed': False}))

    def test_default_disabled(self):
        with patch.object(external_embed, 'settings', SimpleNamespace(external_embed_origins=[])):
            self.assertFalse(external_embed.is_allowed('https://player.example.com/embed'))
            self.assertIsNone(providers.detect_provider('https://player.example.com/embed'))

    def test_existing_direct_media(self):
        self.assertEqual(providers.detect_provider('https://media.example.com/video.mkv'), 'mkv')
