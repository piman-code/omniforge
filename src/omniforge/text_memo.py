"""Process-local memo for pure Markdown parses keyed by the exact text.

Note preparation, review and apply parse the same documents many times; the
results depend only on the text, so repeated parses reuse one result. The
cache is bounded by the characters it keeps and never stores failures.
"""
from collections import OrderedDict
import threading


class TextMemo:
    def __init__(self, limit_chars):
        self.limit = limit_chars
        self.items = OrderedDict()
        self.chars = 0
        self.lock = threading.Lock()

    def get(self, text, compute):
        with self.lock:
            value = self.items.get(text)
            if value is not None:
                self.items.move_to_end(text)
                return value
        value = tuple(compute(text))
        if len(text) > self.limit // 4:
            return value
        with self.lock:
            if text not in self.items:
                self.items[text] = value
                self.chars += len(text)
                while self.chars > self.limit:
                    old, _ = self.items.popitem(last=False)
                    self.chars -= len(old)
        return value
