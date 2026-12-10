# Updating an existing RAT installation

This guide covers the update to the version with background exports, recapture of failed pages,
the security fixes and the reworked scraper and classifier. A new installation does not need it
(see README.md).

**Allow 30–60 minutes.** RAT is offline from step 2 to step 8. Follow the steps in this order:
the backend must not run against the old database schema, and the frontend must not start
without the new settings.

## What changes

| Area | Change | What you have to do |
|---|---|---|
| Database | 13 new migrations (0006–0018): export jobs, login lock, capture method of a source, score version, central log, participant quality and panels, completion e-mails, participant language and consent, own participant texts, title for participants, corrected readability description, results per search query, collection settings | `flask db upgrade` (step 4) |
| Studies | new: panel links (Prolific) with completion link, quality hints and exclusion of participants, target number of ratings per result, agreement (Krippendorff's alpha) on the analysis page and in the export | nothing; see "New for researchers" below |
| All servers | every frontend and backend process also writes its log lines into the database (table `log_entry`) | restart all processes after the migration; check with `check-setup` (step 8) |
| Frontend | `SECRET_KEY` and `SECURITY_PASSWORD_SALT` are required, placeholders are refused | check `.env` (step 0) |
| Frontend | new package `nh3` (safe Markdown) | `pip install -r requirements.txt` |
| Frontend | exports are built in the background by `export_worker.py` | new systemd service (step 7) |
| Frontend | uploads of recapture results can be large | nginx `client_max_body_size` (step 6) |
| Storage | new `/download` endpoint (export archive), placeholder keys are refused | update and restart (step 5) |
| Backend | scraper and classifier write the new columns | update **after** the database (step 9) |
| Extension | version 2.3.0 (recapture) | offered for download by the frontend |
| Deployment | later updates come from GitHub: `staging` to a staging server, `main` to the live servers after approval (`deploy/`, `.github/workflows/deploy.yml`) | optional; one-time setup in [DEPLOYMENT.md](DEPLOYMENT.md), after this update |

## Step 0: settle the secrets (before the update)

Generate new values with `python -c "import secrets; print(secrets.token_urlsafe(48))"`.

| Setting | Where | If you change it |
|---|---|---|
| `SECRET_KEY` | `rat-frontend/.env` | Everybody is logged out; open password-reset and confirmation links stop working. Safe to change. |
| `SECURITY_PASSWORD_SALT` | `rat-frontend/.env` | **Part of every stored password.** A new value alone locks every user out. See below. |
| `LLM_SECRET_KEY` | `rat-frontend/.env`, `rat-backend/.env` | Encrypts the LLM API keys stored in the database. Do not change it in this update. |
| `API_UPLOAD_KEY` | frontend `.env`, storage `.env`, backend `config/config_sources.ini` (`api-key`) | Must be the same in all three places. |

**Password salt.** Keep the current `SECURITY_PASSWORD_SALT` if it is a real random value. Change it
only if it was never set (older versions then used the built-in value `fallback-salt`, and the new
version refuses to start) or if it may be known to others. To change it without locking anybody out:

```bash
SECURITY_PASSWORD_SALT=<new random value>
SECURITY_PASSWORD_SALT_PREVIOUS=<old value, or fallback-salt if none was set>
```

With `SECURITY_PASSWORD_SALT_PREVIOUS`, a password that only matches with the old salt is accepted
and stored again with the new one at the user's next login. Remove the line after a few weeks;
users who did not log in by then reset their password ("Forgot password" or
`python reset_rat_password.py`).
The built-in `fallback-salt` of older versions is always tried as a last resort, also without
`SECURITY_PASSWORD_SALT_PREVIOUS`, so a forgotten line or a restored old database does not lock users out; a
different old salt still needs the line.

## Step 1: stop RAT

On the backend server(s), stop scraper, classifier and query sampler:

```bash
sudo systemctl stop rat-backend          # or: python backend_controller_stop.py
```

On the frontend server:

```bash
sudo systemctl stop rat-frontend
```

## Step 2: back up

```bash
pg_dump -Fc -h <HOST> -U <USER> -d <DB_NAME> -f rat_before_update_$(date +%F).dump
cp rat-frontend/.env rat-frontend/.env.before_update
cp rat-storage/.env rat-storage/.env.before_update
cp rat-backend/config/config_sources.ini rat-backend/config/config_sources.ini.before_update
```

## Step 3: update the code

On every server (frontend, storage, backend), bring the checkout to the new version.

## Step 4: frontend: packages, settings, database

```bash
cd rat-frontend
source <venv>/bin/activate
pip install -r requirements.txt
```

In `rat-frontend/.env`:
- `SECRET_KEY`, `SECURITY_PASSWORD_SALT` (and `SECURITY_PASSWORD_SALT_PREVIOUS`, if needed): see step 0.
- `RAT_BASE_URL=https://<your RAT address>`: link in the export e-mail; default: `https://` + `SERVER_NAME`.
- Optional: `EXPORT_FOLDER`, `EXPORT_RETENTION_DAYS` (7), `EXPORT_MIN_FREE_MB` (1024).
- `DEBUG=False` on a server.
- `MAIL_SIMULATE` must not be `true` on a server (only for local tests: e-mails are then written to the log
  instead of being sent).

The frontend now writes a log file like the backend: `rat-frontend/logs/rat-frontend_YYYY-MM-DD.log`
(errors, sent e-mails with recipient and subject). The directory must be writable by the user of the web
app and of the export worker; `RAT_LOG_DIR` puts it elsewhere.

Super admins see the logs in the frontend: Dashboard → "Analytics & Export" → "Open logs" (`/admin/logs`),
filtered by day, level, component, server, time and text, with download of a whole day.

**Central log in the database.** Every process on every server (frontend, export worker, scraper,
classifier, query sampler, controllers) writes its log lines into the table `log_entry` of the RAT
database, in addition to its log file. The log page shows them for all servers together ("Database (all
servers)"). Nothing has to be set up on the backend servers: they use the connection of
`config/config_db.ini`, the frontend that of `SQLALCHEMY_DATABASE_URI`.

- Lines are written in the background every 2 seconds; logging never waits for the database.
- If the database is unreachable, the lines are only in the log file of that server; once it is back, a
  warning says how many lines are missing there. At most 10,000 lines per process are held back.
- Rows older than 30 days are removed (`db_log_retention_days` / `RAT_DB_LOG_RETENTION_DAYS`).
- Only lines from level INFO up (`db_log_level` / `RAT_DB_LOG_LEVEL`); `db_log=false` / `RAT_DB_LOG=false`
  switches it off for a server.
- Until the migration has run, the processes notice the missing table and log to their files only.

The log page can also show the log files of the frontend server ("Log files (this server)"): the
frontend's log directory and `rat-backend/logs` of the same checkout, or the directories in
`RAT_LOG_VIEW_DIRS` (comma-separated). The files stay the fallback when the database is down.

Bring the database to the current schema and compare it with the models:

```bash
flask --app app db upgrade
flask --app app schema-check          # expected: "The database matches app/models.py."
```

`db upgrade` also works on databases that were never under version control: the first migration only
marks the starting point, and all later ones skip what already exists. If `schema-check` still lists
something, run `flask --app app schema-check --fix`.

## Step 5: storage service

Update the code and check `rat-storage/.env`: `API_UPLOAD_KEY` must be a real value (the same as in the
frontend and the backend), not a placeholder. Then:

```bash
sudo systemctl restart rat-storage
```

## Step 6: nginx

In the frontend's `location /` block (see README.md, "Nginx Reverse Proxy"):

```nginx
proxy_set_header X-Real-IP $remote_addr;   # login lock per IP address
client_max_body_size 1G;                   # result ZIPs and recapture results (default: 1 MB)
proxy_read_timeout 300s;
```

The 1 GB and 300 s apply per file: when a study comes as many ZIP files (extension export or
recapture), the page uploads and imports them one per request, so the total size does not matter.

```bash
sudo nginx -t && sudo systemctl reload nginx
```

## Step 7: start the frontend and the export worker

```bash
sudo systemctl start rat-frontend
```

Export worker (once; edit `User`, `WorkingDirectory` and the paths first; same user as the web app):

```bash
sudo cp rat-frontend/rat-export-worker.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now rat-export-worker.service
```

## New for researchers (tell your users)

- **Prolific and other panels:** the invitation dialog shows a link with `PROLIFIC_PID`, `STUDY_ID` and
  `SESSION_ID` for Prolific. Participants go straight into the study; opening the link again continues
  where they stopped. Enter the Prolific completion URL under "Launch & Invite Participants": participants
  who have finished everything (incl. the post-survey) are sent there. Other panels: `?pid=...`.
- **Quality hints:** the participant list shows time per result and "same answer" shares and marks
  conspicuous participants (fast, same answer). Researchers can exclude participants with a reason: the
  answers stay, are marked in the export (sheets "Assessments" and "Participants") and no longer count for
  the distribution of results and for agreement.
- **Ratings per result:** under the assessment limits, e.g. 3: a result is given to new participants only
  until 3 participants have rated it.
- **Agreement:** the analysis page and the export (sheet "Agreement") show Krippendorff's alpha per question
  and, for LLM tasks with the same categories as a question, the agreement of the LLM with the participants.
- **Archived studies** no longer accept participants; "Reopen study" undoes the archiving.
- **Copy Study Design** (study page, Actions): a new study with the same settings, texts, surveys,
  questions, filters, classifiers and LLM tasks (optionally the search queries), without data.
- **Export:** every export ZIP also contains `methods.md` (methods record: collection, design,
  participants, agreement, classifiers and full LLM prompts) and `codebook.csv` (meaning of every column).
- **E-mail when finished:** the export worker mails the researchers of a study when its data collection
  or its classification is finished (once per completion; needs the mail settings). Studies that exist
  at the update count as already notified.
- **Participant pages in other languages:** "Language of the participant pages" in the assessment settings:
  English, German, and templates for Spanish, French, Italian, Dutch and Polish (to be checked by a native
  speaker). "Edit participant texts" changes any of the ~80 texts per study, for corrections or any other
  language; the texts can be saved as a file and loaded in another study, and copying a study keeps them.
- **Consent:** an optional consent text participants must agree to before they answer anything; the time of
  the consent is in the export. Participants can be deleted with all their answers from the participant list
  (deletion requests).
- **System status** for super admins (dashboard, next to the logs): which servers wrote into the central log
  recently, waiting work, free disk space, e-mail settings.
- **Joining only when ready:** the invitation link takes participants only once the study has questions, a
  result type to assess and results that can be shown (without Live Link: the pages are saved). Before, a
  neutral "not open yet" page is shown and nobody is registered.
- **Consent first:** with a consent text, participants agree before a name and code are created; declining
  stores nothing.
- **Testing your own link:** researchers who open their invitation link while signed in see a hint (pretest
  or private window) instead of being signed out silently.
- **Title for participants:** optional, next to the participant language; otherwise the study name is shown.
- **Questions:** each question type starts with fitting answers (e.g. a 5-point scale instead of
  "False/True"); a question needs a text and at least two answers. Unsaved study settings can be saved when
  leaving the study page ("Save and continue").
- **End page:** a standard thank-you if no completion text is set; progress names the unit (search queries
  or results). Login with name and code ignores capitals and spaces (phones).
- **Account e-mails:** subjects start with "RAT:", HTML and plain text say the same.
- **Help inside RAT:** "Help" in the menu and a question-mark button next to settings (text plus "Learn more").
  The help pages are the Markdown files in `rat-frontend/docs` (shown at `/help`). The same files can feed the
  GitBook knowledge base via GitBook Git Sync (`.gitbook.yaml` at the repository root): edit the help in the
  repository, not in GitBook. Short help texts: `rat-frontend/app/utils/help_texts.py`.
- **"Ready to start?"** on the study page: what is required, recommended or optional for the chosen scenario.
- **Study page in the order participants experience it:** 1 what is assessed, 2 the assessment page, 3 before
  and after the assessment (title, language, welcome, consent, surveys, last page), 4 how much each participant
  assesses. Terms follow the glossary (`rat-frontend/docs/glossary.md`).
- **Survey questions keep their id** when surveys are edited, so stored answers stay with the right question.
- **Saving pages: time limit per result.** The backend saved pages only for studies created in the last 14 days,
  so results uploaded later to an older study were never saved. Now the limit counts from the upload of each
  result. Optional setting in `rat-backend/config/config_sources.ini` on the scraper servers:
  `"save_pages_days": 14`. The study page says how many pages were too old to be saved (they can be recaptured).
  While pages are open, the study page shows until when they can be saved; set `SAVE_PAGES_DAYS` in
  `rat-frontend/.env` to the same value if you change it. When no result type or classifier needs pages, the study
  page warns that nothing is being saved yet.
  Needs the backend update on the scraper servers.
- **Edit questions** ("View and edit questions", pencil): everything until the first answer; afterwards the
  wording, position and labels (values, type and number of answers stay, so given answers keep their meaning).
- **Sliders in surveys** must be moved before a required question counts as answered (like on the assessment
  page); an untouched slider no longer stores the middle value.
- **Name and code belong to one study:** logging in with name and code of another study is refused; a person
  taking part in several studies gets their own name and code in each.
- **LLM tasks:** renaming or removing a task asks first, because its results are deleted.
- **Distribution with whole search queries:** optional "Results per search query and participant": each
  participant gets that many results of a query, those with the fewest ratings first, result types taking
  turns. "Ratings per result" now counts per result (before: participants per query).
- **Invitation only at 100 %:** the invitation link (not only the button) waits until every page of the assessed
  result types is saved or given up. With failed pages the study page offers "invite now" or "recapture first".
- **Only needed pages are saved:** the backend saves pages only for the result types participants assess and the
  types the chosen classifiers / LLM tasks need (AI Overviews need none). Nothing chosen yet: nothing is saved.
  Needs the backend update on the scraper servers.
- **Extension 2.4.0, behaviour:** real clicks on the result page (expanding AI answers and sources), mouse
  movement and irregular pacing are on by default; typing errors (typed search only) are a separate option, off;
  after a captcha the study waits and retries with the same address (switching the proxy is an option, off). Existing study sessions keep their saved settings. Every export records the settings and the
  number of captchas; RAT shows them in the methods record. Researchers should install 2.5.1 (RAT shows a hint
  when results come from an older version).
- **Phone pages (extension 2.5.0):** studies made for phones ("Made for: Mobile") get their result pages saved as
  a phone shows them; studies for both devices get both versions, and every participant sees the one that fits
  the screen (recorded per answer, export column "Shown Version"). The extension has a new engine
  "Google (mobile)" (prototype) that collects Google's mobile result page; its export has a column `device`.
  Needs the backend update on the scraper servers and the new extension.
- **Extension 2.5.2: "Bing (mobile)"** (prototype): Bing as a phone sees it, like "Google (mobile)": organic
  results, the AI answer with its sources and citations, ads and videos from Bing's mobile page. Researchers who
  collect Bing for phone studies install 2.5.2.
- **Extension 2.6.0: phone versions and light design:** "(mobile)" engines also for Google (not personalized),
  DuckDuckGo, YouTube, Bing Images and Google Images (prototypes): every engine has a phone version. Screenshots no longer depend on dark
  mode: the backend and the phone engines always ask pages for their light design (also the HTTP fallback of the
  backend); for desktop engines the side panel asks to set Chrome to light when it is in dark mode. Interaction
  rules work in all 14 languages the engines offer: Google's AI answer and its sources open by the buttons'
  structure (before, only by their label: in Polish the sources stayed closed), pop-ups close, closing offers of AI
  answers are removed and YouTube ads are recognised in every language. Needs the
  backend update on the scraper servers and the new extension.
- **Extension 2.4.3 / 2.5.1, AI answers:** the text of Google's AI Overview no longer includes the interface below the
  answer (disclaimer, copy / share / feedback buttons and the feedback form); on Bing a full stop after a
  source marker stays with its sentence (before, segments started with "."). A closing offer of more help
  ("Möchtest du mehr über ... erfahren?", "Would you like ...?") is removed as well: such phrases can reveal
  the provider to participants. Only new collections change.
- **Collapsible cards:** every card with a heading on the study page, the dashboard, the analysis page, the system
  status, the log page and the export page can be collapsed (click or Enter on its heading; "Expand all" /
  "Collapse all" at the top). The state is remembered in the browser per kind of page. Participant pages are
  unchanged.
- **One question editor for everything:** main questions, pre-survey and post-survey are edited in the same dialog
  on the study page (**Edit main questions**, **Edit pre-survey**, **Edit post-survey**): same types, arrows to
  reorder, **Save questions** stores the whole set at once (no "Save study settings" needed; closing with
  unsaved changes asks first). Storage is unchanged (main questions in `question`/`option`, surveys as JSON), so
  answers, analysis and exports of existing studies stay as they are. Rules kept: on the assessment page text
  questions are optional and all others required; surveys have a **Required** switch with the same default.
  New: once a question has answers, its type, answer values and slider range are locked (wording and labels can
  change); deleting it asks with the number of answers. Import and export use one JSON format for all three
  sets; old exports of main questions and surveys still import. The old question pages (`/study/<id>/questions`
  and the pages behind it) still work but are no longer linked; they will be removed in a later version.
  Older studies: survey ids (`q_pre_0` ...) are kept, so stored answers stay with their questions; answer options
  or slider settings from older versions that the editor would not accept today (e.g. an option without label, a
  slider without step) are kept as they are as long as they are not changed. A stored survey that is not valid JSON
  is not shown as empty but refused, so it cannot be overwritten by mistake.
- **Export, sheet "Assessments":** **Answer** now shows the label participants chose, as the codebook always said
  (a filter compared the wrong column, so it showed the stored value); the new column **Answer Value** holds the
  stored value. If your own scripts read "Answer" for calculations, switch them to "Answer Value".
- **Style guide for super admins:** Dashboard, super admin area, **Style guide** (`/admin/styleguide`) shows the
  building blocks of the researcher pages: colours, font sizes, buttons, cards, hint boxes, forms, links. It reads
  the tokens from `static/custom.css`, so it is always current.
- **Colours and font sizes in one place:** the researcher pages take every colour and font size from the tokens at
  the top of `static/custom.css` (23 colours instead of 47, three font sizes); the page styles of eight templates
  moved there, so forms, hint boxes and help icons look the same on every page.
- **One look for buttons and cards:** researcher pages use four kinds of buttons (dark blue = main action, grey frame
  = any other action, red = delete, green only for "invite participants" once ready), one card frame (coloured only
  with a meaning: green ready, yellow missing, red deleting) and two sizes of card titles. Rules at the end of
  `static/custom.css`; participant pages are unchanged.
- **One hover style:** clickable study rows (dashboard, study lists) are highlighted with a bar and an arrow and
  open with a click anywhere on the row; text links are underlined on hover; collapsible headings and help icons
  react the same way everywhere. The colours are variables at the end of `static/custom.css`.
- **Account forms:** a wrong password or another form error is shown clearly (red box above the form, red frame
  and message at the field). `RECAPTCHA_DISABLED=true` switches reCAPTCHA off for **local tests only** (the
  keys belong to the server's domain); `check-setup` fails if it is set on a server.
- **Python packages:** all requirement files (frontend, storage, backend and its parts) now pin the same,
  newer versions of aiohttp 3.14.5, cryptography 50.0.2, lxml 6.1.3, pillow 12.3.0, pyasn1 0.6.5,
  pyOpenSSL 26.4.0, urllib3 2.8.0 and yarl 1.25.1 (before, the files disagreed). Run `pip install -r` for each
  part during the update.
- **Own data:** "Import your own data instead (CSV)" on the study page with a template (web addresses, AI
  answers, AI sources, images); marked "(own data)" in the export and in the methods record.
- **Outdated extension:** when uploaded results come from an older extension than the one RAT offers, the
  import message says so.
- **LLM answers cut off:** when an LLM answer runs into "Max. answer length (tokens)", the study page says at the
  task how many answers were cut off (and had to be asked again), so the limit can be raised. New tasks and the
  templates start with 500 tokens instead of 250; existing tasks keep their value. Migration
  `0027_llm_cut_off` adds the column `classifier_indicator.cut_off_at`.
- **Retention of saved pages (optional, off by default):** with `STORAGE_RETENTION_MONTHS=6` in the frontend
  `.env`, the saved result pages of a study are removed 6 months after its last saved page or answer. The
  researchers get an e-mail 30 and 7 days before, the study page shows the date, and they can extend once (super
  admins always). Results, answers, classifications and SERP screenshots stay; participants are no longer shown
  results whose page was removed. Pages no study uses any more are removed once they are older than the period.
  The export worker does this every hour; `flask --app app page-retention` shows what is due. Migration
  `0029_page_retention` adds five columns to `study`. When you switch it on, studies older than the period get
  their notice at once and lose their pages 30 days later at the earliest.
- **Smaller screenshots:** the backend stores screenshots as JPEG quality 85 (4:2:0) instead of quality 100 (4:4:4):
  a quarter of the size without a visible difference (25 saved pages: 5.2 MB -> 1.3 MB). Existing pages can be
  compacted the same way: `python rat-storage/compact_storage.py <storage folder>` (estimate; `--yes` does it).
  The storage service has the new endpoint `POST /compact`: update it before the frontend.
- **Screenshots of pages only classifiers use (optional, off by default):** with
  `STORAGE_STRIP_SCREENSHOTS_DAYS=30` in the frontend `.env`, the screenshot of a page that no study shows to
  participants is removed 30 days after saving; the HTML stays (no classifier uses screenshots). Within the 30
  days a study can still choose to have the pages assessed. If participants are to assess such pages later, the
  study page says so and recommends a new collection wave (recapturing them gives today's version of the pages).
  Pages people assess never reuse a copy without screenshot.
- **Tables of old RAT versions:** `flask --app app drop-old-tables` shows tables and columns of old versions that
  no code uses any more; after a backup, `--yes` removes them.

## Step 8: check the installation

```bash
cd rat-frontend
flask --app app check-setup --mail-to <your e-mail address>
```

The command checks the secrets, the database version, the export folder and free disk space, the
export worker, the mail settings (and sends a test e-mail), the storage service (reachable, current
version, same API key) and the extension offered for download. Every line should say `OK`.
A `FAIL` says what to fix; the command exits with code 1 then.

## Step 9: backend

Update the code (step 3), then start it again:

```bash
sudo systemctl start rat-backend
```

`config/config_sources.ini` may contain new optional log settings (`log_level`, `log_console_level`,
`log_dir`, `log_retention_days`, `db_log`, `db_log_level`, `db_log_retention_days`, see
`config_sources.ini.tpl`); without them the defaults apply. After the restart every backend server writes
its log lines into the database as well (needs migration 0010, step 4): `check-setup` lists the servers
that wrote lines in the last 24 hours.

What behaves differently:
- The scraper only stops its own browser processes, resets only its own items and records whether a
  page was captured completely, only as HTML (`partial`) or was blocked by an anti-bot page.
- Classifiers classify pages that were captured later (recapture) and retry failed LLM calls up to
  3 times. New SEO and GEO scores use rule version 2 (export column "Score Version");
  existing results are not recomputed.

## Step 10: try it in the browser

1. Log in (with a researcher account and, if you changed the salt, with an account created before the update).
2. Export a small study, with and without the archive: the e-mail arrives and the download works.
3. On a study page, open "Recapture pages that could not be captured automatically"; download a task file.
4. Download the extension from RAT and check the version (2.3.0) in `chrome://extensions`.
5. Log in as a participant of a running study.

## If something goes wrong

Stop the services (step 1 and the export worker), restore the backup and go back to the previous code:

```bash
pg_restore --clean --if-exists -h <HOST> -U <USER> -d <DB_NAME> rat_before_update_<date>.dump
```

Then restore the `.env` files from step 2 and start the old version.
