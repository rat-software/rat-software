"""
Saved pages for phones (step 2 of mobile collection): studies made for both devices show the phone capture on
narrow screens and the desktop capture on wide ones; every answer records the version that was seen
(answer.shown_device, export column "Shown Version", methods record).
"""
from datetime import datetime

from app import db
from app.models import Answer, Participant, Result, ResultSource, Source, Study

from .test_assignment import make_study  # noqa: F401  (fixture)


def _with_pages(app, sid, desktop=True, phone=True, main_device='desktop'):
    with app.app_context():
        result = db.session.query(Result).filter_by(study_id=sid).first()
        link = db.session.query(ResultSource).filter_by(result_id=result.id).one()
        made = []
        if desktop:
            main = Source(url=result.url, file_path=f'main{sid}.zip', progress=1, device=main_device,
                          created_at=datetime.now())
            db.session.add(main)
            db.session.flush()
            link.source_id = main.id
            made.append(main)
        if phone:
            mob = Source(url=result.url, file_path=f'phone{sid}.zip', progress=1, device='mobile', created_at=datetime.now())
            db.session.add(mob)
            db.session.flush()
            link.source_mobile_id = mob.id
            made.append(mob)
        db.session.commit()
        return [s.id for s in made]


def _join(client, sid):
    r = client.post(f'/join/{sid}', data={'new': 'y'})
    return int(r.location.rstrip('/').rsplit('/', 1)[1])


def _page(client, pid, sid):
    return client.get(f'/assessment/{pid}/{sid}', follow_redirects=True).get_data(as_text=True)


def _cleanup(app, sid, source_ids):
    with app.app_context():
        for link in db.session.query(ResultSource).join(Result).filter(Result.study_id == sid):
            link.source_id = link.source_mobile_id = None
        db.session.flush()
        db.session.query(Source).filter(Source.id.in_(source_ids)).delete(synchronize_session=False)
        db.session.commit()


def test_mixed_study_offers_both_versions_and_records_the_one_seen(app, client, make_study):
    sid = make_study(queries=1, results=1, device='mixed')
    made = _with_pages(app, sid)
    pid = _join(client, sid)
    page = _page(client, pid, sid)
    assert 'rat-capture rat-capture-desktop' in page and 'rat-capture rat-capture-mobile rat-phone-capture' in page
    assert f'main{sid}.zip' in page and f'phone{sid}.zip' in page
    assert page.count('rat-small-screen-hint') == 3            # CSS rule (2) + desktop capture only
    assert 'name="shown_device"' in page
    with app.app_context():
        q_ids = [a.question_id for a in db.session.query(Answer).filter_by(participant_id=pid, status=0)]
    client.post(f'/assessment/{pid}/{sid}', data={f'question_{q}': 'true' for q in q_ids}
                | {'submit': '1', 'shown_device': 'mobile'})
    with app.app_context():
        answers = db.session.query(Answer).filter_by(participant_id=pid, status=1).all()
        assert answers and {a.shown_device for a in answers} == {'mobile'}
        from app.views.export import StudyReport
        sheet = StudyReport(db.session.get(Study, sid)).assessments()
        assert set(sheet['Shown Version'].dropna()) == {'mobile'}
        from app.utils.methods_record import methods_markdown
        assert 'participants saw the version that fits their screen' in methods_markdown(db.session.get(Study, sid))
    _cleanup(app, sid, made)


def test_without_a_phone_version_everyone_sees_the_desktop_page(app, client, make_study):
    sid = make_study(queries=1, results=1, device='mixed')
    made = _with_pages(app, sid, phone=False)
    page = _page(client, _join(client, sid), sid)
    assert 'data-device="desktop"' in page and 'rat-capture-desktop' not in page and 'data-device="mobile"' not in page
    _cleanup(app, sid, made)


def test_desktop_and_mobile_studies_show_one_version(app, client, make_study):
    sid = make_study(queries=1, results=1)                     # desktop: the phone capture is ignored
    made = _with_pages(app, sid)
    page = _page(client, _join(client, sid), sid)
    assert f'phone{sid}.zip' not in page and 'data-device="desktop"' in page
    _cleanup(app, sid, made)

    sid = make_study(queries=1, results=1, device='mobile')     # the main capture is the phone page
    made = _with_pages(app, sid, phone=False, main_device='mobile')
    page = _page(client, _join(client, sid), sid)
    assert 'rat-phone-capture' in page and 'data-device="mobile"' in page
    assert page.count('rat-small-screen-hint') == 2             # no "larger screen" hint under a phone page
    _cleanup(app, sid, made)


def test_wrong_values_are_not_saved(app, client, make_study):
    sid = make_study(queries=1, results=1, device='mixed')
    made = _with_pages(app, sid)
    pid = _join(client, sid)
    _page(client, pid, sid)
    with app.app_context():
        q_ids = [a.question_id for a in db.session.query(Answer).filter_by(participant_id=pid, status=0)]
    client.post(f'/assessment/{pid}/{sid}', data={f'question_{q}': 'true' for q in q_ids}
                | {'submit': '1', 'shown_device': '<script>'})
    with app.app_context():
        assert {a.shown_device for a in db.session.query(Answer).filter_by(participant_id=pid, status=1)} == {None}
    _cleanup(app, sid, made)
