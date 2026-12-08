# Browser extension

The RAT browser extension collects search results. It runs in Google Chrome (Chromium and Microsoft Edge work the same way). Your study sessions and results are stored **in the browser profile**, not in RAT. Back them up regularly.

## Install

1. On the dashboard or a study page, click **Download** next to "Browser Extension". You get `rat-extension.zip`.
2. Unzip it to a folder that stays where it is, e.g. `Documents\RAT-Extension`. Do not use the Downloads folder.
3. Open `chrome://extensions` in the address bar.
4. Switch on **Developer mode** (top right).
5. Click **Load unpacked** and select the unzipped folder (the one that contains `manifest.json`).
6. Pin the extension (puzzle icon in the toolbar). A click on the icon opens the side panel.

Recommended: use a separate Chrome profile for RAT, without your personal logins. Search engines adapt results to cookies, language and logins.

The **Guide** button in RAT shows these steps; `INSTALL.md` in the folder has more details.

## Collect search results

1. In the side panel, click **+ New Study**.
2. Enter a **Study name**.
3. Enter your search queries under **Queries (one per line)**. You can also drop a CSV or TXT file into the field.
4. Under **Scrape Limit**, choose pages (result pages) or items, and the number per search query.
5. Click **+ Add Search Engine**. Choose the search engine, country and language, optionally a location, and click **Save**. Repeat for more search engines.
6. Optional: tick **Save each result page (screenshot and HTML)** if you want screenshots of the result pages. This needs a lot of space.
7. Optional: **Advanced Settings** (delays between requests) and **Behavior & Unattended Operation** (breaks, notifications, repeated runs).
8. Click **Create & Queue**. The study session opens; click **Resume / Start** to begin.

The status, the counters and the **Activity Log** show the progress. **Pause** stops the study session; **Resume / Start** continues it. Several study sessions can be queued; one runs at a time.

### Behaviour and proxies

Under **Behavior & Unattended Operation**:

- **Real clicks on the result page** (on by default, recommended): the extension expands AI answers and their
  sources, accepts cookie banners and goes to the next page with real browser clicks. Scripted clicks are often
  ignored, so without this option AI answers may be incomplete.
- **Imitating a person**: **Mouse movement** and **Irregular pacing** (both on by default) make automatic
  collection harder for search engines to recognise, so more results can be collected in less time.
  **Typing errors** (off by default) only matters with typed search.
- **Typed search** (experimental, off): types the query into the search box instead of opening the result URL.

Under **Advanced Settings**, proxies are optional, e.g. to collect results as seen from another country.
**Switch to another proxy after a captcha** is off by default: after a captcha the study session waits and tries
again with the same address. Switching continues at once with another address and so works around the search
engine's block.

The export of a study session records these settings and the number of captchas. RAT shows them in the methods
record of the study (see [Export](export.md#methods-record)), so your methods section can say how the results were
collected.

## Export the results

1. Open the study (in "Your studies").
2. Under **Export Types (CSV)**, tick the result types you need (all are ticked by default).
3. Click **Download Results (ZIP)**.

The side panel has its own **Help** button: a short guide from the first study to the upload in RAT, with
troubleshooting. A tour shows the main buttons the first time.

Chrome saves the files directly in `Downloads/RAT-Export/`, named after the study and the time, e.g.
`RAT_Export_My_study_2026-11-20_1125.zip`. Large exports are split into `..._part01.zip`, `..._part02.zip` ...
[Upload them](upload.md) to a RAT study (all parts at once).

**Export Study Design (Job File)** saves only the set-up (search queries, search engines, options), not the results. Colleagues load it with **Import**.

**Duplicate** (in a study) starts a new study with the same set-up, without results, e.g. to repeat a study
some months later or to try other search engines. Duplicate and **Import** both open the form **New study**
with the set-up, so you can change the name, search queries, search engines and options before you click
**Create & Queue**. If the name is already taken in this browser, the new study is numbered: "Coffee" becomes
"Coffee #2", the next one "Coffee #3" (repeat runs of one study are called "Coffee (run 2)" instead). Proxies
and the webhook are never copied. For the matching study in RAT, use **Copy Study Design** on the study page.

## Back up and restore

- **Backup All** saves all study sessions with results, screenshots and HTML in `Downloads/RAT-Backup/`.
- **Restore** loads a backup. Select **all ZIP files of one backup at once**. Study sessions with the same ID are replaced; others stay.

Make a backup before every update and regularly during long studies.

## Update the extension

RAT shows the current version next to the **Download** button. When you upload results from an older version, the import message tells you.

1. Click **Backup All**. Let running study sessions finish or pause them.
2. Download the new `rat-extension.zip` from RAT.
3. Unzip it and **replace the files in your existing extension folder**. Keep the folder itself.
4. On `chrome://extensions`, click the reload arrow on the RAT card.
5. Check that your study sessions are still listed.

A new version loaded from a different folder does not see your study sessions. If that happened, update the old folder instead, or restore your backup.

## Large studies: part files

Large exports and backups are written as several ZIP files, e.g. `..._part01.zip`, `..._part02.zip`. This keeps memory use low.

- Set the size next to **File size** (default 250 MB). The files are usually smaller, because HTML and CSV are compressed.
- Each results file is complete: it contains its own rows plus their screenshots and HTML.
- In RAT, select **all files of the folder at once** when you upload. See [Several files](upload.md#several-files).
- For a restore, also select all files of the backup at once.

If a download stops with an error, check the disk space or set a smaller file size.

## Captchas

Search engines sometimes show a captcha ("verify you are human"). The extension never solves a captcha itself.

When a captcha appears:

1. The study session pauses. Its status shows **PAUSED (CAPTCHA)** and the Activity Log says why.
2. The extension waits for a while and then tries again automatically. The status box shows when.
3. The captcha tab stays open. If you complete the check there yourself, the study session continues.
4. You can also click **Resume / Start** to try again at once.

After many captchas in a row (**Max. captcha rounds**, default 10), the study session stays paused until you continue it. You can come back later, e.g. the next day, and click **Resume / Start**. Results collected so far are kept.

Fewer search queries per hour (longer delays) lead to fewer captchas.
