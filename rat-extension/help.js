/**
 * @file help.js - In-tool help of the side panel: the Help view, a short tour on the first start and
 * hints at the right places (next step when a study is finished, what to do after a captcha).
 * Loaded after sidepanel.js (uses showView). Everything works offline.
 */

const RAT_TOUR_DONE = 'rat_help_tour_done';
let helpReturnView = 'listView';

function currentViewId() {
    const v = [...document.querySelectorAll('.view')].find(e => e.style.display === 'block' ||
        (!e.style.display && getComputedStyle(e).display !== 'none'));
    return v ? v.id : 'listView';
}

/** Opens the Help view, optionally at a section (id of an element in #helpView). */
function openHelp(section) {
    const from = currentViewId();
    if (from !== 'helpView') helpReturnView = from;
    showView('helpView');
    const target = section ? document.getElementById('help-' + section) : null;
    if (target) {
        target.open = true;                                    // <details> sections
        target.scrollIntoView({ block: 'start' });
    } else {
        window.scrollTo(0, 0);
    }
}

function closeHelp() {
    showView(helpReturnView || 'listView');
}

// Any element with data-help="<section>" opens the Help view at that section.
document.addEventListener('click', (e) => {
    // a click anywhere outside the tour card ends the tour (the user goes ahead on their own)
    if (tourIndex !== -1 && !e.target.closest('#tourCard')) endTour();
    const link = e.target.closest('[data-help]');
    if (!link) return;
    e.preventDefault();
    e.stopPropagation();
    openHelp(link.getAttribute('data-help'));
});

document.querySelectorAll('.help-open-btn').forEach(b => b.addEventListener('click', () => openHelp()));
document.getElementById('backFromHelpBtn').addEventListener('click', closeHelp);
document.getElementById('helpTourBtn').addEventListener('click', () => { showView('listView'); startTour(); });
document.querySelectorAll('#helpView .help-toc a').forEach(a => a.addEventListener('click', (e) => {
    e.preventDefault();
    openHelp(a.getAttribute('href').replace('#help-', ''));
}));

// --- next step in the status view ------------------------------------------------------------------------
/** Called by updateStatus (sidepanel.js): a short hint what to do next, by the state of the study. */
function renderNextStep(data) {
    const box = document.getElementById('nextStepHint');
    if (!box || !data) return;
    let html = '';
    if (data.status === 'DONE') {
        html = '✅ <b>Finished.</b> Next: <b>Download Results (ZIP)</b> below and upload the file(s) to your study in RAT ' +
            '(study page → Upload Extension Archive). <a href="#" data-help="export">How?</a>';
    } else if (data.status === 'PAUSED_CAPTCHA') {
        html = '⏸️ <b>A captcha stopped the study.</b> RAT never solves captchas: it waits and tries again later. ' +
            'You can also solve it yourself in the open tab. <a href="#" data-help="captchas">What to do</a>';
    } else if (data.status === 'OPEN' || data.status === 'PAUSED') {
        html = '▶️ Press <b>Start</b> to run the study. Keep this Chrome window open and visible while it runs. ' +
            '<a href="#" data-help="running">More</a>';
    }
    box.innerHTML = html;
    box.style.display = html ? 'block' : 'none';
}

// --- tour --------------------------------------------------------------------------------------------------
const TOUR_STEPS = [
    { el: 'createSessionBtn', text: '<b>Start here.</b> Create a study session: your search queries and the search engines, countries and languages to collect them from.' },
    { el: 'importDesignBtn', text: '<b>Import</b> a study design that someone shared with you (queries and settings, no results).' },
    { el: 'openRecaptureBtn', text: '<b>Recapture</b> pages RAT could not save automatically, with a task file from your study in RAT.' },
    { el: 'exportAllBtn', text: '<b>Back up</b> all studies regularly and before every update: they are stored only in this browser.' },
    { el: 'helpBtn', text: '<b>Help</b> explains every step, from the first study to the upload in RAT. You can restart this tour there.' },
];
let tourIndex = -1;

function tourHighlight(on) {
    const step = TOUR_STEPS[tourIndex];
    const el = step && document.getElementById(step.el);
    if (el) el.classList.toggle('tour-target', on);
    return el;
}

function showTourStep() {
    const card = document.getElementById('tourCard');
    const el = tourHighlight(true);
    if (el) el.scrollIntoView({ block: 'center' });
    document.getElementById('tourText').innerHTML = TOUR_STEPS[tourIndex].text;
    document.getElementById('tourCount').innerText = `${tourIndex + 1} / ${TOUR_STEPS.length}`;
    document.getElementById('tourNextBtn').innerText = tourIndex === TOUR_STEPS.length - 1 ? 'Done' : 'Next';
    card.style.display = 'block';
}

function startTour() {
    tourIndex = 0;
    showTourStep();
}

function endTour() {
    tourHighlight(false);
    tourIndex = -1;
    document.getElementById('tourCard').style.display = 'none';
    try { localStorage.setItem(RAT_TOUR_DONE, '1'); } catch (e) { /* not remembered */ }
}

document.getElementById('tourNextBtn').addEventListener('click', () => {
    tourHighlight(false);
    if (tourIndex >= TOUR_STEPS.length - 1) return endTour();
    tourIndex++;
    showTourStep();
});
document.getElementById('tourSkipBtn').addEventListener('click', endTour);

/** First start (no studies yet, tour never seen): show the tour once. Existing users are not interrupted. */
function maybeStartTour(sessions) {
    let done = false;
    try { done = !!localStorage.getItem(RAT_TOUR_DONE); } catch (e) { done = true; }
    if (done || tourIndex !== -1 || (sessions && sessions.length) || currentViewId() !== 'listView') return;
    startTour();
}
