# Glossary

The words RAT uses, always with the same meaning. Help texts, pages and exports follow this list.

## Study
A research project in RAT: the collected search results, the settings, the questions and the answers.
Each study has one **scenario**.

## Scenario
What a study is for. You choose it on the study page:

- **Human assessment** – participants assess the results with your questions.
- **Automatic classification** – classifiers (and optionally a language model) analyse the results; no participants.
- **Hybrid** – both.

## Search query
The words entered into a search engine, e.g. `is coffee healthy`. In the Query Sampler, the words you
start from are called **seed keywords**.

## Search engine
Where the results come from, e.g. Google or Bing. The RAT browser extension knows several and can be extended.

## Result
One thing found for a search query. There are several **result types**:

- **Organic result** – a normal link in the result list.
- **AI Overview** – the answer a search engine generates with AI, shown above the results.
- **AI source** – a page an AI Overview cites.
- **Image** – an image result.
- **SERP** – the screenshot of a whole search result page (SERP = search engine result page).

## Rank
The position of an organic result in the result list (1 = first).

## Study session (extension)
A collection run in the RAT browser extension: your search queries, the search engines and the settings.
Its results file is uploaded to a RAT study.

## Saved page
A copy of a result's web page (screenshot and HTML) that RAT stores soon after the upload, so participants and
classifiers see the page as it was around the time of the search, not as it is weeks later. The export has the
time in the column "Page Saved At".

## Live Link mode
Participants open the current web page instead of a saved page. Nothing is saved, so studies start at once;
classifiers cannot run.

## Participant
A person who takes part in a human assessment. Participants are anonymous: they get a name such as
`user12` and a 4-digit code to continue later.

## Assessment
A participant's answers to the questions about one result. "Assess" means: look at the result and answer.

## Rating
One answer to one question about one result. Several participants rating the same result allow a measure
of **agreement**.

## Questionnaire
The questions participants answer for every result (e.g. "How relevant is this result?").

## Pre-survey and post-survey
Questions asked once, before the first and after the last result (e.g. age, search engine use, feedback).

## Pretest
A walk through all pages of your study as a participant would see them. Nothing is saved.

## Panel
A service that recruits participants, e.g. Prolific. RAT gives you a special invitation link for panels and
sends participants back with a **completion link** when they are done.

## Classifier
A program that analyses results automatically, e.g. a readability score or an SEO score.

## LLM task
Your own instruction (prompt) to a large language model (LLM) that codes the text of each saved page,
e.g. "Is this page for or against the search query?".

## Agreement
How much participants (or the LLM and participants) agree on the same results, measured with
Krippendorff's alpha.

## Export
All data of a study as Excel and CSV files in one ZIP file, with a methods record and a codebook.
