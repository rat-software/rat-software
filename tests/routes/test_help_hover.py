"""
Help buttons (help() in app/utils/help_texts.py, script in templates/master.html), local test 2026-11-26: a click was
needed to see any help. Now resting on the "?" with the mouse shows a preview that stays while the pointer is on the
"?" or the text (the "Learn more" link can be reached); a click or tap pins it; keyboard focus shows the preview;
touch stays tap only.
"""
import os

MASTER = os.path.join(os.path.dirname(__file__), '..', '..', 'rat-frontend', 'app', 'templates', 'master.html')


def _script():
    return open(MASTER, encoding='utf-8').read()


def test_hover_shows_a_preview_after_a_moment_mouse_only():
    s = _script()
    assert "if (e.pointerType !== 'mouse') return;" in s                       # touch: tap only
    assert 'helpShowTimer = setTimeout(() => helpShow(el, false), 400);' in s
    assert "el.addEventListener('focus', () => { if (el.matches(':focus-visible')) helpShow(el, false); });" in s


def test_the_text_keeps_the_preview_open_and_leaving_both_closes_it():
    s = _script()
    assert "tip.addEventListener('pointerenter', () => clearTimeout(helpHideTimer));" in s
    assert "tip.addEventListener('pointerleave', () => helpLeaveSoon(el));" in s
    leave = s[s.index('function helpLeaveSoon'):s.index("document.querySelectorAll(RAT_HELP).forEach(el => {")]
    assert "el.dataset.ratPinned || el.matches(':hover') || (tip && tip.matches(':hover'))" in leave


def test_click_pins_and_a_second_click_closes():
    s = _script()
    click = s[s.index("window.addEventListener('click', e => {"):]
    assert 'if (helpOpen(el) && el.dataset.ratPinned) helpHide(el);' in click
    assert 'else helpShow(el, true);' in click
    assert ", true);" in click.split('document.addEventListener')[0]          # capture phase (card headers)


def test_pages_still_have_the_help_buttons(auth_client, study_id):
    page = auth_client.get(f'/study/{study_id}').get_data(as_text=True)
    assert 'class="btn btn-link p-0 align-baseline rat-help" data-bs-toggle="popover"' in page
    assert "const RAT_HELP = '.rat-help[data-bs-toggle=\"popover\"]';" in page
