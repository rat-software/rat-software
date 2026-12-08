"""
Waves of a repeated data collection.

A study can hold the same search queries collected several times (every week, every day ...): each collection
is a wave (study_wave, column wave of results, SERPs, AI answers and their sources, chatbot answers, images).
Studies with one collection have wave 1 only and look as before.

- current_wave(): the wave new uploads go into unless the researcher starts a new one
- file_overlap(): how much of an upload is already in a wave: a file whose results are mostly there is a new
  collection of the same search queries (import preview: "start wave n+1"), not more parts of the same one
- ensure_wave(): the study_wave row of a wave
- wave_summary() / compare_waves(): what the analysis dashboard and the export show about the waves
"""
from datetime import datetime

import pandas as pd
from sqlalchemy import func

from .. import db
from ..models import Result, ResultAi, ResultAiSource, ResultSource, Serp, Source, StudyWave

OWN_DATA_MARK = ' (own data)'
NEW_WAVE_OVERLAP = 0.5      # share of a file's results already in the current wave from which a new wave is suggested


def engine_key(row, is_zip):
    """Engine, country and language of an upload row as the import stores them (column engine_text)."""
    key = '_'.join(str(row.get(k)).strip() for k in ('engine', 'country', 'lang')
                   if pd.notna(row.get(k)) and str(row.get(k)).strip()).lower()
    return key if is_zip else (key + OWN_DATA_MARK).strip()


def waves_of(study):
    """Numbers of the waves that have results, in order (at least [1] for a study with results)."""
    numbers = {n for (n,) in db.session.query(Result.wave).filter(Result.study_id == study.id).distinct()}
    numbers |= {n for (n,) in db.session.query(ResultAi.wave).filter(ResultAi.study_id == study.id).distinct()}
    numbers |= {w.number for w in StudyWave.query.filter_by(study_id=study.id)}
    return sorted(n for n in numbers if n)


def current_wave(study):
    """The newest wave (1 for a study without results)."""
    numbers = waves_of(study)
    return numbers[-1] if numbers else 1


def has_results(study):
    return db.session.query(Result.id).filter(Result.study_id == study.id).first() is not None or \
        db.session.query(ResultAi.id).filter(ResultAi.study_id == study.id).first() is not None


def file_overlap(study, df, is_zip, wave):
    """
    (results of the file already in the wave, results of the file): organic results by search query, engine and
    rank, AI answers by search query and engine, the keys the import uses to skip what is already there.
    """
    if df is None or 'query' not in df.columns or 'type' not in df.columns:
        return 0, 0
    types = df['type'].astype(str).str.lower()
    organic = df[types == 'organic']
    ai = df[types.str.contains('ai') & types.str.contains('overview')]
    have_r = {(q, e, p) for q, e, p in db.session.query(Result.query_id, Result.engine_text, Result.position)
              .filter(Result.study_id == study.id, Result.wave == wave)}
    have_ai = {(q, e) for q, e in db.session.query(ResultAi.query_id, ResultAi.engine_text)
               .filter(ResultAi.study_id == study.id, ResultAi.wave == wave)}
    from ..models import Query
    queries = {q.query: q.id for q in db.session.query(Query).filter_by(study_id=study.id)}
    total = hits = 0
    for _, row in organic.iterrows():
        total += 1
        rank = int(row['rank']) if 'rank' in row and pd.notna(row['rank']) else 0
        if (queries.get(row['query']), engine_key(row, is_zip), rank) in have_r:
            hits += 1
    for _, row in ai.iterrows():
        total += 1
        if (queries.get(row['query']), engine_key(row, is_zip)) in have_ai:
            hits += 1
    return hits, total


def ensure_wave(study, number, collected_at=None):
    """The study_wave row of a wave (wave 1 of an older study: dated by its first result)."""
    wave = StudyWave.query.filter_by(study_id=study.id, number=number).first()
    if wave is None:
        created = None
        if number == 1:
            created = db.session.query(func.min(Result.created_at)).filter(Result.study_id == study.id).scalar()
        wave = StudyWave(study_id=study.id, number=number, created_at=created or datetime.now())
        db.session.add(wave)
        db.session.flush()
    if collected_at and not wave.collected_at:
        wave.collected_at = collected_at
    return wave


