"""
Delete a study completely: database rows, participants, sources and files.

Everything is removed in one database transaction, so a failure never leaves
a half-deleted study behind. Files are removed afterwards through the storage
service (POST /delete); if that is not reachable, from a local STORAGE_FOLDER.

What is removed:
- all results (organic, AI overview, AI sources/segments, chatbot, images),
  SERPs, scrapers, queries, questions/options, filters, ranges, settings links
- all answers and classifier results/indicators of the study
- participants who take part only in this study (with all their answers);
  participants of several studies lose the link and their survey answers for this study
- sources (scraped pages) no longer used by any other study, with their files
- screenshot/HTML files of SERPs and image results
Usage statistics (analytics_event) are kept, without the study reference.
If anything fails, the transaction is rolled back and the study stays unchanged.

Fast deletion relies on the foreign key indexes of migration 0003.
"""
import json
import logging
import os
import time

import requests
from sqlalchemy import bindparam, text

log = logging.getLogger(__name__)

# (table, column) pairs that point at study items; deleted before the items
_ITEM_REFS = [
    ("result", "result"), ("result_ai", "result_ai"), ("result_ai_source", "result_ai_source"),
    ("result_chatbot", "result_chatbot"), ("result_image", "result_image"),
]


def _sql(sql, *expanding):
    """text() with list parameters expanded to IN (...), works on PostgreSQL and SQLite."""
    stmt = text(sql)
    return stmt.bindparams(*[bindparam(name, expanding=True) for name in expanding]) if expanding else stmt


def _ids(conn, sql, *expanding, **params):
    return [r[0] for r in conn.execute(_sql(sql, *expanding), params)]


def delete_study_rows(conn, study_id):
    """
    Delete all database rows of a study inside the given connection/transaction.
    Returns (stats, files) where files are the storage file names to remove.
    """
    p = {"sid": study_id}
    run = lambda sql: conn.execute(text(sql), p).rowcount  # noqa: E731
    stats = {}

    # --- files and sources that belong to the study (collected before deleting) ---
    files = set(_ids(conn, "SELECT file_path FROM serp WHERE study = :sid AND file_path IS NOT NULL", **p))
    files |= set(_ids(conn, "SELECT file_path FROM result_image WHERE study = :sid AND file_path IS NOT NULL", **p))
    source_ids = set(_ids(conn, """
        SELECT rs.source FROM result_source rs JOIN result r ON r.id = rs.result WHERE r.study = :sid
        UNION SELECT source FROM result_ai_source WHERE study = :sid AND source IS NOT NULL
        UNION SELECT source FROM result_image WHERE study = :sid AND source IS NOT NULL""", **p))
    exclusive_participants = _ids(conn, """
        SELECT ps.participant FROM participant_study ps
        WHERE ps.study = :sid
          AND NOT EXISTS (SELECT 1 FROM participant_study o WHERE o.participant = ps.participant AND o.study <> :sid)""", **p)

    # --- answers and classifier output ---
    stats["answers"] = run("DELETE FROM answer WHERE study = :sid")
    for table in ("classifier_indicator", "classifier_result"):
        n = run(f"DELETE FROM {table} WHERE study = :sid")
        for item_table, col in _ITEM_REFS:
            n += run(f"DELETE FROM {table} WHERE {col} IN (SELECT id FROM {item_table} WHERE study = :sid)")
        stats[table] = n
    for item_table, col in _ITEM_REFS:  # answers stored without study id
        stats["answers"] += run(f"DELETE FROM answer WHERE {col} IN (SELECT id FROM {item_table} WHERE study = :sid)")
    stats["answers"] += run("DELETE FROM answer WHERE result_serp IN (SELECT id FROM serp WHERE study = :sid)")
    stats["answers"] += run("DELETE FROM answer WHERE question IN (SELECT id FROM question WHERE study = :sid)")

    # --- participants in other studies too: drop their survey answers for this study ---
    # pre/post_survey_answers are JSON objects keyed by study id
    stats["survey_answers_removed"] = 0
    key = str(study_id)
    for pid, pre, post in conn.execute(_sql("""
            SELECT p.id, p.pre_survey_answers, p.post_survey_answers FROM participant p
            JOIN participant_study ps ON ps.participant = p.id
            WHERE ps.study = :sid AND (p.pre_survey_answers IS NOT NULL OR p.post_survey_answers IS NOT NULL)"""), p).all():
        if pid in exclusive_participants:
            continue
        cleaned = {}
        for field, raw in (("pre_survey_answers", pre), ("post_survey_answers", post)):
            try:
                data = json.loads(raw) if raw else None
            except ValueError:
                continue
            if isinstance(data, dict) and key in data:
                data.pop(key)
                cleaned[field] = json.dumps(data) if data else None
        if cleaned:
            sets = ", ".join(f"{f} = :{f}" for f in cleaned)
            conn.execute(_sql(f"UPDATE participant SET {sets} WHERE id = :pid"), {**cleaned, "pid": pid})
            stats["survey_answers_removed"] += 1

    # --- participants who only belong to this study ---
    if exclusive_participants:
        pp = {"pids": list(exclusive_participants)}
        conn.execute(_sql("DELETE FROM answer WHERE participant IN :pids", "pids"), pp)
    stats["participant_links"] = run("DELETE FROM participant_study WHERE study = :sid")
    stats["participants"] = conn.execute(_sql("DELETE FROM participant WHERE id IN :pids", "pids"),
                                         {"pids": list(exclusive_participants)}).rowcount if exclusive_participants else 0

    # --- results and their children (children first) ---
    run("DELETE FROM question_result WHERE result IN (SELECT id FROM result WHERE study = :sid)"
        " OR question IN (SELECT id FROM question WHERE study = :sid)")
    run("DELETE FROM result_source WHERE result IN (SELECT id FROM result WHERE study = :sid)")
    run("DELETE FROM ai_segment_source WHERE segment_id IN (SELECT s.id FROM result_ai_segment s"
        " JOIN result_ai a ON a.id = s.result_ai WHERE a.study = :sid)"
        " OR source_id IN (SELECT id FROM result_ai_source WHERE study = :sid)")
    run("DELETE FROM result_ai_segment WHERE result_ai IN (SELECT id FROM result_ai WHERE study = :sid)")
    stats["ai_sources"] = run("DELETE FROM result_ai_source WHERE study = :sid")
    stats["ai_overviews"] = run("DELETE FROM result_ai WHERE study = :sid")
    stats["chatbot_results"] = run("DELETE FROM result_chatbot WHERE study = :sid")
    stats["image_results"] = run("DELETE FROM result_image WHERE study = :sid")
    stats["results"] = run("DELETE FROM result WHERE study = :sid")
    stats["serps"] = run("DELETE FROM serp WHERE study = :sid")
    run("DELETE FROM scraper WHERE study = :sid")
    stats["queries"] = run("DELETE FROM query WHERE study = :sid")

    # --- questions and settings ---
    run("DELETE FROM option WHERE question IN (SELECT id FROM question WHERE study = :sid)")
    stats["questions"] = run("DELETE FROM question WHERE study = :sid")
    for table in ("study_url_filter", "range_study", "study_resulttype", "classifier_study",
                  "searchengine_study", "study_user"):
        run(f"DELETE FROM {table} WHERE study = :sid")

    # --- sources no other study uses any more ---
    stats["sources"] = 0
    if source_ids:
        sp = {"ids": list(source_ids)}
        unused = _ids(conn, """
            SELECT s.id FROM source s WHERE s.id IN :ids
              AND NOT EXISTS (SELECT 1 FROM result_source rs WHERE rs.source = s.id)
              AND NOT EXISTS (SELECT 1 FROM result_ai_source a WHERE a.source = s.id)
              AND NOT EXISTS (SELECT 1 FROM result_image i WHERE i.source = s.id)""", "ids", **sp)
        if unused:
            up = {"ids": list(unused)}
            files |= set(_ids(conn, "SELECT file_path FROM source WHERE id IN :ids AND file_path IS NOT NULL", "ids", **up))
            stats["sources"] = conn.execute(_sql("DELETE FROM source WHERE id IN :ids", "ids"), up).rowcount

    # --- keep usage statistics, drop the study reference ---
    run("UPDATE analytics_event SET study = NULL WHERE study = :sid")
    stats["study"] = run("DELETE FROM study WHERE id = :sid")
    return stats, sorted(f for f in files if f)


