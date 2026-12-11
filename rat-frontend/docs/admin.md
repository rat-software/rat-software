# For administrators

This page is for super admins who run a RAT server. To open the tools: Dashboard, tab **Analytics & Export**, then **Open logs**, **System status** or **Style guide**. Installation and updates are described in `README.md` and `UPGRADE.md` in the repository.

## Logs

Every RAT process (web app, export worker, scraper, classifiers, Query Sampler) writes log lines into a log file on its server and into the RAT database.

To find a problem:

1. Click **Open logs**.
2. Choose the view:
   - **Database (all servers)**: lines of all servers together. Use this view first.
   - **Log files (this server)**: the log files on the frontend server. Use it when the database was not reachable.
3. Choose the **Day** and filter by **Level (at least)**, **Text**, **From** / **To** (time), **Components**, **Server** or source. Click **Filter**; **Reset** clears the filters.
4. Click a level badge (e.g. ERROR) to show that level and above. Long messages (e.g. error traces) open with "more line(s)".

You can download a whole day as a file. For today, **Refresh every 30 s** keeps the view up to date.

Good to know:

- The database keeps lines from level INFO up, for 30 days.
- If the database was unreachable, the missing lines are only in the log file of that server.
- Sent e-mails are logged with recipient and subject.
- When you report an error to the RAT team, include the time and the message from the log.

## System status

**System status** gives a quick overview:

- **Servers**: every server and part that wrote into the central log in the last 7 days, with the time of its last line and the warnings and errors of the last 24 hours. **show problems** opens the matching log lines. "quiet" means nothing was logged for more than 30 minutes. That can be normal; if work is waiting at the same time, check that the services on that server are running.
- **Saving result pages**: pages the backend still has to save, in how many studies, the largest study in the queue, the speed of all backend servers together (pages finished per hour while they were working in the last 6 hours) and how long the whole queue takes at that speed. It turns red if the queue takes longer than the time limit for saving pages (below). Studies share the speed evenly: each run takes one page of every study in turn, so a small study is not stuck behind a large one.
- **Waiting work**: search result pages to scrape, result pages, AI source pages and images to save, classifier runs, exports and study deletions.
- **Disk space and e-mail**: free space of the export, storage and log folders ("low" below 5 GB) and whether e-mail is set up.

If many result pages are waiting and the server that saves pages is quiet, researchers see no progress in their studies.

## E-mail

RAT sends e-mails for:

- account confirmation and password reset,
- finished exports (with the download link),
- studies whose data collection or classification is finished (once per study, to its researchers).

To set it up, enter the mail settings in `rat-frontend/.env`: `MAIL_SERVER`, `MAIL_PORT`, `MAIL_USE_SSL` (port 465) or `MAIL_USE_TLS` (port 587), `MAIL_USERNAME`, `MAIL_PASSWORD` and the sender `SECURITY_EMAIL_SENDER`. Set `RAT_BASE_URL` to the address of your RAT, so links in e-mails work. Restart the web app and the export worker.

To test it, run on the frontend server:

```bash
flask --app app check-setup --mail-to <your e-mail address>
```

It sends a test e-mail and checks other settings. Every line should say `OK`.

`MAIL_SIMULATE=true` writes e-mails to the log instead of sending them. Use it only for local tests, never on a server. System status shows "simulated" in this case, and "not set up" if the server or password is missing.

## Time limit for saving pages

The backend saves the page of a result only within a number of days after the result was uploaded, so that saved
pages are close to what the search showed. Set it with `"save_pages_days"` in `rat-backend/config/config_sources.ini`
on every server that runs the scraper and the reset job (default 14). Results that are older are marked as not
saved (`job_server = 'expired_14_days'`); researchers see them on the study page and can recapture them with the
extension. The age counts per result from its upload, not from the creation of the study.

A backend server saves a few hundred pages per hour (Chrome, cookie banners, screenshot; it depends on the pages).
A very large upload (e.g. 100,000 results) can therefore take longer than the time limit. Researchers are warned
after such an upload and on the study page, with the measured speed (or about 300 pages per hour while nothing has
been measured yet). Then start more backend servers (they share the queue) or raise `save_pages_days`, and set
`SAVE_PAGES_DAYS` in the frontend's `.env` to the same number.

## Style guide

**Style guide** shows the building blocks of the researcher pages: the colours with their variables, the font
sizes, the four kinds of buttons, cards, hint boxes, form fields and the hover of links and rows. All of it comes
from `rat-frontend/app/static/custom.css` (the colours and sizes are read from the token block at its top, so the page
is always current). Use it when you change a page or add one: take these building blocks and do not add colours,
font sizes or `<style>` blocks; tests in `tests/routes/test_design_*.py` check this.
