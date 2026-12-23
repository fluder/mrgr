"""Okapi BM25 over a small set of texts (the team's tasks: id, title and description), in memory.

Words are lowercase letters/digits runs of two or more characters; a plain plural `s` is cut so
"queues" meets "queue". `similarity` divides a score by the score the query would get against
itself (about 1.0: the same words), so one threshold works for short and long queries alike."""
from __future__ import annotations

import math
import re
from collections import Counter

K1, B = 1.2, 0.75
_WORD = re.compile(r"[a-z0-9]+")


def tokens(text: str) -> list[str]:
    out = []
    for w in _WORD.findall((text or "").lower()):
        if len(w) < 2:
            continue
        if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        out.append(w)
    return out


class Bm25:
    def __init__(self, docs: dict[str, str]):
        """`docs`: key -> text."""
        self.tf = {key: Counter(tokens(text)) for key, text in docs.items()}
        self.len = {key: sum(c.values()) for key, c in self.tf.items()}
        self.avg = (sum(self.len.values()) / len(self.len)) if self.len else 0.0
        df: Counter = Counter()
        for c in self.tf.values():
            df.update(c.keys())
        n = len(self.tf)
        self.idf = {w: math.log(1 + (n - d + 0.5) / (d + 0.5)) for w, d in df.items()}

    def scores(self, query: str) -> dict[str, float]:
        """Key -> BM25 score of each text that has a word of the query."""
        out: dict[str, float] = {}
        for w in set(tokens(query)):
            idf = self.idf.get(w)
            if idf is None:
                continue
            for key, c in self.tf.items():
                f = c.get(w)
                if f:
                    norm = K1 * (1 - B + B * self.len[key] / (self.avg or 1))
                    out[key] = out.get(key, 0.0) + idf * f * (K1 + 1) / (f + norm)
        return out

    def similarity(self, query: str) -> dict[str, float]:
        """Key -> score divided by the query's score against itself (as if it were one of the texts)."""
        q = Counter(tokens(query))
        n = sum(q.values())
        norm = K1 * (1 - B + B * n / (self.avg or 1))
        top = sum(self.idf.get(w, math.log(1 + len(self.tf) + 0.5)) * f * (K1 + 1) / (f + norm)
                  for w, f in q.items())
        return {key: s / top for key, s in self.scores(query).items()} if top else {}
