# Copy, archive and delete

When a study is finished, or you want to run it again, you have three options. They are on the study page.

| You want to ... | Use |
|---|---|
| run the same design again, e.g. a follow-up study or a course | [Copy a study](#copy-a-study) |
| repeat a data collection, e.g. every week or every day | [Repeat a study](#repeat-a-study) |
| stop participation but keep all data | [Archive a study](#archive-a-study) |
| remove the study and all its data for good | [Delete a study](#delete-a-study) |

## Copy a study

1. On the study page, open **Actions** and click **Copy Study Design**.
2. Enter the **Name of the new study**.
3. Optional: tick **Also copy the ... search queries**. Do this if you want to collect results again with
   the same search queries, e.g. to compare two points in time.
4. Click **Create copy**.

RAT opens the new study. It belongs to you.

What is copied:

- the settings and the scenario
- texts for participants, own participant texts, consent text, pre-survey and post-survey
- questions with their answer options
- result types, rank ranges, URL filters, search engines
- classifiers and LLM tasks (with their saved API keys)
- the search queries, if you ticked the box

What is not copied: results, participants, answers, classifier results and the completion link of a panel
(it belongs to one panel study; enter a new one).

The new study has no results yet. Collect results with the browser extension and
[upload them](upload.md).

## Repeat a study

To see how search results, AI answers or web pages change over time, repeat the data collection, e.g.
every week or every day. Use **one RAT study per wave**.

1. **In RAT:** **Copy Study Design** with **Also copy the ... search queries**, e.g. "Coffee - week 50".
2. **In the extension:** open the study of the last wave and click **Duplicate** ("Coffee" becomes
   "Coffee #2"), or let the extension repeat the study (**Behavior & Unattended Operation → Repeat study**;
   the browser must stay open):
   - **every day at** / **every week on ... at** a fixed time (local time of the computer): best for waves,
     because search results can depend on the time of day. If a run is still busy at that time, the next
     run starts at the same time the next day (week).
   - **every X hours**: counted from the end of the previous run, so the start moves with the length of a run.

   By default the extension **asks before each run**: when a run is due, the start page of the side panel,
   the extension icon and a notification offer **Start now**, **Skip this run** and **Remind me in 15 min**.
   This also happens when the browser was closed at the planned time: you see how late the run is and can
   start it or skip it. **Start automatically** is for a computer used only for data collection; it also
   asks when a run is later than the minutes you set. Runs open in a window of their own. The methods record
   of the RAT study names each repeat run with its planned and actual start.
3. **Upload** each wave to its own study, soon after the collection.

Why not into the same study: RAT recognises results that are already in a study by search query, search
engine and rank (AI answers by search query and search engine). The results of a second collection with the
same search queries are therefore not imported, and the upload says "nothing new".

**Saved pages per wave.** RAT saves the page of each result after the upload. A page that was saved for an
earlier upload is not used again, so every wave gets pages of its own time (within one upload, the same page
is saved only once, e.g. when Google and Bing both found it). The export shows when each page was saved
(column **Page Saved At** in the sheets "Search Results" and "AI Overview Sources"). With short intervals:

- Upload every wave on the day it was collected: RAT saves pages only after the upload.
- Check on the study page that the pages of a wave are saved before the next one: with many results per
  day, RAT warns when the backend cannot save all pages in time.

**Compare the waves** with the exports of their studies, e.g. by search query, search engine and URL
(sheet "Search Results": Keyword, Search Engine, Position, URL, Page Saved At).

## Archive a study

Archive a study when the data collection is over.

1. On the study page, open **Actions → Archive Study**. It appears once the study has results.
2. Read the notes and click **Archive study**.

What happens:

- The invitation link no longer works. Participants who have not finished cannot continue.
- Nothing is deleted. You can still view, analyse and export all results and answers.
- Collection and classifiers are no longer shown as running, and RAT sends no more e-mails about them.

The study shows the badge **Archived**. Click **Reopen study** to undo it: participants can continue with
the invitation link again.

## Delete a study

Deleting removes the study with everything in it: search queries, results with screenshots and saved
pages, answers, participants and classifier results. This cannot be undone.

1. [Export](export.md) the study first if you might need the data again.
2. On the study page, open **Actions** and click **Delete Study**.
3. Check the numbers RAT shows: search queries, results, answers and participants that will be deleted.
4. Type the name of the study to confirm. The button **Delete study** becomes active.
5. Click **Delete study**.

Small studies are deleted at once. RAT then shows how much was deleted. Very large studies are deleted in
the background; the dashboard shows the progress, and you can keep working. If a background deletion
stops, open **Delete Study** again and confirm: RAT resumes it.

If you only want to stop participation, [archive](#archive-a-study) the study instead. To remove only one
person's data, [delete a participant](monitoring.md#delete-a-participant).
