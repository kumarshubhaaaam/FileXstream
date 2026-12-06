import asyncio
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes  # noqa: E402

from app import mega_core as m  # noqa: E402

FKEY = bytes(range(100, 116))
FID = "FoLdEr01"
K = m.b64e(FKEY)


def enc_attrs(name: str, aes_key: bytes) -> str:
    txt = b"MEGA" + json.dumps({"n": name}).encode()
    txt += b"\0" * (-len(txt) % 16)
    e = Cipher(algorithms.AES(aes_key), modes.CBC(b"\0" * 16)).encryptor()
    return m.b64e(e.update(txt) + e.finalize())


def enc_key(key: bytes) -> str:
    e = Cipher(algorithms.AES(FKEY), modes.ECB()).encryptor()
    return "OWNERuid:" + m.b64e(e.update(key) + e.finalize())


def node(h, parent, name, is_dir=False, size=1234, fa="", seed=1):
    key = bytes((seed + i) % 256 for i in range(16 if is_dir else 32))
    return {"h": h, "p": parent, "u": "OWNERuid", "t": 1 if is_dir else 0, "s": 0 if is_dir else size,
            "a": enc_attrs(name, m.node_aes_key(key)), "k": enc_key(key), "fa": fa}, key


def listing(*pairs):
    return {"f": [p[0] for p in pairs]}


class FolderLinkTests(unittest.TestCase):
    def test_parse_variants(self):
        a = m.parse_folder_link(f"https://mega.nz/folder/{FID}#{K}")
        self.assertEqual((a.id, a.key, a.file, a.sub), (FID, FKEY, "", ""))
        self.assertEqual(a.normalized, f"https://mega.nz/folder/{FID}#{K}")
        self.assertEqual(m.parse_folder_link(f"https://mega.io/folder/{FID}#{K}"), a)
        self.assertEqual(m.parse_folder_link(f"https://mega.co.nz/#F!{FID}!{K}"), a)
        self.assertEqual(m.parse_folder_link(f"https://mega.nz/folder/{FID}#{K}/file/FiLe0001").file, "FiLe0001")
        self.assertEqual(m.parse_folder_link(f"https://mega.nz/folder/{FID}#{K}/folder/SuB00001").sub, "SuB00001")
        self.assertEqual(a.file_url("FiLe0001"), f"https://mega.nz/folder/{FID}#{K}/file/FiLe0001")

    def test_bad_and_detection(self):
        for bad in (f"https://mega.nz/folder/{FID}", f"https://mega.nz/folder/{FID}#short", "https://x.com/folder/a#b"):
            with self.assertRaises(m.MegaError, msg=bad):
                m.parse_folder_link(bad)
        self.assertTrue(m.is_folder_url(f"https://mega.nz/folder/{FID}#{K}"))
        self.assertTrue(m.is_folder_url(f"https://mega.nz/#F!{FID}!{K}"))
        self.assertFalse(m.is_folder_url(f"https://mega.nz/file/{FID}#{m.b64e(bytes(32))}"))
        with self.assertRaises(m.MegaError):  # a file parser must still refuse folders
            m.parse_link(f"https://mega.nz/folder/{FID}#{K}")


