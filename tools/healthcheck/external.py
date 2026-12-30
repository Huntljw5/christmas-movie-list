"""Opt-in, bounded checks of external citations; no persistent files or proxies.

``check_external(data, enabled=False)`` returns (status, URL, detail) tuples.
Detail contains JSON Pointer provenance. Offline calls do not resolve DNS.
The per-call cache and budgets are intentionally not shared between runs.
"""

import hashlib
import http.client
import ipaddress
import queue
import re
import socket
import ssl
import threading
import time
from urllib.parse import parse_qsl, unquote, urljoin, urlsplit, urlunsplit


_FIELDS = frozenset(("sourceRefsV37", "sourceRefsV38", "uncutSourcesV37",
                     "collectorSource", "watchUrl"))
_SAFE_QUERY_KEYS = frozenset(("v", "id", "showid", "tr", "t", "season",
                              "episode", "page", "ref"))
_SENSITIVE = re.compile(
    r"(?i)(?:token|secret|password|passwd|authorization|credential|signature|"
    r"api[_-]?key|access[_-]?key|session|bearer|jwt)")
_TOKEN_VALUE = re.compile(r"(?i)^(?:bearer\s|eyJ[A-Za-z0-9_-]*\.)")
_MAX_URL = 8192
_TIMEOUT = 4.0
_TOTAL_TIME = 30.0
_MAX_REQUESTS = 100
_MAX_REDIRECTS = 5
_INTERVAL = 0.1
_USER_AGENT = "ChristmasMovieArchive-Healthcheck/1.0"


def _pointer(path):
    return "/" + "/".join(str(p).replace("~", "~0").replace("/", "~1") for p in path)


def _citations(data):
    """Yield candidate strings and their precise JSON Pointer locations."""
    def values(value, path):
        if isinstance(value, str):
            yield value, _pointer(path)
        elif isinstance(value, list):
            for i, child in enumerate(value):
                yield from values(child, path + (i,))
        elif isinstance(value, dict):
            for key, child in value.items():
                # Metadata is not a citation, even when it happens to contain text.
                if not isinstance(key, str) or key.lower() not in ("label", "title", "name", "description"):
                    yield from values(child, path + (key,))

    def walk(value, path):
        if isinstance(value, dict):
            for key, child in value.items():
                if key in _FIELDS:
                    yield from values(child, path + (key,))
                else:
                    yield from walk(child, path + (key,))
        elif isinstance(value, list):
            for i, child in enumerate(value):
                yield from walk(child, path + (i,))
    yield from walk(data, ())


def _safe_display(raw):
    # Do not echo credentials, query strings, or fragments on any invalid URL.
    try:
        parts = urlsplit(raw)
        host = parts.hostname or ""
        if ":" in host:
            host = "[" + host + "]"
        try:
            if parts.port:
                host += ":" + str(parts.port)
        except ValueError:
            pass
        # Paths are untrusted and can carry tokens, so only a short fingerprint is kept.
        # It keeps distinct citations distinguishable without retaining the path text.
        fingerprint = hashlib.sha256((parts.path or "/").encode("utf-8", "replace")).hexdigest()[:10]
        shown = urlunsplit((parts.scheme, host, "/[path#" + fingerprint + "]", "", ""))
        if parts.query:
            keys = []
            for field in parts.query.split("&")[:10]:
                key = field.split("=", 1)[0]
                keys.append(key if key.lower() in _SAFE_QUERY_KEYS and re.fullmatch(r"[A-Za-z]{1,12}", key) else "[key]")
            shown += "?" + "&".join(k + "=[value]" for k in keys)
        return shown
    except (ValueError, TypeError):
        return "[invalid URL]"


_QUERY_VALUE_SHAPES = {
    "v": re.compile(r"[A-Za-z0-9_-]{11}\Z"),
    "id": re.compile(r"(?:[0-9]{1,12}|[A-Za-z0-9_-]{11}|OA[A-Z0-9]{3,12})\Z"),
    "showid": re.compile(r"umc\.cmc\.[a-z0-9]{10,40}\Z"),
    "tr": re.compile(r"[a-z]{2}\Z"),
    "t": re.compile(r"[0-9]{1,6}s?\Z"),
    "season": re.compile(r"[0-9]{1,4}\Z"),
    "episode": re.compile(r"[0-9]{1,4}\Z"),
    "page": re.compile(r"[0-9]{1,4}\Z"),
    # "ref" is intentionally absent: arbitrary reference values are not approved.
}


