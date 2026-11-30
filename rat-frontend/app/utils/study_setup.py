"""
Getting started: the setup assistant for new studies and the example study of a new account.

The assistant is a chat with fixed questions and answer buttons (no language model): the same answers always
give the same study, and every setting it makes can be changed on the study page afterwards. STEPS is sent
to the browser (templates/studies/assistant.html), apply_answers() makes the study from the answers.
"""
import csv
import json
import os
import tempfile
from datetime import datetime

from .. import db
from ..models import Option, Question, QuestionType, Study

# --- the conversation ---------------------------------------------------------------------------------------
# "when": the step is asked only if an earlier answer has one of these values.
HUMAN_GOALS = ['relevance', 'ai', 'compare', 'hybrid', 'experiment', 'teaching']

STEPS = [
    {'id': 'name', 'kind': 'text',
     'ask': "Hi! I'll help you set up your study. It takes about a minute, and you can change everything "
            "afterwards. What should your study be called?",
     'hint': 'Only you see this name. Participants see a title you can set later.',
     'placeholder': 'e.g. Relevance of climate search results'},
    {'id': 'goal',
     'ask': 'What do you want to find out?',
     'options': [
         {'value': 'relevance', 'label': 'How relevant are search results?',
          'hint': 'People rate web results (classic relevance judgments).'},
         {'value': 'ai', 'label': 'How good are AI answers?',
          'hint': 'People rate AI answers, e.g. AI Overviews.'},
         {'value': 'compare', 'label': 'AI answers compared with web results',
          'hint': 'People rate both with the same questions.'},
         {'value': 'classify', 'label': 'Describe results automatically',
          'hint': 'Classifiers, e.g. readability or SEO - no participants.'},
         {'value': 'hybrid', 'label': 'Both: classifiers and people',
          'hint': 'Automatic classification plus ratings by people.'},
         {'value': 'experiment', 'label': 'Test my own material',
          'hint': 'Your own list of web addresses or AI answers, e.g. for an experiment.'},
         {'value': 'teaching', 'label': 'An exercise for a class',
          'hint': 'A small study students can take part in.'},
     ]},
    {'id': 'device', 'when': {'goal': HUMAN_GOALS},
     'ask': 'On which device should participants take part?',
     'options': [
         {'value': 'desktop', 'label': 'Computer or tablet',
          'hint': 'Participants on a phone are asked to use a larger screen. Every result page is saved in the '
                  'version of the device it was found with (desktop search: desktop page).'},
         {'value': 'mobile', 'label': 'Phone',
          'hint': 'For studies about mobile search. Result pages are saved as a phone shows them. '
                  'Collect the search results with a "(mobile)" engine of the extension, e.g. "Google (mobile)".'},
         {'value': 'mixed', 'label': 'Both', 'hint': 'Any device. Result pages are saved for desktop and phone; '
                                                     'every participant sees the version that fits the screen.'},
         # page versions: "Both" saves both, the others the version of the device of the search (study.page_device)
     ]},
    {'id': 'view', 'when': {'goal': ['relevance', 'compare', 'hybrid', 'experiment', 'teaching']},
     'ask': 'When participants open a web result, what should they see?',
     'options': [
         {'value': 'saved', 'label': 'A saved copy',
          'hint': 'Shows the page as it was at the time of the search, so the study can be repeated. RAT saves '
                  'the pages after the upload; this takes a while.'},
         {'value': 'live', 'label': 'The live website',
          'hint': 'Ready at once, but pages can change while the study runs.'},
     ]},
    {'id': 'grouping', 'when': {'goal': HUMAN_GOALS},
     'ask': 'Should one person rate all results of a search query?',
     'options': [
         {'value': 'whole', 'label': 'Yes, whole search queries',
          'hint': 'Good when you compare results of the same query. Several people still rate each query.'},
         {'value': 'single', 'label': 'No, single results',
          'hint': 'Each person gets results from different queries.'},
     ]},
    {'id': 'ratings', 'when': {'goal': HUMAN_GOALS},
     'ask': 'How many people should rate each result?',
     'options': [
         {'value': '1', 'label': 'One', 'hint': 'Fast; enough for an exercise.'},
         {'value': '3', 'label': 'Three', 'hint': 'Common for relevance judgments; lets you measure agreement.'},
         {'value': '5', 'label': 'Five', 'hint': 'More reliable, needs more participants.'},
         {'value': '0', 'label': 'As many as take part', 'hint': 'No limit: RAT spreads the ratings evenly.'},
     ]},
    {'id': 'surveys', 'when': {'goal': HUMAN_GOALS},
     'ask': 'Do you want short questionnaires before or after the ratings?',
     'options': [
         {'value': 'none', 'label': 'No', 'hint': 'You can add them later.'},
         {'value': 'pre', 'label': 'Before', 'hint': 'e.g. age group and search experience.'},
         {'value': 'post', 'label': 'After', 'hint': 'e.g. comments on the study.'},
         {'value': 'both', 'label': 'Before and after', 'hint': 'Both examples, ready to edit.'},
     ]},
    {'id': 'data',
     'ask': 'Last question: where do your search results come from?',
     'when': {'goal': ['relevance', 'ai', 'compare', 'classify', 'hybrid', 'teaching']},
     'options': [
         {'value': 'extension', 'label': 'I collect them with the RAT browser extension',
          'hint': 'You run your search queries in your browser; the extension saves the results.'},
         {'value': 'sampler', 'label': 'I need search queries first',
          'hint': 'The Query Sampler suggests and samples search queries for a topic.'},
         {'value': 'own', 'label': 'I have my own list (CSV)',
          'hint': 'Web addresses or AI answers you put together yourself.'},
     ]},
]

