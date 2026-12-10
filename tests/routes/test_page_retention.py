"""Retention of the saved result pages (app/utils/page_retention.py, STORAGE_RETENTION_MONTHS)."""
from datetime import datetime, timedelta

import pytest

from app import db
from app.models import Answer, Result, ResultSource, Source, Study, User
from app.utils import page_retention as pr

from .test_assignment import make_study  # noqa: F401  (fixture)


@pytest.fixture
def retention(app, monkeypatch):
    """6 months; mails and file removals are recorded instead of sent / done."""
    app.config['STORAGE_RETENTION_MONTHS'] = 6
    sent, removed = [], []
    monkeypatch.setattr(pr, '_mail', lambda study, subject, body: sent.append((study.id, subject, body)) or True)
    monkeypatch.setattr(pr, '_remove_files', lambda names: removed.extend(names) or True)
    made = []
    yield sent, removed, made
    app.config['STORAGE_RETENTION_MONTHS'] = 0
    with app.app_context():
        db.session.query(ResultSource).filter(ResultSource.source_id.in_(made or [-1])).update(
            {ResultSource.source_id: None}, synchronize_session=False)
        db.session.query(Source).filter(Source.id.in_(made or [-1])).delete(synchronize_session=False)
        db.session.commit()


def _pages(app, sid, made, saved, file_prefix):
    """Give every result of the study a saved page, saved at ``saved``."""
    with app.app_context():
        for r in Result.query.filter_by(study_id=sid):
            src = Source(url=r.url, file_path=f'{file_prefix}{r.id}.zip', progress=1, capture_status='complete',
                         created_at=saved)
            db.session.add(src)
            db.session.flush()
            made.append(src.id)
            ResultSource.query.filter_by(result_id=r.id).first().source_id = src.id
        db.session.commit()


def _study(app, sid):
    return db.session.get(Study, sid)


def test_off_by_default_nothing_happens(app, make_study):
    sid = make_study(queries=1, results=1)
    with app.app_context():
        assert pr.retention_months() == 0
        assert pr.study_state(_study(app, sid)) is None
        assert not any(pr.run_retention().values())


def test_notice_reminder_then_removal(app, make_study, retention):
    sent, removed, made = retention
    sid = make_study(queries=1, results=2)
    now = datetime.utcnow()
    _pages(app, sid, made, now - timedelta(days=200), 'old')
    with app.app_context():
        state = pr.study_state(_study(app, sid), now=now)
        assert state['pages'] == 2 and state['soon']
        # removal date passed already (old pages): a notice first, the removal 30 days later at the earliest
        pr.run_retention(now)
        assert [s[0] for s in sent] == [sid] and not removed
        study = _study(app, sid)
        assert study.pages_warned_at == now
        assert pr.study_state(study, now=now)['deadline'] == now + timedelta(days=30)
        assert 'will be removed on' in sent[0][1] and 'export the study' in sent[0][2]
        pr.run_retention(now + timedelta(days=10))                 # nothing new
        assert len(sent) == 1
        pr.run_retention(now + timedelta(days=24))                 # 7-day reminder
        assert len(sent) == 2 and sent[1][2].startswith('Reminder')
        pr.run_retention(now + timedelta(days=29))
        assert not removed
        pr.run_retention(now + timedelta(days=30))                 # removal
        assert sorted(removed) == sorted(f'old{r.id}.zip' for r in Result.query.filter_by(study_id=sid))
        assert {s.capture_status for s in Source.query.filter(Source.id.in_(made))} == {'expired'}
        study = _study(app, sid)
        assert study.pages_deleted_at == now + timedelta(days=30) and study.pages_warned_at is None
        assert Result.query.filter_by(study_id=sid).count() == 2  # the results stay
        assert pr.study_state(study)['deleted_at'] is not None
        pr.run_retention(now + timedelta(days=60))                 # nothing left to do
        assert len(removed) == 2 and len(sent) == 2


def test_no_removal_without_a_notice(app, make_study, retention, monkeypatch):
    sent, removed, made = retention
    sid = make_study(queries=1, results=1)
    now = datetime.utcnow()
    _pages(app, sid, made, now - timedelta(days=400), 'nomail')
    monkeypatch.setattr(pr, '_mail', lambda *a: False)            # the mail server fails
    with app.app_context():
        for day in (0, 40, 400):
            pr.run_retention(now + timedelta(days=day))
        assert not removed and _study(app, sid).pages_warned_at is None