def _decoded_forms(value):
    forms = [value]
    for _ in range(3):
        nxt = unquote(forms[-1])
        if nxt == forms[-1]:
            break
        forms.append(nxt)
    return forms


def _query_allowed(query):
    try:
        pairs = parse_qsl(query, keep_blank_values=True, max_num_fields=100, strict_parsing=True)
    except ValueError:
        return False
    if not pairs:
        return False
    for key, value in pairs:
        shape = _QUERY_VALUE_SHAPES.get(key.lower())
        if shape is None or "%" in value:
            return False
        for form in _decoded_forms(value):
            if _SENSITIVE.search(form) or _TOKEN_VALUE.search(form) or not shape.fullmatch(form):
                return False
    return True


def _normalize(raw):
    """Return (normalized URL, reason); errors contain no supplied URL text."""
    if not isinstance(raw, str) or not raw or len(raw) > _MAX_URL:
        return None, "invalid URL"
    if raw != raw.strip() or any(ord(c) < 33 or ord(c) == 127 for c in raw):
        return None, "invalid URL characters"
    try:
        p = urlsplit(raw)
        if p.scheme.lower() not in ("http", "https") or not p.netloc:
            return None, "unsupported or invalid URL"
        if p.username is not None or p.password is not None or "@" in p.netloc:
            return None, "credentials are not allowed"
        host = p.hostname
        port = p.port
        if not host or "%" in host or "\\" in p.netloc:
            return None, "invalid hostname"
        host = host.encode("idna").decode("ascii").lower().rstrip(".")
        if not host or len(host) > 253:
            return None, "invalid hostname"
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            if any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                   for label in host.split(".")):
                return None, "invalid hostname"
        else:
            if not _public_ip(ip):
                return None, "non-public address"
            host = ip.compressed
        if port == 0:
            return None, "invalid port"
        if p.query and not _query_allowed(p.query):
            return None, "query may contain sensitive data"
        scheme = p.scheme.lower()
        authority = "[" + host + "]" if ":" in host else host
        if port and port != (443 if scheme == "https" else 80):
            authority += ":" + str(port)
        # Preserve query ordering and escaping; servers may assign them meaning.
        return urlunsplit((scheme, authority, p.path or "/", p.query, "")), None
    except (ValueError, UnicodeError, TypeError):
        return None, "invalid URL"


def _public_ip(ip):
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not (ip.is_multicast or ip.is_unspecified or
                                 ip.is_loopback or ip.is_link_local or
                                 ip.is_reserved or ip.is_private)


def _resolve(host, port, timeout):
    """Bound DNS waiting and reject the entire answer if any address is unsafe."""
    result = queue.Queue(maxsize=1)

    def lookup():
        try:
            result.put((True, socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)))
        except (OSError, UnicodeError) as exc:
            result.put((False, exc))

    thread = threading.Thread(target=lookup, daemon=True)
    thread.start()
    try:
        success, answer = result.get(timeout=timeout)
    except queue.Empty:
        return None, "DNS timeout"
    if not success or not answer:
        return None, "DNS failure"
    addresses = []
    try:
        for family, socktype, proto, _, sockaddr in answer:
            if family not in (socket.AF_INET, socket.AF_INET6):
                return None, "invalid DNS answer"
            ip = ipaddress.ip_address(sockaddr[0].split("%")[0])
            if not _public_ip(ip) or (family == socket.AF_INET6 and
                                      len(sockaddr) > 3 and sockaddr[3]):
                return None, "non-public DNS answer"
            numeric = str(ip)
            pinned = (numeric, port) if family == socket.AF_INET else (numeric, port, 0, 0)
            addresses.append((family, socktype, proto, pinned))
    except (ValueError, IndexError, TypeError):
        return None, "invalid DNS answer"
    return addresses, None


def _request_once(url, method, addresses, timeout):
    """Connect to a validated numeric address, retaining hostname for HTTP/TLS."""
    p = urlsplit(url)
    host = p.hostname
    port = p.port or (443 if p.scheme == "https" else 80)
    family, socktype, proto, sockaddr = addresses[0]
    sock = socket.socket(family, socktype, proto)
    timer = None
    try:
        sock.settimeout(timeout)
        # A hard deadline also covers slow streaming headers.
        def abort():
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass
        timer = threading.Timer(timeout, abort)
        timer.daemon = True
        timer.start()
        sock.connect(sockaddr)
        if p.scheme == "https":
            context = ssl.create_default_context()
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            sock = context.wrap_socket(
                sock, server_hostname=host, do_handshake_on_connect=False)
            sock.do_handshake()
        target = urlunsplit(("", "", p.path or "/", p.query, ""))
        host_header = ("[" + host + "]") if ":" in host else host
        if port != (443 if p.scheme == "https" else 80):
            host_header += ":" + str(port)
        headers = (f"{method} {target} HTTP/1.1\r\nHost: {host_header}\r\n"
                   f"User-Agent: {_USER_AGENT}\r\nAccept: */*\r\n"
                   "Connection: close\r\n")
        if method == "GET":
            headers += "Range: bytes=0-0\r\n"
        sock.sendall((headers + "\r\n").encode("ascii"))
        response = http.client.HTTPResponse(sock, method=method)
        response.begin()
        return response.status, response.getheader("Location")
    finally:
        if timer is not None:
            timer.cancel()
        sock.close()


