"""
Devices (migration 0023_page_device), one rule instead of settings:
- every result page is saved in the version of the device it was found with: result.device, result_ai.device,
  result_ai_source.device (the extension's column "device", else an engine name with "(mobile)")
- duplicate filtering copies answers only between results of the same device (another page on a phone)
- participants take part on a computer or tablet: a phone gets a page with the link to copy, nobody is registered
- export: "Search Device" and "Page Version"
"""
import io
import os
import zipfile
from datetime import datetime

import pandas as pd

from app import db
from app.models import Participant, Result, ResultAi, ResultAiSource, ResultSource, Source, Study

from .test_assignment import make_study  # noqa: F401  (fixture)
from .test_results_upload import uploads  # noqa: F401  (fixture)

HEADER = 'query,engine,country,lang,page,type,rank,title,url,snippet,image_url,ai_full_text,source_type,device\n'


def export_zip(rows):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('rat_results.csv', '﻿' + HEADER + ''.join(rows))
    return buf.getvalue()


# --- upload -------------------------------------------------------------------------------------------------------

def test_the_device_of_a_row():
    from app.views.study import row_search_device
    assert row_search_device(pd.Series({'device': 'mobile'}), 'Google', True) == 'mobile'
    assert row_search_device(pd.Series({'device': 'desktop'}), 'Google (mobile)', True) == 'desktop'  # the column wins
    assert row_search_device(pd.Series({'device': float('nan')}), 'Bing (mobile)', True) == 'mobile'  # empty: the name
    assert row_search_device(pd.Series({}), 'Google (mobile)', False) == 'mobile'                     # older exports
    assert row_search_device(pd.Series({}), 'Google', False) == 'desktop'
    assert row_search_device(pd.Series({}), None, False) == 'desktop'                                # own data


def test_upload_stores_the_device_of_every_item(app, auth_client, study_id, uploads, monkeypatch):
    import app.views.study as study_view
    monkeypatch.setattr(study_view, 'upload_to_storage', lambda data, name: name)
    rows = [
        '"tee","Google","Germany","de",1,organic,1,"T","https://a.org/1","s",,,,desktop\n',
        '"tee","Google (mobile)","Germany","de",1,organic,1,"T","https://a.org/1","s",,,,mobile\n',
        '"tee","Google (mobile)","Germany","de",1,ai_overview,1,"AI",,,,"Tee ist ein Getraenk.",,mobile\n',
        '"tee","Google (mobile)","Germany","de",1,ai_source,1,"Quelle","https://b.org/x",,,,carousel,mobile\n',
    ]
    auth_client.post(f'/study/{study_id}/upload_results', content_type='multipart/form-data',
                     data={'results_file': [(io.BytesIO(export_zip(rows)), 'RAT_Export_x.zip')]})
    batch = os.listdir(uploads)[0]
    auth_client.post(f'/study/{study_id}/confirm_upload', data={'filename': batch})
    with app.app_context():
        # engine_text keeps country and language: "google (mobile)_germany_de"
        results = {r.engine_text.split('_')[0]: r.device for r in Result.query.filter_by(study_id=study_id)}
        assert results == {'google': 'desktop', 'google (mobile)': 'mobile'}
        assert {a.device for a in ResultAi.query.filter_by(study_id=study_id)} == {'mobile'}
        assert {s.device for s in ResultAiSource.query.filter_by(study_id=study_id)} == {'mobile'}
        ids = [r.id for r in Result.query.filter_by(study_id=study_id)]
        ResultSource.query.filter(ResultSource.result_id.in_(ids)).delete(synchronize_session=False)
        for model in (ResultAiSource, ResultAi, Result):
            model.query.filter_by(study_id=study_id).delete(synchronize_session=False)
        db.session.commit()


# --- no settings --------------------------------------------------------------------------------------------------

def test_no_device_settings_any_more(app, auth_client, study_id):
    assert not hasattr(Study, 'device') and not hasattr(Study, 'page_device')
    assert not hasattr(ResultSource, 'source_mobile_id') and not hasattr(ResultAiSource, 'source_mobile_id')
    page = auth_client.get(f'/study/{study_id}').get_data(as_text=True)
    assert 'name="page_device"' not in page and 'id="device-setting"' not in page and 'Made for' not in page
    assert 'id="device-note"' in page and 'version of the device each result was found with' in page


def test_the_migration():
    path = os.path.join(os.path.dirname(__file__), '..', '..', 'rat-frontend', 'migrations', 'versions',
                        '0023_page_device.py')
    text = open(path, encoding='utf-8').read()
    assert "down_revision = '0022_classification_saved_pages'" in text
    assert "ILIKE '%(mobile)%'" in text                                     # one % per side: plain SQL text
    assert "UPDATE result SET device = 'mobile' FROM serp WHERE result.serp = serp.id AND serp.device = 'mobile'" in text
    assert "DROP COLUMN IF EXISTS source_mobile" in text and 'ALTER TABLE study DROP COLUMN IF EXISTS device' in text


# --- duplicate filtering ------------------------------------------------------------------------------------------

