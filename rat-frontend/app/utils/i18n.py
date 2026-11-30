"""
Language of the pages participants see (join, login, start page, consent, welcome, surveys,
assessment, progress and end pages), chosen per study:

  study.participant_language   a built-in language (LANGUAGES) as the starting point
  study.participant_texts      the study's own wording for single texts (JSON {English text: text});
                               these win, so researchers can correct a template or write any language

Texts researchers write themselves (questions, welcome text, surveys, consent) are shown as written.
Templates write fixed texts as {{ _t("English text") }}; a text without translation stays English.
To add a built-in language: add a list to i18n_catalogs.py and the choice to LANGUAGES.
"""
import json
import re

from flask import g, has_request_context

from . import i18n_catalogs

LANGUAGES = {'en': 'English', 'de': 'Deutsch', 'es': 'Español', 'fr': 'Français', 'it': 'Italiano',
             'nl': 'Nederlands', 'pl': 'Polski'}
MAX_TEXT_LENGTH = 1000

GERMAN = {
    # join, login, start page, end of study
    'Welcome! In this study you rate search results.': 'Willkommen! In dieser Studie bewerten Sie Suchergebnisse.',
    'If you start now, you get a name and a 4-digit code. Please note both: you need them to continue later on another day or device. If you have taken part before, log in with your name and code.':
        'Wenn Sie jetzt beginnen, erhalten Sie einen Namen und einen 4-stelligen Code. Bitte notieren Sie sich beides: '
        'Sie brauchen es, um später an einem anderen Tag oder Gerät weiterzumachen. Wenn Sie schon teilgenommen haben, '
        'melden Sie sich mit Name und Code an.',
    'Start the study': 'Studie starten',
    'I have taken part before': 'Ich habe schon teilgenommen',
    'Log In': 'Anmelden',
    'Log in': 'Anmelden',
    'Username': 'Name',
    'Code': 'Code',
    'Welcome back!': 'Willkommen zurück!',
    'Welcome back, ': 'Willkommen zurück, ',
    'Too many wrong codes. Please wait 15 minutes and try again.':
        'Zu viele falsche Codes. Bitte warten Sie 15 Minuten und versuchen Sie es dann erneut.',
    'User name or code is incorrect.': 'Name oder Code ist nicht richtig.',
    'This link is not valid.': 'Dieser Link ist nicht gültig.',
    'Your login details': 'Ihre Zugangsdaten',
    'Please note your name and code (or save them below): you need them to continue later.':
        'Bitte notieren Sie sich Name und Code (oder speichern Sie sie unten): Sie brauchen beides, um später weiterzumachen.',
    'Name': 'Name',
    'Login Code': 'Code',
    'Save Details': 'Zugangsdaten speichern',
    "Download a text file with your credentials so you don't lose them.":
        'Eine Textdatei mit Ihren Zugangsdaten herunterladen, damit sie nicht verloren gehen.',
    'Assigned Studies': 'Ihre Studien',
    'Start': 'Starten',
    'Done': 'Fertig',
    'Currently, there are no results to evaluate. Please come back later.':
        'Im Moment gibt es nichts zu bewerten. Bitte schauen Sie später wieder vorbei.',
    'This study has ended. Thank you for your interest!': 'Diese Studie ist beendet. Vielen Dank für Ihr Interesse!',
    'New answers can no longer be given. If you have questions, please contact the researchers who invited you.':
        'Es können keine Antworten mehr gegeben werden. Bei Fragen wenden Sie sich bitte an die Forschenden, die Sie eingeladen haben.',
    # consent
    'Consent': 'Einwilligung',
    'Consent to take part': 'Einwilligung zur Teilnahme',
    'I agree and want to take part': 'Ich stimme zu und möchte teilnehmen',
    'I do not agree': 'Ich stimme nicht zu',
    'You have decided not to take part. Nothing has been recorded.':
        'Sie haben sich gegen eine Teilnahme entschieden. Es wurde nichts gespeichert.',
    'You can close this page. If you change your mind, open the invitation link again.':
        'Sie können diese Seite schließen. Wenn Sie es sich anders überlegen, öffnen Sie den Einladungslink erneut.',
    # welcome and surveys
    'Welcome to the Study': 'Willkommen zur Studie',
    'Continue': 'Weiter',
    'Submit Answers': 'Antworten absenden',
    'This field is required.': 'Bitte beantworten Sie diese Frage.',
    'Required': 'Pflichtfrage',
    # assessment page
    '(optional)': '(freiwillig)',
    'Submit': 'Absenden',
    'Save your answers and proceed to the next search result.': 'Antworten speichern und zum nächsten Ergebnis.',
    'Skip This Result': 'Dieses Ergebnis überspringen',
    'Skip this result if the page is broken or you cannot evaluate it.':
        'Überspringen Sie das Ergebnis, wenn die Seite nicht funktioniert oder Sie es nicht bewerten können.',
    'This page could not be saved. Please open it with the link.':
        'Diese Seite konnte nicht gespeichert werden. Bitte öffnen Sie sie über den Link.',
    'Open with the link': 'Über den Link öffnen',
    'Open Website': 'Website öffnen',
    'View Source Website': 'Quellseite öffnen',
    'Direct Image Link': 'Direkter Link zum Bild',
    'AI Generated Answer': 'KI-generierte Antwort',
    'Sources': 'Quellen',
    'Source URL missing': 'Quell-URL fehlt',
    'Chatbot Generated Answer': 'Antwort des Chatbots',
    'Search results page': 'Suchergebnisseite',
    'Click image to enlarge': 'Zum Vergrößern auf das Bild klicken',
    'Click image to enlarge (Original Size)': 'Zum Vergrößern auf das Bild klicken (Originalgröße)',
    'This search results page cannot be shown. Please skip it, or assess it from the information you have.':
        'Diese Suchergebnisseite kann nicht angezeigt werden. Bitte überspringen Sie sie oder bewerten Sie sie '
        'anhand der vorhandenen Informationen.',
    'Image Search Result': 'Bildergebnis',
    'This image cannot be shown. Please open it with the link, or skip it.':
        'Dieses Bild kann nicht angezeigt werden. Bitte öffnen Sie es über den Link oder überspringen Sie es.',
    'Source Domain:': 'Quelle:',
    'Unknown Domain': 'Unbekannte Quelle',
    'PDF Document Preview': 'Vorschau des PDF-Dokuments',
    'No screenshot could be taken of this page. Shown is the stored page text; layout and images may be missing. You can also open the website itself.':
        'Von dieser Seite gibt es kein Bildschirmfoto. Angezeigt wird der gespeicherte Text der Seite; Layout und '
        'Bilder können fehlen. Sie können auch die Website selbst öffnen.',
    'The content could not be visualized directly. Please assess the website by visiting the link below.':
        'Der Inhalt kann hier nicht angezeigt werden. Bitte bewerten Sie die Website über den Link unten.',
    'Move the slider to answer': 'Bewegen Sie den Regler, um zu antworten',
    'Please answer this question.': 'Bitte beantworten Sie diese Frage.',
    'Search query {current} of {total} · result {item} of {items}': 'Suchanfrage {current} von {total} · Ergebnis {item} von {items}',
    'Result {current} of {total}': 'Ergebnis {current} von {total}',
    # progress and end page
    'Assessments for:': 'Bewertungen für:',
    'Welcome,': 'Willkommen,',
    'Your Progress': 'Ihr Fortschritt',
    'This shows how many of your assigned tasks you have already completed.': 'So viele Ihrer Aufgaben haben Sie schon erledigt.',
    'out of': 'von',
    'assessments completed': 'Bewertungen abgeschlossen',
    'Assessment Complete!': 'Bewertung abgeschlossen!',
    'Continue Assessment': 'Bewertung fortsetzen',
    'Start Assessment': 'Bewertung beginnen',
    'Click here to load the next search result to evaluate.': 'Hier geht es zum nächsten Ergebnis.',
    'You will be sent back automatically in': 'Sie werden automatisch weitergeleitet in',
    'seconds.': 'Sekunden.',
    'Return to Prolific': 'Zurück zu Prolific',
    'Return to Mechanical Turk': 'Zurück zu Mechanical Turk',
    'Finish and return': 'Abschließen und zurück',
    # added with the UX review (2026-11-18)
    'This study is not open yet.': 'Diese Studie ist noch nicht geöffnet.',
    'The researchers are still preparing it. Please try again later or contact the researchers who invited you.': 'Die Forschenden bereiten sie noch vor. Bitte versuchen Sie es später noch einmal oder wenden Sie sich an die Forschenden, die Sie eingeladen haben.',
    'Enter the name (for example user12) and the 4-digit code you got when you started the study.': 'Geben Sie den Namen (zum Beispiel user12) und den 4-stelligen Code ein, die Sie beim Start der Studie erhalten haben.',
    'Lost your code? Start again with the invitation link; your earlier answers stay saved.': 'Code verloren? Starten Sie neu über den Einladungslink; Ihre bisherigen Antworten bleiben gespeichert.',
    'Thank you for taking part!': 'Vielen Dank für Ihre Teilnahme!',
    'There is nothing to assess at the moment. Please come back later.': 'Im Moment gibt es nichts zu bewerten. Bitte schauen Sie später noch einmal vorbei.',
    'search queries completed': 'Suchanfragen abgeschlossen',
    'results completed': 'Ergebnisse abgeschlossen',
    'Your answers have been saved. You can close this page now.': 'Ihre Antworten wurden gespeichert. Sie können diese Seite jetzt schließen.',
    'Privacy': 'Datenschutz',
    'Legal notice': 'Impressum',
    'No Content Available': 'Kein Inhalt verfügbar',
    'Open the page in a new tab, look at it, then come back to this tab and answer the questions.': 'Öffnen Sie die Seite in einem neuen Tab, sehen Sie sie sich an und kehren Sie dann zu diesem Tab zurück, um die Fragen zu beantworten.',
    'A new search query starts here.': 'Hier beginnt eine neue Suchanfrage.',
    'Progress': 'Fortschritt',
    'Tap the picture to see the page at full size. On a larger screen it is easier to read.': 'Tippen Sie auf das Bild, um die Seite in voller Größe zu sehen. Auf einem größeren Bildschirm lässt sie sich leichter lesen.',
    'This study is made for a computer or tablet. Please open this link there to take part.': 'Diese Studie ist für einen Computer oder ein Tablet gemacht. Bitte öffnen Sie diesen Link dort, um teilzunehmen.',
    'A few questions before you start': 'Ein paar Fragen vorab',
    'A few questions to finish': 'Ein paar Fragen zum Schluss',
    'Copy the link': 'Link kopieren',
    'Link copied': 'Link kopiert',
}

