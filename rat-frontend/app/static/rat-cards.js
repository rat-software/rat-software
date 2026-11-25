/**
 * Collapsible cards on researcher pages (pages with <body data-rat-cards>).
 *
 * Every card with a heading can be collapsed by clicking (or Enter / Space on) its heading. The heading is the
 * card's .card-header or, without one, the first heading of the card that starts it (h2-h6, .card-title or the
 * title of an analysis widget). Cards marked data-rat-no-collapse, cards in dialogs and tiles that start with
 * something else (an icon) stay as they are. Collapsing only sets a class: nothing is moved in the page, so
 * forms, charts and other scripts keep working. Cards that already collapse with Bootstrap keep doing that.
 *
 * The state is remembered in the browser per kind of page (all studies share it) and card; without a remembered
 * state every card starts open. A card opens by itself when a form field in it is invalid, when the address
 * points into it, and for the page tour (window.ratCards.reveal).
 */
(function () {
  if (!document.body || !document.body.hasAttribute('data-rat-cards')) return;

  const PAGE = 'rat_cards:' + location.pathname.replace(/\/\d+(?=\/|$)/g, '/#');
  const HEADING = 'h2, h3, h4, h5, h6, .card-title, .crd-header-title';
  const INTERACTIVE = 'a, button, input, select, textarea, label, .rat-help, [data-bs-toggle]:not(.rat-card-toggle)';
  const cards = [];

  function load() {
    try { return JSON.parse(localStorage.getItem(PAGE) || '{}'); } catch (e) { return {}; }
  }
  function save(key, closed) {
    try {
      const state = load();
      state[key] = closed ? 1 : 0;        // "open" is remembered too: some cards start closed
      localStorage.setItem(PAGE, JSON.stringify(state));
    } catch (e) { /* not remembered */ }
  }

  function textOf(el) {
    const copy = el.cloneNode(true);
    copy.querySelectorAll('.rat-help, .badge, .rat-card-chevron').forEach(x => x.remove());
    return copy.textContent.replace(/\s+/g, ' ').trim();
  }
  function slug(text) {
    return text.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 60);
  }

  /** The heading that starts the card: its .card-header, or a heading reached through first children only. */
  function headingOf(card) {
    const header = [...card.children].find(c => c.classList.contains('card-header'));
    if (header) return header;
    let el = card.firstElementChild;
    for (let depth = 0; el && depth < 4; depth++) {
      if (el.matches(HEADING)) {
        // a heading that starts a row (e.g. .hstack with a line below): the whole row is the heading,
        // so the arrow sits at its right end; never the card body itself
        const row = el.parentElement;
        const style = row && getComputedStyle(row);
        if (row && row.parentElement !== card && style.display.includes('flex') && !style.flexDirection.startsWith('column')) return row;
        return el;
      }
      const inner = el.firstElementChild;
      if (!inner) return null;
      el = inner;
    }
    return null;
  }

  /** A text selection in the card (e.g. from a quick double click on the heading) is cleared: otherwise the opened
   *  content shows up highlighted. */
  function clearSelectionIn(card) {
    const sel = window.getSelection && window.getSelection();
    if (!sel || sel.isCollapsed || !sel.rangeCount) return;
    const range = sel.getRangeAt(0);
    if (card.contains(range.commonAncestorContainer) || range.intersectsNode(card)) sel.removeAllRanges();
  }

  function setClosed(entry, closed, remember) {
    clearSelectionIn(entry.card);
    if (entry.bootstrap) {
      const inst = bootstrap.Collapse.getOrCreateInstance(entry.target, { toggle: false });
      closed ? inst.hide() : inst.show();
      return;           // saved by the shown / hidden events
    }
    entry.card.classList.toggle('rat-card-closed', closed);
    entry.toggle.setAttribute('aria-expanded', closed ? 'false' : 'true');
    if (remember) save(entry.key, closed);
    if (!closed) window.dispatchEvent(new Event('resize'));       // charts drawn while hidden get their size
  }

  function isClosed(entry) {
    return entry.bootstrap ? !entry.target.classList.contains('show') : entry.card.classList.contains('rat-card-closed');
  }

  function setup(card) {
    if (card.hasAttribute('data-rat-no-collapse') || card.closest('.modal, [data-rat-no-collapse] .card')) return;
    const toggle = headingOf(card);
    if (!toggle) return;
    const key = card.id || slug(textOf(toggle)) || ('card-' + cards.length);
    const state = load();

    // Cards that already collapse with Bootstrap: remember their state, nothing else.
    const bsTarget = toggle.getAttribute('data-bs-toggle') === 'collapse' && document.querySelector(toggle.getAttribute('data-bs-target'));
    if (bsTarget) {
      const entry = { card, toggle, key, bootstrap: true, target: bsTarget };
      if (key in state) {
        const closed = state[key] === 1;
        bsTarget.classList.toggle('show', !closed);
        toggle.classList.toggle('collapsed', closed);
        toggle.setAttribute('aria-expanded', closed ? 'false' : 'true');
      }
      bsTarget.addEventListener('show.bs.collapse', e => { if (e.target === bsTarget) clearSelectionIn(card); });
      bsTarget.addEventListener('hide.bs.collapse', e => { if (e.target === bsTarget) clearSelectionIn(card); });
      bsTarget.addEventListener('shown.bs.collapse', e => { if (e.target === bsTarget) { save(key, false); window.dispatchEvent(new Event('resize')); } });
      bsTarget.addEventListener('hidden.bs.collapse', e => { if (e.target === bsTarget) save(key, true); });
      cards.push(entry);
      return;
    }

    // Mark the way from the card to its heading: everything else in the card is hidden when it is closed.
    for (let el = toggle.parentElement; el && el !== card; el = el.parentElement) el.classList.add('rat-card-path');
    card.classList.add('rat-card');
    toggle.classList.add('rat-card-toggle');
    toggle.setAttribute('role', 'button');
    toggle.setAttribute('tabindex', '0');
    const chevron = document.createElement('i');
    chevron.className = 'fa-solid fa-chevron-down rat-card-chevron';
    chevron.setAttribute('aria-hidden', 'true');
    toggle.appendChild(chevron);

    const entry = { card, toggle, key, bootstrap: false };
    let down = null;      // a drag (analysis widgets are moved by their title) is not a click
    toggle.addEventListener('pointerdown', e => { down = [e.clientX, e.clientY]; });
    // a double or triple click on the heading would select text (and the hidden content with it)
    toggle.addEventListener('mousedown', e => { if (e.detail > 1 && !e.target.closest(INTERACTIVE)) e.preventDefault(); });
    toggle.addEventListener('click', e => {
      if (down && Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 5) return;
      if (e.target.closest(INTERACTIVE) && e.target.closest(INTERACTIVE) !== toggle) return;   // buttons in the heading
      setClosed(entry, !isClosed(entry), true);
    });
    toggle.addEventListener('keydown', e => {
      if (e.target !== toggle || (e.key !== 'Enter' && e.key !== ' ')) return;
      e.preventDefault();
      setClosed(entry, !isClosed(entry), true);
    });
    setClosed(entry, state[key] === 1, false);
    cards.push(entry);
  }

  /** Opens every closed card around an element (not remembered: the researcher did not close it again). */
  function reveal(el) {
    let opened = false;
    cards.forEach(entry => {
      if (!entry.card.contains(el) || !isClosed(entry)) return;
      if (entry.bootstrap && entry.target.contains(el)) { setClosed(entry, false); opened = true; }
      else if (!entry.bootstrap && !entry.toggle.contains(el)) { setClosed(entry, false, false); opened = true; }
    });
    return opened;
  }

  function toolbar() {
    if (cards.length < 3) return;
    const main = document.getElementById('main');
    if (!main) return;
    const bar = document.createElement('div');
    bar.className = 'rat-cards-toolbar d-flex justify-content-end gap-2 mb-2';
    bar.innerHTML =
      '<button type="button" class="btn btn-sm btn-outline-secondary" data-rat-cards="open">' +
      '<i class="fa-solid fa-angles-down me-1" aria-hidden="true"></i>Expand all</button>' +
      '<button type="button" class="btn btn-sm btn-outline-secondary" data-rat-cards="close">' +
      '<i class="fa-solid fa-angles-up me-1" aria-hidden="true"></i>Collapse all</button>';
    bar.addEventListener('click', e => {
      const btn = e.target.closest('[data-rat-cards]');
      if (!btn) return;
      const close = btn.getAttribute('data-rat-cards') === 'close';
      cards.forEach(entry => { if (entry.card.offsetParent !== null || entry.bootstrap) setClosed(entry, close, true); });
    });
    main.insertBefore(bar, main.firstChild);
  }

  function init() {
    document.querySelectorAll('#main .card').forEach(setup);
    toolbar();
    // a form field the browser rejects must be visible
    document.addEventListener('invalid', e => reveal(e.target), true);
    // the address points into a collapsed card (also after a click on a link within the page)
    const revealHash = () => {
      const target = location.hash && document.getElementById(location.hash.slice(1));
      if (target && reveal(target)) setTimeout(() => target.scrollIntoView({ block: 'start' }), 360);
    };
    revealHash();
    window.addEventListener('hashchange', revealHash);
    window.ratCards = { reveal, count: () => cards.length };
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
