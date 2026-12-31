"""Finds the best passages: by meaning and by keyword, relevance check, then one combined ranking."""

import re

from . import config
from .db import connect
from .embeddings import embed

RRF_K = 60  # usual value for Reciprocal Rank Fusion
SHORT_PASSAGE = 300  # letters. A short passage, such as one article of a law, often makes sense only with the one beside it
MAX_NEIGHBORS = 2

# The Code of Conduct always says "consumer", but staff write "customer" or "client". Only for the keyword search.
SAME_MEANING = [
    {"customer", "client", "consumer"},
    {"staff", "employee"},
    {"photo", "photograph", "picture"},
    {"phone", "telephone", "call"},
    {"lend", "lender", "borrow", "funding"},
]

# <=> is the cosine distance, so 1 - distance is the similarity.
SEARCH = r"""
WITH question AS (
  SELECT %(vector)s::vector AS vector,
         -- Any word may match (|), because a whole question almost never matches word for word.
         -- The 1 in ts_rank below makes long passages count less, because they contain more words.
         replace(plainto_tsquery('english', %(text)s)::text, '&', '|')::tsquery AS words
),
active_passages AS (  -- not the documents in the trash, and not near-empty passages such as "ChokChey Finance Plc."
  SELECT p.* FROM passages p JOIN documents d ON d.id = p.document_id
  WHERE d.deleted_at IS NULL AND (
    length(p.content) >= 100
    -- Khmer and Korean words cannot be counted this way, so only a few letters count as near-empty.
    OR (p.content ~ '[\u1780-\u17ff\uac00-\ud7a3]' AND length(p.content) >= 10)
    -- At least 3 different words that are not in the file name. Short facts such as "KRW 1390" in a table stay.
    OR cardinality(ARRAY(
      SELECT unnest(tsvector_to_array(to_tsvector('english', p.content)))
      EXCEPT SELECT unnest(tsvector_to_array(to_tsvector('english', regexp_replace(d.file_name, '[._-]', ' ', 'g'))))
    )) >= 3
  )
),
by_meaning AS (
  SELECT p.id, row_number() OVER (ORDER BY p.embedding <=> q.vector, p.id) AS place
  FROM active_passages p, question q
  ORDER BY place LIMIT %(limit)s
),
by_keyword AS (
  SELECT p.id, row_number() OVER (ORDER BY ts_rank(p.keywords, q.words, 1) DESC, p.id) AS place
  FROM active_passages p, question q
  WHERE p.keywords @@ q.words
  ORDER BY place LIMIT %(limit)s
),
hits AS (
  SELECT id, m.place AS meaning_place, k.place AS keyword_place FROM by_meaning m FULL JOIN by_keyword k USING (id)
),
neighbors AS (  -- short passages just before or after a hit. They have no place in the two searches
  SELECT DISTINCT n.id FROM hits JOIN passages h USING (id)
  JOIN active_passages n ON n.document_id = h.document_id AND n.chunk_no IN (h.chunk_no - 1, h.chunk_no + 1)
  WHERE length(n.content) <= %(short)s AND n.id NOT IN (SELECT id FROM hits)
)
SELECT p.id, p.heading, p.content, p.page, p.sheet, p.chunk_no, d.id AS document_id, d.file_name,
       f.meaning_place, f.keyword_place,
       1 - (p.embedding <=> q.vector) AS similarity
FROM (SELECT * FROM hits UNION ALL SELECT id, NULL, NULL FROM neighbors) f
JOIN passages p USING (id)
JOIN documents d ON d.id = p.document_id
CROSS JOIN question q
"""


def candidates(question: str, english: str | None = None) -> list[dict]:
    """Up to 20 results from each search and their short neighbors, with the similarity of each one.

    english: the translation of a Khmer or Korean question. Both are searched, because the translation can be wrong.
    """
    found = _candidates(question)
    if not english:
        return found
    together = {p["id"]: p for p in found}
    for passage in _candidates(english):
        same = together.setdefault(passage["id"], passage)
        for place in ("meaning_place", "keyword_place"):
            same[place] = min((p[place] for p in (same, passage) if p[place]), default=None)
        same["similarity"] = max(same["similarity"], passage["similarity"])
    return list(together.values())


