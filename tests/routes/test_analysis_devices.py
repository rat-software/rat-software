"""
Analysis dashboard of a study with results of desktop and phone searches: classifier values, answers and top
domains per device ("Organic Results · Phone", tabs All / Desktop / Phone), and the number of results per device.
Studies with one device look as before.
"""
from datetime import datetime

from app import db
from app.models import (Answer, Classifier, ClassifierResult, Participant, Question, Result, ResultType, Study,
                        User)
from app.views.analysis_func import (device_group, get_answer_stats, get_classifier_stats, get_result_stats,
                                     get_top_main_domains, study_devices)

from .test_assignment import make_study  # noqa: F401  (fixture)


def _two_devices(app, make_study, phone=True):
    """Study with 4 results (2 desktop, 2 phone when ``phone``), a classifier value and an answer for each."""
    sid = make_study(queries=1, results=4)
    with app.app_context():
        study = db.session.get(Study, sid)
        study.users.append(User.query.filter_by(email='admin@example.com').first())
        clf = Classifier(name=f'analysis_dev_{sid}', display_name=f'Readability {sid}')
        db.session.add(clf)
        db.session.flush()
        study.classifier.append(clf)
        p = Participant(name=f'an{sid}', created_at=datetime.now())
        p.studies.append(study)
        db.session.add(p)
        db.session.flush()
        q = sorted(study.questions, key=lambda x: x.position)[0]
        organic = ResultType.query.filter_by(id=1).first()
        for r in Result.query.filter_by(study_id=sid).order_by(Result.position):
            mobile = phone and r.position > 2
            r.device = 'mobile' if mobile else 'desktop'
            r.main = 'phone.org' if mobile else 'desk.org'
            db.session.add(ClassifierResult(classifier_id=clf.id, result_id=r.id, value='easy' if mobile else 'hard',
                                            created_at=datetime.now()))
            db.session.add(Answer(study_id=sid, question_id=q.id, participant_id=p.id, result_id=r.id, status=1,
                                  value='true' if mobile else 'false', created_at=datetime.now(),
                                  resulttype=organic.id if organic else None))
        db.session.commit()
    return sid


def test_group_names():
    assert device_group('Organic Results', 'mobile', True) == 'Organic · Phone'          # short: one line in a tab
    assert device_group('Organic Results', 'desktop', True) == 'Organic · Desktop'
    assert device_group('AI Sources', 'mobile', True) == 'AI Sources · Phone'
    assert device_group('Organic Results', 'mobile', False) == 'Organic Results'        # one device: as before
    assert device_group('Chatbots', None, True) == 'Chatbots'                          # no device


def test_values_per_device(app, make_study):
    sid = _two_devices(app, make_study)
    with app.app_context():
        study = db.session.get(Study, sid)
        assert study_devices(study) == {'desktop', 'mobile'}
        stats = get_classifier_stats(study)[f'Readability {sid}']['source_types']
        assert stats['Organic · Desktop']['raw_stats'] == {'hard': 2}
        assert stats['Organic · Phone']['raw_stats'] == {'easy': 2}
        answers = get_answer_stats(study)[0]['by_type']
        assert set(answers) == {'Organic · Desktop', 'Organic · Phone'}
        assert get_result_stats(study)['Organic Results (Desktop / Phone)'] == '2 / 2'
        domains = get_top_main_domains(study, limit=10)
        assert {d['domain'] for d in domains['standard_results']} == {'desk.org', 'phone.org'}
        assert [d['domain'] for d in domains['by_device']['mobile']['standard_results']] == ['phone.org']
        assert [d['domain'] for d in domains['by_device']['desktop']['standard_results']] == ['desk.org']


def test_one_device_looks_as_before(app, make_study):
    sid = _two_devices(app, make_study, phone=False)
    with app.app_context():
        study = db.session.get(Study, sid)
        stats = get_classifier_stats(study)[f'Readability {sid}']['source_types']
        assert list(stats) == ['Organic Results']
        assert list(get_answer_stats(study)[0]['by_type']) == ['Organic Results']
        assert 'Organic Results (Desktop / Phone)' not in get_result_stats(study)
        assert 'by_device' not in get_top_main_domains(study, limit=10)


def test_the_dashboard_shows_the_devices(app, auth_client, make_study):
    sid = _two_devices(app, make_study)
    page = auth_client.get(f'/{sid}/analysis').get_data(as_text=True)
    assert 'Organic · Phone' in page and 'Organic · Desktop' in page
    assert 'Organic Results (Desktop / Phone)' in page
    assert 'rat-device-tabs' in page and 'id="dom-standard_results-mobile"' in page
    single = _two_devices(app, make_study, phone=False)
    page = auth_client.get(f'/{single}/analysis').get_data(as_text=True)
    assert 'rat-device-tabs' not in page and '· Phone' not in page


def test_the_data_summary_counts_per_device(app, auth_client, make_study):
    """Study page, "Collected Data Summary": with results of both devices each count has "(n desktop · m phone)"."""
    sid = _two_devices(app, make_study)
    page = auth_client.get(f'/study/{sid}').get_data(as_text=True)
    assert '<span id="results-count">4</span><span class="text-muted ms-1 rat-device-split">(2 desktop · 2 phone)</span>' in page
    single = _two_devices(app, make_study, phone=False)
    assert 'rat-device-split' not in auth_client.get(f'/study/{single}').get_data(as_text=True)


def test_questions_without_position_do_not_break_the_analysis(app, make_study):
    # migration rehearsal 2026-12-10: in the live database, questions of studies from old RAT versions had no
    # position, and their analysis page failed (sorted() compared None with numbers)
    sid = _two_devices(app, make_study)
    with app.app_context():
        study = db.session.get(Study, sid)
        question = study.questions[0]
        old_position, question.position = question.position, None
        db.session.commit()
        stats = get_answer_stats(db.session.get(Study, sid))
        assert stats and stats[-1]['title'] == question.title            # no error; the question without position last
        question.position = old_position
        db.session.commit()
