# How much each participant assesses

Only for the scenarios **Human Assessment** and **Hybrid**. These settings decide which results are assessed and how they are shared out among participants. Most of them appear only after you switch on **Show advanced options (filters, custom limits, etc.)**. The switch is on whenever advanced settings are in use and lists them; hiding them does not change them.

Below the settings, a grey box describes your choice in plain words, e.g. "Each participant gets 2 search queries, one after the other, and assesses the top 10 results of each." A yellow box warns about settings that exclude each other. Click **Save study settings** after every change.

## Whole search queries

**Give participants whole search queries (recommended): all results of a query, one query after the other** is on by default.

- **On:** a participant gets the results of one search query, then the next query. The queries whose results have the fewest ratings come first.
  - **Results per search query and participant** (optional, e.g. 5): each participant gets at most this many results of a query - the ones with the fewest ratings so far, the result types (organic results, AI Overviews, images ...) taking turns. Participant A and B then get different sets of the same query, and all results are rated about equally often. Empty: all results of the query.
- **Off:** a participant gets single results, mixed from all search queries. The results assessed least often come first.

Whole search queries let participants compare the results of one query and keep the context. Switch it off if every result should be assessed about equally often, independent of its query.

## Limits

All limits are optional. Without limits, each participant assesses everything that is left for them.

With whole search queries:

- **Search queries per participant (0 = no limit)**: e.g. 2. Empty or 0: all search queries.
- **Only the top results of each search query** with **Up to rank**: e.g. 10 for the first result page (see [Rank filters](#rank-filters)).

Without whole search queries:

- **Limit the number of results per participant** with **Results per participant**: at most this many results in total, all search queries and result types together.

A participant is finished when their limit is reached or when no more results are open to them.

## Ratings per result

**Ratings per result (target)**, optional. Example: 3. A result is no longer given to new participants once 3 participants have rated it. This counts per result, also with whole search queries: a query is offered as long as it has results below the target.

- Needed to measure [agreement](analysis.md#agreement): use 2 or more.
- Empty: no limit, every participant can get every result.
- Excluded participants do not count (see [Follow your study](monitoring.md)).
- A participant who started a result but has not finished it holds a place for 3 hours. After that, the result can go to someone else.

Plan enough participants: number of results × target ÷ results per participant. The planning line under
the field does this for you: enter how many results one person rates (filled in from "Results per participant"
if you set a limit), and it shows about how many participants you need. Plan some more for people who stop
early.

## Rank filters

Optional. Only results at certain ranks are assessed.

- **Up to rank** (with whole search queries): e.g. 10 for the top 10 results.
- **Result Ranges / Rank Subsections**: click **Add Range** and enter **Start** and **End**, e.g. 1–3 and 8–10. Empty: all ranks.

If you use both, a result must meet both. Rank filters apply to organic results, AI sources and images. They do not apply to AI Overviews and SERPs.

## URL filters

Optional. Leave out or keep only results from certain domains, e.g. your own website.

1. Under **URL filters**, click **Manage Filtering Rules**.
2. Enter one domain per line, e.g. `example.com`:
    - **Included Domains**: only results from these domains are assessed.
    - **Excluded Domains**: results from these domains are left out.
3. Click **Save Filters**. The filters are saved at once.

`www.` and `https://` are ignored. URL filters apply to organic results only.

## Identical URLs

The same web address can appear several times, e.g. for two search queries. When a participant has assessed it once, RAT uses the same answers for the other appearance; the participant does not see it again.

- Default: this applies within one search query. For another search query the participant assesses the address again.
- **Evaluate identical URLs only once across the entire study (Global Deduplication)**: this applies across all search queries.

This works per participant: other participants still assess the address themselves. It applies to organic results, AI sources and images.

## Pages that could not be saved

Not relevant in [Live Link mode](study-setup.md#live-link-mode).

Sometimes RAT cannot save a page, e.g. because the website blocks it. Participants assess screenshots only: a page saved as HTML only (without a screenshot) counts as not saved here, because its layout and pictures are missing. By default, such results are not given to participants.

To include them, tick **Also assess results whose page could not be saved** (under **What participants see**). Participants then open the live website instead of the saved page. The page may have changed since the search; note this in your methods section.

Often it is better to save the missing pages with the browser extension first, see [Pages that could not be saved](upload.md#pages-that-could-not-be-saved).