def test_answers_are_copied_only_within_one_device(app, make_study):
    from app.models import Answer
    from app.utils import assignment
    assert assignment.duplicates_per_device(Study(live_link_mode=False))
    assert not assignment.duplicates_per_device(Study(live_link_mode=True))   # the live website: one page for both
    sid = make_study(queries=1, results=2)
    with app.app_context():
        first, second = Result.query.filter_by(study_id=sid).order_by(Result.position).all()
        second.normalized_url, second.device = first.normalized_url, 'mobile'
        p = Participant(name='p', created_at=datetime.now())
        db.session.add(p)
        db.session.flush()
        study = db.session.get(Study, sid)
        q = study.questions[0]
        db.session.add(Answer(study_id=sid, question_id=q.id, participant_id=p.id, result_id=first.id, status=1,
                              value='true', created_at=datetime.now()))
        db.session.flush()
        organic = next(t for t in assignment.ITEM_TYPES if t.key == 'organic')
        assert assignment._copied_answers(study, p, organic, second) == {}           # phone page: another page
        second.device = 'desktop'
        assert assignment._copied_answers(study, p, organic, second) == {q.id: ('true', 1)}
        db.session.rollback()


# --- phones cannot take part --------------------------------------------------------------------------------------

def _count_participants(app):
    with app.app_context():
        return db.session.query(Participant).count()


def test_the_first_visit_checks_the_screen(app, client, make_study):
    sid = make_study(queries=1, results=1, live_link_mode=True)
    page = client.get(f'/join/{sid}?PROLIFIC_PID=abc').get_data(as_text=True)
    assert "url.searchParams.set('rat_screen', side)" in page and 'Math.min(window.screen.width' in page
    assert 'rat_screen=nojs' in page                                   # without JavaScript: go on
    assert 'PROLIFIC_PID=abc' in page                                  # the panel id is kept


def test_a_phone_gets_the_link_and_nobody_is_registered(app, client, make_study):
    sid = make_study(queries=1, results=1, live_link_mode=True, participant_language='de')
    before = _count_participants(app)
    for url in (f'/join/{sid}?rat_screen=412', f'/join/{sid}?rat_screen=390&PROLIFIC_PID=p1&STUDY_ID=s',
                f'/returning/{sid}?rat_screen=412'):
        page = client.get(url).get_data(as_text=True)
        assert 'id="rat-phone-gate"' in page, url
        assert 'Diese Studie ist für einen Computer oder ein Tablet gemacht.' in page   # the study language
        assert 'Link kopieren' in page
        assert 'rat_screen' not in page.split('id="rat-study-link" value="')[1].split('"')[0]
    assert 'PROLIFIC_PID=p1' in client.get(f'/join/{sid}?rat_screen=390&PROLIFIC_PID=p1').get_data(as_text=True)
    assert _count_participants(app) == before


def test_computers_tablets_and_no_javascript_go_on(app, client, make_study):
    sid = make_study(queries=1, results=1, live_link_mode=True)
    for screen in ('1080', '768', '600', 'nojs', 'unknown'):
        page = client.get(f'/join/{sid}?rat_screen={screen}').get_data(as_text=True)
        assert 'rat-phone-gate' not in page and 'name="new"' in page, screen
    r = client.get(f'/join/{sid}?rat_screen=800&PROLIFIC_PID=tab1&STUDY_ID=s&SESSION_ID=x')
    assert r.status_code == 302 and '/assessment/' in r.location     # panel link on a tablet: straight in


def test_the_gate_texts_exist_in_every_language():
    from app.utils.i18n import CATALOGS, SOURCE_TEXTS
    for text in ('This study is made for a computer or tablet. Please open this link there to take part.',
                 'Copy the link', 'Link copied'):
        assert text in SOURCE_TEXTS
        for lang, catalog in CATALOGS.items():
            assert catalog[text] and catalog[text] != text, (lang, text)


# --- export -------------------------------------------------------------------------------------------------------

def test_export_names_the_search_device_and_the_page_version(app, make_study):
    from app.views.export import StudyReport
    from app.utils.methods_record import DESCRIPTIONS, methods_markdown
    sid = make_study(queries=1, results=2)
    with app.app_context():
        first, second = Result.query.filter_by(study_id=sid).order_by(Result.position).all()
        second.device = 'mobile'
        src = Source(url=second.url, file_path='m.zip', progress=1, device='mobile', created_at=datetime.now())
        db.session.add(src)
        db.session.flush()
        ResultSource.query.filter_by(result_id=second.id).one().source_id = src.id
        db.session.commit()
        study = db.session.get(Study, sid)
        sheet = StudyReport(study).search_results().set_index('Position')
        assert sheet.loc[1, 'Search Device'] == 'desktop' and sheet.loc[2, 'Search Device'] == 'mobile'
        assert sheet.loc[2, 'Page Version'] == 'mobile'
        assessments = StudyReport(study).assessments()
        assert 'Search Device' in assessments.columns and 'Shown Version' not in assessments.columns
        assert 'Search Device' in DESCRIPTIONS and 'Page Version' in DESCRIPTIONS and 'Shown Version' not in DESCRIPTIONS
        assert 'every result page was saved in the version of the device the result was found with' in methods_markdown(study)
        ResultSource.query.filter_by(result_id=second.id).one().source_id = None
        db.session.flush()
        db.session.delete(src)
        db.session.commit()