SOURCE_TEXTS = list(GERMAN)      # all texts that can be translated, in the order of the editor


# Where each text appears, for the editor on the study page: the "# ..." comments of GERMAN, with the
# texts added later assigned to their page.
_SECTION_NAMES = {
    'join, login, start page, end of study': 'Start page, login and access data',
    'consent': 'Consent',
    'welcome and surveys': 'Welcome (panel links) and surveys',
    'assessment page': 'Assessment page',
    'progress and end page': 'Progress and end page',
}
_LATER = {
    'This study is not open yet.': 'Start page, login and access data',
    'The researchers are still preparing it. Please try again later or contact the researchers who invited you.':
        'Start page, login and access data',
    'Enter the name (for example user12) and the 4-digit code you got when you started the study.':
        'Start page, login and access data',
    'Lost your code? Start again with the invitation link; your earlier answers stay saved.':
        'Start page, login and access data',
    'Thank you for taking part!': 'Progress and end page',
    'There is nothing to assess at the moment. Please come back later.': 'Progress and end page',
    'search queries completed': 'Progress and end page',
    'results completed': 'Progress and end page',
    'Your answers have been saved. You can close this page now.': 'Progress and end page',
    'Privacy': 'Footer',
    'Legal notice': 'Footer',
    'No Content Available': 'Assessment page',
    'Open the page in a new tab, look at it, then come back to this tab and answer the questions.': 'Assessment page',
    'A new search query starts here.': 'Assessment page',
    'Progress': 'Assessment page',
    'Tap the picture to see the page at full size. On a larger screen it is easier to read.': 'Assessment page',
    'This study is made for a computer or tablet. Please open this link there to take part.': 'Start page, login and access data',
    'Copy the link': 'Start page, login and access data',
    'Link copied': 'Start page, login and access data',
    'A few questions before you start': 'Welcome (panel links) and surveys',
    'A few questions to finish': 'Welcome (panel links) and surveys',
}


