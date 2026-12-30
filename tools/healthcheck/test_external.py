import http.client
import socket
import unittest
from unittest import mock

import external


def answer(*ips):
    return [(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, 6, "",
             (ip, 443, 0, 0) if ":" in ip else (ip, 443)) for ip in ips]


class ExternalTests(unittest.TestCase):
    def test_offline_never_opens_sockets_and_retains_all_paths(self):
        data = {"items": [
            {"id": 1, "sourceRefsV37": [{"label": "example", "url": "HTTPS://Example.COM:443/a#x"}]},
            {"watchUrl": "https://example.com/a", "collectorSource":
                "https://" + "user" + ":" + "pass" + "@" + "example.com/?token=secret"},
            {"sourceRefsV38": [{"nested": {"url": "http://[invalid"}}]},
        ]}
        with mock.patch.object(socket, "socket", side_effect=AssertionError("socket")), \
             mock.patch.object(socket, "getaddrinfo", side_effect=AssertionError("DNS")):
            results = external.check_external(data)
        self.assertEqual(len(results), 3)
        self.assertTrue(all(result[0] == "SKIPPED" for result in results))
        self.assertEqual(results[0][1], "https://example.com/" + external._safe_display("https://example.com/a").split("/", 3)[3])
        self.assertIn("/items/0/sourceRefsV37/0/url", results[0][2])
        self.assertIn("/items/1/watchUrl", results[0][2])
        self.assertNotIn("pass", repr(results))
        self.assertNotIn("secret", repr(results))
        self.assertNotIn("token", repr([r[1] for r in results]))

    def test_malformed_and_unsafe_urls_never_resolve(self):
        values = ["", "http://[::1", "https://" + "user" + ":" + "pass" + "@" + "example.com/",
                  "file:///etc/passwd", "http://127.0.0.1/", "http://[::1]/",
                  "http://169.254.169.254/", "https://example.com/?token=sensitive",
                  "https://example.com/?x=secret", "http://example.com:99999/",
                  "http://example.com/\nheader", "http://foo\\@example.com/"]
        with mock.patch.object(socket, "getaddrinfo", side_effect=AssertionError("DNS")):
            results = external.check_external({"watchUrl": values}, enabled=True)
        self.assertEqual(len(results), len(values))
        self.assertTrue(all(x[0] == "SKIPPED" for x in results))
        self.assertNotIn("sensitive", repr([x[1] for x in results]))
        self.assertNotIn("pass@", repr(results))

    def test_public_dns_rejects_mixed_and_mapped_private_addresses(self):
        for ips in [("93.184.216.34", "127.0.0.1"), ("::ffff:127.0.0.1",),
                    ("169.254.169.254",), ("224.0.0.1",), ("fe80::1",)]:
            with self.subTest(ips=ips), mock.patch.object(socket, "getaddrinfo", return_value=answer(*ips)), \
                 mock.patch.object(external, "_request_once", side_effect=AssertionError("request")):
                status, _, detail = external.check_external({"watchUrl": "https://example.com"}, True)[0]
                self.assertEqual(status, "SKIPPED")
                self.assertIn("non-public DNS", detail)

    def test_pinned_numeric_connection_and_tls_hostname(self):
        sock = mock.MagicMock()
        tls_sock = mock.MagicMock()
        context = mock.MagicMock()
        context.wrap_socket.return_value = tls_sock
        response = mock.MagicMock(status=200)
        response.getheader.return_value = None
        with mock.patch.object(socket, "getaddrinfo", return_value=answer("93.184.216.34")), \
             mock.patch.object(socket, "socket", return_value=sock), \
             mock.patch.object(external.ssl, "create_default_context", return_value=context), \
             mock.patch.object(http.client, "HTTPResponse", return_value=response):
            result = external.check_external({"watchUrl": "https://example.com/path"}, True)
        self.assertEqual(result[0][0], "OK")
        sock.connect.assert_called_once_with(("93.184.216.34", 443))
        context.wrap_socket.assert_called_once_with(sock, server_hostname="example.com",
                                                    do_handshake_on_connect=False)
        tls_sock.do_handshake.assert_called_once()
        self.assertIn(b"Host: example.com\r\n", tls_sock.sendall.call_args.args[0])

    def test_rebinding_revalidated_before_get_and_redirects(self):
        dns = [answer("93.184.216.34"), answer("127.0.0.1")]
        with mock.patch.object(socket, "getaddrinfo", side_effect=dns), \
             mock.patch.object(external, "_request_once", return_value=(405, None)) as request:
            result = external.check_external({"watchUrl": "https://example.com"}, True)
        self.assertEqual(result[0][0], "SKIPPED")
        self.assertEqual(request.call_count, 1)

        with mock.patch.object(socket, "getaddrinfo", side_effect=dns), \
             mock.patch.object(external, "_request_once", return_value=(302, "http://public.example/next")) as request:
            result = external.check_external({"watchUrl": "https://example.com"}, True)
        self.assertEqual(result[0][0], "SKIPPED")
        self.assertEqual(request.call_count, 1)

    def test_redirect_safety_and_terminal_classification(self):
        cases = [
            ([(302, "https://other.example/x"), (200, None)], "REDIRECTED", 2),
            ([(302, "http://127.0.0.1/")], "SKIPPED", 1),
            ([(302, "https://" + "user" + ":" + "pw" + "@" + "other.example/")], "SKIPPED", 1),
            ([(302, "https://other.example/?access_token=secret")], "SKIPPED", 1),
            ([(302, "https://other.example/\r\nX: bad")], "SKIPPED", 1),
            ([(302, "/"), (302, "/")], "UNKNOWN", 1),
            ([(302, "https://other.example/"), (404, None), (404, None)], "BROKEN", 3),
            ([(302, "https://other.example/"), (403, None), (403, None)], "BLOCKED", 3),
            ([(304, None)], "UNKNOWN", 1),
        ]
        for responses, expected, count in cases:
            with self.subTest(responses=responses), \
                 mock.patch.object(socket, "getaddrinfo", return_value=answer("93.184.216.34")), \
                 mock.patch.object(external, "_INTERVAL", 0), \
                 mock.patch.object(external, "_request_once", side_effect=responses) as request:
                result = external.check_external({"watchUrl": "https://example.com/"}, True)
                self.assertEqual(result[0][0], expected)
                self.assertEqual(request.call_count, count)
                self.assertNotIn("secret", repr(result))
                self.assertNotIn("pw", repr(result))

    def test_fallbacks_and_conservative_results(self):
        cases = [
            ([(405, None), (200, None)], "OK"),
            ([(403, None), (200, None)], "OK"),
            ([(404, None), (200, None)], "OK"),
            ([(410, None), (410, None)], "BROKEN"),
            ([(401, None)], "BLOCKED"),
            ([(429, None)], "BLOCKED"),
            ([(503, None)], "UNKNOWN"),
            ([socket.timeout()], "UNKNOWN"),
        ]
        for responses, expected in cases:
            with self.subTest(responses=responses), \
                 mock.patch.object(socket, "getaddrinfo", return_value=answer("93.184.216.34")), \
                 mock.patch.object(external, "_INTERVAL", 0), \
                 mock.patch.object(external, "_request_once", side_effect=responses) as request:
                result = external.check_external({"watchUrl": "https://example.com/"}, True)
                self.assertEqual(result[0][0], expected)
                self.assertEqual(request.call_count, len(responses))

    def test_deduplication_rate_and_request_budget(self):
        data = {"watchUrl": ["https://EXAMPLE.com:443/a#one", "https://example.com/a#two",
                             "https://example.com/b"]}
        with mock.patch.object(socket, "getaddrinfo", return_value=answer("93.184.216.34")), \
             mock.patch.object(external, "_request_once", return_value=(200, None)) as request, \
             mock.patch.object(external, "_MAX_REQUESTS", 1):
            result = external.check_external(data, True)
        self.assertEqual([x[0] for x in result], ["OK", "UNKNOWN"])
        self.assertEqual(request.call_count, 1)
        self.assertIn("/watchUrl/0, /watchUrl/1", result[0][2])

        with mock.patch.object(socket, "getaddrinfo", return_value=answer("93.184.216.34")), \
             mock.patch.object(external, "_request_once", return_value=(200, None)), \
             mock.patch.object(external.time, "sleep") as sleep:
            external.check_external({"watchUrl": ["https://example.com/a", "https://example.com/b"]}, True)
        sleep.assert_called_once()

    def test_redirect_limit(self):
        with mock.patch.object(socket, "getaddrinfo", return_value=answer("93.184.216.34")), \
             mock.patch.object(external, "_INTERVAL", 0), \
             mock.patch.object(external, "_request_once",
                               side_effect=[(302, f"/{i}") for i in range(10)]) as request:
            result = external.check_external({"watchUrl": "https://example.com/"}, True)
        self.assertEqual(result[0][0], "UNKNOWN")
        self.assertIn("redirect limit", result[0][2])
        self.assertEqual(request.call_count, external._MAX_REDIRECTS + 1)


if __name__ == "__main__":
    unittest.main()