# --- what the answers set up ----------------------------------------------------------------------------------
RELEVANCE = ('How relevant is this result to the search query?', 'likert_scale',
             [('0', 'Not relevant'), ('1', 'Somewhat relevant'), ('2', 'Relevant'), ('3', 'Highly relevant')])
AI_QUALITY = ('How well does this AI answer respond to the search query?', 'likert_scale',
              [('1', 'Very poorly'), ('2', 'Poorly'), ('3', 'Fairly'), ('4', 'Well'), ('5', 'Very well')])
# one answer only (radio buttons); 'true_false' is the stored type of single choice questions
AI_CORRECT = ('As far as you can tell, is the information in this answer correct?', 'true_false',
              [('2', 'Yes'), ('1', 'Partly'), ('0', 'No'), ('-1', 'I cannot tell')])
TRUST = ('How trustworthy does this result seem to you?', 'likert_scale',
         [('1', 'Not at all'), ('2', 'Slightly'), ('3', 'Moderately'), ('4', 'Very'), ('5', 'Completely')])
COMMENT = ('Comment', 'long_text', [])   # text questions are marked "(optional)" on the page

GOALS = {
    # mode, result types participants assess, questions, task shown to participants
    'relevance': ('human', ['organic'], [RELEVANCE],
                  'Look at each search result and rate how relevant it is to the search query.'),
    'ai': ('human', ['ai_overview'], [AI_QUALITY, AI_CORRECT],
           'Read each AI answer and rate how well it responds to the search query.'),
    'compare': ('human', ['organic', 'ai_overview'], [RELEVANCE, TRUST],
                'You will see web results and AI answers. Rate each one: how relevant is it to the search query, '
                'and how trustworthy does it seem?'),
    'classify': ('algorithmic', [], [], ''),
    'hybrid': ('hybrid', ['organic'], [RELEVANCE],
               'Look at each search result and rate how relevant it is to the search query.'),
    'experiment': ('human', ['organic', 'ai_overview'], [RELEVANCE, COMMENT],
                   'Look at each result and rate how relevant it is to the search query.'),
    'teaching': ('human', ['organic'], [RELEVANCE, COMMENT],
                 'Look at each search result and rate how relevant it is to the search query.'),
}

