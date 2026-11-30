"""
Per answer: did the participant assess a saved copy of the web page or the live website? Recorded when the answer
is given (shown_device 'live'), shown in the export ("Page Shown") and counted in the methods record. Needed to
separate both groups in the analysis when "Also assess results whose page could not be saved" is on.
"""
from app import db
from app.models import Answer, Participant, Study, User

from .test_assignment import make_study  # noqa: F401  (fixture)


def _own(app, sid):
    with app.app_context():
        study = db.session.get(Study, sid)
        study.users.append(User.query.filter_by(email='admin@example.com').first())
        db.session.commit()


def _answer_first(client, app, sid, shown):
    r = client.post(f'/join/{sid}', data={'new': 'y'})
    pid = int(r.location.rstrip('/').rsplit('/', 1)[1])
    page = client.get(f'/assessment/{pid}/{sid}', follow_redirects=True).get_data(as_text=True)
    with app.app_context():
        q_ids = [a.question_id for a in db.session.query(Answer).filter_by(participant_id=pid, status=0)]
    client.post(f'/assessment/{pid}/{sid}', data={f'question_{q}': 'true' for q in q_ids} |
                {'submit': '1', 'shown_device': shown})
    return pid, page


def test_live_website_is_recorded_with_the_answer(app, client, make_study):
    sid = make_study(queries=1, results=2, live_link_mode=True)
    pid, page = _answer_first(client, app, sid, 'live')
    assert 'data-page-result="1"' in page and "shown = 'live'" in page
    with app.app_context():
        values = {a.shown_device for a in db.session.query(Answer).filter_by(participant_id=pid, status=1)}
    assert values == {'live'}


def test_unknown_values_are_not_stored(app, client, make_study):
    sid = make_study(queries=1, results=2, live_link_mode=True)
    pid, _ = _answer_first(client, app, sid, 'anything')
    with app.app_context():
        values = {a.shown_device for a in db.session.query(Answer).filter_by(participant_id=pid, status=1)}
    assert values == {None}


def test_export_and_methods_name_what_was_shown(app, client, make_study):
    sid = make_study(queries=1, results=2, live_link_mode=True, study_mode='human')
    _own(app, sid)
    _answer_first(client, app, sid, 'live')
    with app.app_context():
        from app.views.export import StudyReport
        from app.utils.methods_record import methods_markdown
        study = db.session.get(Study, sid)
        df = StudyReport(study).assessments()
        answered = df[df['Status Code'] == 1]
        assert set(answered['Page Shown']) == {'live website'}
        assert 'Shown Version' not in df.columns                 # one page version per result (0023)
        text = methods_markdown(study)
        assert 'the live website in 2 answer(s)' in text and 'Page Shown' in text
