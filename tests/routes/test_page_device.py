"""
Result pages in the version of the search device (migration 0023_page_device):
- study.page_device: search (the device of the search, default of new studies) / desktop / mobile / both
- result.device, result_ai.device, result_ai_source.device: the device of the search, from the extension's column
  "device" or an engine name with "(mobile)"
- duplicate filtering copies answers only between results of the same device when the pages differ
- both versions: the main capture is the version of the search device; participants see the desktop page first
- export: "Search Device" and "Page Version"
"""
import io
import os
import zipfile
from datetime import datetime

import pandas as pd

from app import db
from app.models import Result, ResultAi, ResultAiSource, ResultSource, Source, Study

from .test_assignment import make_study  # noqa: F401  (fixture)
from .test_results_upload import _flashes, uploads  # noqa: F401  (fixture)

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
        for model in (ResultAiSource, ResultAi, Result):
            if model is Result:
                ids = [r.id for r in Result.query.filter_by(study_id=study_id)]
                ResultSource.query.filter(ResultSource.result_id.in_(ids)).delete(synchronize_session=False)
            model.query.filter_by(study_id=study_id).delete(synchronize_session=False)
        db.session.commit()


# --- setting ------------------------------------------------------------------------------------------------------

def test_new_studies_save_the_version_of_the_search_device(app):
    with app.app_context():
        study = Study(name='new', created_at=datetime.now())
        db.session.add(study)
        db.session.flush()
        assert study.page_device == 'search'
        db.session.rollback()


def test_the_setting_is_saved_in_every_scenario(app, auth_client, study_id):
    for mode, value in (('algorithmic', 'both'), ('human', 'mobile'), ('hybrid', 'search')):
        auth_client.post(f'/study/{study_id}/update_settings', data={'study_mode': mode, 'page_device': value,
                                                                    'sections_sent': ['classifiers']})
        with app.app_context():
            db.session.expire_all()
            assert db.session.get(Study, study_id).page_device == value, mode
    auth_client.post(f'/study/{study_id}/update_settings', data={'study_mode': 'human', 'page_device': 'tablet'})
    with app.app_context():
        db.session.expire_all()
        assert db.session.get(Study, study_id).page_device == 'search'            # unknown values change nothing


def test_the_study_page_offers_the_setting(app, auth_client, study_id):
    page = auth_client.get(f'/study/{study_id}').get_data(as_text=True)
    assert 'id="page-device-setting"' in page and 'name="page_device"' in page
    for value in ('search', 'desktop', 'mobile', 'both'):
        assert f'<option value="{value}"' in page
    assert 'Version of the search device (recommended)' in page


def test_the_assistant_saves_both_versions_only_for_both_devices(app):
    from app.utils import study_setup
    with app.app_context():
        for device, expected in (('desktop', 'search'), ('mobile', 'search'), ('mixed', 'both')):
            study = Study()
            study_setup.apply_answers(study, {'goal': 'relevance', 'device': device}, dry_run=True)
            assert study.page_device == expected, device


def test_existing_studies_keep_what_they_did():
    path = os.path.join(os.path.dirname(__file__), '..', '..', 'rat-frontend', 'migrations', 'versions',
                        '0023_page_device.py')
    text = open(path, encoding='utf-8').read()
    assert "down_revision = '0022_classification_saved_pages'" in text
    assert "WHEN 'mobile' THEN 'mobile' \"\n               \"WHEN 'mixed' THEN 'both' ELSE 'desktop' END" in text
    assert "ILIKE '%(mobile)%'" in text                                     # one % per side: plain SQL text
    assert "UPDATE result SET device = 'mobile' FROM serp WHERE result.serp = serp.id AND serp.device = 'mobile'" in text


# --- duplicate filtering ------------------------------------------------------------------------------------------

def test_answers_are_copied_only_within_one_device_when_the_pages_differ(app):
    from app.utils.assignment import duplicates_per_device
    assert duplicates_per_device(Study(page_device='search', live_link_mode=False))
    assert duplicates_per_device(Study(page_device=None, live_link_mode=False))
    for study in (Study(page_device='desktop', live_link_mode=False), Study(page_device='mobile', live_link_mode=False),
                  Study(page_device='both', live_link_mode=False), Study(page_device='search', live_link_mode=True)):
        assert not duplicates_per_device(study)


def test_copied_answers_follow_the_device(app, make_study):
    from app.models import Answer, Participant
    from app.utils import assignment
    sid = make_study(queries=1, results=2, page_device='search')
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
        assert assignment._copied_answers(study, p, organic, second) == {}           # phone page: not the same page
        study.page_device = 'both'
        assert assignment._copied_answers(study, p, organic, second) == {q.id: ('true', 1)}
        db.session.rollback()


# --- both versions ------------------------------------------------------------------------------------------------

def test_both_versions_desktop_first_also_when_the_phone_page_is_the_main_capture(app, make_study):
    from app.views.assessment import page_captures
    sid = make_study(queries=1, results=1, device='mixed', page_device='both')
    with app.app_context():
        result = Result.query.filter_by(study_id=sid).one()
        result.device = 'mobile'
        link = ResultSource.query.filter_by(result_id=result.id).one()
        phone = Source(url=result.url, file_path='p.zip', progress=1, device='mobile', created_at=datetime.now())
        desk = Source(url=result.url, file_path='d.zip', progress=1, device='desktop', created_at=datetime.now())
        db.session.add_all([phone, desk])
        db.session.flush()
        link.source_id, link.source_mobile_id = phone.id, desk.id           # phone search: the phone page is main
        study = db.session.get(Study, sid)
        assert [c.device for c in page_captures(study, result, 'result')] == ['desktop', 'mobile']
        study.device = 'desktop'                                            # not made for both: the main page only
        assert [c.device for c in page_captures(study, result, 'result')] == ['mobile']
        link.source_id = link.source_mobile_id = None
        db.session.flush()
        db.session.delete(phone)
        db.session.delete(desk)
        db.session.commit()


# --- export -------------------------------------------------------------------------------------------------------

def test_export_names_the_search_device_and_the_page_version(app, make_study):
    from app.views.export import StudyReport
    from app.utils.methods_record import DESCRIPTIONS, methods_markdown
    sid = make_study(queries=1, results=2, page_device='search')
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
        assert 'Search Device' in assessments.columns
        assert 'Search Device' in DESCRIPTIONS and 'Page Version' in DESCRIPTIONS
        assert 'Saved result pages: in the version of the device each result was found with' in methods_markdown(study)
        ResultSource.query.filter_by(result_id=second.id).one().source_id = None
        db.session.flush()
        db.session.delete(src)
        db.session.commit()
