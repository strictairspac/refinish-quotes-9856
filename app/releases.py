from app.errors import Conflict, Missing
from app.jsoncodec import integer, load
from app.inventory import change_number, snapshot_digest, snapshot_digest_stream
from app.policies import get
from app.postings import build


def active(db):
    row = db.execute("SELECT releases.* FROM releases JOIN live USING(generation)").fetchone()
    return dict(row) if row else None


def require_generation(db, expected):
    integer(expected, "expected_generation")
    current = active(db)
    observed = current["generation"] if current else 0
    if observed != expected:
        raise Conflict("Publication changed", details={"generation": observed})
    return current


def get_release(db, generation):
    integer(generation, "generation", 1)
    row = db.execute("SELECT * FROM releases WHERE generation=?", (generation,)).fetchone()
    if row is None:
        raise Missing("Release does not exist")
    return dict(row)


def all_releases(db):
    return [dict(row) for row in db.execute("SELECT * FROM releases ORDER BY generation DESC LIMIT 100")]


def materialized(db, generation):
    return [(row["document_id"], row["sequence"], load(row["body"])) for row in db.execute(
        "SELECT * FROM release_documents WHERE generation=? ORDER BY document_id", (generation,))]


def snapshot_rows(db, target):
    """Stream (id, sequence, canonical body) for the snapshot a publish would write.

    A target keeps the historical member scope but takes current values and current
    withdrawals, exactly like a rollback. Rows are ordered by id to match the digest.
    """
    if target is None:
        return db.execute("SELECT id, sequence, body FROM documents WHERE withdrawn=0 ORDER BY id")
    return db.execute(
        "SELECT d.id, d.sequence, d.body FROM release_documents AS rd "
        "JOIN documents AS d ON d.id=rd.document_id "
        "WHERE rd.generation=? AND d.withdrawn=0 ORDER BY d.id", (target,))


DIFF = """
INSERT INTO release_changes(event_no,generation,document_id,before_sequence,after_sequence,kind)
SELECT NULL, ?, document_id, before_sequence, after_sequence, kind
FROM (
    SELECT n.document_id, NULL AS before_sequence, n.sequence AS after_sequence, 'added' AS kind
    FROM release_documents AS n
    WHERE n.generation = ?
      AND NOT EXISTS (SELECT 1 FROM release_documents AS o
                      WHERE o.generation = ? AND o.document_id = n.document_id)
    UNION ALL
    SELECT o.document_id, o.sequence, NULL, 'removed'
    FROM release_documents AS o
    WHERE o.generation = ?
      AND NOT EXISTS (SELECT 1 FROM release_documents AS n
                      WHERE n.generation = ? AND n.document_id = o.document_id)
    UNION ALL
    SELECT n.document_id, o.sequence, n.sequence, 'updated'
    FROM release_documents AS n
    JOIN release_documents AS o ON o.generation = ? AND o.document_id = n.document_id
    WHERE n.generation = ? AND n.body != o.body
)
ORDER BY document_id
"""


def record_batch(db, generation, parent):
    """Freeze the net change set between the parent release and this generation.

    The comparison runs in SQL against stored canonical bodies, so a large snapshot is
    never duplicated in memory. Only real content changes count: a document rewritten
    to its previous body, or rewritten twice inside one batch, is one entry or none.
    Sequence numbers and draft traffic alone never make a document look changed.

    Each frozen entry receives a database-wide monotonic event number. Because every
    later batch writes higher numbers, a page cursor pinned to a ceiling can never
    drift into a concurrently published batch, even without repeating the generation.
    """
    db.execute("DELETE FROM release_changes WHERE generation=?", (generation,))
    parent = parent or 0  # A generation-0 parent has no release_documents rows.
    db.execute(DIFF, (generation, generation, parent, parent, generation, parent, generation))
    changed = db.execute("SELECT COUNT(*) FROM release_changes WHERE generation=?",
                         (generation,)).fetchone()[0]
    if changed == 0:
        # An empty batch still needs a unique, monotonic end marker so a carried
        # ceiling resolves back to this batch rather than a previously published one.
        db.execute("INSERT INTO release_changes(generation, document_id, kind) "
                   "VALUES (?, '', 'boundary')", (generation,))
    last_event = db.execute("SELECT COALESCE(MAX(event_no), 0) FROM release_changes "
                            "WHERE generation=?", (generation,)).fetchone()[0]
    db.execute("UPDATE releases SET changed=?, last_event=? WHERE generation=?",
               (changed, last_event, generation))
    return changed


def backfill_changes(db):
    """Rebuild per-release change sets, used when upgrading an older database."""
    for generation in [row[0] for row in db.execute(
            "SELECT generation FROM releases ORDER BY generation")]:
        release = get_release(db, generation)
        record_batch(db, generation, release["parent"])


def checked_snapshot(db, release):
    rows = materialized(db, release["generation"])
    if snapshot_digest(rows) != release["checksum"]:
        raise Conflict("Published snapshot does not match its checksum")
    return rows


