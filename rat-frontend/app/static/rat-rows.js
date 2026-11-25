/**
 * Clickable rows (hover pattern 1 in custom.css): a row of a study list (.rat-list-row, or a row of a
 * .rat-list-table) that contains a .rat-list-link opens that link when it is clicked anywhere. Buttons, links and
 * form fields in the row keep their own action; Ctrl / Cmd / Shift / middle click open the link in a new tab, as
 * on the link itself. The link stays the element for the keyboard (Tab, Enter).
 */
(function () {
  const INTERACTIVE = 'a, button, input, select, textarea, label, [data-bs-toggle], .dropdown-menu';

  function setup(row) {
    const link = row.querySelector('.rat-list-link[href]');
    if (!link || row.classList.contains('rat-row-clickable')) return;
    row.classList.add('rat-row-clickable');
    const open = e => {
      if (e.target.closest(INTERACTIVE)) return;                       // the row's own buttons and links
      if (window.getSelection && String(window.getSelection())) return;  // selecting text is not a click
      if (e.ctrlKey || e.metaKey || e.shiftKey || e.button === 1) window.open(link.href, '_blank', 'noopener');
      else window.location.href = link.href;
    };
    row.addEventListener('click', open);
    row.addEventListener('auxclick', e => { if (e.button === 1) open(e); });
  }

  function init() {
    document.querySelectorAll('.rat-list-row, .rat-list-table > tbody > tr').forEach(setup);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
