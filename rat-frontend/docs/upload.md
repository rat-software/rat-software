# Upload results

The results file from the [browser extension](extension.md) brings your search queries and results into a RAT study. You need this step in every scenario.

## Upload a results file

1. Open the study page.
2. Go to the section **Data Collection & Upload**.
3. Under **Upload Extension Archive**, choose the ZIP file(s) from the extension (`Downloads/RAT-Export/...`).
4. Click **Upload**. A bar shows the progress. Do not close the page while it runs.
5. RAT opens the **Import Preview**. Check it (see below) and click **Confirm Import**.

After the import, **Collected Data Summary** shows the results per result type, the search queries and the search engines.

Then RAT saves the result pages (screenshot and HTML) in the background. **Background Download Progress** shows how far it is. This is needed for classifiers and for showing saved pages to participants. In [Live Link mode](study-setup.md#live-link-mode) RAT saves nothing and the study can start at once.

Good to know:

- You can upload before you choose a scenario.
- You can upload more files later. Results that are already in the study are not imported twice.
- RAT saves the page of a result only within 14 days after you uploaded it (your administrator can change the number of days). Later, a web page may no longer show what the search showed. Upload your results soon after you collected them; uploading later to an older study is fine. Results that were too old are counted under the pages that could not be saved on the study page, with a note.
- Besides extension ZIP files, RAT accepts a CSV file. A CSV with only a `url` column is imported as organic results under the search query "Manual Import".

## Check the preview

The **Import Preview** shows:

- how many search queries, organic results, AI Overviews, AI sources, AI segments and images the file(s) contain,
- example rows from the file,
- files that could not be read (these are not imported).

If the numbers do not match what you collected, click **Cancel** and check that you chose the right files. If the import message says the file comes from an older extension, consider [updating the extension](extension.md#update-the-extension) before your next collection.

## Several files

Large studies come as several ZIP files, e.g. `RAT_Export_..._part01.zip`, `_part02.zip` (see [Large studies: part files](extension.md#large-studies-part-files)).

1. In the file dialog, select **all files of the folder at once** (Ctrl/Cmd + click, or Ctrl/Cmd + A).
2. Click **Upload**. RAT uploads the files one after the other.
3. The preview counts all files together. Click **Confirm Import**. RAT imports the files one by one and then shows a message per file.

The order of the files does not matter. If the upload stops at one file, the message names it. Upload that file again; files that were already imported are skipped.

## Pages that could not be saved

RAT tries to save each page up to 3 times. Some websites block automatic saving, e.g. with a "verify you are human" check. The study page then shows how many results failed and will be skipped.

You can save these pages in your own browser:

1. On the study page, click **Recapture pages that could not be captured automatically (with the browser extension)**.
2. The page lists why pages are missing. Click **Task file** to download a task file (it contains only result IDs and URLs).
3. In the extension's side panel, click **Recapture failed pages**, load the task file and click **Start**.
4. When a page shows a check, complete it yourself and click **Continue**, or click **Skip page**.
5. The extension saves ZIP files in `Downloads/RAT-Recapture/study<id>/`.
6. Back on the recapture page in RAT, select all these files at once and click **Import**.

Pages that were not saved because the result was uploaded too long ago (see above) can be recaptured the same way; note in your methods section that these pages were saved later than the search.

Use a browser profile without personal logins. Recaptured pages are marked in the export (column "Capture Method"). This is not needed in Live Link mode.
