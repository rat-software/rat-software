"""
Fixes from the second UX walk-through (2026-11-26): the search query is always shown next to the result,
the setup assistant's correctness question allows one answer only, survey headings in the study language,
no doubled "(optional)", plainer field names on the study page.
"""
from app import db
from app.models import Question, QuestionType, Study

from .test_assignment import make_study, new_participant  # noqa: F401  (fixture and helpers)


def _remember(client, pid):
    from app.utils import participant_session
    with client.session_transaction() as s:
        s[participant_session.SESSION_KEY] = [pid]


def _assessment_page(app, client, sid):
    """Join like a participant (invitation link) and open the first assessment page."""
    r = client.post(f'/join/{sid}', data={'new': 'y'})
    pid = int(r.location.rstrip('/').rsplit('/', 1)[1])
    return client.get(f'/assessment/{pid}/{sid}', follow_redirects=True).get_data(as_text=True)


def test_query_is_shown_without_a_placeholder_in_the_task(app, client, make_study):
    sid = make_study(queries=1, results=2, live_link_mode=True, task='Rate how relevant each result is to its search query.')
    page = _assessment_page(app, client, sid)
    assert 'class="rat-query' in page
    assert '>query 0</div>' in page


def test_query_is_shown_without_any_task(app, client, make_study):
    sid = make_study(queries=1, results=2, live_link_mode=True)
    page = _assessment_page(app, client, sid)
    assert '>query 0</div>' in page


def test_query_placeholder_in_the_task_still_works(app, client, make_study):
    sid = make_study(queries=1, results=2, live_link_mode=True, task='Is the result relevant for [QUERY]?')
    page = _assessment_page(app, client, sid)
    assert '<strong>query 0</strong>' in page


def test_optional_is_not_shown_twice(app, client, make_study):
    sid = make_study(queries=1, results=2, live_link_mode=True)
    with app.app_context():
        long_text = db.session.query(QuestionType).filter_by(display='long_text').first()
        db.session.add(Question(title='Comment (optional)', position=3, study_id=sid, questiontype_id=long_text.id))
        db.session.add(Question(title='Remarks', position=4, study_id=sid, questiontype_id=long_text.id))
        db.session.commit()
    page = _assessment_page(app, client, sid)
    assert 'Comment (optional)</b></div>' in page                        # nothing added to the title
    assert 'Remarks</b> <span class="text-muted small fw-normal">(optional)</span>' in page


def test_assistant_correctness_question_allows_one_answer(app):
    from app.utils import study_setup
    title, display, options = study_setup.AI_CORRECT
    assert display == 'true_false'                    # single choice: radio buttons, one stored value
    assert [label for _, label in options] == ['Yes', 'Partly', 'No', 'I cannot tell']
    assert study_setup.COMMENT[0] == 'Comment'        # the page adds "(optional)" itself


def test_survey_heading_is_in_the_study_language(app, client, make_study):
    survey = '[{"id": "q_pre_a", "title": "Age", "type": "short_text", "mandatory": false}]'
    sid = make_study(queries=1, results=1, pre_survey_json=survey, post_survey_json=survey,
                     participant_language='de')
    with app.app_context():
        pid = new_participant(sid, 1).id
    _remember(client, pid)
    pre = client.get(f'/study/{sid}/survey/pre/{pid}').get_data(as_text=True)
    post = client.get(f'/study/{sid}/survey/post/{pid}').get_data(as_text=True)
    assert 'Ein paar Fragen vorab' in pre and 'Pre-Survey' not in pre
    assert 'Ein paar Fragen zum Schluss' in post and 'Post-Survey' not in post


def test_survey_heading_in_english(app, client, make_study):
    survey = '[{"id": "q_pre_a", "title": "Age", "type": "short_text", "mandatory": false}]'
    sid = make_study(queries=1, results=1, pre_survey_json=survey)
    with app.app_context():
        pid = new_participant(sid, 1).id
    _remember(client, pid)
    pre = client.get(f'/study/{sid}/survey/pre/{pid}').get_data(as_text=True)
    assert 'A few questions before you start' in pre


def test_survey_headings_exist_in_every_participant_language():
    from app.utils import i18n
    for lang in ('de', 'es', 'fr', 'it', 'nl', 'pl'):
        for text in ('A few questions before you start', 'A few questions to finish'):
            translated = i18n.CATALOGS[lang][text]
            assert translated and translated != text


def test_study_page_uses_plain_field_names(app, auth_client, make_study):
    sid = make_study(queries=1, results=1)
    with app.app_context():
        from app.models import User
        study = db.session.get(Study, sid)
        study.users.append(User.query.filter_by(email='admin@example.com').first())
        db.session.commit()
    page = auth_client.get(f'/study/{sid}').get_data(as_text=True)
    for new in ('Task for participants', 'Welcome text', 'End page text', 'Show the sources cited in AI answers',
                'Save study settings', 'The link works once all required steps in "Ready to start?" are done.'):
        assert new in page, new
    for old in ('Task Description Instructions', 'Introduction Welcome Text', 'Fulfillment / Goodbye',
                'ai generated answers', 'Save Study Configurations', 'will remain limited'):
        assert old not in page, old
