"""Read-only HTTP reachability checks restricted to one loopback origin."""

import http.client
from urllib.parse import urlencode, urljoin, urlsplit, urlunsplit


_HOSTS = {"localhost": "127.0.0.1", "127.0.0.1": "127.0.0.1", "::1": "::1"}
_REDIRECTS = {301, 302, 303, 307, 308}
_TIMEOUT = 8


def validate_base_url(base_url):
    """Return a literal-loopback origin; raise ValueError for any other URL.

    Pin localhost to IPv4 to avoid DNS and hosts-file surprises. Paths,
    credentials, queries and fragments are not accepted on the base URL.
    """
    try:
        u = urlsplit(base_url)
        port = u.port
        if (u.scheme not in ("http", "https") or u.hostname not in _HOSTS
                or u.username is not None or u.password is not None
                or u.path not in ("", "/") or u.query or u.fragment
                or not u.netloc or u.netloc.endswith(":")):
            raise ValueError("invalid loopback origin")
        host = _HOSTS[u.hostname]
        authority = f"[{host}]" if ":" in host else host
        if port is not None:
            if not 1 <= port <= 65535:
                raise ValueError("invalid port")
            authority += f":{port}"
        return f"{u.scheme}://{authority}"
    except (TypeError, AttributeError, ValueError) as exc:
        raise ValueError("base_url must be an explicit http(s) loopback origin") from exc


def _same_origin(url, origin):
    try:
        u, b = urlsplit(url), urlsplit(origin)
        u_port = u.port if u.port is not None else (443 if u.scheme == "https" else 80)
        b_port = b.port if b.port is not None else (443 if b.scheme == "https" else 80)
        return (u.scheme == b.scheme and u.hostname == b.hostname
                and u_port == b_port
                and u.username is None and u.password is None)
    except ValueError:
        return False


def _http_check(origin, path):
    url = origin + path
    for _ in range(6):
        if not _same_origin(url, origin):
            return False, "redirect outside selected loopback origin blocked"
        u = urlsplit(url)
        conn = (http.client.HTTPSConnection if u.scheme == "https"
                else http.client.HTTPConnection)(u.hostname, u.port, timeout=_TIMEOUT)
        try:
            target = urlunsplit(("", "", u.path or "/", u.query, ""))
            conn.request("GET", target, headers={"Accept": "text/html"})
            response = conn.getresponse()
            status, location = response.status, response.getheader("Location")
        except (OSError, ValueError, http.client.HTTPException) as exc:
            return False, f"HTTP request failed: {exc}"
        finally:
            conn.close()
        if status in _REDIRECTS:
            if not location:
                return False, f"HTTP {status} without Location"
            try:
                url = urljoin(url, location)
            except ValueError:
                return False, "invalid redirect URL"
            continue
        return (True, f"HTTP {status}") if 200 <= status < 300 else (False, f"HTTP {status}")
    return False, "too many redirects"


def _route_specs(data):
    items = data.get("items") if isinstance(data, dict) else None
    cards = data.get("debateCards") if isinstance(data, dict) else None
    if not isinstance(items, list) or not isinstance(cards, list):
        return [], [("FAIL", "data", "items and debateCards must be arrays")]
    ids = {x.get("id") for x in items if isinstance(x, dict) and isinstance(x.get("id"), str)}
    checks, specs, seen = [], [("/", "home"), ("/?view=debate", "debate")], set()
    for card in cards:
        card_id = card.get("id") if isinstance(card, dict) else None
        if not isinstance(card_id, str) or not card_id:
            checks.append(("FAIL", "data", "debate card missing string id"))
        elif card_id in seen:
            checks.append(("FAIL", "data", f"duplicate debate card id: {card_id}"))
        else:
            seen.add(card_id)
            if card_id not in ids:
                checks.append(("FAIL", "data", f"debate card id not in items: {card_id}"))
            specs.append(("/?" + urlencode({"view": "debate", "card": card_id}), "debate card"))
    if not cards:
        checks.append(("FAIL", "data", "debateCards is empty"))
    if cards and not checks:
        checks.append(("PASS", "data", "all debate card ids resolve to items"))
    specs.extend([
        ("/?view=uncut", "uncut"),
        ("/?view=uncut&col=1", "uncut collector"),
        ("/?view=uncut&all=1", "uncut all"),
        ("/?view=shelves", "shelves"),
        ("/?view=countdown", "countdown"),
        ("/?tab=all&beyond=any", "beyond"),
        ("/?tab=all&max=30&family=10&santa=1", "filters"),
        ("/elf-bowling/", "bowling"),
    ])
    return specs, checks


def check_routes(base_url, data):
    """Return (status, category, detail) tuples for local HTTP reachability.

    Raises ValueError before networking for an invalid base URL. HTTP success
    is not proof of client-side rendering. Browser checks are deliberately
    skipped: request interception alone cannot confine all Chromium traffic.
    """
    origin = validate_base_url(base_url)
    specs, results = _route_specs(data)
    for path, _ in specs:
        ok, detail = _http_check(origin, path)
        results.append(("PASS" if ok else "FAIL", "http", f"{path}: {detail} (reachability only)"))
    if specs:
        results.extend([
            ("SKIPPED", "browser", "rendered routes and query state not verified; no OS-confined browser implementation"),
            ("SKIPPED", "backup", "synthetic saved/watched backup not verified; browser disabled"),
            ("SKIPPED", "analytics", "real analytics requests not verified; browser disabled"),
        ])
    return results
