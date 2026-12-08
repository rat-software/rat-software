"""
Waves of a repeated data collection (app/utils/waves.py, migration 0026): the same search queries collected
again are uploaded into the same study as a new wave. Within a wave nothing is imported twice; another wave is
not looked at. An AI answer that differs from the one in the wave is not given the new sources (before, the
collections got mixed). The import preview suggests a new wave when the file is mostly there already; the
analysis page compares the waves; the export and the methods record name them.
"""
import io
import os
import zipfile

import pytest

from app import db
from app.models import Result, ResultAi, ResultAiSource, Serp, Study, StudyWave
from app.views.study import process_upload_file

from .test_results_upload import HEADER, uploads  # noqa: F401  (fixture)


def organic(query, rank, url):
    return f'"{query}","Google","Germany","de",1,organic,{rank},"T{rank}","{url}","snippet",,,\n'


def ai(query, text):
    return f'"{query}","Google","Germany","de",1,ai_overview,0,"","","",,"{text}",\n'


def ai_source(query, url):
    return f'"{query}","Google","Germany","de",1,ai_source,1,"S","{url}","",,,carousel\n'


def collection(tmp_path, name, rows):
    path = tmp_path / name
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('rat_results.csv', '﻿' + HEADER + ''.join(rows))
    return str(path)


WEEK1 = [organic('coffee', 1, 'https://a.org/'), organic('coffee', 2, 'https://b.org/'),
         ai('coffee', 'Coffee is a drink.'), ai_source('coffee', 'https://wiki.org/coffee')]
WEEK2 = [organic('coffee', 1, 'https://a.org/'), organic('coffee', 2, 'https://c.org/'),
         ai('coffee', 'Coffee is a brewed drink.'), ai_source('coffee', 'https://news.org/coffee')]


@pytest.fixture
def wave_study(app):
    with app.app_context():
        from datetime import datetime
        s = Study(name='Waves', status=1, created_at=datetime.now(), live_link_mode=False, visible=True)
        db.session.add(s)
        db.session.commit()
        sid = s.id
    yield sid
    with app.app_context():
        for model in (ResultAiSource, ResultAi, Result, Serp, StudyWave):
            model.query.filter_by(study_id=sid).delete()
        db.session.commit()


def counts(sid, wave):
    return (Result.query.filter_by(study_id=sid, wave=wave).count(), ResultAi.query.filter_by(study_id=sid, wave=wave).count(),
            ResultAiSource.query.filter_by(study_id=sid, wave=wave).count())


def test_a_new_collection_is_a_wave_of_its_own(app, wave_study, tmp_path):
    with app.app_context():
        ok, msg = process_upload_file(wave_study, collection(tmp_path, 'w1.zip', WEEK1))
        assert ok and counts(wave_study, 1) == (2, 1, 1)
        # the same queries again into the same wave: nothing new (as before)
        ok, msg = process_upload_file(wave_study, collection(tmp_path, 'w2.zip', WEEK2))
        assert 'nothing new' in msg and counts(wave_study, 1) == (2, 1, 1)
        # as wave 2: imported completely, wave 1 unchanged
        ok, msg = process_upload_file(wave_study, collection(tmp_path, 'w2b.zip', WEEK2), 2)
        assert ok and 'into wave 2' in msg
        assert counts(wave_study, 2) == (2, 1, 1) and counts(wave_study, 1) == (2, 1, 1)
        assert [w.number for w in StudyWave.query.filter_by(study_id=wave_study).order_by(StudyWave.number)] == [1, 2]
        # more parts of the same collection into wave 2: nothing twice
        ok, msg = process_upload_file(wave_study, collection(tmp_path, 'w2c.zip', WEEK2), 2)
        assert 'nothing new' in msg and counts(wave_study, 2) == (2, 1, 1)


def test_another_ai_answer_does_not_get_the_new_sources(app, wave_study, tmp_path):
    """Before: the sources of the second collection were added to the AI answer of the first one."""
    with app.app_context():
        process_upload_file(wave_study, collection(tmp_path, 'w1.zip', WEEK1))
        ok, msg = process_upload_file(wave_study, collection(tmp_path, 'w2.zip', WEEK2))
        assert '1 AI answer(s) differ' in msg and 'new wave' in msg
        urls = [s.url for s in ResultAiSource.query.filter_by(study_id=wave_study)]
        assert urls == ['https://wiki.org/coffee']
        # the same answer again (e.g. a part file uploaded twice): its sources are found as before
        ok, msg = process_upload_file(wave_study, collection(tmp_path, 'w1b.zip', WEEK1))
        assert 'differ' not in msg


