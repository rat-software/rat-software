# Upload results

The results file from the [browser extension](extension.md) brings your search queries and results into a RAT study. You need this step in every scenario.

## Upload a results file

1. Open the study page.
2. Go to the section **Data Collection & Upload**.
3. Under **Upload extension results**, choose the ZIP file(s) from the extension (`Downloads/RAT-Export/...`).
4. Click **Upload**. A bar shows the progress. Do not close the page while it runs.
5. RAT opens the **Import Preview**. Check it (see below) and click **Confirm Import**.

After the import, **Collected Data Summary** shows the results per result type, the search queries and the search engines.

Then RAT saves the result pages (screenshot and HTML) in the background. **Background Download Progress** shows how far it is. This is needed for classifiers and for showing saved pages to participants. In [Live Link mode](study-setup.md#live-link-mode) RAT saves nothing and the study can start at once.

Good to know:

- You can upload before you choose a scenario.
- You can upload more files later. Results that are already in the study are not imported twice. To collect
  the same search queries again (e.g. every week), upload the new collection into the same study as a new
  **wave**: the preview asks for it, see [Repeat a study](copy-archive.md#repeat-a-study).
- RAT saves the page of a result only within 14 days after you uploaded it (your administrator can change the number of days). Later, a web page may no longer show what the search showed. Upload your results soon after you collected them; uploading later to an older study is fine. Results that were too old are counted under the pages that could not be saved on the study page, with a note. While pages are waiting, the study page shows how long saving them takes at the backend's current speed; after a very large upload RAT warns you if not all pages can be saved in time. Then ask your RAT administrators for more backend capacity, or upload the results in smaller parts, one after the other.
- Besides extension ZIP files, RAT accepts a CSV file. A CSV with only a `url` column is imported as organic results under the search query "Manual Import".

## Check the preview

The **Import Preview** shows:

- how many search queries, organic results, AI Overviews, AI sources, AI segments and images the file(s) contain,
- example rows from the file,
- files that could not be read (these are not imported).

In a study that has results already, the preview also asks whether the file is a **new wave** (a new
collection of the same search queries) or belongs to the current wave (more files of the same collection). If
most of its results are in the study already, it warns and chooses **New wave**.

If the numbers do not match what you collected, click **Cancel** and check that you chose the right files. If the import message says the file comes from an older extension, consider [updating the extension](extension.md#update-the-extension) before your next collection.

## Several files

Large studies come as several ZIP files, e.g. `RAT_Export_..._part01.zip`, `_part02.zip` (see [Large studies: part files](extension.md#large-studies-part-files)).

1. In the file dialog, select **all files of the folder at once** (Ctrl/Cmd + click, or Ctrl/Cmd + A).
2. Click **Upload**. RAT uploads the files one after the other.
3. The preview counts all files together. Click **Confirm Import**. RAT imports the files one by one and then shows a message per file.

The order of the files does not matter. If the upload stops at one file, the message names it. Upload that file again; files that were already imported are skipped.

## Pages that could not be saved

RAT saves only the pages your study needs: those of the result types participants assess (organic results, AI sources, images) and those the chosen classifiers or LLM tasks work on. AI Overviews need no saved page. Saving starts once these settings are saved - until then the study page says that RAT is waiting.

RAT tries to save each page up to 3 times. Some websites block automatic saving, e.g. with a "verify you are human" check; such a page is given up at once, without further attempts. A page whose screenshot stays blank is saved without a screenshot (HTML only): classifiers use its HTML, but participants assess screenshots only, so for the assessment it counts as not saved, and it is offered for recapture. The study page shows how many pages could not be saved (with how many of them HTML only) and from which websites (failures are seldom random: often shops, news sites with bot protection or pages behind a paywall). In the assessment they are left out, unless you switch on **Also assess results whose page could not be saved** (step 1): then participants assess them on the live website, and the export marks these answers (column **Page Shown**, see [Export](export.md)).

Optionally, you can save these pages in your own browser:

1. On the study page, click **Recapture pages that could not be captured automatically (with the browser extension)**.
2. The page lists why pages are missing. Click **Task file** to download a task file (it contains only result IDs and URLs).
3. In the extension's side panel, click **Recapture failed pages**, load the task file and click **Start**.
4. When a page shows a check, complete it yourself and click **Continue**, or click **Skip page**.
   Cookie banners are handled as RAT handles them when it saves pages itself: the extension clicks "accept" in the banner and hides banners that are left, so recaptured pages look like the others (this sets consent cookies in the browser profile you use).
5. The extension saves ZIP files in `Downloads/RAT-Recapture/` (`RAT_Recapture_study<id>_part<n>_file<nn>.zip`).
6. Back on the recapture page in RAT, select all these files at once and click **Import**.

Pages that were not saved because the result was uploaded too long ago (see above) can be recaptured the same way; note in your methods section that these pages were saved later than the search.

Use a browser profile without personal logins. Recaptured pages are marked in the export (column "Capture Method"). This is not needed in Live Link mode.

## Import your own data

Besides the extension's ZIP files, a study can take results you bring yourself, for example a list of web
addresses, AI answers or chatbot dialogues for an experiment.

1. On the study page, open **Import your own data instead (Excel or CSV)** and download the **Excel template**
   (recommended: it explains every column and has examples) or the **CSV template**.
2. Fill in one row per result:
   - `query`: the search query the result belongs to (participants see it), or the topic of a chatbot dialogue
   - `engine`, `country`, `lang`: describe the source, e.g. `own`, `us`, `en` or `chatgpt`, `xx`, `xx`
   - `type`: `organic` (a web page), `ai_overview` (an AI answer of a search engine, text in `ai_full_text`),
     `chatbot` (a chatbot answer, text in `ai_full_text`), `ai_source` (a page cited by the AI answer above it),
     `image` (with `image_url`)
   - `rank`, `title`, `url`, `snippet`: as in a result list
   - `ai_full_text`: the answer text. Markdown works (`**bold**`, lists with `- `, links `[text](https://...)`);
     line breaks are kept.
3. Save the file (Excel, or CSV in UTF-8) and upload it like an extension file. Check the preview, then
   **Confirm Import**.

The extension's own files have one more column, `device` (`desktop` or `mobile`): the device the search page
was collected for (the extension's "(mobile)" engines collect `mobile`).

### Chatbot dialogues

A chatbot answer can be one answer or a whole dialogue. For a dialogue, give each turn its own row with the
same `query` and `engine`, the number of the turn in `turn` (1, 2, 3 ...) and what was asked in `prompt`.
Participants see the dialogue as one result: questions on the right, answers on the left. In turn 1 an empty
`prompt` means the query.

A file with only a column `url` also works: every address becomes an organic result of the search query
"Manual Import".

RAT saves the pages of the addresses as usual (not in Live Link mode). Everything from a CSV or Excel file is marked
"(own data)" in the search engine column of the export, and the methods record says how many items were your own.

If you present made-up content as real (e.g. your own text as an AI answer), this is deception: describe it
in your ethics application, debrief participants at the end (for example in the text of the last page) and
describe it in your methods section.