PRE_SURVEY = [
    {'id': 'age_group', 'type': 'single_choice', 'title': 'Your age group', 'mandatory': False,
     'options': [{'value': '1', 'label': 'Under 25'}, {'value': '2', 'label': '25-39'},
                 {'value': '3', 'label': '40-59'}, {'value': '4', 'label': '60 or older'},
                 {'value': '0', 'label': 'Prefer not to say'}]},
    {'id': 'search_frequency', 'type': 'single_choice', 'title': 'How often do you use search engines?',
     'mandatory': False,
     'options': [{'value': '4', 'label': 'Several times a day'}, {'value': '3', 'label': 'About once a day'},
                 {'value': '2', 'label': 'A few times a week'}, {'value': '1', 'label': 'Less often'}]},
]
POST_SURVEY = [
    {'id': 'comments', 'type': 'long_text', 'title': 'Do you have any comments on this study?', 'mandatory': False},
]

NEXT_STEP = {
    'extension': 'Next: collect search results with the browser extension and upload the file '
                 '(Data Collection & Upload).',
    'sampler': 'Next: create search queries with the Query Sampler (menu "New Query Sampler"), then collect the '
               'results with the browser extension.',
    'own': 'Next: fill in the CSV template and upload it ("Import your own data instead" under Data Collection '
           '& Upload).',
}


def _add_questions(study, questions):
    for position, (title, display, options) in enumerate(questions, start=1):
        qtype = QuestionType.query.filter_by(display=display).first()
        if not qtype:
            continue
        q = Question(title=title, questiontype=qtype, position=position, study=study)
        db.session.add(q)
        for i, (value, label) in enumerate(options, start=1):
            db.session.add(Option(value=value, label=label, position=i, question=q))


def apply_answers(study, answers, dry_run=False):
    """Set up the (new, empty) study from the assistant's answers. Returns (what was set, next step), for the
    researcher. dry_run: only describe it (the summary in the chat before the study is made)."""
    goal = answers.get('goal') if answers.get('goal') in GOALS else 'relevance'
    mode, types, questions, task = GOALS[goal]
    done = []
    study.study_mode = mode
    done.append({'human': 'Scenario: Human Assessment', 'algorithmic': 'Scenario: Automatic Classification',
                 'hybrid': 'Scenario: Hybrid (classifiers and people)'}[mode])
    if types:
        study.assessable_result_types_text = ','.join(types)
        names = {'organic': 'web results', 'ai_overview': 'AI answers (AI Overviews)'}
        done.append('Participants assess: ' + ' and '.join(names[t] for t in types))
    if questions:
        if not dry_run:
            _add_questions(study, questions)
        done.append(f'{len(questions)} question(s): ' + '; '.join(q[0] for q in questions))
    if task:
        study.task = task
        done.append('Task description for participants')
    if mode in ('human', 'hybrid'):
        view = answers.get('view')
        study.live_link_mode = mode == 'human' and (view == 'live' if view in ('live', 'saved') else
                                                    ('ai_overview' in types and 'organic' not in types))
        if 'organic' in types:
            done.append('Web results are shown ' + ('live' if study.live_link_mode else 'as saved copies'))
        device = answers.get('device') if answers.get('device') in ('desktop', 'mobile', 'mixed') else 'desktop'
        study.device = device
        study.page_device = 'both' if device == 'mixed' else 'search'
        done.append({'desktop': 'Made for computers and tablets', 'mobile': 'Made for phones',
                     'mixed': 'Made for any device'}[device])
        whole = answers.get('grouping', 'whole') != 'single'
        study.group_by_query = study.limit_by_query = whole
        study.max_queries_per_participant = 0 if whole else -1
        done.append('Results are given out by ' + ('whole search queries' if whole else 'single result'))
        ratings = answers.get('ratings')
        study.ratings_per_item = int(ratings) if ratings in ('1', '3', '5') else None
        done.append(f'{ratings} rating(s) per result' if study.ratings_per_item else 'No limit of ratings per result')
        surveys = answers.get('surveys', 'none')
        if surveys in ('pre', 'both'):
            study.pre_survey_json = json.dumps(PRE_SURVEY)
            done.append('Example pre-survey (age group, search experience)')
        if surveys in ('post', 'both'):
            study.post_survey_json = json.dumps(POST_SURVEY)
            done.append('Example post-survey (comments)')
    if mode in ('algorithmic', 'hybrid'):
        study.live_link_mode = False            # classifiers need saved pages: Live Link only for human assessment
    if mode in ('algorithmic', 'hybrid'):
        done.append('Classifiers: choose them on the study page once your results are uploaded')
    source = 'own' if goal == 'experiment' else answers.get('data', 'extension')
    return done, NEXT_STEP.get(source, NEXT_STEP['extension'])


