## RAT Browser Extension (Scraper)

The **Result Assessment Tool (RAT) Scraper** is a Manifest V3 browser extension for automated data collection from search engines (**Google, Bing, DuckDuckGo, YouTube** and your own engine definitions). It collects organic results, ads and AI-generated overviews. Studies are built in the extension's sidepanel; the extension works as a stand-alone tool (no server needed) and can also run unattended in the background on a server, in a container or on a second PC.

---

### Key Features

* **Multi-Engine Support**: Google, Bing, DuckDuckGo, YouTube, plus custom engines (JSON, editable in the sidepanel).
* **AI Data Extraction**: Extracts text and citations from Google AI Overviews and Bing Chat where present.
* **Interaction with the result page**: real (trusted) clicks via the Chrome DevTools protocol to expand AI answers and their sources, accept cookie banners and go to the next page (on by default; scripted clicks are often ignored).
* **Imitating a person** (switchable per study, recorded in the export): mouse movement and irregular (lognormal) pacing, on by default; optional typed search (experimental) with optional typing errors (off by default).
* **Pauses**: waits between result pages, optional longer breaks and random order of tasks.
* **Proxies** (optional, e.g. to collect results as seen from another country): list mode (IP:Port:User:Pass) and gateway mode, a "Test proxies" button shows the exit IP of each proxy. Switching to another proxy after a captcha is an option, off by default.
* **Captchas**: the extension never solves a captcha. The study pauses, waits and tries again (or the researcher completes the check in the open tab); after too many captchas in a row it stays paused.
* **Unattended operation**: studies survive service-worker and browser restarts; several studies can be queued (one runs at a time); studies can repeat on a schedule; an optional webhook (JSON POST, events `finished`, `captcha`, `attention`) reports the status.
* **Live metrics** per study: pages, results, zero-result pages, captchas, rotations, per-engine/country breakdown. A streak of empty result pages pauses the study instead of silently collecting nothing.
* **IndexedDB persistence**: sessions, results and logs are stored locally.

---

### Architecture Overview

* **Background Worker (`background.js`)**: scheduler, queue, captcha/proxy logic, persistence. A watchdog alarm (every minute) restarts runs that lost their worker.
* **`lib/proxy.js`**: proxy parsing, rotation state, authentication, tests.
* **`lib/human.js`**: pacing and trusted input (mouse, wheel, keys).
* **Content Script (`content.js`)**: DOM extraction, captcha detection.
* **Sidepanel UI (`sidepanel.html`/`.js`)**: study builder and dashboard.
* **`engines/*.json`**: engine definitions (selectors, URL parameters, optional `typing` block for typed search).

---

### Important Preliminary Information

Back up your session results before updating the extension. Do not change the IndexedDB version (`RAT_Database` v8) when modifying the code.

---

### Installation

**Step-by-step guide for researchers (install, update without losing data, backup, unattended
operation on a second PC or with Docker): [INSTALL.md](INSTALL.md).** Short version:

1. Download `rat-extension.zip` from RAT and unzip it to a permanent folder (or clone this repository).
2. Open Chrome and navigate to `chrome://extensions/`.
3. Enable **Developer mode**.
4. Click **Load unpacked** and select the directory that contains `manifest.json`.
5. Click the **RAT Scraper** icon to open the sidepanel.

> Note: Chrome 137 and newer (branded builds) ignore the `--load-extension` command line flag. Loading via the UI as above still works. For automatic start-up (servers/containers) use Chromium or "Chrome for Testing", see *Running unattended*.

---

### Configuration & Usage

The side panel has its own **Help** (button at the top): getting started, running a study, captchas, export and
upload to RAT, backups and troubleshooting. A short tour starts the first time the side panel is opened without
any studies; *Help → Show the tour again* repeats it.

#### 1. Creating a Study

* **Queries**: keywords, one per line.
* **Engines**: combine engines, countries and languages.
* **Limit**: target number of results or pages per task.
* **Delays**: min/max seconds between requests (this is the median range for the lognormal pacing).
* **Proxies**: tick "Use proxies" and paste one proxy per line.
* **Google (mobile)**: Google Search as an Android phone sees it (412 px wide, touch, phone user agent
  and client hints). The tab is set up as a phone before Google is opened, so Google sends its mobile result page;
  screenshots are phone-sized. Keep Chrome's bar "RAT started debugging this browser" open: closing it ends the
  phone view, and the page is then not saved. Google shows no "next" button on phones, so further pages are
  loaded by their address (`start=10`, `20`, ...). The export marks these pages with `device` = `mobile`.
