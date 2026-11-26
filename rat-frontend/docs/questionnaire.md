# Questions and surveys

Only for the scenarios **Human Assessment** and **Hybrid**.

There are two kinds of questions:

- The **questionnaire**: questions participants answer for every result, e.g. "How relevant is this result?". You need at least one.
- The **pre-survey** and **post-survey**: questions asked once, before the first and after the last result. Both are optional.

## Question types

To add a question to the questionnaire:

1. On the study page, go to **Study Questionnaire** and click **Add Main Question**.
2. Choose the **Question type**. A short text explains it, and the answers are filled in with a fitting start (e.g. a 5-point scale).
3. Enter the **Question**.
4. **Position** is the order on the assessment page (1 = first).
5. Adjust the answers (see [Labels and values](#labels-and-values)) and click **Create question**.

| Question type | Participants ... | Required? |
|---|---|---|
| Short Text | type a short answer (one line) | no, optional |
| Long Text | type a longer answer (several lines) | no, optional |
| Single Choice | pick exactly one answer, e.g. yes / no | yes |
| Rating Scale | pick one point on a scale shown side by side | yes |
| Multiple Choice | tick one or more answers | yes, at least one |
| Sliding Scale | move a slider between a start and an end value | yes, the slider must be moved |

A question needs a text, and choice and scale questions need at least two answers. For a **Sliding Scale**, set **Starting Value**, **End Value**, **Steps** and the texts at both ends (**Start Text**, **Stop Text**). The slider starts in the middle and counts as answered only after the participant has moved it.

Participants can also skip a whole result with **Skip This Result**, e.g. when the page does not load.

**View questions** lists your questions. A question cannot be changed after it was created. To change it, delete it and create it again. Deleting a question also deletes all its answers; RAT shows how many before you confirm.

## Labels and values

Each answer of a choice or scale question has two parts:

- **Label**: what participants see, e.g. "Very relevant".
- **Value**: what is stored and exported, e.g. `4`.

Use numbers as values for scales (e.g. 1 to 5). Then you can calculate averages and the [agreement](analysis.md#agreement) between participants. Use the buttons **More options** and **Fewer options** to change the number of answers. Every answer needs both a label and a value.

## Pre-survey and post-survey

Typical uses: age, search engine use (pre-survey), feedback (post-survey).

1. Under **Participant Onboarding & Surveys**, click **Edit Pre-Survey** or **Edit Post-Survey**.
2. Click **Add a new question**. Enter the **Question text** and choose the **Type**: Short Text, Long Text, Single Choice, Multiple Choice, Rating Scale (Likert), Sliding Scale, or **Heading (text only, no answer)** for a title between questions.
3. For choice questions, edit the **Answer Options** (value and label). For a Rating Scale, choose the **Layout** (side by side or one below the other). For a Sliding Scale, set **Min**, **Max**, **Step**, **Left Label** and **Right Label**.
4. **Required** is on by default. Switch it off for optional questions.
5. Click **Save questionnaire**. It is saved at once (no need to save the study settings afterwards). Closing the
   dialog with changes that are not saved asks first.

Questions without a text are left out. Participants see the pre-survey after the [welcome page](participants.md#welcome-page) and before the first result, and the post-survey after the last result, before the end page. Panel participants are sent back to the panel only after the post-survey (see [Completion link](participants.md#completion-link)).

Every survey question keeps its id, so reordering questions is safe once participants have answered. Deleting a
question leaves its stored answers without a question; avoid it once the study runs.

## Import and export

To reuse questions in another study:

- **Questionnaire:** under **Study Questionnaire**, click **Export** to download a JSON file. In the other study, click **Import**, choose the file and click **Import Questions**. Imported questions are added at the end. Questions with the same text and type as an existing one are skipped.
- **Surveys:** click **Export JSON** next to the pre-survey or post-survey. In the other study, click **Import JSON**. The imported file replaces the survey there and is saved at once.

To reuse the whole study design (questions, surveys, texts and settings) at once, use **Copy Study Design**, see [Copy, archive and delete](copy-archive.md).
