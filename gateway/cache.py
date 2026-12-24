"""Exact-match answers, kept apart by tenant."""

import hashlib
import json
from collections import OrderedDict


def cache_key(request):
    """None if this request must get its own answer. Otherwise a hash of the tenant and all that shapes the answer."""
    if request.body.get("temperature") != 0:
        return None
    shapes_answer = {name: value for name, value in request.body.items() if name != "stream"}
    text = json.dumps([request.tenant, shapes_answer], sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()


class Cache:
    """Holds up to `size` answers for `ttl` seconds and drops the least recently used first."""

    def __init__(self, size=1000, ttl=300.0):
        self.size = size
        self.ttl = ttl
        self.items = OrderedDict()

    def get(self, key, now):
        if key not in self.items:
            return None
        stored_at, answer = self.items[key]
        if now - stored_at > self.ttl:
            del self.items[key]
            return None
        self.items.move_to_end(key)
        return answer

    def put(self, key, answer, now):
        self.items[key] = (now, answer)
        self.items.move_to_end(key)
        if len(self.items) > self.size:
            self.items.popitem(last=False)
