/**
 * @file recapture-panel.js
 * Side panel part of "Recapture failed pages" (see lib/recapture.js and RAT's
 * app/utils/recapture.py): loads a task file from RAT, opens the pages one after another,
 * waits for the researcher when a page shows a check, and saves the result as ZIP files:
 *   manifest.json                           format "rat-recapture-result", one entry per page
 *   items/<result_123>/source.html           the page's HTML
 *   items/<result_123>/screenshot.jpg        screenshot of the whole page
 *
 * Memory: captures are only kept until the current file reaches the size limit (default 150 MB);
 * then that file is saved automatically into Downloads/RAT-Recapture/ (no dialog) and the
 * memory is freed. Every file is complete on its own; RAT imports several of them in one upload.
 * Pages in saved files are remembered (chrome.storage.local), so a run that was interrupted
 * (panel closed, browser crash) continues with the remaining pages when the same task file is loaded.
 */
(function () {
    const $ = (id) => document.getElementById(id);
    const sleep = (ms) => new Promise(r => setTimeout(r, ms));
    const LOAD_TIMEOUT_MS = 45000;
    const DEFAULT_PART_MB = 150;

    let task = null;          // loaded task file
    let progressKey = null;   // chrome.storage.local key of this task file
    let saved = new Set();    // keys of pages that are in saved files (also skipped / failed ones)
    let filesSaved = 0;       // files saved for this task file
    let partItems = [];       // manifest entries of the file being built
    let partBytes = 0;        // approximate size of the captures in memory
    let zip = null;
    let running = false;
    let saving = null;        // promise of a running save
    let stopRequested = false;
    let tabId = null;
    let decide = null;        // resolves the wait for the researcher: 'continue' | 'capture' | 'skip'

    function log(line) {
        const box = $('recaptureLog');
        box.textContent += line + '\n';
        box.scrollTop = box.scrollHeight;
    }
    function status(text) { $('recaptureStatus').textContent = text; }
    function folderOf(key) { return String(key).replace(/[^A-Za-z0-9_-]/g, '_'); }
    function partLimitBytes() {
        const mb = Number($('recapturePartMb').value) || DEFAULT_PART_MB;
        return Math.min(500, Math.max(5, mb)) * 1024 * 1024;
    }
    function unsavedCaptures() { return partItems.filter(i => i.status === 'captured').length; }

    function bg(action, payload) {
        return new Promise((resolve, reject) => {
            chrome.runtime.sendMessage({ action, payload }, (res) => {
                if (chrome.runtime.lastError) return reject(new Error(chrome.runtime.lastError.message));
                if (res && res.error) return reject(new Error(res.error));
                resolve(res);
            });
        });
    }

    function waitForUser(text) {
        $('recaptureWaitText').textContent = text;
        $('recaptureWaitBox').style.display = 'block';
        return new Promise(resolve => { decide = resolve; }).finally(() => {
            decide = null;
            $('recaptureWaitBox').style.display = 'none';
        });
    }

    async function openPage(url) {
        if (tabId !== null) {
            try { await chrome.tabs.update(tabId, { url, active: true }); }
            catch (e) { tabId = null; }
        }
        if (tabId === null) tabId = (await chrome.tabs.create({ url, active: true })).id;
        const started = Date.now();
        await sleep(500);
        while (Date.now() - started < LOAD_TIMEOUT_MS) {
            const tab = await chrome.tabs.get(tabId);
            if (tab.status === 'complete') return true;
            await sleep(500);
        }
        return false;
    }

    async function processItem(item, index, total) {
        status(`Page ${index + 1} of ${total}: ${item.url}`);
        const entry = { key: item.key, url: item.url, folder: folderOf(item.key), status: 'error', note: '' };
        try {
            const loaded = await openPage(item.url);
            if (!loaded) entry.note = 'page did not finish loading within 45 s; ';
            await sleep(Math.max(1, Number($('recaptureWait').value) || 4) * 1000);

            let check = await bg('RECAPTURE_INSPECT', { tabId });
            let captureAnyway = false;
            while (check.blocked && !captureAnyway) {
                entry.waited_for_check = true;
                const choice = await waitForUser(`This page shows a check (${check.blocked}). Please complete it in the ` +
                    `tab yourself, then click Continue. Or skip the page.`);
                if (choice === 'skip' || stopRequested) { entry.status = 'skipped'; entry.note += 'skipped at a check page'; return entry; }
                if (choice === 'capture') captureAnyway = true;
                else check = await bg('RECAPTURE_INSPECT', { tabId });
            }
            if (!captureAnyway) {
                // cookie banners as RAT's scraper handles them: "accept" in the banner, the rest hidden
                try {
                    const cookies = await bg('RECAPTURE_COOKIES', { tabId });
                    if (cookies && cookies.clicked) {
                        entry.cookie_banner = 'accepted';
                        entry.note += `cookie banner accepted ("${cookies.clicked}"); `;
                        await sleep(1500);      // a page may reload or redraw after the consent
                    }
                } catch (e) {
                    entry.note += 'cookie banner script failed; ';
                }
            }
            if ($('recaptureManual').checked && !captureAnyway) {
                const choice = await waitForUser('Ready to capture this page? Close banners etc. if needed, then click Continue.');
                if (choice === 'skip' || stopRequested) { entry.status = 'skipped'; entry.note += 'skipped'; return entry; }
            }

            const cap = await bg('RECAPTURE_CAPTURE', { tabId });
            entry.final_url = cap.url;
            entry.title = cap.title;
            entry.captured_at = new Date().toISOString();
            if (cap.blocked && !captureAnyway) {
                entry.status = 'blocked';
                entry.note += `still a check page (${cap.blocked}); not saved`;
                return entry;
            }
            zip.file(`items/${entry.folder}/source.html`, cap.html);
            zip.file(`items/${entry.folder}/screenshot.jpg`, cap.screenshot, { base64: true });
            partBytes += (cap.html || '').length + Math.ceil((cap.screenshot || '').length * 0.75);
            entry.files = ['source.html', 'screenshot.jpg'];
            entry.status = 'captured';
            if (cap.blocked) entry.note += `saved although it looked like a check page (${cap.blocked}); `;
        } catch (e) {
            entry.status = 'error';
            entry.note += String(e && e.message || e);
        }
        return entry;
    }

    /** Wait until a download has been written completely (or failed). */
    function downloadFinished(id) {
        return new Promise((resolve, reject) => {
            function check(delta) {
                if (delta.id !== id || !delta.state) return;
                if (delta.state.current === 'complete') { chrome.downloads.onChanged.removeListener(check); resolve(); }
                if (delta.state.current === 'interrupted') {
                    chrome.downloads.onChanged.removeListener(check);
                    reject(new Error('the file could not be saved (' + ((delta.error && delta.error.current) || 'interrupted') + ')'));
                }
            }
            chrome.downloads.onChanged.addListener(check);
            chrome.downloads.search({ id }, (items) => {   // finished before the listener was added
                const d = items && items[0];
                if (d && d.state === 'complete') { chrome.downloads.onChanged.removeListener(check); resolve(); }
            });
        });
    }

    /** Save the pages collected so far as one ZIP file and free the memory. */
    function savePart() {
        if (saving) return saving;
        if (!partItems.length) return Promise.resolve(null);
        saving = (async () => {
            const items = partItems, partZip = zip, number = filesSaved + 1;
            partZip.file('manifest.json', JSON.stringify({
                format: 'rat-recapture-result',
                version: 1,
                study_id: task.study_id,
                part: task.part,
                file_number: number,
                extension_version: chrome.runtime.getManifest().version,
                browser: navigator.userAgent,
                created_at: new Date().toISOString(),
                items,
            }, null, 1));
            status(`Saving file ${number} (${items.length} page(s))...`);
            const blob = await partZip.generateAsync({ type: 'blob', compression: 'DEFLATE', compressionOptions: { level: 3 } });
            const url = URL.createObjectURL(blob);
            const name = `RAT-Recapture/RAT_Recapture_study${task.study_id}_part${task.part || 1}_file${String(number).padStart(2, '0')}.zip`;
            try {
                const id = await chrome.downloads.download({ url, filename: name, saveAs: false, conflictAction: 'uniquify' });
                await downloadFinished(id);
            } finally {
                URL.revokeObjectURL(url);
            }
            // only now the pages count as done: an interrupted save keeps them for the next run
            items.forEach(i => saved.add(i.key));
            filesSaved = number;
            await storeProgress();
            if (partZip === zip) { zip = new JSZip(); partItems = []; partBytes = 0; }
            log(`saved    Downloads/${name}  (${items.filter(i => i.status === 'captured').length} page(s) captured, ` +
                `${(blob.size / 1048576).toFixed(1)} MB)`);
            updateButtons();
            return name;
        })().finally(() => { saving = null; });
        return saving;
    }

    async function storeProgress() {
        if (!progressKey) return;
        await chrome.storage.local.set({ [progressKey]: { saved: [...saved], files: filesSaved, updated: Date.now() } });
    }

    function updateButtons() {
        const remaining = task ? task.items.filter(i => !saved.has(i.key) && !partItems.some(p => p.key === i.key)).length : 0;
        $('recaptureStartBtn').disabled = running || !task || remaining === 0;
        $('recaptureStopBtn').disabled = !running;
        $('recaptureDownloadBtn').disabled = !partItems.length;
        $('recaptureResetBtn').style.display = task && (saved.size || filesSaved) && !running ? 'block' : 'none';
    }

    async function run() {
        running = true; stopRequested = false;
        updateButtons();
        const items = task.items.filter(i => !saved.has(i.key) && !partItems.some(p => p.key === i.key));
        try {
            for (let i = 0; i < items.length && !stopRequested; i++) {
                const entry = await processItem(items[i], task.items.indexOf(items[i]), task.items.length);
                partItems.push(entry);
                log(`${entry.status.padEnd(8)} ${entry.key}  ${entry.note || ''}`);
                if (partBytes >= partLimitBytes()) await savePart();
                updateButtons();
            }
            await savePart();      // the rest, also when stopped
        } catch (e) {
            log(`error    saving failed: ${e.message}. The pages stay in memory; click "Save captured pages now".`);
        }
        running = false;
        $('recaptureStartBtn').textContent = 'Continue';
        updateButtons();
        const done = task.items.filter(i => saved.has(i.key)).length;
        status(stopRequested
            ? `Stopped. ${done} of ${task.items.length} page(s) are in saved files.`
            : `Done: ${filesSaved} file(s) in Downloads/RAT-Recapture/ (RAT_Recapture_study${task.study_id}_...). ` +
              `Upload them in RAT (several files can be selected at once).`);
    }

    function loadTask(file) {
        const reader = new FileReader();
        reader.onload = async () => {
            try {
                const data = JSON.parse(reader.result);
                if (data.format !== 'rat-recapture-tasks' || !Array.isArray(data.items)) throw new Error('not a RAT task file');
                task = data; partItems = []; partBytes = 0; zip = new JSZip();
                progressKey = `ratRecapture:${data.study_id}:${data.part || 1}:${data.created_at || ''}`;
                const stored = (await chrome.storage.local.get(progressKey))[progressKey] || {};
                saved = new Set((stored.saved || []).filter(k => data.items.some(i => i.key === k)));
                filesSaved = stored.files || 0;
                $('recaptureLog').textContent = '';
                let info = `Study ${data.study_id} "${data.study_name || ''}": ${data.items.length} page(s)` +
                    (data.parts > 1 ? ` (part ${data.part} of ${data.parts})` : '') + '.';
                if (saved.size) info += ` ${saved.size} of them are already in saved files from an earlier run; Continue captures the rest.`;
                $('recaptureInfo').textContent = info;
                $('recaptureStartBtn').textContent = saved.size ? 'Continue' : 'Start';
                status('');
            } catch (e) {
                task = null;
                $('recaptureInfo').textContent = 'This file cannot be used: ' + e.message;
            }
            updateButtons();
        };
        reader.readAsText(file);
    }

    document.addEventListener('DOMContentLoaded', () => {
        $('openRecaptureBtn').addEventListener('click', () => showView('recaptureView'));
        $('backFromRecaptureBtn').addEventListener('click', () => {
            if (running && !confirm('The recapture is still running. Leave this view anyway? (It keeps running.)')) return;
            showView('listView');
        });
        $('recaptureFile').addEventListener('change', (e) => {
            if (running) return alert('Please stop the running recapture first.');
            if (unsavedCaptures() && !confirm('Discard the captured pages that were not saved yet?')) return;
            if (e.target.files[0]) loadTask(e.target.files[0]);
        });
        $('recaptureStartBtn').addEventListener('click', () => { if (task && !running) run(); });
        $('recaptureStopBtn').addEventListener('click', () => { stopRequested = true; if (decide) decide('skip'); status('Stopping after this page...'); });
        $('recaptureContinueBtn').addEventListener('click', () => decide && decide('continue'));
        $('recaptureCaptureAnywayBtn').addEventListener('click', () => decide && decide('capture'));
        $('recaptureSkipBtn').addEventListener('click', () => decide && decide('skip'));
        $('recaptureDownloadBtn').addEventListener('click', () => savePart().catch(e => alert('The file could not be saved: ' + e.message)));
        $('recaptureResetBtn').addEventListener('click', async () => {
            if (!task || running) return;
            if (!confirm('Forget which pages were already saved for this task file and start from the first page?')) return;
            saved = new Set(); filesSaved = 0;
            await chrome.storage.local.remove(progressKey);
            $('recaptureInfo').textContent = `Study ${task.study_id}: ${task.items.length} page(s).`;
            $('recaptureStartBtn').textContent = 'Start';
            updateButtons();
        });
        window.addEventListener('beforeunload', (e) => {
            if (unsavedCaptures()) { e.preventDefault(); e.returnValue = ''; }
        });
    });
})();
