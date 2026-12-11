"""
Methods record and codebook for the export (methods.md, codebook.csv in the export ZIP).

methods.md   what a methods section needs: how the data were collected (search engines, queries,
             period, capture), the assessment design (result types, limits, questions), participants
             (panel, exclusions, time per result), agreement and the automatic classification (incl.
             the full LLM prompts). Written for researchers, to copy from and adapt.
codebook     one row per column of every exported sheet with its meaning.
"""
import json
from collections import Counter
from datetime import datetime
from urllib.parse import urlsplit

from sqlalchemy import func, or_

from .. import db
from ..models import (Answer, ClassifierResult, Query, RangeStudy, Result, ResultAi, ResultAiSource, ResultChatbot,
                      ResultImage, ResultSource, Serp, Source)

MODES = {'human': 'human assessment', 'hybrid': 'automatic classification and human assessment',
         'algorithmic': 'automatic classification', 'unselected': 'not chosen'}


def _period(study_id):
    lo, hi = None, None
    for model in (Result, Serp, ResultAi, ResultImage):
        a, b = db.session.query(func.min(model.created_at), func.max(model.created_at)).filter(model.study_id == study_id).one()
        lo = a if lo is None or (a and a < lo) else lo
        hi = b if hi is None or (b and b > hi) else hi
    return lo, hi


def _workload_sentence(study):
    ranges = [(r.range_start, r.range_end) for r in db.session.query(RangeStudy).filter_by(study=study.id)]
    which = []
    if study.result_count:
        which.append(f'the top {study.result_count} results')
    if ranges:
        which.append('results at rank ' + ', '.join(f'{a}-{b}' for a, b in ranges))
    results = ' and only '.join(which) if which else 'all results'
    if study.group_by_query:
        q = study.max_queries_per_participant if study.limit_by_query and (study.max_queries_per_participant or 0) > 0 else None
        text = (f"Each participant was given {q} search {'query' if q == 1 else 'queries'}" if q else
                'Each participant was given every search query') + f', one after the other, and assessed {results} of each'
    else:
        text = f'Each participant assessed {results}, mixed from all search queries'
    if study.limit_per_participant and (study.max_results_per_participant or 0) > 0:
        text += f', at most {study.max_results_per_participant} results in total'
    if (study.ratings_per_item or 0) > 0:
        text += f'; each result was given to {study.ratings_per_item} participants'
    return text + '.'


