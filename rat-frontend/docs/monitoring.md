# Follow your study

Once participants have joined, you follow their progress on the participant list. This page matters for
the scenarios **Human assessment** and **Hybrid**. For agreement and answer charts, see
[Analysis](analysis.md).

## Participant list

Open the study page and click **Participants and progress** (or **Track Participants** under
"Launch & Invite Participants"). Above the table you see the number of participants and the typical time
per result in this study.

| Column | Meaning |
|---|---|
| Name | The anonymous name of the participant, e.g. `user12`. |
| Panel ID | The ID from the panel, e.g. Prolific. Only shown if someone joined with a panel link. |
| Finished | Results (or search queries) the participant has finished. |
| Open | What is still to do for this participant. |
| Skipped | Results the participant skipped, e.g. because of a broken link. |
| Time per result | Median seconds between two finished results. The first result and breaks over 30 minutes are left out. |
| Same answer | Highest share of one answer in a choice question (from 8 results on). |
| Quality | Quality hints, or **excluded** with the reason. |
| Created at | The day the participant joined. |

The counts use the current settings of the study. If you change limits later, the numbers change too.

## Quality hints

RAT marks participants who may not have worked carefully. There are two hints:

- **fast**: the time per result is less than a third (33 %) of the typical time in your study, or under
  2 seconds. The typical time is the median over all participants who are not excluded. RAT needs at least
  3 finished results to compute the time.
- **same answer**: the participant gave the same answer to one question for at least 90 % of the results.
  This is checked for yes/no, scale, single choice and multiple choice questions, from 8 results on.

Hints are no proof. A fast expert or a list of really bad results can cause a hint. Look at the answers in
the [export](export.md) before you exclude someone. RAT never excludes anybody by itself.

## Screen width

The column **Screen** shows the width of the participant's browser window when they gave the first answer.
Phones cannot take part (see [Devices](study-setup.md#devices)); below 768 px it is a narrow window on a computer
or a small tablet (phone icon). These participants get the quality hint **small screen**: desktop pages are harder
to read in a narrow window. The export has the column "Screen Width (px)".

## Exclude a participant

Exclude a participant if you decide their answers should not count, e.g. after checking the quality hints.

1. Click **Exclude** in the row of the participant.
2. Enter a reason. RAT suggests the quality hints as the reason. The reason goes into the export.
3. Confirm. The row turns grey and shows **excluded**.

What happens:

- The answers are kept. They are marked in the export (sheets "Assessments" and "Participants").
- The participant no longer counts for the distribution of results. If you set a number of ratings per
  result, their results are given to other participants again.
- The participant is left out of [agreement](analysis.md#agreement) and of the typical time per result.
- The methods record lists the number of excluded participants and the reasons.

Click **Include again** to undo the exclusion.

## Delete a participant

Delete a participant only if the person asks for it (deletion request) or if you must remove the data.

1. Click the bin icon in the row of the participant.
2. Confirm the message.

RAT deletes the participant with all answers and all survey answers. This cannot be undone. If the
participant takes part in several studies, you need access to all of them, because the answers of all
these studies are deleted. To only leave someone out of the analysis, [exclude](#exclude-a-participant)
them instead.

## Changes after the start

When participants have answered, the study page shows: "Participants have already answered". You can
still change the study, but keep in mind:

- Changes to questions, result types or limits apply only to answers given from now on. Earlier answers
  stay as they were. Note such changes in your methods section.
- Deleting a question deletes all answers to it. RAT shows how many answers will be lost before you
  confirm. Export the data first.
- To stop new participants, archive the study (see [Archive a study](copy-archive.md#archive-a-study)).
- If you want to run the same design again with new people, [copy the study](copy-archive.md#copy-a-study)
  instead of changing a running one.
