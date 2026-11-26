# Questions and surveys

Only for the scenarios **Human Assessment** and **Hybrid**.

There are two kinds of questions:

- The **questionnaire**: questions participants answer for every result, e.g. "How relevant is this result?". You need at least one.
- The **pre-survey** and **post-survey**: questions asked once, before the first and after the last result. Both are optional.

## One editor for all questions

The main questions, the pre-survey and the post-survey are edited in the same dialog:

- **Main questions:** under **Study Questionnaire**, click **Edit main questions**.
- **Surveys:** under **Participant Onboarding & Surveys**, click **Edit pre-survey** or **Edit post-survey**.

In the dialog:

1. Click **Add question**, enter the **Question text** and choose the **Type**. Choice questions start with fitting
   answers (e.g. a 5-point scale), which you can change.
2. Change the order with the arrow buttons. Click a question's title to open or close it (with more than three
   questions they start closed).
3. Click **Save questions**. Everything is saved at once; there is no need to save the study settings afterwards.
   If something is missing (e.g. an answer without a value), the dialog says what and keeps your questions.
   Closing the dialog with changes that are not saved asks first.

Questions without a text are left out.

## Question types

| Question type | Participants ... | Main questions | Surveys |
|---|---|---|---|
| Short text | type a short answer (one line) | optional | switch **Required** (default: off) |
| Long text | type a longer answer (several lines) | optional | switch **Required** (default: off) |
| Single choice | pick exactly one answer, e.g. yes / no | required | switch **Required** (default: on) |
| Rating scale (Likert) | pick one point on a scale | required | switch **Required** (default: on) |
| Multiple choice | tick one or more answers | required, at least one | switch **Required** (default: on) |
| Sliding scale | move a slider between a start and an end value | required, the slider must be moved | switch **Required** (default: on) |
| Heading | read a title between questions, no answer | not available | always optional |

On the assessment page the rule is fixed: text questions are optional, all other questions must be answered, so
that no rating is forgotten by accident. In the surveys each question has a **Required** switch with the same
starting value. A rating scale in a survey can be shown side by side or one below the other (**Layout**).

Choice and scale questions need at least two answers, each with a value and a label; two answers cannot have the
same value. For a **Sliding scale**, set **Start**, **End**, **Step** and the labels at both ends. The slider starts
in the middle and counts as answered only after the participant has moved it.

Participants can also skip a whole result with **Skip This Result**, e.g. when the page does not load.

## Questions that already have answers

Once participants have answered a question, its stored answers must keep their meaning (analysis, agreement,
export). The question shows a lock with the number of answers, and:

- You can still change the **wording**, the **labels** of the answers and the **order**.
- The **type**, the **values** of the answers and the **range of a slider** are fixed. To ask something
  differently, add a new question.
- **Deleting** the question asks first, with the number of answers. For main questions, saving then deletes the
  question together with its answers. For survey questions, the answers stay stored and appear in the export
  under the question's id only.

If participants have already started, a new main question appears only on results handed out from now on: results
that participants already have open keep their questions. Note such changes in your methods section.

## Labels and values

Each answer of a choice or scale question has two parts:

- **Label**: what participants see, e.g. "Very relevant".
- **Value**: what is stored and exported, e.g. `4`.

Use numbers as values for scales (e.g. 1 to 5). Then you can calculate averages and the [agreement](analysis.md#agreement) between participants. Use **Add option** and the × button to change the number of answers. Every answer needs both a label and a value. In the export, the column **Answer** shows the label and **Answer Value** the stored value (see [Export](export.md)).

## Pre-survey and post-survey

Typical uses: age, search engine use (pre-survey), feedback (post-survey). Both are optional and edited in the same
dialog as the main questions (see [One editor for all questions](#one-editor-for-all-questions)).

Participants see the pre-survey after the [welcome page](participants.md#welcome-page) and before the first result,
and the post-survey after the last result, before the end page. Panel participants are sent back to the panel only
after the post-survey (see [Completion link](participants.md#completion-link)).

Every question keeps its id, so reordering questions is safe once participants have answered.

## Import and export

All three question sets use the same file format (JSON), so a file exported from the main questions can also be
imported into a survey and the other way round.

- **Export:** in the dialog, click **Export**. The file contains the questions as they are in the dialog.
- **Import:** in the dialog, click **Import** and choose a file. The questions are added at the end of the list; check
  them and click **Save questions**. Headings are left out when importing into the main questions.

Files exported from older RAT versions (main questions and surveys) can still be imported.

To reuse the whole study design (questions, surveys, texts and settings) at once, use **Copy Study Design**, see [Copy, archive and delete](copy-archive.md).