def methods_markdown(study):
    from .agreement import llm_agreement, question_agreement
    from .quality import participant_quality
    out = [f'# Methods record: {study.name}', '',
           f'Study {study.id}, exported {datetime.now():%Y-%m-%d %H:%M} from RAT (Result Assessment Tool). '
           'Generated from the study settings and data; check and adapt it before you use it in a paper.', '',
           f'Workflow: {MODES.get(study.study_mode or "unselected", study.study_mode)}.',
           'Devices: every result page was saved in the version of the device the result was found with '
           '(results of phone searches as phone pages: 412 px wide, Android user agent; desktop results as desktop '
           'pages: 1280 px wide). Participants took part on a computer or tablet; phones were not admitted (shorter '
           'screen side below 600 px) and saw the phone pages phone-sized.',
           '']

    # data collection
    engines = sorted({e for (e,) in db.session.query(Result.engine_text).filter(Result.study_id == study.id).distinct() if e}
                     | {e for (e,) in db.session.query(Serp.engine_text).filter(Serp.study_id == study.id).distinct() if e})
    n_queries = db.session.query(func.count(Query.id)).filter(Query.study_id == study.id).scalar()
    counts = {label: db.session.query(func.count(m.id)).filter(m.study_id == study.id).scalar()
              for label, m in (('organic results', Result), ('search result pages', Serp), ('AI overviews', ResultAi),
                               ('AI sources', ResultAiSource), ('chatbot answers', ResultChatbot), ('image results', ResultImage))}
    lo, hi = _period(study.id)
    out += ['## Data collection', '',
            f'- Search queries: {n_queries}',
            f'- Search engines: {", ".join(engines) or "none recorded"}',
            '- Collected: ' + (', '.join(f'{n} {label}' for label, n in counts.items() if n) or 'nothing yet')]
    if lo:
        out.append(f'- Period of collection: {lo:%Y-%m-%d} to {hi:%Y-%m-%d}')
    capture = Counter(dict(db.session.query(Source.capture_status, func.count(Source.id))
                           .join(ResultSource, ResultSource.source_id == Source.id)
                           .join(Result, ResultSource.result_id == Result.id)
                           .filter(Result.study_id == study.id).group_by(Source.capture_status).all()))
    if capture:
        out.append('- Pages of the results saved: ' + ', '.join(f'{n} {status or "unknown"}' for status, n in capture.most_common()))
        out.append('- Saving the pages: RAT opened each page in Chrome, clicked "accept" in cookie and consent banners '
                   '(the pages show the state after consent, e.g. with advertising), hid banners that were left, and '
                   'saved a full-page screenshot and the HTML. Pages saved as HTML only (no screenshot) were not shown '
                   'to participants; classifiers used their HTML.')
        from .page_retention import strip_days
        if strip_days() is not None:
            out.append(f'- Screenshots of pages only classifiers used were removed {strip_days()} days after saving '
                       '(the HTML the classifiers used was kept).')
    own = [e for e in engines if e.endswith(' (own data)')]
    if own:
        n_own = sum(db.session.query(func.count(m.id)).filter(m.study_id == study.id, m.engine_text.like('% (own data)')).scalar()
                    for m in (Result, ResultAi, ResultAiSource, ResultImage))
        out.append(f'- Own data: {n_own} item(s) were imported by the researchers from a CSV file, not collected with '
                   'the RAT browser extension (marked "(own data)" in the search engine column). Describe their source; '
                   'if participants were shown made-up content (e.g. texts presented as AI answers), describe the '
                   'deception and the debriefing.')
    if study.collection_settings:
        from .extension import describe_collection
        try:
            entries = json.loads(study.collection_settings)
        except ValueError:
            entries = []
        for entry in entries:
            out.append('- Collection with the RAT browser extension'
                       + (f" ({entry.get('uploads', 1)} upload(s))" if len(entries) > 1 else '') + ': '
                       + describe_collection(entry) + '.')
    from .waves import wave_summary
    waves = wave_summary(study)
    if len(waves) > 1:
        def when(w):
            t = w['collected_at'] or w['created_at']
            return f"{t:%Y-%m-%d %H:%M}" + ('' if w['collected_at'] else ' (upload)') if t else 'unknown'
        out.append(f'- Repeated collection in {len(waves)} waves (the same search queries collected again; column "Wave" '
                   'in the result sheets): ' + '; '.join(f"wave {w['number']}: {when(w)}, {w['organic']} organic results, "
                                                       f"{w['ai']} AI answers" for w in waves) + '.')
    if study.live_link_mode:
        out.append('- Live link mode: participants assessed the live web pages (no saved copies).')
    out.append('')

    # assessment design
    if study.study_mode in ('human', 'hybrid') or study.questions:
        types = study.assessable_result_types_text or 'none chosen'
        out += ['## Assessment design', '', f'- Result types assessed: {types}', f'- {_workload_sentence(study)}']
        if study.global_duplicate_filtering:
            out.append('- The same URL was assessed only once per participant across all search queries.')
        if study.assess_failed:
            out.append('- Results whose page could not be saved were assessed on the live website.')
        shown = dict(db.session.query(Answer.shown_device, func.count(Answer.id)).filter(
            Answer.study_id == study.id, Answer.status == 1, Answer.shown_device.isnot(None))
            .group_by(Answer.shown_device).all())
        saved, live = shown.get('desktop', 0) + shown.get('mobile', 0), shown.get('live', 0)
        if saved or live:
            out.append(f'- Web pages shown to participants: a saved copy in {saved} answer(s), the live website in '
                       f'{live} answer(s) (export column "Page Shown").')
        out += ['', '### Questions', '']
        for q in sorted(study.questions, key=lambda q: (q.position or 0, q.id)):
            options = ', '.join(o.label or o.value for o in sorted(q.options, key=lambda o: o.position or 0)
                                if o.label not in ('start', 'stop', 'step', 'start_text', 'stop_text'))
            qtype = q.questiontype.name if q.questiontype else ''
            out.append(f'{q.position or ""}. {q.title} ({qtype}{": " + options if options else ""})')
        out.append('')

        # participants
        participants = list(study.participants)
        if participants:
            active = {pid for (pid,) in db.session.query(Answer.participant_id).filter(
                Answer.study_id == study.id, Answer.status == 1).distinct()}
            excluded = [p for p in participants if p.excluded]
            panels = Counter(p.external_source for p in participants if p.external_source)
            _, median_time = participant_quality(study)
            out += ['## Participants', '', f'- Joined: {len(participants)}; gave at least one assessment: {len(active)}']
            if study.consent_text:
                out.append(f'- Consent: participants agreed to a consent text before taking part '
                           f'({sum(1 for p in participants if p.consent_at)} agreed).')
            if panels:
                out.append('- Recruited via: ' + ', '.join(f'{src} ({n})' for src, n in panels.items()))
            if excluded:
                reasons = Counter((p.exclusion_reason or 'no reason given') for p in excluded)
                out.append(f'- Excluded by the researchers: {len(excluded)} (' +
                           '; '.join(f'{r}: {n}' for r, n in reasons.items()) + ')')
            widths = [p.screen_width for p in participants if p.screen_width]
            if widths:
                small = sum(1 for w in widths if w < 768)
                out.append(f'- Screen width known for {len(widths)} participant(s); {small} of them used a phone-sized '
                           'screen (narrower than 768 px).')
            if median_time:
                out.append(f'- Typical time per result (median of the participants\' medians): {median_time} s')
            out.append('')
            agreement = [r for r in question_agreement(study) if r['alpha'] is not None]
            if agreement:
                out += ['## Agreement', '']
                out += [f"- {r['question']}: Krippendorff's alpha ({r['metric']}) = {r['alpha']:.2f} "
                        f"over {r['items']} results with {r['ratings']} ratings ({r['reading']})" for r in agreement]
                out += [f"- LLM task {r['task']} ({r['field']}) vs. participants' majority for \"{r['question']}\": "
                        f"{round(r['percent'] * 100)} % same code, alpha = {r['alpha'] if r['alpha'] is not None else 'n/a'} "
                        f"over {r['items']} results" for r in llm_agreement(study)]
                out.append('')

    # classification
    classifiers = [c for c in study.classifier if c.name != 'universal_llm']
    try:
        tasks = [t for t in json.loads(study.llm_classifiers_json or '[]') if t.get('active', True)]
    except ValueError:
        tasks = []
    if classifiers or tasks:
        out += ['## Automatic classification', '']
        for c in classifiers:
            versions = sorted({v for (v,) in db.session.query(ClassifierResult.version).filter(
                ClassifierResult.classifier_id == c.id,
                or_(ClassifierResult.study_id == study.id,
                    ClassifierResult.result_id.in_(db.session.query(Result.id).filter(Result.study_id == study.id)))
            ).distinct() if v})
            out.append(f'- {c.display_name or c.name}' + (f' (version {", ".join(versions)})' if versions else ''))
        for t in tasks:
            host = urlsplit(t.get('base_url') or '').netloc or 'local'
            out += ['', f"### LLM task: {t.get('display_name')}", '',
                    f"- Model: {t.get('model')} via {host}; applied to: {t.get('target_type', 'all')}; "
                    f"{'page HTML (links, images, structure; without scripts, styles and head)' if t.get('input_format') == 'html' else 'page text'} "
                    f"cut to {t.get('max_context', 3000)} characters; answer length up to "
                    f"{t.get('max_tokens', 250)} tokens; temperature 0.1",
                    '- Role prompt:', '', '```', (t.get('system_prompt') or '(none)').strip(), '```', '',
                    '- Prompt ({query} = the search query; the page ' + ('HTML follows after "HTML:"):'
                      if t.get('input_format') == 'html' else 'text follows after "Text:"):'), '', '```',
                    (t.get('prompt') or '').strip(), '```']
        out.append('')
    return '\n'.join(out) + '\n'