def delete_files(filenames, storage_base_url="", api_key="", local_folder=""):
    """Remove files via the storage service, falling back to a local storage folder."""
    if not filenames:
        return 0
    if storage_base_url and api_key:
        try:
            removed = 0
            for i in range(0, len(filenames), 500):
                r = requests.post(storage_base_url.rstrip("/") + "/delete", json={"filenames": filenames[i:i + 500]},
                                  headers={"X-API-Key": api_key}, timeout=60)
                r.raise_for_status()
                removed += r.json().get("deleted", 0)
            return removed
        except Exception:
            log.exception("Storage service could not delete files; trying the local storage folder")
    removed = 0
    if local_folder and os.path.isdir(local_folder):
        base = os.path.realpath(local_folder)
        for name in filenames:
            path = os.path.realpath(os.path.join(base, os.path.basename(name)))
            if path.startswith(base + os.sep) and os.path.isfile(path):
                try:
                    os.remove(path)
                    removed += 1
                except OSError:
                    log.warning("Could not delete file %s", name)
    return removed


def delete_study_completely(app, db, study_id):
    """Delete a study and everything that belongs to it. Returns the statistics dict."""
    started = time.monotonic()
    with app.app_context():
        try:
            with db.engine.begin() as conn:  # one transaction: all or nothing
                stats, files = delete_study_rows(conn, study_id)
        except Exception:
            # the transaction was rolled back, so the study is unchanged
            log.exception("Deleting study %s failed; nothing was deleted", study_id)
            raise
        stats["files"] = delete_files(files, app.config.get("STORAGE_BASE_URL", ""),
                                      app.config.get("API_UPLOAD_KEY", ""), app.config.get("STORAGE_FOLDER", ""))
        stats["seconds"] = round(time.monotonic() - started, 2)
        log.info("Study %s deleted: %s", study_id, stats)
        return stats