def text_sections():
    """[(page, [text, ...])] in the order participants meet the pages; every text of SOURCE_TEXTS once."""
    import os
    source = open(os.path.abspath(__file__), encoding='utf-8').read()
    block = source[source.index('GERMAN = {'):source.index('\n}\n', source.index('GERMAN = {'))]
    page_of, current = {}, None
    for line in block.splitlines():
        comment = re.match(r'\s+#\s*(.+?)\s*$', line)
        if comment:
            current = _SECTION_NAMES.get(comment.group(1).strip(), current)
            continue
        key = re.match(r"""\s+(['"])(.*?)\1\s*:""", line)
        if key and current:
            page_of.setdefault(key.group(2), current)
    order = list(_SECTION_NAMES.values()) + ['Footer']
    groups = {name: [] for name in order}
    for text in SOURCE_TEXTS:
        groups[_LATER.get(text) or page_of.get(text) or 'Start page, login and access data'].append(text)
    return [(name, texts) for name, texts in groups.items() if texts]


def _catalog(texts):
    assert len(texts) == len(SOURCE_TEXTS), 'a catalog needs one text per entry of SOURCE_TEXTS'
    return dict(zip(SOURCE_TEXTS, texts))


CATALOGS = {'de': GERMAN, 'es': _catalog(i18n_catalogs.SPANISH), 'fr': _catalog(i18n_catalogs.FRENCH),
            'it': _catalog(i18n_catalogs.ITALIAN), 'nl': _catalog(i18n_catalogs.DUTCH), 'pl': _catalog(i18n_catalogs.POLISH)}


