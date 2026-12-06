import asyncio
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes  # noqa: E402

from app import mega_core as m  # noqa: E402

KEY = bytes(range(1, 33))
LINK = m.MegaLink("AbCdEfGh", KEY)


def encrypt_whole(link: m.MegaLink, plain: bytes) -> bytes:
    """Reference: encrypt the entire file from offset 0 with one CTR stream (how Mega stores it)."""
    enc = Cipher(algorithms.AES(link.aes_key), modes.CTR(link.nonce + b"\0" * 8)).encryptor()
    return enc.update(plain)


def run(coro):
    return asyncio.run(coro)


class Resp:
    def __init__(self, status=200, content=b"", js=None):
        self.status_code, self.content, self._js = status, content, js

    def json(self):
        return self._js


class FakeMega:
    """Stands in for httpx.AsyncClient: API + path-style ranged download (/start-end)."""

    def __init__(self, cipher: bytes, exclusive_end=False, expire_first=False):
        self.cipher, self.exclusive_end, self.expire_first = cipher, exclusive_end, expire_first
        self.api_calls = 0
        self.gets = []

    async def post(self, url, **kw):
        self.api_calls += 1
        return Resp(js=[{"g": f"https://gfs1.userstorage.mega.co.nz/dl/tok{self.api_calls}", "s": len(self.cipher)}])

    async def get(self, url):
        self.gets.append(url)
        if self.expire_first and url.endswith(tuple("0123456789")) and "tok1/" in url:
            return Resp(403)
        rng = url.rsplit("/", 1)[1]
        s, e = (int(x) for x in rng.split("-"))
        if self.exclusive_end:
            e -= 1
        return Resp(200, self.cipher[s:e + 1])


class LinkTests(unittest.TestCase):
    def test_parse_new_and_legacy(self):
        k = m.b64e(KEY)
        a = m.parse_link(f"https://mega.nz/file/AbCdEfGh#{k}")
        b = m.parse_link(f"https://mega.io/file/AbCdEfGh#{k}")
        c = m.parse_link(f"https://mega.co.nz/#!AbCdEfGh!{k}")
        self.assertEqual((a.id, a.key), ("AbCdEfGh", KEY))
        self.assertEqual(a, b)
        self.assertEqual(a, c)
        self.assertEqual(a.normalized, f"https://mega.nz/file/AbCdEfGh#{k}")

    def test_bad_links(self):
        for bad in ("https://mega.nz/file/AbCdEfGh", "https://mega.nz/file/AbCdEfGh#short", "https://example.com/x",
                    "https://mega.nz/folder/AbCdEfGh#" + "A" * 22):
            with self.assertRaises(m.MegaError, msg=bad):
                m.parse_link(bad)

    def test_key_derivation(self):
        self.assertEqual(LINK.aes_key, bytes(a ^ b for a, b in zip(KEY[:16], KEY[16:])))
        self.assertEqual(LINK.nonce, KEY[16:24])


class CryptoTests(unittest.TestCase):
    def test_decrypt_at_any_aligned_offset(self):
        plain = os.urandom(10_000)
        cipher = encrypt_whole(LINK, plain)
        for off in (0, 16, 160, 4096, 9984):
            self.assertEqual(m.decrypt_at(LINK, off, cipher[off:off + 1000]), plain[off:off + 1000])
        with self.assertRaises(ValueError):
            m.decrypt_at(LINK, 5, b"x")

    def test_counter_beyond_32_bits(self):
        # block index > 2**32 must land in the low 8 bytes big-endian
        blk = (1 << 32) + 7
        self.assertEqual(m.counter_block(b"\1" * 8, blk), b"\1" * 8 + (blk).to_bytes(8, "big"))

    def test_attrs_roundtrip(self):
        txt = b'MEGA{"n":"Movie.mp4"}'
        txt += b"\0" * (-len(txt) % 16)
        enc = Cipher(algorithms.AES(LINK.aes_key), modes.CBC(b"\0" * 16)).encryptor()
        at = m.b64e(enc.update(txt) + enc.finalize())
        self.assertEqual(m.decrypt_attrs(at, LINK.aes_key)["n"], "Movie.mp4")
        with self.assertRaises(m.MegaError):
            m.decrypt_attrs(at, bytes(16))

    def test_mime(self):
        self.assertEqual(m.mime_for("a.MP4"), "video/mp4")
        self.assertEqual(m.mime_for("a.webm"), "video/webm")
        self.assertEqual(m.mime_for("noext"), "video/mp4")

    def test_token(self):
        t = m.make_token("secret-secret-secret", LINK, "video/webm")
        link, mime = m.open_token("secret-secret-secret", t)
        self.assertEqual((link, mime), (LINK, "video/webm"))
        self.assertNotIn(m.b64e(KEY), t)
        with self.assertRaises(m.MegaError):
            m.open_token("other-secret-other-secret", t)
        with self.assertRaises(m.MegaError):
            m.open_token("secret-secret-secret", t, ttl=-1)