def test_recent_activity_keeps_the_pages(app, make_study, retention):
    sent, removed, made = retention
    sid = make_study(queries=1, results=1)
    now = datetime.utcnow()
    _pages(app, sid, made, now - timedelta(days=200), 'answered')
    with app.app_context():
        user = User.query.filter_by(email='admin@example.com').first()
        r = Result.query.filter_by(study_id=sid).first()
        db.session.add(Answer(study_id=sid, result_id=r.id, value='true', status=1, created_at=now - timedelta(days=5)))
        db.session.commit()
        state = pr.study_state(_study(app, sid), now=now)
        assert state['deadline'] == pr.add_months(now - timedelta(days=5), 6) and not state['soon']
        pr.run_retention(now)
        assert not sent and not removed
        assert user is not None


def test_a_page_of_another_study_is_kept(app, make_study, retention):
    sent, removed, made = retention
    now = datetime.utcnow()
    old, recent = make_study(queries=1, results=1), make_study(queries=1, results=1)
    _pages(app, old, made, now - timedelta(days=300), 'shared')
    _pages(app, recent, made, now - timedelta(days=2), 'recent')
    with app.app_context():
        shared = Source.query.filter(Source.file_path.like('shared%')).first()
        db.session.add(ResultSource(result_id=Result.query.filter_by(study_id=recent).first().id,
                                    source_id=shared.id, progress=1, created_at=now))
        db.session.commit()
        for day in (0, 24, 31):
            pr.run_retention(now + timedelta(days=day))
        assert _study(app, old).pages_deleted_at is not None
        assert not removed                                         # still used by the recent study
        assert db.session.get(Source, shared.id).capture_status == 'complete'


def test_researchers_extend_once_super_admins_always(app, make_study, retention):
    sent, removed, made = retention
    sid = make_study(queries=1, results=1)
    now = datetime.utcnow()
    _pages(app, sid, made, now - timedelta(days=170), 'ext')
    with app.app_context():
        study = _study(app, sid)
        before = pr.study_state(study)['deadline']
        until = pr.extend(study)
        assert until > before + timedelta(days=150)
        assert pr.study_state(_study(app, sid))['deadline'] == until
        assert not pr.study_state(_study(app, sid))['can_extend']
        assert pr.study_state(_study(app, sid), is_admin=True)['can_extend']


def test_unused_old_pages_are_removed(app, retention):
    sent, removed, made = retention
    now = datetime.utcnow()
    with app.app_context():
        old = Source(url='https://gone.org', file_path='unused-old.zip', progress=1, created_at=now - timedelta(days=200))
        new = Source(url='https://new.org', file_path='unused-new.zip', progress=1, created_at=now - timedelta(days=3))
        db.session.add_all([old, new])
        db.session.commit()
        made += [old.id, new.id]
        pr.run_retention(now)
        assert 'unused-old.zip' in removed and 'unused-new.zip' not in removed


def test_study_page_shows_the_date_and_extends(app, auth_client, make_study, retention):
    sent, removed, made = retention
    sid = make_study(queries=1, results=1)
    _pages(app, sid, made, datetime.utcnow() - timedelta(days=10), 'page')
    with app.app_context():
        study = _study(app, sid)
        study.users.append(User.query.filter_by(email='admin@example.com').first())
        db.session.commit()
    page = auth_client.get(f'/study/{sid}').get_data(as_text=True)
    assert 'id="page-retention-note"' in page and 'Keep them 6 months longer' in page
    r = auth_client.post(f'/study/{sid}/keep-pages', follow_redirects=True)
    assert 'The saved pages are now kept until' in r.get_data(as_text=True)
    assert 'Keep them 6 months longer' not in auth_client.get(f'/study/{sid}').get_data(as_text=True)


# ---- screenshots of pages only classifiers use (STORAGE_STRIP_SCREENSHOTS_DAYS) -------------------------------