def parse_texts(raw):
    """The study's own texts from JSON: only known texts, non-empty strings, limited length; {} if invalid."""
    try:
        data = json.loads(raw) if isinstance(raw, str) else (raw or {})
    except ValueError:
        return {}
    if isinstance(data, dict) and isinstance(data.get('texts'), dict):
        data = data['texts']                     # an exported file: {"language": ..., "texts": {...}}
    if not isinstance(data, dict):
        return {}
    known = set(SOURCE_TEXTS)
    return {k: v.strip()[:MAX_TEXT_LENGTH] for k, v in data.items()
            if k in known and isinstance(v, str) and v.strip()}


def current_language():
    return g.get('rat_language', 'en') if has_request_context() else 'en'


def set_language(study):
    """Use the participant language and the own texts of this study for the rest of the request."""
    lang = getattr(study, 'participant_language', None) or 'en'
    g.rat_language = lang if lang in LANGUAGES else 'en'
    g.rat_texts = parse_texts(getattr(study, 'participant_texts', None))


def tr(text, lang=None, **values):
    """Translation of an English text (with {placeholders} filled in from values)."""
    own = g.get('rat_texts') if (lang is None and has_request_context()) else None
    out = (own or {}).get(text) or CATALOGS.get(lang or current_language(), {}).get(text, text)
    if values:
        try:
            return out.format(**values)
        except (KeyError, IndexError, ValueError):           # a placeholder was removed or misspelled
            return CATALOGS.get(lang or current_language(), {}).get(text, text).format(**values)
    return out


def participant_page():
    """True on pages participants see (they set the study's language, see set_language)."""
    return has_request_context() and 'rat_language' in g


def init_app(app):
    app.jinja_env.globals['_t'] = tr
    app.jinja_env.globals['rat_participant_page'] = participant_page
    app.jinja_env.globals['rat_page_language'] = current_language
    app.jinja_env.globals['PARTICIPANT_LANGUAGES'] = LANGUAGES