class RangeTests(unittest.TestCase):
    def test_ranges(self):
        self.assertIsNone(m.parse_range(None, 100))
        self.assertEqual(m.parse_range("bytes=0-", 100), (0, 99))
        self.assertEqual(m.parse_range("bytes=10-19", 100), (10, 19))
        self.assertEqual(m.parse_range("bytes=90-500", 100), (90, 99))
        self.assertEqual(m.parse_range("bytes=-10", 100), (90, 99))
        for bad in ("bytes=100-", "bytes=50-10", "bytes=-0", "bytes=a-b"):
            with self.assertRaises(ValueError, msg=bad):
                m.parse_range(bad, 100)


class StreamTests(unittest.TestCase):
    def setUp(self):
        self.plain = os.urandom(3 * 1024 * 1024 + 123)
        self.cipher = encrypt_whole(LINK, self.plain)

    async def collect(self, fetch, s, e, **kw):
        return b"".join([c async for c in m.stream_range(fetch, LINK, s, e, **kw)])

    def test_stream_matches_plaintext_for_unaligned_ranges(self):
        fake = FakeMega(self.cipher)
        up = m.Upstream(fake, LINK)
        n = len(self.plain)
        for s, e in ((0, n - 1), (5, 99), (17, 1_200_000), (1_048_575, 2_500_001), (n - 10, n - 1), (123, 123)):
            got = run(self.collect(up.fetch, s, e))
            self.assertEqual(got, self.plain[s:e + 1], (s, e))
        self.assertEqual(fake.api_calls, 1)  # URL cached across ranges

    def test_exclusive_end_is_auto_adjusted(self):
        up = m.Upstream(FakeMega(self.cipher, exclusive_end=True), LINK)
        got = run(self.collect(up.fetch, 100, 2_000_000))
        self.assertEqual(got, self.plain[100:2_000_001])
        self.assertEqual(up.end_adj, 1)

    def test_expired_url_is_refreshed(self):
        fake = FakeMega(self.cipher, expire_first=True)
        up = m.Upstream(fake, LINK)
        got = run(self.collect(up.fetch, 0, 600_000))
        self.assertEqual(got, self.plain[:600_001])
        self.assertEqual(fake.api_calls, 2)

    def test_chunks_arrive_in_order_even_if_later_ones_finish_first(self):
        plain, cipher = self.plain, self.cipher

        async def fetch(s, e):
            await asyncio.sleep(0.05 if s == 0 else 0)  # first chunk is the slowest
            return cipher[s:e + 1]

        got = run(self.collect(fetch, 0, len(plain) - 1, first=65536, chunk=262144, conc=4))
        self.assertEqual(got, plain)

    def test_cancel_stops_downloads(self):
        started = []

        async def fetch(s, e):
            started.append(s)
            await asyncio.sleep(0.01)
            return self.cipher[s:e + 1]

        async def go():
            g = m.stream_range(fetch, LINK, 0, len(self.plain) - 1, first=65536, chunk=65536, conc=3)
            await g.__anext__()
            await g.aclose()

        run(go())
        self.assertLessEqual(len(started), 5)  # did not run away through the whole file


if __name__ == "__main__":
    unittest.main()
