# Export

The export gives you all data of a study as Excel and CSV files in one ZIP file. Use it for your own
analysis in Excel, R, Python or SPSS, and to archive your study.

## Start an export

1. On the study page, click **Export data …** (or **Export Report** on the analysis page).
2. Choose the sheets. All sheets with data are ticked.
   - **ANALYSIS**: summaries, e.g. result stats, answer stats, classifier stats, domains.
   - **RAW DATA**: one row per item, e.g. "Assessments", "Participants", "Agreement", "Participant
     Surveys", "Search Results", "Classifier Results", "Classifier Indicators", "Questions".
   Large raw-data sheets such as "Classifier Indicators" take the longest. Leave them out if you do not
   need them.
3. Optional: tick **Screenshots and source code of the captured pages** under ARCHIVE. You only need it
   for archiving or qualitative analysis. It can make the export much larger and slower.
4. Click **Start Export**.

RAT prepares the export in the background. You can keep working. When it is ready, you get an e-mail, and
the export appears under "Exports of this study" with the button **Download**. Each export is kept for a
limited time (by default 7 days); the list shows the date until which it is available.

You can run one export of a study at a time. The bin icon deletes an export you no longer need.

The ZIP file contains:

| File | Content |
|---|---|
| `<study>.xlsx` | All selected sheets. Very long tables continue on "Sheet (2)", "Sheet (3)" and so on. |
| `csv/` | Every raw-data table as CSV (UTF-8), without row limit. |
| `methods.md` | The [methods record](#methods-record). |
| `codebook.csv` | The [codebook](#codebook). |
| `archive/` | Only if selected: screenshots and source code, with `archive/index.csv`. |
| `README.txt` | A short description of the files. |

In the sheet "Assessments", **Answer** is what participants chose as they saw it (the label of the answer;
multiple choice: the labels separated by commas), and **Answer Value** is the stored value (e.g. `4` on a 1 to 5
scale), which you use for calculations. For text and slider questions both columns are the same.

**Page Shown** says per answer whether the participant assessed a **saved copy** of the web page (as RAT saved it at
the time of the search) or the **live website** (Live Link mode, or a page that could not be saved while "Also assess
results whose page could not be saved" is on). The live website may have changed since the search and can look
different for each participant: compare both groups in your analysis, or leave the live answers out. methods.md
gives the numbers.

Excluded participants stay in the export. Their answers are marked in the sheets "Assessments" and
"Participants" (columns "Participant Excluded" and "Excluded" with the reason), so you can filter them out.

## Methods record

`methods.md` describes your study in plain sentences, to copy from for the methods section of a paper or
thesis. RAT writes it from the settings and the data:

- **Data collection**: number of search queries, search engines, what was collected, period of
  collection, how many pages were saved.
- **Assessment design**: result types, how many results each participant assessed, the questions with
  their answer options.
- **Participants**: how many joined and assessed, consent, panel, excluded participants with reasons,
  typical time per result.
- **Agreement**: Krippendorff's alpha per question and the comparison of LLM tasks with participants.
- **Automatic classification**: classifiers with version, and for each LLM task the model, settings and
  the full prompts.

Check and adapt the text before you use it. It cannot know what you changed during the study (see
[Changes after the start](monitoring.md#changes-after-the-start)).

## Codebook

`codebook.csv` explains every column of every exported sheet: one row per column, with the sheet, the
column name and its meaning. For example:

- "Status Code": 0 = assigned, not answered; 1 = answered; 2 = skipped.
- "Quality Hints": fast or same answer (see [Quality hints](monitoring.md#quality-hints)).
- `Value_<field>`: a field of a classifier or LLM answer.

Pass the codebook on with your data, e.g. to co-authors or a data archive.

## E-mail notifications

RAT sends these e-mails:

- **Export ready**: to the researcher who started the export, with the date until which it can be
  downloaded.
- **Collection finished**, to all researchers of the study: when RAT has processed all pages of
  the results. The e-mail says how many pages could not be saved; you can recapture them on the study page. Not in Live Link mode.
- **Classification finished**, to all researchers of the study: when the classifiers and LLM tasks are
  done.

Each event is mailed once. If new work starts (e.g. new results uploaded or classifiers added), you get
another e-mail when it is finished. Archived studies get no collection or classification e-mails. E-mails only work if your RAT
installation has mail settings; ask your administrator if none arrive (see [Administration](admin.md)).