def verify_snapshot(db, release):
    """Verify a stored snapshot's checksum without materializing every record."""
    digest_value = snapshot_digest_stream(
        (row["document_id"], row["sequence"], row["body"]) for row in db.execute(
            "SELECT document_id, sequence, body FROM release_documents "
            "WHERE generation=? ORDER BY document_id", (release["generation"],)))
    if digest_value != release["checksum"]:
        raise Conflict("Published snapshot does not match its checksum")
    return release


def publish(db, revision, expected, actor, reason="publish", target=None):
    previous = require_generation(db, expected)
    get(db, revision)
    if target is not None:
        # A rollback target must be an existing, intact release.
        verify_snapshot(db, get_release(db, target))
    source = snapshot_rows(db, target)
    signature = snapshot_digest_stream(
        (row["id"], row["sequence"], row["body"]) for row in source)
    high_water = change_number(db)
    if previous and reason == "publish" and all(
        previous[key] == value for key, value in
        (("checksum", signature), ("revision", revision), ("high_water", high_water))
    ):
        return previous
    generation = db.execute(
        "INSERT INTO releases(revision,parent,high_water,checksum,reason,actor) VALUES (?,?,?,?,?,?)",
        (revision, previous["generation"] if previous else None, high_water, signature, reason, actor)
    ).lastrowid
    # Copy the snapshot straight from its source table so record bodies are never
    # duplicated in Python memory for a large release.
    if target is None:
        db.execute(
            "INSERT INTO release_documents(generation,sequence,body, document_id) "
            "SELECT ?, sequence, body, id FROM documents WHERE withdrawn=0",
            (generation,))
    else:
        db.execute(
            "INSERT INTO release_documents(generation,sequence,body, document_id) "
            "SELECT ?, d.sequence, d.body, rd.document_id FROM release_documents AS rd "
            "JOIN documents AS d ON d.id=rd.document_id "
            "WHERE rd.generation=? AND d.withdrawn=0",
            (generation, target))
    record_batch(db, generation, previous["generation"] if previous else None)
    build(db, generation, previous["generation"] if previous else None)
    db.execute("INSERT INTO live VALUES (1,?) ON CONFLICT(singleton) DO UPDATE SET generation=excluded.generation",
               (generation,))
    return get_release(db, generation)


CHANGES_SQL = (
    "SELECT event_no, document_id, before_sequence, after_sequence, kind "
    "FROM release_changes WHERE generation=? AND event_no>? AND event_no<=? "
    "AND kind!='boundary' ORDER BY event_no LIMIT ?"
)


def _release_for_ceiling(db, ceiling):
    """Find the release whose frozen event range contains a carried cursor.

    Because every batch ends on a unique, strictly increasing event number (including
    an empty batch's end marker), a ceiling identifies exactly one batch even after
    later publications land. The same holds for a non-zero events cursor, so continuing
    a traversal from `after` alone also stays within the batch it started in.
    """
    if ceiling == 0:
        current = active(db)
        if current is not None and current["changed"] == 0:
            return current
        return None
    return db.execute(
        "SELECT * FROM releases WHERE last_event>=? AND last_event-changed<=? "
        "ORDER BY last_event LIMIT 1", (ceiling, ceiling)).fetchone()


def _resolve_release(db, generation, cursor, ceiling):
    if generation is not None:
        return get_release(db, generation)
    if ceiling is not None:
        release = _release_for_ceiling(db, integer(ceiling, "ceiling"))
        if release is None:
            raise Conflict("Change cursor does not belong to any release batch")
        return release
    if cursor:
        release = _release_for_ceiling(db, cursor)
        if release is not None:
            return release
    release = active(db)
    if release is None:
        raise Missing("Publish a catalog before reading a change batch")
    return release


def change_page(db, generation=None, after=0, ceiling=None, limit=25):
    """Page through the frozen net change set of one published batch.

    The batch is pinned to one publication generation. Without an explicit generation
    the first page uses the active release; once a caller carries a ceiling (or a
    non-zero cursor) back, that value resolves to its batch, so concurrent publishing
    cannot move a traversal into a different release.
    """
    cursor = integer(after, "after")
    limit = integer(limit, "limit", 1, 100)
    release = _resolve_release(db, generation, cursor, ceiling)
    total = release["changed"]
    last_event = release["last_event"]
    start = last_event - total
    ceiling = last_event if ceiling is None else integer(ceiling, "ceiling")
    if cursor == 0:
        cursor = start
    if not start <= cursor <= ceiling <= last_event:
        raise Conflict("Change cursor does not belong to this release")
    rows = db.execute(CHANGES_SQL, (release["generation"], cursor, ceiling, limit + 1)).fetchall()
    page = [{"change": row["event_no"], "id": row["document_id"],
             "sequence": row["after_sequence"] if row["after_sequence"] is not None
             else row["before_sequence"],
             "before_sequence": row["before_sequence"], "after_sequence": row["after_sequence"],
             "kind": row["kind"], "withdrawn": row["kind"] == "removed"} for row in rows[:limit]]
    return {"changes": page, "after": page[-1]["change"] if page else cursor,
            "ceiling": ceiling, "changed": total, "generation": release["generation"],
            "has_more": len(rows) > limit}


def changes_page(db, after=0, ceiling=None, limit=25, generation=None):
    return change_page(db, generation, after, ceiling, limit)
