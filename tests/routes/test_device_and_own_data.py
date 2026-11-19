"""
Device of a study (desktop / mobile / both), screen width of participants, and own data: Excel files, chatbot
answers and dialogues, Markdown in AI answers.
"""
import io
import json
from datetime import datetime

import pandas as pd

from app import db
from app.models import Answer, Participant, ResultAi, ResultChatbot, Study, User
from app.utils import study_setup

from .test_assignment import make_study  # noqa: F401  (fixture)

PHONE_TEXT = 'This study is made for a computer or tablet.'


# --- device -----------------------------------------------------------------------------------------------

def test_desktop_studies_ask_phone_users_for_a_larger_screen(app, client, make_study):
    sid = make_study(queries=1, results=1, live_link_mode=True)
    page = client.get(f'/join/{sid}').get_data(as_text=True)
    assert PHONE_TEXT in page and 'rat-phone-only' in page          # only shown on phone-sized screens (CSS)
    for device in ('mobile', 'mixed'):
        with app.app_context():
            db.session.get(Study, sid).device = device
            db.session.commit()
        assert PHONE_TEXT not in client.get(f'/join/{sid}').get_data(as_text=True)


def test_screen_width_is_saved_once_and_flagged_in_desktop_studies(app, client, make_study):
    sid = make_study(queries=1, results=2, group_by_query=False, live_link_mode=True)
    r = client.post(f'/join/{sid}', data={'new': 'y'})
    pid = int(r.location.rstrip('/').rsplit('/', 1)[1])
    for width in ('390', '1400'):                                # the first answer counts
        client.get(f'/assessment/{pid}/{sid}', follow_redirects=True)
        with app.app_context():
            q_ids = [a.question_id for a in db.session.query(Answer).filter_by(participant_id=pid, status=0)]
        client.post(f'/assessment/{pid}/{sid}', data={f'question_{q}': 'true' for q in q_ids}
                    | {'submit': '1', 'screen_width': width})
    with app.app_context():
        assert db.session.get(Participant, pid).screen_width == 390
        from app.utils.quality import participant_quality
        study = db.session.get(Study, sid)
        assert 'small screen' in participant_quality(study)[0][pid]['flags']
        study.device = 'mixed'
        db.session.commit()
        assert 'small screen' not in participant_quality(study)[0][pid]['flags']
        from app.utils.methods_record import methods_markdown
        record = methods_markdown(study)
        assert 'Made for: desktop and mobile;' in record and '1 of them used a phone-sized screen' in record


def test_participants_page_shows_the_screen_width(app, auth_client, make_study):
    sid = make_study(queries=1, results=1)
    with app.app_context():
        study = db.session.get(Study, sid)
        study.users.append(User.query.filter_by(email='admin@example.com').first())
        p = Participant(name=f'dev{sid}', password=1234, created_at=datetime.now(), screen_width=375)
        p.studies.append(study)
        db.session.add(p)
        db.session.commit()
    page = auth_client.get(f'/study/{sid}/participants').get_data(as_text=True)
    assert '375 px' in page and 'fa-mobile-screen' in page


def test_assistant_sets_the_device():
    done, _ = study_setup.preview({'goal': 'relevance', 'device': 'mobile'})
    assert 'Made for phones' in done
    assert 'device' in [s['id'] for s in study_setup.STEPS]


# --- own data ------------------------------------------------------------------------------------------------

def _excel(rows):
    from app.views.study import OWN_DATA_COLUMNS
    out = io.BytesIO()
    pd.DataFrame(rows, columns=OWN_DATA_COLUMNS).to_excel(out, sheet_name='results', index=False)
    return out.getvalue()


def test_excel_template_has_examples_and_explanations(app, auth_client):
    r = auth_client.get('/study/download_template/own_data.xlsx')
    assert r.status_code == 200
    book = pd.ExcelFile(io.BytesIO(r.data))
    assert book.sheet_names == ['results', 'How to fill in']
    results = book.parse('results')
    assert set(results['type']) >= {'organic', 'ai_overview', 'chatbot', 'ai_source', 'image'}
    assert 'turn' in results.columns and 'prompt' in results.columns
    csv_template = auth_client.get('/study/download_template/manual_results').get_data(as_text=True)
    assert csv_template.splitlines()[0].endswith('turn,prompt')


def test_excel_import_with_chatbot_dialogue_and_markdown(app, make_study, tmp_path):
    from app.views.study import OWN_DATA_EXAMPLES, process_upload_file
    sid = make_study(queries=0, results=0)
    path = tmp_path / 'own.xlsx'
    path.write_bytes(_excel(OWN_DATA_EXAMPLES))
    with app.app_context():
        ok, message = process_upload_file(sid, str(path))
        assert ok, message
        assert '1 chatbot answers' in message and '1 AI Overviews' in message
        chat = db.session.query(ResultChatbot).filter_by(study_id=sid).one()
        assert chat.answer_html.count('rat-turn-user') == 2 and chat.answer_html.count('rat-turn-bot') == 2
        assert 'I do not like museums. What else?' in chat.answer_html
        assert chat.engine_text.endswith('(own data)')
        ai = db.session.query(ResultAi).filter_by(study_id=sid).one()
        assert '<strong>Photosynthesis</strong>' in ai.answer_html and '<li>' in ai.answer_html
        # imported again: nothing twice
        ok, message = process_upload_file(sid, str(path))
        assert db.session.query(ResultChatbot).filter_by(study_id=sid).count() == 1
        db.session.query(ResultChatbot).filter_by(study_id=sid).delete()
        db.session.query(ResultAi).filter_by(study_id=sid).delete()
        db.session.commit()


def test_single_chatbot_answer_without_dialogue_markup(app, make_study, tmp_path):
    from app.views.study import process_upload_file
    sid = make_study(queries=0, results=0)
    path = tmp_path / 'answers.csv'
    pd.DataFrame([{'query': 'what is RAT', 'engine': 'chatbot-b', 'country': 'xx', 'lang': 'xx', 'type': 'chatbot',
                   'ai_full_text': 'A tool for **search studies**.\nSecond line.'}]).to_csv(path, index=False)
    with app.app_context():
        ok, message = process_upload_file(sid, str(path))
        assert ok, message
        chat = db.session.query(ResultChatbot).filter_by(study_id=sid).one()
        assert 'rat-dialogue' not in chat.answer_html
        assert '<strong>search studies</strong>' in chat.answer_html and '<br' in chat.answer_html
        db.session.delete(chat)
        db.session.commit()


def test_upload_accepts_excel(app, auth_client, make_study):
    sid = make_study(queries=0, results=0)
    with app.app_context():
        study = db.session.get(Study, sid)
        study.users.append(User.query.filter_by(email='admin@example.com').first())
        db.session.commit()
    from app.views.study import OWN_DATA_EXAMPLES
    r = auth_client.post(f'/study/{sid}/upload_results',
                         data={'results_file': (io.BytesIO(_excel(OWN_DATA_EXAMPLES)), 'own.xlsx')},
                         content_type='multipart/form-data')
    assert r.status_code == 302 and f'/study/{sid}/upload_results/' in r.location     # to the preview
    preview = auth_client.get(r.location).get_data(as_text=True)
    assert 'how does photosynthesis work' in preview
    plain = ' '.join(preview.replace('<strong>', '').replace('</strong>', '').split())
    assert '1 chatbot answers (2 turns)' in plain
