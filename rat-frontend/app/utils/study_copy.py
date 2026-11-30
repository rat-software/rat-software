"""
Copy of a study design for a follow-up study or a course: settings, texts, surveys, questions
with their answer options, rank ranges, URL filters, result types, search engines, classifiers and
LLM tasks; optionally the search queries. Never copied: collected results, participants, answers,
classifier results, scraper jobs, the panel completion link (it belongs to one panel study).
"""
from datetime import datetime

from .. import db
from ..models import Option, Query, Question, RangeStudy, Study, StudyURLFilter

DESIGN_COLUMNS = [
    'description', 'study_mode', 'result_count', 'show_urls', 'show_ai_sources', 'task', 'live_link_mode',
    'limit_per_participant', 'max_results_per_participant', 'skippable', 'assess_failed', 'completion_text',
    'assessable_result_types_text', 'group_by_query', 'global_duplicate_filtering', 'limit_by_query',
    'max_queries_per_participant', 'llm_classifiers_json', 'participant_description',
    'show_description_after_join', 'ratings_per_item', 'pre_survey_json', 'post_survey_json', 'participant_language',
    'consent_text', 'participant_texts', 'participant_title', 'max_items_per_query', 'device', 'page_device',
]


def copy_study(source, user, name, with_queries=False):
    """Returns the new study (status 0: nothing collected yet), owned by `user`."""
    new = Study(name=name, created_at=datetime.now(), status=0, visible=True)
    for column in DESIGN_COLUMNS:
        setattr(new, column, getattr(source, column))
    new.users = [user]
    new.searchengines = list(source.searchengines)
    new.classifier = list(source.classifier)
    new.assessment_result_types = list(source.assessment_result_types)
    db.session.add(new)
    db.session.flush()

    for q in sorted(source.questions, key=lambda q: (q.position or 0, q.id)):
        copy = Question(title=q.title, description=q.description, position=q.position, interval=q.interval,
                        study_id=new.id, questiontype_id=q.questiontype_id)
        db.session.add(copy)
        db.session.flush()
        for o in q.options:
            db.session.add(Option(question_id=copy.id, value=o.value, label=o.label, position=o.position))
    for r in db.session.query(RangeStudy).filter_by(study=source.id):
        db.session.add(RangeStudy(study=new.id, range_start=r.range_start, range_end=r.range_end))
    for f in source.study_url_filters:
        db.session.add(StudyURLFilter(study_id=new.id, url=f.url, include=f.include, exclude=f.exclude))
    if with_queries:
        for q in sorted(source.queries, key=lambda q: q.id):
            db.session.add(Query(query=q.query, description=q.description, limit=q.limit, study_id=new.id,
                                 created_at=datetime.now(), source_type='manual'))
    db.session.commit()
    return new