class _Checker:
    def __init__(self):
        self.deadline = time.monotonic() + _TOTAL_TIME
        self.requests = 0
        self.last_request = None
        self.cache = {}

    def request(self, url, method):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0 or self.requests >= _MAX_REQUESTS:
            return None, None, "request budget exhausted"
        p = urlsplit(url)
        addresses, error = _resolve(p.hostname, p.port or (443 if p.scheme == "https" else 80),
                                    min(_TIMEOUT, remaining))
        if error:
            return None, None, error
        if self.last_request is not None:
            delay = _INTERVAL - (time.monotonic() - self.last_request)
            if delay > 0:
                if time.monotonic() + delay >= self.deadline:
                    return None, None, "request budget exhausted"
                time.sleep(delay)
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            return None, None, "request budget exhausted"
        self.requests += 1
        self.last_request = time.monotonic()
        try:
            status, location = _request_once(url, method, addresses, min(_TIMEOUT, remaining))
            return status, location, None
        except (OSError, ValueError, UnicodeError, http.client.HTTPException):
            return None, None, "network or protocol error"

    def check(self, initial):
        if initial in self.cache:
            return self.cache[initial]
        url, seen, redirected = initial, set(), False
        result = ("UNKNOWN", "redirect limit exceeded")
        for _ in range(_MAX_REDIRECTS + 1):
            if url in seen:
                result = ("UNKNOWN", "redirect loop")
                break
            seen.add(url)
            status, location, error = self.request(url, "HEAD")
            if status in (400, 403, 404, 405, 410, 501):
                status, location, error = self.request(url, "GET")
            if error:
                result = ("SKIPPED" if error == "non-public DNS answer" else "UNKNOWN", error)
                break
            if 200 <= status < 300:
                result = ("REDIRECTED" if redirected else "OK", f"HTTP {status}")
                break
            if status in (301, 302, 303, 307, 308):
                if not location:
                    result = ("UNKNOWN", "redirect without location")
                    break
                if any(ord(c) < 32 or ord(c) == 127 for c in location):
                    result = ("SKIPPED", "invalid redirect")
                    break
                try:
                    target = urljoin(url, location)
                except ValueError:
                    result = ("SKIPPED", "invalid redirect")
                    break
                target, error = _normalize(target)
                if error:
                    result = ("SKIPPED", "unsafe or invalid redirect: " + error)
                    break
                url, redirected = target, True
                continue
            if status in (404, 410):
                result = ("BROKEN", f"HTTP {status}")
            elif status in (401, 403, 429):
                result = ("BLOCKED", f"HTTP {status}")
            else:
                result = ("UNKNOWN", f"HTTP {status}")
            break
        self.cache[initial] = result
        return result


def check_external(data, enabled=False):
    """Return citation results with status, sanitized URL, and provenance detail.

    Network access is strictly opt-in. Unsafe URLs and redirects are skipped.
    Live checks have per-call request, redirect, DNS, and elapsed-time limits.
    """
    grouped = {}
    for raw, path in _citations(data):
        normalized, error = _normalize(raw)
        # Invalid inputs remain distinct without exposing query values or credentials.
        key = (normalized, None) if normalized else (raw, error)
        if key not in grouped:
            grouped[key] = [_safe_display(normalized or raw), error, [], normalized]
        grouped[key][2].append(path)
    checker = _Checker() if enabled else None
    results = []
    for display, error, paths, target in grouped.values():
        if not enabled:
            status, detail = "SKIPPED", error or "offline"
        elif error:
            status, detail = "SKIPPED", error
        else:
            # The real normalized URL is requested, but only its redacted display is reported.
            status, detail = checker.check(target)
        results.append((status, display, detail + "; provenance: " + ", ".join(paths)))
    return results
