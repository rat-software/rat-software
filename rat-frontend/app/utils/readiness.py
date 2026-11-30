"""
"Ready to start?" on the study page: what a study still needs, depending on its scenario.

Each item: (label, level, done, where, help page, anchor). anchor: id of the place on the study page where the step
is done ("Go there" opens a collapsed card and scrolls to it). Levels:
  required     - without it the study cannot run (red while missing)
  recommended  - usually expected, e.g. by ethics boards or for good data (amber while missing)
  optional     - only if you need it (grey)
done is True / False, or None for steps RAT cannot see (e.g. whether you checked the pretest).
"""
from . import assignment


def _set(text):
    return bool((text or '').strip()) and (text or '').strip() not in ('[]', '{}')


MODES = ('unselected', 'algorithmic', 'human', 'hybrid')


def readiness(study, has_data, pages_percent, mode=None):
    """The items for the saved scenario, or for `mode` (the study page shows the list of the scenario chosen in the
    menu at once, before it is saved)."""
    mode = mode or study.study_mode or 'unselected'
    items = [
        ('Collect search results and upload them', 'required', has_data, 'Data Collection & Upload', 'upload#upload-a-results-file',
         'data-collection-card'),
        ('Choose the scenario', 'required', mode != 'unselected', 'Configuration & Design', 'study-setup#choose-the-scenario',
         'study-mode-selector'),
    ]
    if mode in ('human', 'hybrid'):
        live = bool(study.live_link_mode) and mode == 'human'      # no Live Link mode with classifiers
        items += [
            ('Choose the result types participants assess', 'required', _set(study.assessable_result_types_text),
             'Step 1', 'study-setup#result-types-to-assess', 'step-what-participants-assess'),
            ('Write at least one question', 'required', bool(study.questions), 'Step 2', 'questionnaire#question-types',
             'step-questions'),
        ]
        from .collection import needed_page_types
        if not live and needed_page_types(study):
            items.append(('Wait until the result pages are saved', 'required', has_data and pages_percent >= 100,
                          f'{pages_percent}% saved or given up' + (' - or use Live Link mode' if mode == 'human' else ''),
                          'upload#pages-that-could-not-be-saved',
                          'progress-container'))
        items += [
            ('Write a consent text', 'recommended', _set(study.consent_text), 'Step 3', 'participants#consent', 'consent_text'),
            ('Describe the task', 'recommended', _set(study.task), 'Step 2', 'study-setup#task-description',
             'task_description'),
            ('Run the pretest', 'recommended', None, 'Launch & Invite Participants', 'pretest#run-the-pretest',
             'section-pretest'),
            ('Welcome text', 'optional', bool(study.show_description_after_join and _set(study.participant_description)),
             'Step 3', 'participants#welcome-page', 'show_introduction_checkbox'),
            ('Pre-survey or post-survey', 'optional', _set(study.pre_survey_json) or _set(study.post_survey_json),
             'Step 3', 'questionnaire#pre-survey-and-post-survey', 'step-surveys'),
            ('Completion link for a panel', 'optional', _set(study.panel_completion_url),
             'Launch & Invite Participants', 'participants#completion-link', 'panel_completion_url'),
        ]
    if mode in ('algorithmic', 'hybrid'):
        # RAT saves the result pages only for the chosen classifiers: say so, or it looks as if nothing happens
        items.append(('Choose classifiers or LLM tasks', 'required', bool(study.classifier),
                      'Automated Classifiers; result pages are saved once a classifier needs them',
                      'classifiers#built-in-classifiers', 'classifiers-card'))
    return items


def summary(study, items, mode=None):
    """(ready, number of missing required items) and whether participants can join now (saved settings only)."""
    missing = sum(1 for _, level, done, *_ in items if level == 'required' and done is False)
    mode = mode or study.study_mode or 'unselected'
    can_join = (mode in ('human', 'hybrid') and mode == (study.study_mode or 'unselected')
                and assignment.open_for_participants(study))
    return missing == 0, missing, can_join
