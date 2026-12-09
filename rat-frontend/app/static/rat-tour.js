/*
 * A short page tour: one popover after the other, each pointing at a part of the page.
 *   ratTour(steps, {onEnd})   steps: [{target: 'css selector' or ['first choice', 'fallback', ...], title, text}]
 * The first visible element is used; steps without one are left out. Esc or "Skip" ends the tour.
 */
(function () {
  function visible(el) {
    return el && el.offsetParent !== null && el.getClientRects().length > 0;
  }

  let running = null;           // end() of the tour that runs now: a new tour ends it first (no two at once)

  window.ratTour = function (steps, options) {
    options = options || {};
    if (running) running();
    // an element in a collapsed card (static/rat-cards.js) is shown by opening the card
    const revealed = el => (window.ratCards && window.ratCards.reveal(el) && visible(el)) ? el : null;
    const first = targets => [].concat(targets).map(t => {
      const all = [...document.querySelectorAll(t)];
      return all.find(visible) || all.map(revealed).find(Boolean);
    }).find(Boolean);
    const list = steps.map(s => Object.assign({}, s, {el: first(s.target)})).filter(s => s.el);
    if (!list.length || !window.bootstrap) return;
    let index = -1;
    let popover = null;
    let current = null;

    function close() {
      if (popover) { popover.dispose(); popover = null; }
      if (current) { current.classList.remove('rat-tour-target'); current = null; }
    }
    function end() {
      run += 1;                                 // a step still waiting for the page to stop scrolling is dropped
      close();
      document.removeEventListener('keydown', onKey, true);
      if (running === end) running = null;
      if (options.onEnd) options.onEnd();
    }
    function onKey(e) { if (e.key === 'Escape') end(); }

    // resolves when the page has stopped scrolling (smooth scrolling has no reliable end event everywhere)
    function scrollSettled() {
      return new Promise(resolve => {
        let last = window.scrollY, still = 0, ticks = 0;
        (function check() {
          ticks += 1;
          still = window.scrollY === last ? still + 1 : 0;
          last = window.scrollY;
          if (still >= 3 || ticks > 40) resolve(); else setTimeout(check, 50);    // still for 150 ms, at most 2 s
        })();
      });
    }
    function inView(el) {
      const r = el.getBoundingClientRect();
      return r.top >= -1 && r.bottom <= window.innerHeight + 1;          // fractions of a pixel do not count
    }

    let run = 0;                                // a newer step (quick "Next") cancels an older one still waiting
    function show(i) {
      close();
      index = i;
      if (index >= list.length) { end(); return; }
      const step = list[index];
      const mine = ++run;
      current = step.el;
      current.classList.add('rat-tour-target');
      current.scrollIntoView({block: 'center', behavior: 'smooth'});
      const last = index === list.length - 1;
      const body = document.createElement('div');
      body.innerHTML = '<div class="mb-2"></div><div class="d-flex align-items-center gap-2">'
        + '<span class="small text-muted me-auto"></span>'
        + '<button type="button" class="btn btn-link btn-sm px-1" data-tour="skip">Skip tour</button>'
        + '<button type="button" class="btn btn-primary btn-sm" data-tour="next"></button></div>';
      body.firstChild.textContent = step.text;
      body.querySelector('.text-muted').textContent = (index + 1) + ' / ' + list.length;
      body.querySelector('[data-tour="next"]').textContent = last ? 'Done' : 'Next';
      body.querySelector('[data-tour="skip"]').classList.toggle('d-none', last);
      body.querySelector('[data-tour="skip"]').addEventListener('click', end);
      body.querySelector('[data-tour="next"]').addEventListener('click', () => show(index + 1));
      popover = new bootstrap.Popover(current, {
        title: step.title, content: body, html: true, sanitize: false, trigger: 'manual',
        placement: step.placement || 'bottom', customClass: 'rat-tour-popover', container: 'body',
        fallbackPlacements: ['bottom', 'top', 'right', 'left'],
      });
      // Show the popover only once the page has stopped scrolling to the part, and bring the popover into view
      // only after it has been placed: right after show() it still sits at the top of the page, and scrolling to
      // it then sent the page back up (local test 2026-11-26).
      const target = current;
      target.addEventListener('shown.bs.popover', () => {
        if (mine !== run || !popover) return;
        const tip = document.querySelector('.rat-tour-popover');
        // a part taller than the window can push the popover out of view
        if (tip && !inView(tip)) tip.scrollIntoView({block: 'nearest', behavior: 'smooth'});
        const next = tip && tip.querySelector('[data-tour="next"]');
        if (next) next.focus({preventScroll: true});
      }, {once: true});
      scrollSettled().then(() => { if (mine === run && popover) popover.show(); });
    }

    document.addEventListener('keydown', onKey, true);
    running = end;
    show(0);
  };
})();