* **Bing (mobile)** (2.5.2): Bing Search as the same Android phone sees it. Organic results, the AI
  answer with its sources, ads and videos follow Bing's mobile page. Bing ignores a scripted click on its "next"
  link on phones, so the extension opens the link's address (`first=9`, `19`, ... as Bing sets them).
* **Choosing a phone engine** (2.6.0): the engine list shows each search engine once, grouped into web search,
  image search and video; below it, **Desktop** or **Phone** picks the version. A phone engine names its desktop
  engine in `engine.phoneVersionOf`; custom engines without a phone version can only be used as desktop engines.
* **More phone engines** (2.6.0): every search engine has a phone version now: Google (not
  personalized, mobile), DuckDuckGo (mobile), YouTube (mobile), Bing Images (mobile) and Google Images (mobile,
  also not personalized). DuckDuckGo and Bing Images use the same markup on phones as on the desktop; YouTube's
  phone site (m.youtube.com) has its own rules, and its video links are saved as `www.youtube.com` addresses, so
  phone and desktop collections can be compared. Google Images on phones links through a redirect; the page of an
  image is read from the result's `data-lpage`.
* **Light design** (2.6.0): pages are captured in the light design. Phone engines ask for it before the page is
  loaded; for desktop engines the extension switches pages to light before the screenshot, but Google and Bing
  choose a dark result page on their server when Chrome is in dark mode: the side panel then shows a note to set
  Chrome to light (Settings → Appearance → Mode).

Accepted proxy formats:

```
IP:Port                         (no authentication)
IP:Port:User:Pass               (Webshare "Proxy list" export, passwords may contain ':')
User:Pass@IP:Port
http://User:Pass@IP:Port
```

**Mode "List"**: every line is one IP; the extension rotates through them (least recently used first) and puts an IP on cooldown after a captcha.

**Mode "Gateway"** (residential providers): one line with the provider's endpoint. The *username template* decides how a new exit IP is requested; placeholders are `{user}`, `{session}` (random id, new on every rotation) and `{rand}`. Example: `{user}-session-{session}`. Check your provider's documentation for the exact syntax.

Use **Test proxies** to see whether authentication works and which exit IP each proxy has. Tests are refused while a study is running (the proxy setting is global for the browser profile).

SOCKS proxies with credentials are not supported by Chrome and are rejected when entered.

#### 2. Behaviour options (collapsible panel in the create view and while a study is open)