def _with_same_meaning(question: str) -> str:
    words = {word.removesuffix("s") for word in re.findall(r"[a-z]+", question.lower())}
    more = sorted(word for group in SAME_MEANING if group & words for word in group - words)
    return " ".join([question, *more])


def _candidates(question: str) -> list[dict]:
    values = {"vector": embed(question), "text": _with_same_meaning(question), "limit": config.RESULTS_PER_SEARCH, "short": SHORT_PASSAGE}
    with connect() as db:
        return db.execute(SEARCH, values).fetchall()


def best(found: list[dict], cutoff: float | None = None) -> list[dict]:
    """The relevance check uses the similarity and comes first. Then the best 5 of the combined ranking (PASSAGES_TO_MODEL).

    The 1st passage of each search is added when it is not in the best 5, so there are 7 at most. The combined ranking
    alone can lose it, because it prefers passages that are average in both searches.

    At the end come the 2 closest short passages from just before or after a chosen short passage, so there are 9 at most.

    The closest passage comes first, because the small model trusts the first passages most: it answered "No" to gifts
    from a law about land, although the Code of Conduct was closer to the question.
    """
    cutoff = config.RELEVANCE_CUTOFF if cutoff is None else cutoff
    relevant = [p for p in found if p["similarity"] >= cutoff]
    for passage in relevant:
        places = [passage["meaning_place"], passage["keyword_place"]]
        passage["score"] = sum(1 / (RRF_K + place) for place in places if place)
    relevant.sort(key=lambda p: (-p["score"], -p["similarity"]))
    chosen = [p for p in relevant if p["score"]][: config.PASSAGES_TO_MODEL]
    first = [p for p in relevant if p["meaning_place"] == 1 or p["keyword_place"] == 1]
    chosen += [p for p in first if p not in chosen]
    chosen += _neighbors(chosen, relevant)
    return sorted(chosen, key=lambda p: (_is_chart(p), -p["similarity"]))


def _is_chart(passage: dict) -> bool:
    """Loose numbers from a chart: axis labels and values of several years, without the link between them.

    The model took "$55.0M" from an axis as the loans of 2025, so they come last.
    """
    lines = [line for line in passage["content"].split("\n") if line.strip()]
    numbers = sum(bool(re.fullmatch(r"[$€]?[\d.,]+\s*[%MK]?", line.strip())) for line in lines)
    return passage["heading"] == "Text in a picture" and numbers > len(lines) / 2


def _neighbors(chosen: list[dict], relevant: list[dict]) -> list[dict]:
    """For example Article 4 with the number, when only Article 5 ("as stated in the Article 4 above") was chosen.

    They need a higher similarity than the hits: most short passages are only names or titles, which confuse the model.
    """
    beside = {
        (p["document_id"], p["chunk_no"] + step) for p in chosen if len(p["content"]) <= SHORT_PASSAGE for step in (-1, 1)
    }
    found = [
        p for p in relevant
        if p not in chosen and p["similarity"] >= config.GENERAL_FIRST_BELOW and len(p["content"]) <= SHORT_PASSAGE and (p["document_id"], p["chunk_no"]) in beside
    ]  # fmt: skip
    return sorted(found, key=lambda p: -p["similarity"])[:MAX_NEIGHBORS]


def looks_general(question: str, found: list[dict]) -> bool:
    """True when no passage is close to the question, such as "What is Java?".

    Questions with a number (a form code) or in another alphabet score low even when the documents have the answer.
    """
    if re.search(r"\d|[^\x00-\u024f\u2000-\u206f]", question):
        return False
    return max((p["similarity"] for p in found), default=0) < config.GENERAL_FIRST_BELOW


def search(question: str) -> list[dict]:
    return best(candidates(question))