def collected_at_of(collection):
    """Start of the collection from the extension's manifest (repeat runs: collection.run.started_at), or None."""
    run = (collection or {}).get('run') if isinstance(collection, dict) else None
    value = run.get('started_at') if isinstance(run, dict) else None
    if not value:
        return None
    try:
        when = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except ValueError:
        return None
    return when.replace(tzinfo=None) if when.tzinfo is None else when.astimezone().replace(tzinfo=None)


def wave_summary(study):
    """[{number, created_at, collected_at, queries, organic, ai, ai_sources, pages_saved}] per wave."""
    rows = {w.number: w for w in StudyWave.query.filter_by(study_id=study.id)}
    out = []
    for n in waves_of(study):
        def count(model, *extra):
            return db.session.query(func.count(model.id)).filter(model.study_id == study.id, model.wave == n,
                                                                    *extra).scalar() or 0
        saved = db.session.query(func.count(Result.id)).join(ResultSource, ResultSource.result_id == Result.id) \
            .join(Source, Source.id == ResultSource.source_id) \
            .filter(Result.study_id == study.id, Result.wave == n, Source.progress == 1).scalar() or 0
        queries = db.session.query(func.count(func.distinct(Result.query_id))) \
            .filter(Result.study_id == study.id, Result.wave == n).scalar() or 0
        w = rows.get(n)
        out.append({'number': n, 'created_at': w.created_at if w else None, 'collected_at': w.collected_at if w else None,
                    'queries': queries, 'organic': count(Result), 'ai': count(ResultAi),
                    'ai_sources': count(ResultAiSource), 'serps': count(Serp), 'pages_saved': saved})
    return out


def _jaccard(a, b):
    return (len(a & b) / len(a | b)) if (a or b) else 1.0


def compare_waves(study, before, after, top=10):
    """
    Changes from wave ``before`` to wave ``after``, per search query and engine: the top ``top`` organic URLs
    (same, new, dropped, overlap), whether the AI answer changed, and the overlap of its sources.
    Returns {'pairs': [...], 'organic_overlap', 'new_urls', 'dropped_urls', 'ai_compared', 'ai_changed',
    'source_overlap'} (overlaps as shares 0-1, None without data).
    """
    from ..models import Query
    names = {q.id: q.query for q in db.session.query(Query).filter_by(study_id=study.id)}

    def organic(wave):
        out = {}
        for q, e, url, pos in db.session.query(Result.query_id, Result.engine_text, Result.normalized_url, Result.position) \
                .filter(Result.study_id == study.id, Result.wave == wave, Result.position <= top):
            out.setdefault((q, e), set()).add(url)
        return out

    def ai(wave):
        out = {}
        for a in ResultAi.query.filter(ResultAi.study_id == study.id, ResultAi.wave == wave):
            srcs = {s.url for s in a.sources} if hasattr(a, 'sources') else set()
            out[(a.query_id, a.engine_text)] = (' '.join((a.answer or '').split()), srcs)
        return out

    o1, o2, a1, a2 = organic(before), organic(after), ai(before), ai(after)
    pairs, overlaps, src_overlaps = [], [], []
    new_total = dropped_total = ai_compared = ai_changed = 0
    for key in sorted(set(o1) | set(o2) | set(a1) | set(a2), key=lambda k: (names.get(k[0], ''), k[1] or '')):
        u1, u2 = o1.get(key, set()), o2.get(key, set())
        row = {'query': names.get(key[0], ''), 'engine': key[1], 'organic_overlap': None, 'new': 0, 'dropped': 0,
               'ai_changed': None, 'source_overlap': None}
        if u1 and u2:
            row['organic_overlap'] = _jaccard(u1, u2)
            row['new'], row['dropped'] = len(u2 - u1), len(u1 - u2)
            overlaps.append(row['organic_overlap'])
            new_total += row['new']
            dropped_total += row['dropped']
        if key in a1 and key in a2:
            ai_compared += 1
            row['ai_changed'] = a1[key][0] != a2[key][0]
            ai_changed += row['ai_changed']
            if a1[key][1] or a2[key][1]:
                row['source_overlap'] = _jaccard(a1[key][1], a2[key][1])
                src_overlaps.append(row['source_overlap'])
        pairs.append(row)
    mean = lambda xs: (sum(xs) / len(xs)) if xs else None   # noqa: E731
    return {'before': before, 'after': after, 'pairs': pairs, 'organic_overlap': mean(overlaps),
            'new_urls': new_total, 'dropped_urls': dropped_total, 'ai_compared': ai_compared,
            'ai_changed': ai_changed, 'source_overlap': mean(src_overlaps)}
