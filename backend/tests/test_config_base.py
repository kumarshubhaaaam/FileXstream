import os, sys, unittest
os.environ["SECRET_KEY"] = "unit-test-secret-key-123456"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app.config import _api_base  # noqa: E402


class T(unittest.TestCase):
    def test_cases(self):
        d = "https://savefiles.com/api"
        for raw, want in [("", d), ("   ", d), ("savefiles.com/api", d), ('"https://savefiles.com/api/"', d),
                          ("'savefiles.com/api'", d), ("//savefiles.com/api", d), ("http://x.com/api/", "http://x.com/api"),
                          ("https://savefiles.com/api", d)]:
            self.assertEqual(_api_base(raw), want, raw)


if __name__ == "__main__":
    unittest.main()