class PlaylistTests(unittest.TestCase):
    def setUp(self):
        self.folder = m.parse_folder_link(f"https://mega.nz/folder/{FID}#{K}")
        root, _ = node(FID, "", "My Show", True, seed=3)
        s1, _ = node("SeAsOn01", FID, "Season 1", True, seed=4)
        s2, _ = node("SeAsOn02", FID, "Season 2", True, seed=5)
        e10, self.k10 = node("EpIsOd10", "SeAsOn01", "Episode 10.mp4", fa="9:0*ThUmBnAiL01/1*PrEvIeW0001", seed=6)
        e2, self.k2 = node("EpIsOde2", "SeAsOn01", "Episode 2.mkv", seed=7)
        e3, _ = node("EpIsOde3", "SeAsOn02", "Pilot.WEBM", seed=8)
        pic, _ = node("PiC00001", FID, "poster.JPG", seed=9, fa="9:1*OnlyPreview1")
        doc, _ = node("DoC00001", FID, "notes.txt", seed=10)
        top, _ = node("ToP00001", FID, "intro.mp4", seed=11)
        self.listing = listing((root, 0), (s1, 0), (s2, 0), (e10, 0), (e2, 0), (e3, 0), (pic, 0), (doc, 0), (top, 0))

    def test_items_sorted_naturally_with_paths_and_types(self):
        pl = m.build_playlist(self.folder, self.listing)
        self.assertEqual(pl["title"], "My Show")
        got = [(i["path"], i["name"], i["type"]) for i in pl["items"]]
        self.assertEqual(got, [
            ("", "intro.mp4", "video"), ("", "poster.JPG", "image"),
            ("Season 1", "Episode 2.mkv", "video"), ("Season 1", "Episode 10.mp4", "video"),
            ("Season 2", "Pilot.WEBM", "video"),
        ])
        self.assertEqual((pl["videos"], pl["images"], pl["total"], pl["truncated"]), (4, 1, 5, False))

    def test_item_fields_are_enough_to_stream(self):
        pl = m.build_playlist(self.folder, self.listing)
        it = next(i for i in pl["items"] if i["id"] == "EpIsOd10")
        self.assertEqual(m.b64d(it["nk"]), self.k10)
        self.assertEqual(it["th"], "ThUmBnAiL01")
        self.assertEqual(it["mime"], "video/mp4")
        self.assertEqual(it["url"], self.folder.file_url("EpIsOd10"))
        self.assertEqual(next(i for i in pl["items"] if i["id"] == "EpIsOde2")["mime"], "video/x-matroska")
        self.assertEqual(next(i for i in pl["items"] if i["id"] == "PiC00001")["th"], "")  # preview-only: no thumbnail
        self.assertEqual(next(i for i in pl["items"] if i["id"] == "PiC00001")["mime"], "image/jpeg")
        self.assertEqual(next(i for i in pl["items"] if i["id"] == "EpIsOde2")["size"], 1234)

    def test_sub_folder_focus(self):
        sub = m.parse_folder_link(f"https://mega.nz/folder/{FID}#{K}/folder/SeAsOn01")
        pl = m.build_playlist(sub, self.listing)
        self.assertEqual(pl["title"], "Season 1")
        self.assertEqual([i["name"] for i in pl["items"]], ["Episode 2.mkv", "Episode 10.mp4"])
        self.assertTrue(all(i["path"] == "" for i in pl["items"]))

    def test_limit_and_empty_and_wrong_key(self):
        pl = m.build_playlist(self.folder, self.listing, limit=2)
        self.assertEqual((len(pl["items"]), pl["total"], pl["truncated"]), (2, 5, True))
        self.assertEqual(m.build_playlist(self.folder, {"f": []})["items"], [])
        wrong = m.MegaFolder(FID, bytes(16))
        with self.assertRaises(m.MegaError):
            m.build_playlist(wrong, self.listing)

    def test_node_key_with_two_owners(self):
        n, key = node("TwO00001", FID, "two.mp4", seed=20)
        n["k"] = "OTHERuid:" + m.b64e(bytes(32)) + "/" + n["k"]  # first part is garbage for this folder
        pl = m.build_playlist(self.folder, {"f": [n]})
        self.assertEqual(m.b64d(pl["items"][0]["nk"]), key)


