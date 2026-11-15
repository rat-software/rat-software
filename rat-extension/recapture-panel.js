/**
 * @file recapture-panel.js
 * Side panel part of "Recapture failed pages" (see lib/recapture.js and RAT's
 * app/utils/recapture.py): loads a task file from RAT, opens the pages one after another,
 * waits for the researcher when a page shows a check, and builds the result ZIP:
 *   manifest.json                           format "rat-recapture-result", one entry per page
 *   items/<result_123>/source.html           the page's HTML
 *   items/<result_123>/screenshot.jpg        screenshot of the whole page
 */
(function () {
    const $ = (id) => document.getElementById(id);
    const sleep = (ms) => new Promise(r => setTimeout(r, ms));
    const LOAD_TIMEOUT_MS = 45000;

    let task = null;          // loaded task file
    let manifestItems = [];   // results so far
    let zip = null;
    let running = false;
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
            entry.files = ['source.html', 'screenshot.jpg'];
            entry.status = 'captured';
            if (cap.blocked) entry.note += `saved although it looked like a check page (${cap.blocked}); `;
        } catch (e) {
            entry.status = 'error';
            entry.note += String(e && e.message || e);
        }
        return entry;
    }

    async function run() {
        running = true; stopRequested = false;
        $('recaptureStartBtn').disabled = true; $('recaptureStopBtn').disabled = false;
        $('recaptureDownloadBtn').disabled = true;
        const done = new Set(manifestItems.map(i => i.key));
        const items = task.items.filter(i => !done.has(i.key));
        for (let i = 0; i < items.length && !stopRequested; i++) {
            const entry = await processItem(items[i], task.items.indexOf(items[i]), task.items.length);
            manifestItems.push(entry);
            log(`${entry.status.padEnd(8)} ${entry.key}  ${entry.note || ''}`);
            $('recaptureDownloadBtn').disabled = false;
        }
        running = false;
        $('recaptureStopBtn').disabled = true;
        $('recaptureStartBtn').disabled = manifestItems.length >= task.items.length;
        $('recaptureStartBtn').textContent = 'Continue';
        const captured = manifestItems.filter(i => i.status === 'captured').length;
        status(stopRequested ? `Stopped. ${captured} page(s) captured so far.`
            : `Done: ${captured} of ${task.items.length} page(s) captured. Download the result ZIP and upload it in RAT.`);
    }

    async function download() {
        zip.file('manifest.json', JSON.stringify({
            format: 'rat-recapture-result',
            version: 1,
            study_id: task.study_id,
            part: task.part,
            extension_version: chrome.runtime.getManifest().version,
            browser: navigator.userAgent,
            created_at: new Date().toISOString(),
            items: manifestItems,
        }, null, 1));
        const blob = await zip.generateAsync({ type: 'blob', compression: 'DEFLATE', compressionOptions: { level: 3 } });
        const url = URL.createObjectURL(blob);
        const name = `rat_recapture_result_study${task.study_id}_part${task.part || 1}.zip`;
        chrome.downloads.download({ url, filename: name, saveAs: true }, () => setTimeout(() => URL.revokeObjectURL(url), 60000));
    }

    function loadTask(file) {
        const reader = new FileReader();
        reader.onload = () => {
            try {
                const data = JSON.parse(reader.result);
                if (data.format !== 'rat-recapture-tasks' || !Array.isArray(data.items)) throw new Error('not a RAT task file');
                task = data; manifestItems = []; zip = new JSZip();
                $('recaptureLog').textContent = '';
                $('recaptureInfo').textContent = `Study ${data.study_id} "${data.study_name || ''}": ${data.items.length} page(s)` +
                    (data.parts > 1 ? ` (part ${data.part} of ${data.parts})` : '') + '.';
                $('recaptureStartBtn').disabled = data.items.length === 0;
                $('recaptureStartBtn').textContent = 'Start';
                $('recaptureDownloadBtn').disabled = true;
                status('');
            } catch (e) {
                task = null;
                $('recaptureInfo').textContent = 'This file cannot be used: ' + e.message;
                $('recaptureStartBtn').disabled = true;
            }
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
            if (manifestItems.some(i => i.status === 'captured') && !confirm('Discard the captures that were not downloaded yet?')) return;
            if (e.target.files[0]) loadTask(e.target.files[0]);
        });
        $('recaptureStartBtn').addEventListener('click', () => { if (task && !running) run(); });
        $('recaptureStopBtn').addEventListener('click', () => { stopRequested = true; if (decide) decide('skip'); status('Stopping after this page...'); });
        $('recaptureContinueBtn').addEventListener('click', () => decide && decide('continue'));
        $('recaptureCaptureAnywayBtn').addEventListener('click', () => decide && decide('capture'));
        $('recaptureSkipBtn').addEventListener('click', () => decide && decide('skip'));
        $('recaptureDownloadBtn').addEventListener('click', () => download().catch(e => alert('ZIP could not be created: ' + e.message)));
    });
})();
