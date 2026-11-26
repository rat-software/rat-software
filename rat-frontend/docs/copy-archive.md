# Copy, archive and delete

When a study is finished, or you want to run it again, you have three options. They are on the study page.

| You want to ... | Use |
|---|---|
| run the same design again, e.g. a follow-up study or a course | [Copy a study](#copy-a-study) |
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