| Option | Effect |
| --- | --- |
| Human pacing | Lognormal waits, small random pauses. |
| Trusted input | Real mouse/wheel/click events through the debugger API (shows Chrome's "debugging" banner). |
| Typed search *(experimental)* | Opens the engine's home page and types the query. Falls back to a direct URL if the search box is not found. Country/language parameters of the engine may behave differently than with direct URLs, so check a sample first. |
| Shuffle | Random task order. |
| Break every N tasks | A longer pause of min–max seconds every N tasks. |
| Max captcha rounds | After this many captcha rounds the study stays paused. |
| Webhook | URL (http/https) that receives a small JSON POST (`event`, `text`) on `finished`, `captcha` (IP switched / waiting) and `attention` (manual action needed). |
| Repeat | Re-run the whole study N more times (each run is a new study, "(run 2)"): every X hours after a run ended, or every day / every week at a fixed time (local time of this computer). "Ask me first" (default): a due run waits for *Start now* / *Skip this run* / *Remind me in 15 min* (banner, icon badge, notification); "Start automatically" asks too when the run is later than the set minutes. Runs open in a window of their own; the export records planned and actual start. |
| Request budget / cooldown | Maximum requests per IP before rotating, minutes an IP rests after a captcha. |

#### 3. Managing Captchas

1. With proxies: the extension rotates to the next IP that is not cooling down and continues.
2. If all IPs are cooling down, the study waits until the first one is available again (shown in the status box) and resumes automatically.
3. Without proxies or after the maximum number of rounds, the captcha tab stays open for a manual solve; the study resumes when it is solved.

#### 4. Exporting Data

* **CSV**: queries, ranks, titles, AI overview texts, ads.
* **ZIP**: CSV, logs and, if enabled, saved SERP data (screenshot and HTML per page). Large studies are
  written as several complete ZIP files of a set size (default 250 MB, `Downloads/RAT-Export/`), one
  after another, so memory use does not grow with the study; HTML and CSV are compressed. In RAT select
  all files of the study at once (study page → Upload extension results).
* **Backup All / Restore**: all studies, results, templates and logs, split the same way
  (`Downloads/RAT-Backup/`); restore by selecting all files of a backup at once. See [INSTALL.md](INSTALL.md#3-back-up-and-restore-your-data).
* **Study design export/import**: shares the study set-up only. Results, proxy lists and webhook URLs are removed on export.

#### 5. Add your own engine

1. Open the engines manager in the sidepanel.
2. Create a new engine: base URL, query parameter and CSS selectors (container, title, URL, snippet, next link).
3. Optional: add a `typing` block (`homeUrl`, `inputSelectors`, `submit`) to allow typed search.
4. Export/import engines as JSON to share them.

---

#### 6. Recapturing pages RAT could not capture

Some websites block automated capturing with a check ("verify you are human"). Such pages can be
captured again in your own browser:

1. In RAT, open the study and follow *Recapture pages* to download a task file (JSON). It only
   lists result IDs and URLs; no passwords or database access are given to the extension.
2. In the side panel, click *Recapture failed pages*, load the task file and start. The pages open
   one after another; screenshot and HTML are saved. When a page shows a check, the extension
   **waits for you** to complete it and click *Continue* (or *Skip page*). It never tries to solve
   or get around a check itself.
3. The results are saved automatically as ZIP files in `Downloads/RAT-Recapture/` (`RAT_Recapture_study<id>_part<n>_file<nn>.zip`): whenever
   the captured pages reach the file size set in the panel (default 150 MB), one file is written and the
   memory is freed. Upload **all files at once** on the same page in RAT (select them together in the file
   dialog); the order does not matter, and pages that are already imported are skipped. The pages are
   marked as captured with the extension (export column "Capture Method").
4. If the run is interrupted (panel closed, browser crash), load the same task file again: pages that
   are already in saved files are not captured again.

Screenshots of pages wider than 1,920 px are scaled down; pages longer than 20,000 px are cut.

Use a separate browser profile without personal logins: pages are captured as your browser shows
them (language, cookies, region).

### Running unattended (server, container, second PC)

Step-by-step instructions: [INSTALL.md](INSTALL.md), sections 4 and 5.

The extension has to run inside a real, non-headless browser window; headless Chrome is detected much more easily. A virtual display is enough.

* **Second Windows PC / VM**: run `powershell -ExecutionPolicy Bypass -File deploy\start-windows.ps1 -Chrome "C:\path\to\chrome.exe"` (Chrome for Testing or Chromium; branded Chrome 137+ ignores the load flag, so load the extension once via `chrome://extensions` in that dedicated profile). Create the study, press Start and leave the machine running. The script keeps Windows from sleeping. The screen may turn off, but do not lock the session or minimise the window; a locked session can throttle the browser. A VM or an RDP/VNC session that stays connected is the safest choice.
* **Docker (Linux)**: `deploy/` contains a Dockerfile, `docker-compose.yml` and `start.sh` with Chromium, a virtual display (Xvfb) and a small web viewer (noVNC). Start with `docker compose -f deploy/docker-compose.yml up -d --build` and open `http://localhost:6080/vnc.html` to build studies in the sidepanel or solve captchas. Port 6080 is bound to localhost only; use an SSH tunnel for remote access and set `VNC_PASSWORD`. Profile data (IndexedDB with your results) lives in the `rat-profile` volume.

Set it up once, create the study (in the sidepanel through the web viewer), start it and close the viewer. The study continues; the watchdog restarts it after crashes or browser restarts, the webhook tells you when it finished.

Studies and results live in the browser profile (IndexedDB, about 1 MB per SERP page with screenshot
and HTML; SERP screenshots are JPEG quality 80). The side panel shows the space used. Back up the
volume/profile directory or use Backup All.

---

### Known limits

* The extension cannot be validated against live Google/Bing behaviour automatically; captcha rates depend on IP quality, query volume and region. Datacenter proxies are flagged far more often than residential ones.
* Typed search and trusted input have only been tested against a local mock server, not against live search engines.
* There is no remote coordinator/worker mode; each browser runs its own studies.
* Google (mobile): its rules were written against the mobile Google page of November 2026 and only
  organic results are adapted; AI overviews, videos and ads use the desktop rules and may be missed.
* Bing (mobile) and the other phone engines: their rules were checked against the mobile pages
  of November 2026 (German queries).
* No bandwidth/volume counter for metered residential proxies (the request budget per IP counts requests, not bytes).
* A study set to run only in certain hours ("active hours") is not implemented.

---

### Permissions used in `manifest.json`

* `debugger`: trusted input (mouse, wheel, keys) and screenshots.
* `proxy` & `webRequest` & `webRequestAuthProvider`: IP rotation and proxy authentication (credentials are only given to the configured proxy, never to websites).
* `cookies` & `browsingData`: cookie clearing on proxy rotation.
* `alarms`: watchdog and scheduled retries.
* `storage` & `unlimitedStorage`: local persistence.
* `power`: prevents the system from sleeping during a study.

---

## License

GNU GENERAL PUBLIC LICENSE Version 3, 29 June 2007
