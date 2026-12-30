import contextlib
from functools import partial
from http.server import BaseHTTPRequestHandler, SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

try:
    from . import routes
except ImportError:
    import routes


ROOT = Path(__file__).resolve().parents[2]


@contextlib.contextmanager
def serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield "http://127.0.0.1:%s" % server.server_port
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


class FixtureHandler(BaseHTTPRequestHandler):
    requests = []
    redirects = {}

    def do_GET(self):
        self.requests.append(self.path)
        status, location = self.redirects.get(self.path, (200, None))
        self.send_response(status)
        if location:
            self.send_header("Location", location)
        self.end_headers()

    def log_message(self, *args):
        pass


class QuietSiteHandler(SimpleHTTPRequestHandler):
    def copyfile(self, source, outputfile):
        try:
            super().copyfile(source, outputfile)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, *args):
        pass


class RoutesTest(unittest.TestCase):
    def setUp(self):
        FixtureHandler.requests = []
        FixtureHandler.redirects = {}
        self.data = {"items": [{"id": "m:a & b:1"}],
                     "debateCards": [{"id": "m:a & b:1"}]}

    def test_validate_only_explicit_loopback(self):
        self.assertEqual(routes.validate_base_url("http://localhost:123/"), "http://127.0.0.1:123")
        self.assertEqual(routes.validate_base_url("https://[::1]:443"), "https://[::1]:443")
        for value in ("https://example.com", "http://127.0.0.2", "http://[::ffff:127.0.0.1]",
                      "http://localhost.evil", "http://user@localhost", "http://localhost/a",
                      "http://localhost/?x=1", "http://localhost/#x", "http://localhost:0",
                      "http://localhost:", "file://localhost", "http://localhost:99999", None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                routes.validate_base_url(value)

    def test_invalid_origin_rejected_before_network(self):
        with patch.object(routes.http.client, "HTTPConnection", side_effect=AssertionError("network")):
            with self.assertRaises(ValueError):
                routes.check_routes("http://example.org", self.data)

    def test_all_paths_and_explicit_browser_skips(self):
        with serve(FixtureHandler) as base:
            results = routes.check_routes(base, self.data)
        paths = FixtureHandler.requests
        self.assertEqual(len(paths), 11)
        self.assertIn("/?view=uncut&all=1", paths)
        self.assertIn("/?view=uncut&col=1", paths)
        self.assertIn("/?tab=all&max=30&family=10&santa=1", paths)
        self.assertIn("/elf-bowling/", paths)
        card_queries = [parse_qs(urlsplit(p).query) for p in paths if "card=" in p]
        self.assertEqual(card_queries, [{"view": ["debate"], "card": ["m:a & b:1"]}])
        self.assertEqual({r[1] for r in results if r[0] == "SKIPPED"}, {"browser", "backup", "analytics"})
        self.assertTrue(all("reachability only" in r[2] for r in results if r[1] == "http"))
        self.assertFalse(any(r[0] == "FAIL" for r in results))

    def test_same_origin_redirect_and_outside_origin_never_contacted(self):
        with serve(FixtureHandler) as outside:
            class OutsideHandler(BaseHTTPRequestHandler):
                def do_GET(self):
                    self.server.contact_count += 1
                    self.send_response(200)
                    self.end_headers()

                def log_message(self, *args):
                    pass

            outside_server = ThreadingHTTPServer(("127.0.0.1", 0), OutsideHandler)
            outside_server.contact_count = 0
            thread = threading.Thread(target=outside_server.serve_forever, daemon=True)
            thread.start()
            try:
                FixtureHandler.redirects = {
                    "/same": (302, "/final"),
                    "/external": (302, f"http://127.0.0.1:{outside_server.server_port}/"),
                    "/dns": (302, "http://example.org/"),
                    "/bad": (302, "http://[invalid/"),
                    "/credentials": (302, f"http://user@{urlsplit(outside).netloc}/"),
                    "/loop": (302, "/loop"),
                    "/error": (404, None),
                }
                self.assertTrue(routes._http_check(outside, "/same")[0])
                for path in ("/external", "/dns", "/bad", "/credentials", "/loop", "/error"):
                    self.assertFalse(routes._http_check(outside, path)[0])
                self.assertEqual(outside_server.contact_count, 0)
                self.assertEqual(FixtureHandler.requests.count("/loop"), 6)
            finally:
                outside_server.shutdown()
                outside_server.server_close()
                thread.join()
        self.assertFalse(routes._same_origin("http://127.0.0.1:0/", "http://127.0.0.1"))

    def test_bad_card_reference_and_invalid_data(self):
        self.data["debateCards"].extend([{"id": "missing"}, {"id": "missing"}, {}])
        specs, results = routes._route_specs(self.data)
        self.assertEqual(len([s for s in specs if "card=" in s[0]]), 2)
        self.assertEqual(len([r for r in results if r[0] == "FAIL"]), 3)
        self.assertEqual(routes._route_specs({})[1][0][0], "FAIL")

    def test_repository_baseline_http(self):
        data = json.loads((ROOT / "data.json").read_text(encoding="utf-8"))
        handler = partial(QuietSiteHandler, directory=str(ROOT))
        with serve(handler) as base:
            results = routes.check_routes(base, data)
        http = [r for r in results if r[1] == "http"]
        self.assertEqual(len(http), 10 + len(data["debateCards"]))
        self.assertEqual([r for r in results if r[0] == "FAIL"], [])
        self.assertEqual(len([r for r in results if r[0] == "SKIPPED"]), 3)


if __name__ == "__main__":
    unittest.main()