def preview(answers):
    """What apply_answers() would set, without making a study."""
    return apply_answers(Study(), answers, dry_run=True)


# --- the example study ----------------------------------------------------------------------------------------
EXAMPLE_NAME = 'Example: relevance of search results and AI answers'
EXAMPLE_DESCRIPTION = ('Example study to try RAT: 3 search queries with web results and AI answers. The results '
                       'were put together by hand for this example (not taken from a real search engine). Try '
                       'the pretest, take part yourself, look at the analysis - and delete the study when you no '
                       'longer need it.')
EXAMPLE_WELCOME = ('## Welcome!\n\nThis is the example study of RAT. You will see results for three search '
                   'queries - links to web pages and AI answers - and rate how relevant each one is to its search '
                   'query. It takes about 5 minutes.')
EXAMPLE_COMPLETION = 'Thank you! This was the example study. Your answers appear in the analysis of the study.'

# (query, [(title, url, snippet)], AI answer, [(source title, source url)])
EXAMPLE_DATA = [
    ('how does photosynthesis work', [
        ('Photosynthesis - Wikipedia', 'https://en.wikipedia.org/wiki/Photosynthesis',
         'Encyclopedia article on how plants, algae and some bacteria turn light energy into chemical energy.'),
        ('Photosynthesis | Definition, Formula, Process | Britannica', 'https://www.britannica.com/science/photosynthesis',
         'Overview of the process, its overall formula, and the light-dependent and light-independent reactions.'),
        ('Light-dependent reactions - Wikipedia', 'https://en.wikipedia.org/wiki/Light-dependent_reactions',
         'The first stage of photosynthesis, in which light energy is captured in the thylakoid membranes.'),
        ('Calvin cycle - Wikipedia', 'https://en.wikipedia.org/wiki/Calvin_cycle',
         'The light-independent reactions that fix carbon dioxide into sugars.'),
        ('Chlorophyll - Wikipedia', 'https://en.wikipedia.org/wiki/Chlorophyll',
         'The green pigment that absorbs light in plants; structure, types and role in photosynthesis.'),
     ],
     'Photosynthesis is the process by which plants, algae and some bacteria use the energy of light to make '
     'sugar from carbon dioxide and water, releasing oxygen. It happens in two stages: the light-dependent '
     'reactions capture light energy, and the Calvin cycle uses that energy to build sugars.',
     [('Photosynthesis - Wikipedia', 'https://en.wikipedia.org/wiki/Photosynthesis'),
      ('Photosynthesis | Britannica', 'https://www.britannica.com/science/photosynthesis')]),
    ('what causes the northern lights', [
        ('Aurora - Wikipedia', 'https://en.wikipedia.org/wiki/Aurora',
         'Article on the natural light displays near the polar regions and how they form.'),
        ('Aurora | NOAA Space Weather Prediction Center', 'https://www.swpc.noaa.gov/phenomena/aurora',
         'Explanation of the aurora and how space weather affects where it can be seen.'),
        ('Solar wind - Wikipedia', 'https://en.wikipedia.org/wiki/Solar_wind',
         'The stream of charged particles released from the Sun.'),
        ('Magnetosphere - Wikipedia', 'https://en.wikipedia.org/wiki/Magnetosphere',
         "The region around a planet shaped by its magnetic field, including Earth's."),
        ('Geomagnetic storm - Wikipedia', 'https://en.wikipedia.org/wiki/Geomagnetic_storm',
         "Disturbances of Earth's magnetosphere caused by the solar wind."),
     ],
     "The northern lights (aurora borealis) appear when charged particles from the Sun, carried by the solar "
     "wind, are guided by Earth's magnetic field towards the polar regions. There they collide with gases in the "
     "upper atmosphere, which then give off light - green and red from oxygen, blue and purple from nitrogen.",
     [('Aurora - Wikipedia', 'https://en.wikipedia.org/wiki/Aurora'),
      ('Aurora | NOAA SWPC', 'https://www.swpc.noaa.gov/phenomena/aurora')]),
    ('who invented the printing press', [
        ('Printing press - Wikipedia', 'https://en.wikipedia.org/wiki/Printing_press',
         'History of the printing press, from early woodblock printing to the movable-type press.'),
        ('Johannes Gutenberg - Wikipedia', 'https://en.wikipedia.org/wiki/Johannes_Gutenberg',
         'Biography of the German goldsmith and inventor of the movable-type printing press in Europe.'),
        ('Johannes Gutenberg | Biography, Printing Press | Britannica',
         'https://www.britannica.com/biography/Johannes-Gutenberg',
         "Gutenberg's life, his invention and its effect on European culture."),
        ('Movable type - Wikipedia', 'https://en.wikipedia.org/wiki/Movable_type',
         'Printing with movable components, with early forms in China and Korea.'),
        ('Gutenberg Bible - Wikipedia', 'https://en.wikipedia.org/wiki/Gutenberg_Bible',
         'The first major book printed in Europe with movable metal type.'),
     ],
     'Johannes Gutenberg developed the movable-type printing press in Mainz, Germany, around 1440. Printing '
     'with movable type had been invented earlier in China and Korea, but Gutenberg\'s press with metal type '
     'made printing fast and cheap and spread quickly across Europe.',
     [('Johannes Gutenberg - Wikipedia', 'https://en.wikipedia.org/wiki/Johannes_Gutenberg'),
      ('Movable type - Wikipedia', 'https://en.wikipedia.org/wiki/Movable_type')]),
]


