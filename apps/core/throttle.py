"""Brakes against guessing: a count per key, with a window. A wrong password on a sharing link and requests to a public page count
against the visitor's address, and when the count is over the limit the next try is refused until the window has passed, even with
the right password.

Each count is stored with the moment its window ends, and every write keeps that moment: Django's file cache would otherwise reset
the lifetime to its 5-minute default on each increment (found by the second reviewer, Khattab Test 2026-12-04). An IPv6 visitor
counts per /64 network, the block one machine gets, so changing addresses inside it does not reset the brake."""
import ipaddress
import time

from django.core.cache import caches

from apps.audit.log import client_ip


def _key(kind, *parts):
    return 'throttle:' + kind + ':' + ':'.join(str(p).lower() for p in parts)


def key(kind, *parts):
    return _key(kind, *parts)


def _cache():
    return caches['counters']          # shared by every worker process (settings.CACHES)


def address(request) -> str:
    """The visitor's address as a brake counts it: an IPv4 address, or the /64 network of an IPv6 one."""
    ip = client_ip(request) or 'none'
    try:
        parsed = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    if parsed.version == 6:
        return str(ipaddress.ip_network(f'{parsed}/64', strict=False))
    return str(parsed)


def _read(key, now):
    data = _cache().get(key)
    if isinstance(data, tuple) and len(data) == 2 and data[1] > now:
        return data
    return None


def count(key) -> int:
    data = _read(key, time.time())
    return data[0] if data else 0


def hit(key, window) -> int:
    """Count one try; the window starts at the first try and is never stretched or shortened by later ones."""
    now = time.time()
    data = _read(key, now) or (0, now + window)
    data = (data[0] + 1, data[1])
    _cache().set(key, data, timeout=max(1, int(data[1] - now) + 1))
    return data[0]


def clear(key):
    _cache().delete(key)


def over(request, kind, limit_window) -> bool:
    """Count one try of `kind` from this address; True when it is over the limit."""
    limit, window = limit_window
    return hit(_key(kind, address(request)), window) > limit
