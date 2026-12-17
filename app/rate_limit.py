"""Bound paid API traffic in the single-process demo service."""
from collections import OrderedDict, deque
from time import monotonic


class RateLimit:
    def __init__(self, limit=40, clients=2048):
        self.limit = limit
        self.clients = clients
        self.calls = OrderedDict()

    def allow(self, client, now=None):
        now = monotonic() if now is None else now
        queue = self.calls.setdefault(client, deque())
        self.calls.move_to_end(client)
        if len(self.calls) > self.clients:
            self.calls.popitem(last=False)
        while queue and queue[0] <= now - 60:
            queue.popleft()
        if len(queue) >= self.limit:
            return False
        queue.append(now)
        return True