def test_compare_waves(app, wave_study, tmp_path):
    from app.utils.waves import compare_waves, wave_summary
    with app.app_context():
        process_upload_file(wave_study, collection(tmp_path, 'w1.zip', WEEK1))
        process_upload_file(wave_study, collection(tmp_path, 'w2.zip', WEEK2), 2)
        study = db.session.get(Study, wave_study)
        summary = wave_summary(study)
        assert [(w['number'], w['organic'], w['ai'], w['ai_sources']) for w in summary] == [(1, 2, 1, 1), (2, 2, 1, 1)]
        c = compare_waves(study, 1, 2)
        assert c['organic_overlap'] == pytest.approx(1 / 3)      # a.org in both, b.org and c.org in one each
        assert (c['new_urls'], c['dropped_urls']) == (1, 1)
        assert (c['ai_compared'], c['ai_changed']) == (1, 1)
        assert c['source_overlap'] == 0
        pair, = c['pairs']
        assert pair['query'] == 'coffee' and pair['ai_changed'] is True


def test_preview_suggests_a_new_wave(app, auth_client, wave_study, tmp_path, uploads):
    with app.app_context():
        process_upload_file(wave_study, collection(tmp_path, 'w1.zip', WEEK1))
        study = db.session.get(Study, wave_study)
        from app.models import User
        study.users.append(User.query.filter_by(email='admin@example.com').first())
        db.session.commit()
    with open(collection(tmp_path, 'w2.zip', WEEK2), 'rb') as f:
        data = f.read()
    r = auth_client.post(f'/study/{wave_study}/upload_results',
                         data={'results_file': [(io.BytesIO(data), 'RAT_Export_coffee.zip')]},
                         content_type='multipart/form-data', follow_redirects=True)
    page = r.get_data(as_text=True)
    assert 'This looks like a new collection of the same search queries.' in page
    assert '3 of 3 results of the file are already in this study' in page     # rank 1, rank 2 and the AI answer
    assert 'id="waveNew" value="2" form="confirmImportForm" checked' in page
    # confirming with the choice imports wave 2
    import re
    batch = re.search(r'name="filename" type="hidden" value="([0-9a-f]+)"', page).group(1)
    r = auth_client.post(f'/study/{wave_study}/confirm_upload', data={'filename': batch, 'wave': '2'}, follow_redirects=True)
    with app.app_context():
        assert counts(wave_study, 2) == (2, 1, 1)


def test_dashboard_export_and_methods_name_the_waves(app, auth_client, wave_study, tmp_path):
    from app.utils.methods_record import methods_markdown
    from app.views.export import StudyReport
    with app.app_context():
        process_upload_file(wave_study, collection(tmp_path, 'w1.zip', WEEK1))
        study = db.session.get(Study, wave_study)
        from app.models import User
        study.users.append(User.query.filter_by(email='admin@example.com').first())
        db.session.commit()
    page = auth_client.get(f'/{wave_study}/analysis').get_data(as_text=True)
    assert 'id="waveSummary"' not in page                        # one wave: no card
    with app.app_context():
        process_upload_file(wave_study, collection(tmp_path, 'w2.zip', WEEK2), 2)
    page = auth_client.get(f'/{wave_study}/analysis').get_data(as_text=True)
    assert 'id="waveSummary"' in page and 'Wave 1 → wave 2' in page and '1 of 1' in page
    with app.app_context():
        study = db.session.get(Study, wave_study)
        report = StudyReport(study)
        results = report.search_results()
        assert sorted(results['Wave'].tolist()) == [1, 1, 2, 2]
        assert report.ai_results()['Wave'].tolist() == [1, 2]
        assert sorted(report.ai_sources()['Wave'].tolist()) == [1, 2]
        assert 'Repeated collection in 2 waves' in methods_markdown(study)