def _example_csv(path):
    header = ['query', 'engine', 'country', 'lang', 'page', 'type', 'rank', 'title', 'url', 'snippet',
              'ai_full_text', 'source_type', 'image_url']
    with open(path, 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(header)
        for query, results, answer, sources in EXAMPLE_DATA:
            w.writerow([query, 'example', 'us', 'en', 1, 'ai_overview', '', '', '', '', answer, '', ''])
            for rank, (title, url) in enumerate(sources, start=1):
                w.writerow([query, 'example', 'us', 'en', 1, 'ai_source', rank, title, url, '', '', 'inline', ''])
            for rank, (title, url, snippet) in enumerate(results, start=1):
                w.writerow([query, 'example', 'us', 'en', 1, 'organic', rank, title, url, snippet, '', '', ''])


def create_example_study(user):
    """The ready-to-try example study (live websites: works at once, no pages to save). Returns the study."""
    from ..views.study import check_and_update_status, process_upload_file
    study = Study(name=EXAMPLE_NAME, description=EXAMPLE_DESCRIPTION, status=0, created_at=datetime.now(),
                  visible=True, is_example=True, study_mode='human', live_link_mode=True, show_urls=True,
                  show_ai_sources=True, assessable_result_types_text='organic,ai_overview',
                  group_by_query=True, limit_by_query=True, max_queries_per_participant=0,
                  task='Rate how relevant each result is to its search query.',
                  participant_title='Example study', show_description_after_join=True,
                  participant_description=EXAMPLE_WELCOME, completion_text=EXAMPLE_COMPLETION,
                  pre_survey_json=json.dumps(PRE_SURVEY[1:]), post_survey_json=json.dumps(POST_SURVEY))
    study.users.append(user)
    db.session.add(study)
    db.session.flush()
    _add_questions(study, [RELEVANCE, COMMENT])
    user.example_study_created = True
    db.session.commit()
    folder = tempfile.mkdtemp(prefix='rat-example-')
    path = os.path.join(folder, 'example.csv')
    try:
        _example_csv(path)
        ok, message = process_upload_file(study.id, path)
    finally:
        try:
            os.remove(path)
            os.rmdir(folder)
        except OSError:
            pass
    if not ok:
        raise RuntimeError(message)
    check_and_update_status(study)
    return study
