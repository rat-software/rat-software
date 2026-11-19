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


# --- search result pages collected as a phone (extension engine "Google (mobile)") ---------------------------------

def _extension_zip(engine, device_column, device):
    import io
    import zipfile
    header = 'query,engine,country,lang,page,type,rank,title,url,snippet,image_url,ai_full_text,source_type'
    row = f'"phone study","{engine}","Germany","de",1,organic,1,"T","https://a.org/1","s",,,'
    if device_column:
        header, row = header + ',device', row + f',{device}'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('rat_results.csv', '\ufeff' + header + '\n' + row + '\n')
        safe = ''.join(c for c in engine if c.isalnum())
        z.writestr(f'screenshots/{safe}_DE_DE_phone_study_p1.jpg', b'\xff\xd8\xff\xe0' + b'0' * 50)
    return buf.getvalue()


def test_import_marks_phone_search_pages(app, make_study, tmp_path, monkeypatch):
    import app.views.study as study_view
    from app.models import Serp
    monkeypatch.setattr(study_view, 'upload_to_storage', lambda data, name: name)
    for engine, column, device, expected in (('Google (mobile)', True, 'mobile', 'mobile'),
                                             ('Google', True, 'desktop', 'desktop'),
                                             ('Bing', False, None, 'desktop')):      # files of older extensions
        sid = make_study(queries=0, results=0)
        path = tmp_path / f'{engine[:4]}{device}.zip'
        path.write_bytes(_extension_zip(engine, column, device))
        with app.app_context():
            ok, message = study_view.process_upload_file(sid, str(path))
            assert ok, message
            serp = db.session.query(Serp).filter_by(study_id=sid).one()
            assert serp.device == expected and serp.file_path
            db.session.query(Result).filter_by(study_id=sid).delete()
            db.session.delete(serp)
            db.session.commit()


def test_phone_search_page_is_shown_phone_sized(app, client, make_study):
    from app.models import Serp
    sid = make_study(queries=1, results=0, serps=True, types='serp')
    with app.app_context():
        db.session.query(Serp).filter_by(study_id=sid).one().device = 'mobile'
        db.session.commit()
    page = _page(client, _join(client, sid), sid)
    assert 'rat-capture rat-phone-capture" data-device="mobile"' in page
