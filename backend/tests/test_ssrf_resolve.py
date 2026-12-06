"""DNS resolution rules of ssrf._resolve (httpx and the network are faked)."""
import asyncio, os, socket, sys, types, unittest

os.environ["SECRET_KEY"] = "unit-test-secret-key-123456"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import importlib.util
_httpx = sys.modules.get("httpx")
sys.modules["httpx"] = types.SimpleNamespace(AsyncClient=None, Response=object)
_spec = importlib.util.spec_from_file_location("app.ssrf_real", os.path.join(os.path.dirname(__file__), "..", "app", "ssrf.py"), submodule_search_locations=None)
ssrf = importlib.util.module_from_spec(_spec); ssrf.__package__ = "app"
_spec.loader.exec_module(ssrf)
if _httpx is not None: sys.modules["httpx"] = _httpx

run = asyncio.run
SYS = {}
DOH = {}


class FakeLoop:
    async def getaddrinfo(self, host, port, type=0):
        r = SYS.get(host)
        if r is None:
            raise socket.gaierror("nope")
        return [(0, 0, 0, "", (ip, port)) for ip in r]


async def fake_doh(host):
    return DOH.get(host, [])


ssrf._doh_lookup = fake_doh
ssrf.asyncio = types.SimpleNamespace(get_running_loop=lambda: FakeLoop())


class T(unittest.TestCase):
    def setUp(self):
        SYS.clear(); DOH.clear(); ssrf._dns_cache.clear()

    def test_public_system_dns(self):
        SYS["a.com"] = ["93.184.216.34"]
        self.assertEqual(run(ssrf._resolve("a.com", 443)), ["93.184.216.34"])

    def test_dns_cached(self):
        SYS["c.com"] = ["93.184.216.34"]
        run(ssrf._resolve("c.com", 443)); SYS.pop("c.com")
        self.assertEqual(run(ssrf._resolve("c.com", 443)), ["93.184.216.34"])

    def test_ipv4_first(self):
        SYS["a.com"] = ["2606:2800::1", "93.184.216.34"]
        self.assertEqual(run(ssrf._resolve("a.com", 443))[0], "93.184.216.34")

    def test_fake_ip_dns_falls_back_to_doh(self):
        SYS["savefiles.com"] = ["198.18.0.7"]; DOH["savefiles.com"] = ["104.21.1.1"]
        self.assertEqual(run(ssrf._resolve("savefiles.com", 443)), ["104.21.1.1"])

    def test_broken_dns_falls_back_to_doh(self):
        DOH["savefiles.com"] = ["104.21.1.1"]
        self.assertEqual(run(ssrf._resolve("savefiles.com", 443)), ["104.21.1.1"])

    def test_private_everywhere_blocked_with_reason(self):
        SYS["evil.com"] = ["127.0.0.1"]; DOH["evil.com"] = ["10.0.0.5"]
        with self.assertRaises(ssrf.UnsafeURL) as c:
            run(ssrf._resolve("evil.com", 443))
        self.assertIn("private", str(c.exception))

    def test_unresolvable(self):
        with self.assertRaises(ssrf.UnsafeURL) as c:
            run(ssrf._resolve("nx.invalid", 443))
        self.assertIn("DNS failed", str(c.exception))

    def test_ip_literals(self):
        self.assertEqual(run(ssrf._resolve("8.8.8.8", 443)), ["8.8.8.8"])
        for ip in ("127.0.0.1", "10.1.1.1", "169.254.169.254", "::1"):
            with self.assertRaises(ssrf.UnsafeURL):
                run(ssrf._resolve(ip, 80))


if __name__ == "__main__":
    unittest.main()
