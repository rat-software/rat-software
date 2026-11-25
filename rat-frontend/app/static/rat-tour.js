/*
 * A short page tour: one popover after the other, each pointing at a part of the page.
 *   ratTour(steps, {onEnd})   steps: [{target: 'css selector' or ['first choice', 'fallback', ...], title, text}]
 * The first visible element is used; steps without one are left out. Esc or "Skip" ends the tour.
 */
(function () {
  function visible(el) {
    return el && el.offsetParent !== null && el.getClientRects().length > 0;
  }

  window.ratTour = function (steps, options) {
    options = options || {};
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
      close();
      document.removeEventListener('keydown', onKey, true);
      if (options.onEnd) options.onEnd();
    }
    function onKey(e) { if (e.key === 'Escape') end(); }

    function show(i) {
      close();
      index = i;
      if (index >= list.length) { end(); return; }
      const step = list[index];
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
      // after the smooth scroll, so the popover is placed at the final position
      setTimeout(() => {
        if (!popover) return;
        popover.show();
        // a tall part of the page can push the popover out of view: bring the popover itself into view
        const tip = document.querySelector('.rat-tour-popover');
        if (tip) tip.scrollIntoView({block: 'nearest', behavior: 'smooth'});
        const next = document.querySelector('.rat-tour-popover [data-tour="next"]');
        if (next) next.focus({preventScroll: true});
      }, 350);
    }

    document.addEventListener('keydown', onKey, true);
    show(0);
  };
})();
