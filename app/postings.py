from collections import Counter
from itertools import chain
import re
import unicodedata

from app.jsoncodec import load

TERM = re.compile(r"[^\W_]+", re.UNICODE)


def terms(value):
    normalized = unicodedata.normalize("NFKC", value).casefold()
    words = []
    for match in TERM.finditer(normalized):
        word = match.group()
        if any("\u3400" <= letter <= "\u9fff" for letter in word):
            words.extend(word)
            words.extend(a + b for a, b in zip(word, word[1:]))
        else:
            words.append(word[:60])
    return words


def surface(value):
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return list(chain.from_iterable(surface(element) for element in value[:100]))
    return []


def document_terms(record):
    # Only searchable surface fields are indexed. ACL, workflow state and metadata remain private.
    parts = {"text", "title", "name", "summary", "aliases", "tags", "keywords"}
    tokens = chain.from_iterable(terms(part) for key in sorted(parts & record.keys())
                                 for part in surface(record[key]))
    return Counter(token for token in tokens if token.strip())


def build(db, generation, previous):
    if previous is not None:
        db.execute(
            "INSERT INTO postings(generation,term,document_id,frequency) "
            "SELECT ?,p.term,p.document_id,p.frequency FROM postings AS p "
            "JOIN release_documents AS old ON old.generation=p.generation AND old.document_id=p.document_id "
            "JOIN release_documents AS new ON new.generation=? AND new.document_id=p.document_id "
            "AND old.sequence=new.sequence AND old.body=new.body WHERE p.generation=?",
            (generation, generation, previous),
        )
        pending = db.execute(
            "SELECT new.document_id, new.body FROM release_documents AS new "
            "WHERE new.generation=? AND NOT EXISTS ("
            "SELECT 1 FROM release_documents AS old "
            "WHERE old.generation=? AND old.document_id=new.document_id "
            "AND old.sequence=new.sequence AND old.body=new.body) "
            "ORDER BY new.document_id",
            (generation, previous))
    else:
        pending = db.execute(
            "SELECT document_id, body FROM release_documents WHERE generation=? "
            "ORDER BY document_id", (generation,))
    # Only documents whose indexed text may have changed are decoded, keeping a large
    # unchanged snapshot out of memory.
    db.executemany(
        "INSERT INTO postings VALUES (?,?,?,?)",
        ((generation, term, document_id, count)
         for document_id, body in ((row["document_id"], load(row["body"])) for row in pending)
         for term, count in document_terms(body).items()),
    )


def lookup(db, generation, query):
    vocabulary = sorted(set(terms(query)))[:48]
    if not vocabulary:
        return []
    placeholders = ",".join("?" for _ in vocabulary)
    return [row[0] for row in db.execute(
        f"SELECT document_id FROM postings WHERE generation=? AND term IN ({placeholders}) "
        "GROUP BY document_id ORDER BY COUNT(*) DESC, SUM(frequency) DESC, document_id LIMIT 250",
        (generation, *vocabulary))]