# --- codebook ------------------------------------------------------------------------------------------

DESCRIPTIONS = {
    'Query ID': 'Id of the search query in RAT.', 'Keyword (Query)': 'The search query.',
    'Source Type': 'Kind of item (search result, SERP, AI overview, chatbot, image).',
    'Search Engine': 'Search engine (and settings) the item comes from.', 'Source Title': 'Title of the result.',
    'Source Position': 'Rank of the result on the search result page.', 'SERP Page': 'Number of the search result page.',
    'Source Domain': 'Domain of the result.', 'Source URL': 'URL of the result.', 'Source ID': 'Id of the item in RAT.',
    'Participant Name': 'Name of the participant in RAT (pseudonym, e.g. user12).',
    'Panel ID': 'Id of the participant in the panel (e.g. Prolific), if they came via a panel link.',
    'Participant Excluded': '1 = the researchers excluded this participant (see sheet Participants).',
    'Question': 'Question text.', 'Question Position': 'Order of the question.', 'Question Type': 'Answer format.',
    'Answer': 'The answer (label of the chosen option, number or text).',
    'Answer Value': 'The stored value of the answer (value of the chosen option; multiple choice: values joined by commas; slider number or text).',
    'Status Code': '0 = assigned, not answered; 1 = answered; 2 = skipped.', 'Timestamp': 'Time of the answer.',
    'Search Device': 'Device of the search the item was found with: desktop or mobile (extension engine "... (mobile)").',
    'Page Version': 'Version of the saved web page: desktop or mobile, the device of the search. Classifiers read '
                    'this version and participants see it.',
    'Page Shown': 'saved copy = the page as RAT saved it after the upload (when: column Page Saved At in the sheets '
                  'Search Results and AI Overview Sources); live website = the website as it '
                  'was when the participant opened it (Live Link mode, or a page that could not be saved); '
                  'empty = no web page (AI answer, chatbot, SERP) or answered before RAT recorded it.',
    'Page Saved At': 'When RAT saved the web page of the result (screenshot and HTML); empty = not saved. Always after '
                     'the upload: a page saved for an earlier upload is not reused, so in a repeated study every wave '
                     'has pages of its own time.',
    'Participant ID': 'Id of the participant in RAT.', 'Panel': 'Panel the participant came from.',
    'Link Parameters': 'All parameters of the invitation link (JSON).', 'Joined': 'Time the participant joined.',
    'Consent Given': 'Time the participant agreed to the consent text (empty: no consent step or not agreed).',
    'Unit': 'What the counts refer to: search queries or results.', 'Finished': 'Finished queries or results.',
    'Skipped': 'Skipped results.', 'Open': 'Still to do.',
    'Seconds per Result (median)': 'Median seconds between two finished results.',
    'Same Answer Share (max)': 'Highest share of one answer in a choice question.',
    'Quality Hints': 'fast = much faster than the other participants; same answer = almost always the same answer.',
    'Excluded': '1 = excluded by the researchers.', 'Exclusion Reason': 'Reason given when excluding.',
    'Comparison': 'Who is compared (participants with each other, or an LLM task with the participants).',
    "Krippendorff's Alpha": '1 = perfect agreement, 0 = agreement by chance; >= 0.80 reliable, >= 0.667 tentative.',
    'Share of Same Answers': 'Share of pairs of ratings (or LLM and majority) with the same answer.',
    'Results': 'Number of results compared.', 'Ratings': 'Number of ratings used.', 'Reading': 'Interpretation of alpha.',
    'Scale': 'nominal (categories) or interval (numbers).', 'LLM Task': 'Name of the LLM task.',
    'LLM Field': 'Field of the LLM answer compared.', 'Indicator Parameter': 'Name of the classifier indicator (LLM_<task> for LLM tasks).',
    'Value': 'Value of the classifier or indicator.', 'URL': 'URL of the item.',
    'Wave': 'Wave of a repeated collection: 1 = the first collection of the search queries, 2 = the next one, ... '
            '(see the analysis page, card Waves).',
}


# a column that means something else in one sheet (sheet name, column)
SHEET_DESCRIPTIONS = {
    ('Search Results', 'Timestamp'): 'When the result was uploaded to RAT (the search itself was earlier: see the '
                                     'export of the browser extension).',
    ('SERP Results Master', 'Timestamp'): 'When the search result page was uploaded to RAT.',
    ('Chatbot Results', 'Timestamp'): 'When the chatbot answer was uploaded to RAT.',
}


def codebook_rows(columns_by_sheet):
    """[(sheet, column, meaning)] for the columns that were exported."""
    rows = []
    for sheet, columns in columns_by_sheet.items():
        for col in columns:
            meaning = SHEET_DESCRIPTIONS.get((sheet, col)) or DESCRIPTIONS.get(col, '')
            if not meaning and str(col).startswith('Value_'):
                meaning = f'Field "{str(col)[6:]}" of the classifier / LLM answer.'
            if not meaning and str(col).startswith(('[PRE]', '[POST]')):
                meaning = 'Answer to this question of the pre- or post-survey.'
            rows.append((sheet, col, meaning))
    return rows
