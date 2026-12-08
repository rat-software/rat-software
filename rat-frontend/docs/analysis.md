# Analysis

The analysis page shows the state of your study and first results. Open it on the study page with
**View Analysis** (card "Analysis Dashboard"). Use it to check your data while the study runs. For your
own statistics, use the [export](export.md).

The page is made of cards. Which cards you see depends on the scenario and on the data. With
**Customize Dashboard** you can hide and show cards; you can drag cards to another place.
**Reset Layout** brings back the original order.

## Desktop and phone results

If the study has results of desktop and of phone searches (extension engines such as "Google" and
"Google (mobile)", see [Devices](study-setup.md#devices)), the page keeps them apart: classifier results and
answers have a tab per result type and device (e.g. **Organic · Desktop** and **Organic · Phone**),
the top domains have the tabs **All**, **Desktop** and **Phone**, and *Collected results* shows how many organic
results each device has. The overlap between search engines compares e.g. "Google" with "Google (mobile)".
Studies with results of one device look as before. In the [export](export.md) the column **Search Device** has
the device of every item.

## Overview

- **Collected results**: how many results were collected per result type, and how many saved pages were
  processed or failed. Pages that failed can be recaptured with the browser extension (link "Recapture
  pages ..." on the study page, see [Upload results](upload.md)).
- **Assessment progress**: participants, questions, progress of the assessment and skipped results,
  with a breakdown by result type. Only for human assessment.
- **Progress per search query**: how far each search query is. *Items* = results of the query that can be
  assessed; *Participants finished* = participants who completed the query; *Still open* = participants
  working on it now; *Progress* = share of results assessed at least once.

If classifiers or LLM tasks failed, the button **Retry Errors** appears at the top. It sends the failed
results to the classifiers again.

## Agreement

The card **Agreement between raters** shows how much participants agree when they rate the same result.
RAT uses **Krippendorff's alpha**:

- 1 means perfect agreement.
- 0 means the agreement is no better than chance.
- Below 0 means systematic disagreement.

RAT reads the value like this (Krippendorff 2004):

| Alpha | Reading |
|---|---|
| 0.80 or more | reliable |
| 0.667 to under 0.80 | tentative: only for tentative conclusions |
| under 0.667 | not reliable |

Details:

- Only results rated by at least two participants count.
- Excluded participants and skipped results are left out (see
  [Exclude a participant](monitoring.md#exclude-a-participant)).
- Yes/no and single choice questions are treated as categories (nominal). Scales and sliders are treated
  as numbers (interval). Text and multiple choice questions are not included.
- **Same answer** is the share of pairs of ratings with the same answer (only for categories).
- If you set a target number of ratings per result, the card shows how many results have reached it.

Alpha needs several ratings per result. Set the ratings per result in the
[assessment settings](assessment-settings.md) if agreement matters for your study.

The second table compares an LLM task with the participants. See
[Check the LLM against people](classifiers.md#check-the-llm-against-people).

## Answers per question

There is one card per question. Tabs split the answers by result type. You see each answer with count and
share and a chart. Scales also show the average and standard deviation; sliders show average, minimum and
maximum. Text answers appear as a word cloud with the latest comments.

Note: these charts count the answers of all participants, also excluded ones. Use the export to leave
excluded participants out.

## Domains

**Top Domains (Organic)** lists the domains that appear most often among the organic results, with
count, share and average rank. **Top Domains (AI Sources)** does the same for the pages cited in AI
Overviews. Each card has a chart of the top 10.

Some classifiers add a card of their own with the top domains of the results they mark, e.g.
**Top domains with affiliate links** (classifier Affiliate Links: pages with at least one affiliate link).
It has the organic results and the AI sources one below the other. *Share* is the share of the marked
results; *Of domain* is the share of all results of that domain that are marked (e.g. 2 of 3 pages of a shop).

## Waves

The card **Waves** appears when a study holds several collections of the same search queries (waves, see
[Repeat a study](copy-archive.md#repeat-a-study)). It lists each wave (when it was collected and uploaded, its
search queries, organic results, saved pages, AI answers and AI sources) and compares each wave with the one
before:

- **Top 10 the same**: the share of web addresses among the first 10 organic results that are in both waves
  (per search query and search engine, then the mean).
- **New / dropped URLs**: web addresses among the top 10 that appear only in the later or only in the earlier wave.
- **AI answers changed**: AI answers of the same search query and search engine whose text differs.
- **AI sources the same**: the share of sources of the AI answer that are in both waves.

Open **Per search query and search engine** for the details. The other cards of the page count all waves
together; the export has the wave of every result (column **Wave**).

## Overlap between search engines

The card **Organic Results Overlap between Search Engines** appears if your study has results from at
least two search engines. For each pair of search engines, RAT compares the URLs per search query:

- **SE 1 exclusive / SE 2 exclusive**: URLs found only by one of the two.
- **Overlap**: URLs found by both.
- **Total**: all different URLs of the pair.

The numbers are added up over all search queries. If the study is limited to the top results, only these
are compared.

## Classifier results

There is one card per classifier and per LLM task, with tabs per result type.

- Scores from 0 to 100 (e.g. SEO Score) are grouped: 0-20, >20-40, >40-60, >60-80, >80-100, the same in
  table and chart. With up to 10 results the scores themselves are listed below the table.
- Counts (e.g. Affiliate Links) first say how many results have at least one, then group the numbers
  (0, 1, 2-5, 6-20, 21 or more). Affiliate Links also lists the affiliate networks it found: the results
  with each network and the number of links.
- For LLM tasks, choose the field of the answer under **Group by Key**, e.g. `stance`. Fields with free
  text (e.g. `reasoning`) show three examples; all answers are in the export.
- A line above each table counts the classified results and, apart from them, those in process, failed
  and excluded. Shares are shares of the classified results.
- Long lists show the 15 most frequent values; the rest is shown as "other values".

What the classifiers measure is explained in [Classifiers and LLM tasks](classifiers.md).