@pytest.fixture
def stripping(app, monkeypatch):
    app.config['STORAGE_STRIP_SCREENSHOTS_DAYS'] = '30'
    stripped = []
    monkeypatch.setattr(pr, '_strip_files', lambda names: stripped.extend(names) or True)
    made = []
    yield stripped, made
    app.config['STORAGE_STRIP_SCREENSHOTS_DAYS'] = ''
    with app.app_context():
        db.session.query(ResultSource).filter(ResultSource.source_id.in_(made or [-1])).update(
            {ResultSource.source_id: None}, synchronize_session=False)
        db.session.query(Source).filter(Source.id.in_(made or [-1])).delete(synchronize_session=False)
        db.session.commit()


def test_screenshots_off_by_default(app, make_study):
    with app.app_context():
        assert pr.strip_days() is None and pr.strippable() == []


def test_only_pages_nobody_assesses_lose_their_screenshot_after_the_grace_days(app, make_study, stripping):
    stripped, made = stripping
    now = datetime.utcnow()
    classify = make_study(queries=1, results=2, types='')                 # only classifiers use its pages
    assess = make_study(queries=1, results=1, types='organic')            # participants assess them
    young = make_study(queries=1, results=1, types='')
    _pages(app, classify, made, now - timedelta(days=40), 'clf')
    _pages(app, assess, made, now - timedelta(days=40), 'people')
    _pages(app, young, made, now - timedelta(days=5), 'young')
    with app.app_context():
        assert pr.strip_classifier_screenshots(now) == 2
        assert sorted(stripped) == sorted(f'clf{r.id}.zip' for r in Result.query.filter_by(study_id=classify))
        src = Source.query.filter(Source.file_path.like('clf%')).first()
        assert src.capture_status == 'partial' and pr.STRIPPED_NOTE in src.error_code
        assert src.file_path                                                # the HTML stays
        assert pr.strip_classifier_screenshots(now) == 0                   # nothing twice
        assert not any(n.startswith('young') for n in stripped)          # within the grace days: kept


def test_a_page_shared_with_a_study_people_assess_keeps_its_screenshot(app, make_study, stripping):
    stripped, made = stripping
    now = datetime.utcnow()
    classify, assess = make_study(queries=1, results=1, types=''), make_study(queries=1, results=1, types='organic')
    _pages(app, classify, made, now - timedelta(days=40), 'both')
    with app.app_context():
        shared = Source.query.filter(Source.file_path.like('both%')).first()
        ResultSource.query.filter_by(result_id=Result.query.filter_by(study_id=assess).first().id).first().source_id = shared.id
        db.session.commit()
        assert pr.strip_classifier_screenshots(now) == 0 and not stripped


def test_failed_storage_call_marks_nothing(app, make_study, stripping, monkeypatch):
    stripped, made = stripping
    monkeypatch.setattr(pr, '_strip_files', lambda names: False)
    sid = make_study(queries=1, results=1, types='')
    _pages(app, sid, made, datetime.utcnow() - timedelta(days=40), 'down')
    with app.app_context():
        assert pr.strip_classifier_screenshots() == 0
        assert Source.query.filter(Source.file_path.like('down%')).first().capture_status == 'complete'


def test_study_page_warns_when_participants_are_to_assess_pages_without_screenshot(app, auth_client, make_study, stripping):
    stripped, made = stripping
    from app.models import Classifier, ResultType
    sid = make_study(queries=1, results=2, types='')
    _pages(app, sid, made, datetime.utcnow() - timedelta(days=40), 'late')
    with app.app_context():
        study = _study(app, sid)
        study.users.append(User.query.filter_by(email='admin@example.com').first())
        organic = ResultType.query.filter(db.func.lower(ResultType.name) == 'organic').first()
        if organic is None:
            organic = ResultType(name='Organic', display='Organic')
            db.session.add(organic)
        clf = Classifier(name=f'strip_note_{sid}', display_name='SEO')        # a classifier that uses the pages
        clf.resulttypes.append(organic)
        study.classifier.append(clf)
        db.session.commit()
    page = auth_client.get(f'/study/{sid}').get_data(as_text=True)
    assert 'id="strip-screenshots-note"' in page and 'within' in page and '30 days' in page
    with app.app_context():
        pr.strip_classifier_screenshots()
        _study(app, sid).assessable_result_types_text = 'organic'          # decided later: people assess them
        db.session.commit()
    page = auth_client.get(f'/study/{sid}').get_data(as_text=True)
    assert '2 result page(s) participants are to assess have no screenshot' in page
    assert 'a new collection wave' in page and 'id="strip-screenshots-note"' not in page
