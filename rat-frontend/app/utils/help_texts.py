"""
Help texts of the researcher pages, in one place.

Each entry: key -> (short text, help page or None). The help page is a file in rat-frontend/docs (shown at
/help/<page>, and the same files can be synchronised to the GitBook knowledge base); "page#anchor" jumps to
a heading (anchor = heading text in lower case, spaces as hyphens).

Templates show a text with {{ help('key') }} (question-mark button: the text and a "Learn more" link) or use
the plain text with help_text('key'). tests/routes/test_help.py checks that every key used in a template
exists here, that every entry is used, and that every page and anchor exists.

Terms: rat-frontend/docs/glossary.md. Texts for participants are not here (they are translated, see i18n.py).
"""
from markupsafe import Markup, escape

HELP = {
    # --- dashboard --------------------------------------------------------------------------------------
    'dashboard.extension': (
        'Collect search results with the RAT browser extension in your own Chrome browser. Its results file is '
        'what you upload to a RAT study. Back up your study sessions in the extension before you update it.',
        'extension#update-the-extension'),

    # --- new study --------------------------------------------------------------------------------------
    'new_study.name': (
        'Shown in your list of studies. Participants see it too, unless you set a title for participants later.',
        'participants#title-for-participants'),
    'new_study.description': ('Optional, only for you and your team.', None),

    # --- study page: top and data -----------------------------------------------------------------------
    'study.header': (
        'The main page of your study: collect data, set up the study, invite participants and see the results. '
        'Use "Actions" to rename, copy or delete the study.',
        'README#where-to-start'),
    'study.extension': (
        'Collect search results with the RAT browser extension in your own Chrome browser, then upload its '
        'results file below.',
        'extension#collect-search-results'),
    'study.upload': (
        'Upload the ZIP file(s) from the export of the extension. A large study comes as several part files: '
        'select all of them at once. You see a preview before anything is imported.',
        'upload#upload-a-results-file'),
    'participants.screen': ('Width of the participant\'s browser window when they gave the first answer. Below 768 px '
                            'it is usually a phone. In desktop studies these participants get the hint "small screen".',
                            'monitoring#screen-width'),
    'study.own_data': (
        'Results that do not come from the extension: your own web addresses or texts. Presenting made-up texts as '
        'real AI answers is deception: plan a debriefing (e.g. in the text of the last page) and tell your ethics board.',
        'upload#import-your-own-data'),
    'study.collection_progress': (
        'RAT saves a copy of each result page (screenshot and HTML) in the background. Participants can start '
        'once this is finished, unless you use Live Link mode.',
        'upload#pages-that-could-not-be-saved'),
    'study.data_summary': ('What has been imported so far, by result type; with results of desktop and phone '
                           'searches also how many of each.', 'upload#check-the-preview'),

    # --- study page: human assessment -------------------------------------------------------------------
    'study.human_settings': (
        'Everything participants see and do: the task, your questions, welcome and consent, surveys, the '
        'language and how much each person assesses.',
        'study-setup#choose-the-scenario'),
    'study.task_description': (
        'Optional. Shown above every result while participants assess it. Say what to look at, e.g. "How '
        'relevant is this result for the search query [QUERY]?" – [QUERY] is replaced by the search query.',
        'study-setup#task-description'),
    'study.questionnaire': (
        'The questions participants answer for every result. Needed for human assessment: at least one question.',
        'questionnaire#question-types'),
    'study.onboarding': (
        'Optional pages before and after the assessment: welcome text, consent, pre-survey, post-survey and '
        'the text of the last page.',
        'participants#welcome-page'),
    'study.consent': (
        'Optional. If filled in, participants read this first and must agree before a name and code are created; '
        'the time of the consent is in the export. Typical content: purpose, data stored and for how long, '
        'voluntary participation, how to withdraw, contact.',
        'participants#consent'),
    'study.completion_text': (
        'Optional. Shown on the last page when a participant has finished everything, e.g. with a reward code. '
        'Without it participants see a short standard thank-you.',
        'participants#completion-link'),
    'study.url_filters': (
        'Optional. Leave out results from certain domains or web addresses, e.g. your own website.',
        'assessment-settings#url-filters'),
    'study.rank_ranges': (
        'Optional. Only results at these ranks are assessed, e.g. 1-3 and 8-10. Empty: all ranks.',
        'assessment-settings#rank-filters'),
    'study.assignment': (
        'How the results are shared out among the participants.',
        'assessment-settings#whole-search-queries'),
    'study.items_per_query': (
        'Optional. Each participant gets at most this many results of a search query - the ones with the fewest '
        'ratings so far, the result types taking turns. So participant A and B get different sets of the same '
        'query, and all results get rated about equally often.',
        'assessment-settings#whole-search-queries'),
    'study.max_rank': (
        'Optional. Only results up to this rank are assessed, e.g. 10 for the first ten results.',
        'assessment-settings#rank-filters'),
    'study.max_results': (
        'Each participant assesses at most this many results in total (all search queries and result types '
        'together), then they are finished.',
        'assessment-settings#limits'),
    'study.language': (
        'Language of the buttons, hints and messages participants see. Your own texts (questions, welcome '
        'text, surveys) are shown as you write them.',
        'participants#language-and-own-texts'),
    'study.ratings_per_result': (
        'Optional. A result is no longer given to new participants once this many have rated it (excluded '
        'participants do not count). Use 2 or more if you want to measure agreement.',
        'assessment-settings#ratings-per-result'),
    'study.duplicates': (
        'Ticked: a web address that appears for several search queries is assessed only once in the whole '
        'study. Not ticked: it is assessed again for each search query.',
        'assessment-settings#identical-urls'),
    'study.result_types': (
        'Which result types participants assess. Only the types found in your uploaded data are listed. '
        'Needed for human assessment: at least one.',
        'study-setup#result-types-to-assess'),
    'study.what_participants_see': (
        'What participants see besides the page itself.',
        'study-setup#what-participants-see'),
    'study.show_urls': (
        'Show the web address of each result. It can influence judgements (e.g. a well-known brand); hide it '
        'for a blind assessment. Always shown in Live Link mode.',
        'study-setup#what-participants-see'),
    'study.show_ai_sources': (
        'Show the sources an AI Overview cites below the answer.',
        'study-setup#what-participants-see'),
    'study.assess_failed': (
        'Participants then open the live website instead of the saved page. The page may have changed since '
        'the search; note this in your methods section.',
        'assessment-settings#pages-that-could-not-be-saved'),
    'study.completion_url': (
        'Optional, for panels: e.g. the Prolific completion URL (https://app.prolific.com/submissions/'
        'complete?cc=...). Participants who have finished everything are sent there automatically.',
        'participants#completion-link'),

    # --- study page: classifiers ------------------------------------------------------------------------
    'study.classifiers': (
        'Built-in classifiers score each saved page automatically, e.g. its readability. They need saved pages, '
        'so they do not work in Live Link mode.',
        'classifiers#built-in-classifiers'),
    'study.whole_queries': (
        'On: each participant gets all results of one search query, then the next query, so results are judged in '
        'the context of their query. Off: single results mixed from all queries, the least rated first, so every '
        'result is rated about equally often.',
        'assessment-settings#whole-search-queries'),
    'study.queries_per_participant': (
        'How many search queries one participant gets, e.g. 2. Empty or 0: all of them. With many queries, a limit '
        'keeps the session short.',
        'assessment-settings#limits'),
    'study.advanced': (
        'The less common settings: URL and rank filters, whole search queries or mixed results, limits per '
        'participant and duplicates across search queries. Settings saved there apply even when this section is '
        'hidden ("In use" lists them).',
        'assessment-settings#whole-search-queries'),
    'llm.base_url': (
        'Address of the model service, e.g. http://localhost:11434/v1 (Ollama), https://api.openai.com/v1, '
        'https://openrouter.ai/api/v1 or mlx://local (Mac). The RAT server calls it, so it must be reachable from '
        'there.',
        'classifiers#connection-and-costs'),
    'llm.api_key': (
        'The key of the model service. RAT stores it encrypted and uses it only on its server to call the model; it '
        'is not shown again and is in no export. Local models often need none. Left empty, a saved key is kept.',
        'classifiers#connection-and-costs'),
    'llm.model': (
        'The model name exactly as the service writes it, e.g. llama3.2:latest (Ollama) or '
        'google/gemini-3.1-flash-lite (OpenRouter).',
        'classifiers#connection-and-costs'),
    'llm.prompt': (
        'Your instruction. {query} is replaced by the search query; the text of the page is added after the prompt. '
        'Ask for one JSON object: each of its fields becomes a column in the export (Value_<field>).',
        'classifiers#llm-tasks'),
    'llm.max_input': (
        'The page text (or HTML) is cut after this many characters (default 3000 for text, 15000 for HTML). '
        'Longer inputs cost more and take longer.',
        'classifiers#llm-tasks'),
    'llm.input_format': (
        'Text: the visible text of the page, for questions about the content. HTML: the page with its links, '
        'images and structure (without scripts, styles and the page head), for questions about links, '
        'advertising or the layout. For AI answers both are the stored answer.',
        'classifiers#llm-tasks'),
    'study.waves': (
        'A wave is one collection of the search queries. Upload a new collection (e.g. one week later) as a new wave: '
        'the waves are compared on the analysis page. Further part files of the same collection go into the same wave.',
        'copy-archive#repeat-a-study'),
    'study.import_preview': (
        'Check the numbers against what you collected: search queries, results, AI answers and images. Files that '
        'could not be read are listed and not imported. Nothing is saved until you confirm.',
        'upload#check-the-preview'),
    'export.archive': (
        'Screenshots and source code of the saved pages, for archiving or qualitative analysis. It can make the '
        'export much larger and slower; leave it out if you only need the data.',
        'export#start-an-export'),
    'analysis.group_by_key': (
        'LLM tasks answer with a JSON object. Choose the field to count, e.g. stance.',
        'analysis#classifier-results'),
    'study.llm': (
        'LLM tasks run when the study is classified, on the RAT server in the background. Costs of the '
        'language model service may apply.',
        'classifiers#llm-tasks'),
    'study.classifier_progress': (
        'How many results the selected classifiers have processed so far.',
        'classifiers#built-in-classifiers'),
    'study.llm_tasks': (
        'Your own instructions to a language model (any OpenAI-compatible service, e.g. a local Ollama or a '
        'cloud API). The text of each saved page is sent with your prompt; the answer becomes a column in the '
        'export.',
        'classifiers#llm-tasks'),
    'llm.max_tokens': (
        'Length of the model\'s answer, about 0.75 words per token. Too low and the answer is cut off and asked '
        'again (the study page then says how often). 500 is enough for a label and a reason of a few sentences.',
        'classifiers#connection-and-costs'),

    # --- study page: results ----------------------------------------------------------------------------
    'study.analysis': (
        'Charts and tables of your data and the answers, including the agreement between participants.',
        'analysis#overview'),
    'study.export': (
        'All data as Excel and CSV files in one ZIP file, with a methods record and a codebook, e.g. for SPSS, '
        'R or Excel.',
        'export#start-an-export'),

    # --- participant list -------------------------------------------------------------------------------
    'participants.finished': ('Number of results (or search queries) this participant has finished.',
                              'monitoring#participant-list'),
    'participants.open': ('Still to do for this participant.', 'monitoring#participant-list'),
    'participants.skipped': ('Results the participant skipped, e.g. because the page did not load.',
                             'monitoring#participant-list'),
    'participants.time': ('Median time between two finished results (the first result and breaks over 30 '
                          'minutes left out).', 'monitoring#quality-hints'),
    'participants.same_answer': ('Highest share of one answer in a choice question (from 8 results on).',
                                 'monitoring#quality-hints'),

    # --- analysis ---------------------------------------------------------------------------------------
    'analysis.results': ('How much data was collected and how far saving the pages has got.', 'analysis#overview'),
    'analysis.assessments': ('Progress of the human assessment.', 'analysis#overview'),
    'analysis.agreement': (
        'Krippendorff\'s alpha over all results rated by at least two participants (excluded participants and '
        'skipped results left out). 0.80 or more: reliable; 0.67 to 0.80: tentative; below: not reliable.',
        'analysis#agreement'),
    'analysis.queries': (
        'How far each search query is: results that can be assessed, participants who finished it, and '
        'participants working on it now.',
        'analysis#overview'),
    'analysis.answers': ('How the participants answered this question.', 'analysis#answers-per-question'),
    'analysis.waves': ('How the results changed from one wave (collection) to the next: the same, new and dropped '
                       'web addresses among the top 10, and whether the AI answers and their sources changed.',
                       'analysis#waves'),
    'analysis.overlap': ('How many identical web addresses appear in the results of several search engines.',
                         'analysis#overlap-between-search-engines'),
    'analysis.classifier': ('Distribution of the scores or labels this classifier gave.', 'analysis#classifier-results'),
    'analysis.domains': ('The most frequent domains among the organic results.', 'analysis#domains'),
    'analysis.ai_domains': ('The domains AI Overviews cite most often.', 'analysis#domains'),
    'analysis.classifier_domains': (
        'The most frequent domains among the results a classifier marks (e.g. pages with affiliate links). '
        '"Of domain": the share of all results of that domain.', 'analysis#domains'),

    # --- Query Sampler ----------------------------------------------------------------------------------
    'qs.name': ('A name you recognise, e.g. "Health queries Germany 2026".', 'query-sampler#seed-keywords'),
    'qs.description': ('Optional notes for you and your team.', None),
    'qs.country': ('The country the search queries are suggested for; it affects search volumes.',
                   'query-sampler#country-and-language'),
    'qs.language': ('The language of the suggested search queries.', 'query-sampler#country-and-language'),
    'qs.seeds': ('The words to start from, one per line. The Query Sampler suggests related search queries.',
                 'query-sampler#seed-keywords'),
    'qs.csv': ('Instead of typing them: a CSV file with a column "query" that holds the seed keywords.',
               'query-sampler#seed-keywords'),
    'qs.more_seeds': ('More seed keywords for this study; RAT then looks for suggestions for them as well.',
                      'query-sampler#seed-keywords'),
    'qs.progress': ('How many seed keywords the RAT server has processed so far.', 'query-sampler#progress'),
    'qs.seeds_table': ('The seed keywords and settings of this study.', 'query-sampler#seed-keywords'),
    'qs.ideas': ('The suggested search queries. Download them and choose the ones for your study.',
                 'query-sampler#next-step'),
}


def _page_url(target):
    from flask import url_for
    page, _, anchor = target.partition('#')
    return url_for('help_page', page=page) + ('#' + anchor if anchor else '')


def help_text(key):
    """The plain text of a help entry (e.g. for a field description)."""
    return HELP[key][0]


def help_button(key, label=None):
    """
    A small question-mark button with the text and a "Learn more" link: resting on it with the mouse shows a preview,
    a click or tap pins it (templates/master.html).
    """
    text, target = HELP[key]
    body = str(escape(text))
    if target:
        body += f' <a href="{escape(_page_url(target))}" target="_blank" rel="noopener">Learn more →</a>'
    return Markup(
        '<button type="button" class="btn btn-link p-0 align-baseline rat-help" data-bs-toggle="popover" '
        f'data-bs-trigger="manual" data-bs-html="true" data-bs-content="{escape(body)}" '
        f'aria-label="Help: {escape(label or text[:60])}"><i class="fa-solid fa-circle-question" aria-hidden="true"></i></button>')


def init_app(app):
    app.jinja_env.globals['help'] = help_button
    app.jinja_env.globals['help_text'] = help_text