class NodeStreamTests(unittest.TestCase):
    def test_node_decryption_matches_a_file_link_with_the_same_key(self):
        key = bytes(range(1, 33))
        node_link = m.MegaLink("EpIsOd10", key, FID)
        file_link = m.MegaLink("AbCdEfGh", key)
        data = os.urandom(5000)
        enc = Cipher(algorithms.AES(file_link.aes_key), modes.CTR(file_link.nonce + b"\0" * 8)).encryptor().update(data)
        self.assertEqual(m.decrypt_at(node_link, 160, enc[160:1000]), data[160:1000])

    def test_token_roundtrip_for_node(self):
        link = m.MegaLink("EpIsOd10", bytes(range(1, 33)), FID)
        t = m.make_token("secret-secret-secret", link, "video/mp4")
        self.assertNotIn(m.b64e(link.key), t)
        self.assertEqual(m.open_token("secret-secret-secret", t), (link, "video/mp4"))
        with self.assertRaises(m.MegaError):
            m.open_token("other-secret-other-secret", t)

    def test_download_url_uses_node_command_and_folder_context(self):
        calls = []

        class R:
            status_code = 200

            def json(self):
                return [{"g": "https://gfs1.userstorage.mega.co.nz/dl/tok", "s": 99}]

        class C:
            async def post(self, url, params=None, content=None, headers=None):
                calls.append((params, json.loads(content)[0]))
                return R()

        link = m.MegaLink("EpIsOd10", bytes(range(1, 33)), FID)
        url, size = asyncio.run(m.download_url(C(), link))
        self.assertEqual((url, size), ("https://gfs1.userstorage.mega.co.nz/dl/tok", 99))
        self.assertEqual(calls[0][0]["n"], FID)
        self.assertEqual(calls[0][1], {"a": "g", "g": 1, "ssl": 1, "n": "EpIsOd10"})
        calls.clear()
        asyncio.run(m.download_url(C(), m.MegaLink("AbCdEfGh", bytes(range(1, 33)))))
        self.assertNotIn("n", calls[0][0])
        self.assertEqual(calls[0][1]["p"], "AbCdEfGh")


class ProviderFlowTests(unittest.TestCase):
    """providers._mega_folder end to end, with Mega's listing faked."""

    @classmethod
    def setUpClass(cls):
        # httpx may not be installed where tests run (other test files stub it too): fake just what providers touches,
        # and leave sys.modules exactly as we found it afterwards so no other test sees our stand-ins.
        import types

        class FakeClient:
            def __init__(self, *a, **k):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

        fake = types.SimpleNamespace(AsyncClient=FakeClient, Timeout=lambda *a, **k: None, Response=object)
        names = ("httpx", "app.ssrf", "app.providers")
        cls._saved = {n: sys.modules.get(n) for n in names}
        for n in ("app.ssrf", "app.providers"):
            sys.modules.pop(n, None)
        sys.modules["httpx"] = fake
        from app import providers
        cls.providers = providers

    @classmethod
    def tearDownClass(cls):
        for n, mod in cls._saved.items():
            if mod is None:
                sys.modules.pop(n, None)
            else:
                sys.modules[n] = mod

    def setUp(self):
        root, _ = node(FID, "", "Trip", True, seed=3)
        a, self.ka = node("ViD00001", FID, "day1.mp4", seed=4, fa="3:0*TuMbNaIl0001")
        b, _ = node("PiC00001", FID, "beach.png", seed=5)
        self.raw = {"f": [root, a, b]}
        self._orig = m.list_folder

        async def fake(client, folder):
            return self.raw

        m.list_folder = fake

    def tearDown(self):
        m.list_folder = self._orig

    def test_resolve_folder_returns_a_playlist(self):
        url = f"https://mega.nz/folder/{FID}#{K}/file/PiC00001"
        pb = asyncio.run(self.providers._mega(url)).dict()
        self.assertEqual((pb["provider"], pb["kind"], pb["title"], pb["folder_id"]), ("mega", "playlist", "Trip", FID))
        self.assertEqual((pb["videos"], pb["images"], pb["start"]), (1, 1, "PiC00001"))
        self.assertEqual([i["name"] for i in pb["items"]], ["beach.png", "day1.mp4"])
        for it in pb["items"]:  # every file has a relay token that opens back to the right node
            link, mime = m.open_token(self.providers.settings.secret_key, it["proxy"].rsplit("/", 1)[1])
            self.assertEqual((link.folder, link.id, mime), (FID, it["id"], it["mime"]))

    def test_empty_folder_is_a_clear_error(self):
        self.raw = {"f": [node(FID, "", "Docs", True, seed=3)[0], node("DoC00001", FID, "a.pdf", seed=4)[0]]}
        with self.assertRaises(self.providers.ResolveError) as cx:
            asyncio.run(self.providers._mega(f"https://mega.nz/folder/{FID}#{K}"))
        self.assertIn("no videos or images", str(cx.exception))

    def test_wrong_key_is_a_clear_error(self):
        with self.assertRaises(self.providers.ResolveError):
            asyncio.run(self.providers._mega(f"https://mega.nz/folder/{FID}#{m.b64e(bytes(16))}"))


if __name__ == "__main__":
    unittest.main()
