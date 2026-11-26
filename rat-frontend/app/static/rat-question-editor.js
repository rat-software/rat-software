/*
 * One question editor for the main questions, the pre-survey and the post-survey (study page).
 * Server side: app/utils/questions.py (format, checks), views/question.py (/study/<id>/question-set/<kind>).
 *
 *   RatQuestionEditor.init({modalId, baseUrl: '.../question-set/__kind__', onSaved: (kind, result) => {}});
 *   RatQuestionEditor.open('main' | 'pre' | 'post');
 *
 * Saving stores the whole set at once. Questions with answers keep their type and stored values (answer option values,
 * slider range): only the wording and the labels can change. Main questions: text answers are optional and all other
 * questions must be answered (fixed); surveys have a "Required" switch per question with the same default.
 */
(function () {
    'use strict';

    const TYPES = [
        ['short_text', 'Short text'], ['long_text', 'Long text'], ['single_choice', 'Single choice'],
        ['multiple_choice', 'Multiple choice'], ['likert_scale', 'Rating scale (Likert)'],
        ['scale_number', 'Sliding scale'], ['heading', 'Heading (text only, no answer)'],
    ];
    const TYPE_NAME = Object.fromEntries(TYPES);
    const CHOICE = ['single_choice', 'multiple_choice', 'likert_scale'];
    const TEXT = ['short_text', 'long_text'];
    const PRESETS = {
        single_choice: [['1', 'Yes'], ['0', 'No']],
        multiple_choice: [['1', 'Option 1'], ['2', 'Option 2'], ['3', 'Option 3']],
        likert_scale: [['1', 'Strongly disagree'], ['2', 'Disagree'], ['3', 'Neither agree nor disagree'],
                       ['4', 'Agree'], ['5', 'Strongly agree']],
    };
    const TITLES = { main: 'Edit main questions', pre: 'Edit pre-survey', post: 'Edit post-survey' };
    const FILES = { main: 'questions', pre: 'pre_survey', post: 'post_survey' };

    let modal, root, list, baseUrl, onSaved;
    let kind = null, answered = {}, snapshot = null, closingOk = false, deleteAnswered = false, counter = 0;

    const esc = s => String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/"/g, '&quot;')
        .replace(/</g, '&lt;').replace(/>/g, '&gt;');
    const url = (k, tail) => baseUrl.replace('__kind__', k) + (tail || '');
    const defaultRequired = type => !TEXT.includes(type) && type !== 'heading';
    const $ = sel => root.querySelector(sel);

    async function call(address, body) {
        const opts = body === undefined ? {} : {
            method: 'POST', body: JSON.stringify(body),
            headers: { 'Content-Type': 'application/json',
                       'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').getAttribute('content') },
        };
        const r = await fetch(address, opts);
        let res = {};
        try { res = await r.json(); } catch (e) { /* not JSON, e.g. the login page after a timeout */ }
        if (!r.ok || !res.ok) {
            throw new Error(res.error || (r.status === 400 ? 'The page has expired; reload it.' : 'The server answered ' + r.status + '.'));
        }
        return res;
    }

    function message(text, level) {
        const box = $('.rqe-message');
        box.textContent = text || '';
        box.className = 'rqe-message small fw-bold me-auto' + (text ? '' : ' d-none') +
            (level === 'ok' ? ' text-success' : ' text-danger');
    }

    // ------------------------------------------------------------------ cards

    function optionRow(card, value, label, locked) {
        const row = document.createElement('div');
        row.className = 'input-group input-group-sm mb-1 rqe-option';
        row.innerHTML = `
            <span class="input-group-text">Value</span>
            <input type="text" class="form-control rqe-opt-value" style="max-width: 6rem;" value="${esc(value)}"
                   ${locked ? 'readonly title="Answered: the value cannot change"' : ''} aria-label="Value">
            <span class="input-group-text">Label</span>
            <input type="text" class="form-control rqe-opt-label" value="${esc(label)}" aria-label="Label">
            ${locked ? '' : '<button class="btn btn-outline-danger" type="button" data-act="remove-option" aria-label="Remove option"><i class="fa-solid fa-xmark"></i></button>'}`;
        card.querySelector('.rqe-options').appendChild(row);
        return row;
    }

    function preset(card, type) {
        // starting options per type; replaced only while they are still the untouched starting ones
        const rows = [...card.querySelectorAll('.rqe-option')];
        const untouched = rows.every(r => r.dataset.preset === '1' && r.querySelector('.rqe-opt-value').value === r.dataset.v &&
                                          r.querySelector('.rqe-opt-label').value === r.dataset.l);
        if (!untouched || !PRESETS[type]) return;
        rows.forEach(r => r.remove());
        PRESETS[type].forEach(([v, l]) => {
            const row = optionRow(card, v, l, false);
            row.dataset.preset = '1'; row.dataset.v = v; row.dataset.l = l;
        });
    }

    function showParts(card, byUser) {
        const type = card.querySelector('.rqe-type').value;
        card.querySelector('.rqe-choice').classList.toggle('d-none', !CHOICE.includes(type));
        card.querySelector('.rqe-slider').classList.toggle('d-none', type !== 'scale_number');
        const ori = card.querySelector('.rqe-orientation');
        if (ori) ori.classList.toggle('d-none', type !== 'likert_scale');
        const req = card.querySelector('.rqe-required');
        if (req) {
            req.classList.toggle('d-none', type === 'heading');
            const box = req.querySelector('input');
            if (box.dataset.touched !== '1') box.checked = defaultRequired(type);
        }
        card.querySelector('.rqe-kind').textContent = TYPE_NAME[type] || type;
        if (CHOICE.includes(type) && byUser) preset(card, type);
    }

    function summary(card) {
        const t = card.querySelector('.rqe-title').value.trim();
        card.querySelector('.rqe-summary').textContent = t || 'New question';
    }

    function addCard(q, collapsed) {
        q = q || {};
        const id = q.id || ('q_' + kind + '_' + Date.now().toString(36) + (counter++));
        const type = q.type || 'short_text';
        const given = answered[id] || 0;
        const locked = given > 0;
        const types = TYPES.filter(([v]) => kind !== 'main' || v !== 'heading');
        const card = document.createElement('div');
        card.className = 'card mb-2 rqe-card';
        card.dataset.id = id;
        card.dataset.answers = given;
        const required = q.mandatory === undefined ? defaultRequired(type) : !!q.mandatory;
        card.innerHTML = `
          <div class="card-header d-flex align-items-center gap-2 py-2">
            <span class="btn-group btn-group-sm" role="group" aria-label="Move">
              <button type="button" class="btn btn-outline-secondary" data-act="up" title="Move up" aria-label="Move up"><i class="fa-solid fa-arrow-up"></i></button>
              <button type="button" class="btn btn-outline-secondary" data-act="down" title="Move down" aria-label="Move down"><i class="fa-solid fa-arrow-down"></i></button>
            </span>
            <button type="button" class="btn btn-link text-start text-decoration-none flex-grow-1 p-0 rqe-toggle" data-act="toggle" aria-expanded="${!collapsed}">
              <span class="rqe-summary fw-bold text-dark"></span>
            </button>
            <span class="badge bg-light text-secondary border rqe-kind"></span>
            ${locked ? `<span class="badge rat-badge-locked" title="Participants have answered this question: the type and the stored values cannot change any more."><i class="fa-solid fa-lock me-1"></i>${given} answer${given === 1 ? '' : 's'}</span>` : ''}
            <button type="button" class="btn btn-sm btn-outline-danger" data-act="delete" title="Delete question" aria-label="Delete question"><i class="fa-solid fa-trash"></i></button>
          </div>
          <div class="card-body p-3 rqe-body ${collapsed ? 'd-none' : ''}">
            <div class="row g-2">
              <div class="col-md-8">
                <label class="form-label small fw-bold">Question text</label>
                <input type="text" class="form-control form-control-sm rqe-title" value="${esc(q.title)}">
              </div>
              <div class="col-md-4">
                <label class="form-label small fw-bold">Type</label>
                <select class="form-select form-select-sm rqe-type" ${locked ? 'disabled title="Answered: the type cannot change"' : ''}>
                  ${types.map(([v, n]) => `<option value="${v}" ${v === type ? 'selected' : ''}>${n}</option>`).join('')}
                </select>
              </div>
            </div>
            ${kind === 'main' ? '' : `
            <div class="mt-2 rqe-orientation">
              <label class="form-label small fw-bold">Layout</label>
              <select class="form-select form-select-sm w-50 rqe-orientation-value">
                <option value="horizontal" ${q.orientation !== 'vertical' ? 'selected' : ''}>Side by side</option>
                <option value="vertical" ${q.orientation === 'vertical' ? 'selected' : ''}>One below the other</option>
              </select>
            </div>
            <div class="mt-2 form-check form-switch rqe-required">
              <input class="form-check-input" type="checkbox" id="rqe-req-${esc(id)}" ${required ? 'checked' : ''} data-touched="${q.mandatory === undefined ? '0' : '1'}">
              <label class="form-check-label small" for="rqe-req-${esc(id)}">Required</label>
            </div>`}
            <div class="mt-3 p-2 rat-subtle-box rqe-choice">
              <label class="form-label small fw-bold mb-1">Answer options</label>
              <div class="form-text mt-0 mb-2">Label = what participants see. Value = what is stored and exported (numbers for scales).</div>
              <div class="rqe-options"></div>
              ${locked ? '<div class="form-text">Answered: values and the number of options stay as they are.</div>'
                       : '<button type="button" class="btn btn-sm btn-outline-secondary mt-1" data-act="add-option"><i class="fa-solid fa-plus me-1"></i> Add option</button>'}
            </div>
            <div class="mt-3 p-2 rat-subtle-box rqe-slider">
              <div class="row g-2">
                ${[['min', 'Start', '1'], ['max', 'End', '5'], ['step', 'Step', '1']].map(([k, n, d]) => `
                <div class="col-4"><label class="small text-muted">${n}</label>
                  <input type="number" class="form-control form-control-sm rqe-${k}" placeholder="${d}"
                         value="${esc(q[k] !== undefined && (q[k] !== '' || q.id) ? q[k] : d)}" ${locked ? 'readonly' : ''}></div>`).join('')}
                <div class="col-6 mt-2"><label class="small text-muted">Label at the start</label>
                  <input type="text" class="form-control form-control-sm rqe-min_label" value="${esc(q.min_label !== undefined ? q.min_label : 'Strongly disagree')}"></div>
                <div class="col-6 mt-2"><label class="small text-muted">Label at the end</label>
                  <input type="text" class="form-control form-control-sm rqe-max_label" value="${esc(q.max_label !== undefined ? q.max_label : 'Strongly agree')}"></div>
              </div>
            </div>
          </div>`;
        list.appendChild(card);
        if (q.options && q.options.length) q.options.forEach(o => optionRow(card, o.value, o.label, locked));
        summary(card);
        showParts(card, !q.id);                                     // new questions start with example options
        return card;
    }

    function collect() {
        return [...list.querySelectorAll('.rqe-card')].map(card => {
            const title = card.querySelector('.rqe-title').value.trim();
            if (!title) return null;                                // empty cards are left out
            const q = { id: card.dataset.id, title, type: card.querySelector('.rqe-type').value };
            const req = card.querySelector('.rqe-required input');
            if (req && q.type !== 'heading') q.mandatory = req.checked;
            if (CHOICE.includes(q.type)) {
                q.options = [...card.querySelectorAll('.rqe-option')].map(r => ({
                    value: r.querySelector('.rqe-opt-value').value.trim(), label: r.querySelector('.rqe-opt-label').value.trim() }));
                const ori = card.querySelector('.rqe-orientation-value');
                if (ori && q.type === 'likert_scale') q.orientation = ori.value;
            } else if (q.type === 'scale_number') {
                ['min', 'max', 'step', 'min_label', 'max_label'].forEach(k => { q[k] = card.querySelector('.rqe-' + k).value.trim(); });
            }
            return q;
        }).filter(Boolean);
    }

    function render(questions) {
        list.innerHTML = '';
        deleteAnswered = false;
        const collapsed = questions.length > 3;
        questions.forEach(q => addCard(q, collapsed));
        if (!questions.length) addCard(null, false);
        snapshot = JSON.stringify(collect());
    }

    // ------------------------------------------------------------------ actions

    function onClick(e) {
        const btn = e.target.closest('[data-act]');
        if (!btn || !root.contains(btn)) return;
        const card = btn.closest('.rqe-card');
        const act = btn.dataset.act;
        if (act === 'toggle') {
            const body = card.querySelector('.rqe-body');
            body.classList.toggle('d-none');
            btn.setAttribute('aria-expanded', String(!body.classList.contains('d-none')));
        } else if (act === 'up' && card.previousElementSibling) {
            list.insertBefore(card, card.previousElementSibling);
        } else if (act === 'down' && card.nextElementSibling) {
            list.insertBefore(card.nextElementSibling, card);
        } else if (act === 'delete') {
            const n = +card.dataset.answers;
            const title = card.querySelector('.rqe-title').value.trim() || 'this question';
            if (n > 0) {
                const what = kind === 'main'
                    ? 'Delete the question together with its answers? This cannot be undone once you save.'
                    : 'Delete the question? Its answers stay stored and appear in the export under the question id only.';
                if (!confirm(`"${title}" has ${n} answer${n === 1 ? '' : 's'}. ` + what)) return;
                deleteAnswered = true;
            }
            card.remove();
        } else if (act === 'add-option') {
            optionRow(card, String(card.querySelectorAll('.rqe-option').length + 1), '', false).querySelector('.rqe-opt-label').focus();
        } else if (act === 'remove-option') {
            btn.closest('.rqe-option').remove();
        } else if (act === 'add') {
            const c = addCard(null, false);
            c.querySelector('.rqe-title').focus();
        } else if (act === 'save') {
            save();
        } else if (act === 'import') {
            importFile();
        } else if (act === 'export') {
            exportFile();
        }
    }

    async function save() {
        const btn = $('[data-act="save"]');
        btn.disabled = true;
        message('');
        try {
            const res = await call(url(kind), { questions: collect(), delete_answered: deleteAnswered });
            closingOk = true;
            modal.hide();
            if (onSaved) onSaved(kind, res);
        } catch (err) {
            message('Not saved: ' + err.message + ' Your questions are still here.');
        } finally {
            btn.disabled = false;
        }
    }

    function importFile() {
        const input = document.createElement('input');
        input.type = 'file'; input.accept = '.json,application/json';
        input.onchange = () => {
            const file = input.files[0];
            if (!file) return;
            const reader = new FileReader();
            reader.onload = async () => {
                let data;
                try { data = JSON.parse(reader.result); } catch (e) { message('The file is not valid JSON.'); return; }
                try {
                    const res = await call(url(kind, '/import'), { data });
                    // an empty starting card is replaced by the imported questions
                    const cards = [...list.querySelectorAll('.rqe-card')];
                    if (cards.length === 1 && !cards[0].querySelector('.rqe-title').value.trim()) cards[0].remove();
                    res.questions.forEach(q => addCard(q, res.questions.length > 3));
                    message(res.questions.length + ' question(s) added. Save to keep them.', 'ok');
                } catch (err) {
                    message('Not imported: ' + err.message);
                }
            };
            reader.readAsText(file);
        };
        input.click();
    }

    function exportFile() {
        const questions = collect().map(q => { const c = Object.assign({}, q); delete c.id; return c; });
        if (!questions.length) { message('There are no questions to export.'); return; }
        const blob = new Blob([JSON.stringify(questions, null, 2)], { type: 'application/json' });
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = FILES[kind] + '.json';
        a.click();
        URL.revokeObjectURL(a.href);
    }

    // ------------------------------------------------------------------ public

    function init(opts) {
        root = document.getElementById(opts.modalId);
        if (!root) return;
        list = $('.rqe-list');
        baseUrl = opts.baseUrl;
        onSaved = opts.onSaved;
        modal = new bootstrap.Modal(root);
        root.addEventListener('click', onClick);
        root.addEventListener('input', e => {
            const card = e.target.closest('.rqe-card');
            if (card && e.target.classList.contains('rqe-title')) summary(card);
        });
        root.addEventListener('change', e => {
            const card = e.target.closest('.rqe-card');
            if (!card) return;
            if (e.target.classList.contains('rqe-type')) showParts(card, true);
            if (e.target.closest('.rqe-required')) e.target.dataset.touched = '1';
        });
        // closing (X, Cancel, Esc) with changes that are not saved asks first
        root.addEventListener('hide.bs.modal', e => {
            if (closingOk || snapshot === null) return;
            if (JSON.stringify(collect()) !== snapshot && !confirm('Discard the changes to these questions? They are not saved.')) {
                e.preventDefault();
            }
        });
    }

    async function open(k) {
        kind = k;
        closingOk = false;
        snapshot = null;
        answered = {};
        $('.rqe-heading').textContent = TITLES[k];
        $('.rqe-rule').innerHTML = k === 'main'
            ? '<i class="fa-solid fa-circle-info me-1"></i> Participants answer these questions for every result. Text questions are optional, all other questions must be answered.'
            : '<i class="fa-solid fa-circle-info me-1"></i> Shown once ' + (k === 'pre' ? 'before' : 'after') + ' the assessment. Use "Required" so that participants cannot skip a question.';
        $('.rqe-started').classList.add('d-none');
        list.innerHTML = '<div class="text-muted small p-3">Loading ...</div>';
        message('');
        modal.show();
        try {
            const res = await call(url(k));
            answered = res.answered || {};
            $('.rqe-started').classList.toggle('d-none', !res.started);
            render(res.questions || []);
        } catch (err) {
            list.innerHTML = '';
            message('The questions could not be loaded: ' + err.message);
        }
    }

    window.RatQuestionEditor = { init, open, _collect: () => collect() };
})();
