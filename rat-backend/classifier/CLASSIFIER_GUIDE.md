# Adding a classifier to RAT and configuring it with `classifier.json`

This guide shows how a classifier gets into RAT, what each field of its `classifier.json` means, and how
the analysis dashboard can be told how to show its values. How to write the classification code itself
is described in [README.md, section 3](README.md#-3-adding-a-custom-classifier).

Contents:

1. [Overview: where a classifier lives](#1-overview-where-a-classifier-lives)
2. [Step by step: a new classifier](#2-step-by-step-a-new-classifier)
3. [`classifier.json`: the basic fields](#3-classifierjson-the-basic-fields)
4. [`dashboard`: how the analysis dashboard shows the values](#4-dashboard-how-the-analysis-dashboard-shows-the-values)
5. [Registering: what is written to the database](#5-registering-what-is-written-to-the-database)
6. [Reading all `classifier.json` files at once](#6-reading-all-classifierjson-files-at-once)
7. [Changing a classifier later](#7-changing-a-classifier-later)
8. [Error messages and what they mean](#8-error-messages-and-what-they-mean)
9. [Complete examples](#9-complete-examples)

---

## 1. Overview: where a classifier lives

A classifier consists of a folder in `rat-backend/classifier/classifiers/`:

```text
rat-backend/classifier/classifiers/
└── my_analyzer/
    ├── my_analyzer.py      the code: class MyAnalyzer(Classifier)
    └── classifier.json     the description: name, texts, result types, dashboard
```

The two files are used by different parts of RAT:

| File | Used by | When |
|---|---|---|
| `my_analyzer.py` | the backend (classifier process) | every time it classifies results |
| `classifier.json` | `flask classifier-register` (frontend) | only when you register; the command writes its contents to the database |

The frontend (study page, analysis dashboard) never reads `classifier.json` itself: it reads the
database. That is why a change in `classifier.json` only counts after you register again (section 5).
It also means the frontend and the backend can run on different servers.

---

## 2. Step by step: a new classifier

For a classifier called `my_analyzer`:

1. **Copy the template.** Copy `classifiers/classifier_template/` to `classifiers/my_analyzer/`, rename
   `classifier_template.py` to `my_analyzer.py` and the class `ClassifierTemplate` to `MyAnalyzer`.
   Folder name, file name, `"name"` in `classifier.json` and the class name must match
   (`my_analyzer` → `MyAnalyzer`).
2. **Write the rules** in `get_indicators()` and `process_result()` (README, sections 3.3 to 3.5) and test
   them with `python my_analyzer.py` on the example pages.
3. **Fill in `classifier.json`** (sections 3 and 4 of this guide). Remove `"register": false`, which
   only the template has.
4. **Check it without changing anything**, from the `rat-frontend` folder:
   ```bash
   flask --app app classifier-register my_analyzer --dry-run
   ```
5. **Register it**:
   ```bash
   flask --app app classifier-register my_analyzer
   ```
6. **Restart the classifier process** of the backend (README, section 4), so it loads the new code.
7. Researchers can now choose the classifier on the study page. Its results appear on the analysis
   dashboard as the `dashboard` block says.

**On a server**, the order is the same: deploy the folder with the backend, run the command once on the
server where the frontend runs (with its `.env`, i.e. its database connection), restart the classifier.
No SQL by hand and no database migration per classifier.

---

## 3. `classifier.json`: the basic fields

```json
{
  "name": "my_analyzer",
  "display_name": "My Analyzer: short description for researchers",
  "description": "One or two sentences: what the classifier finds and what its value means.",
  "description_url": null,
  "display": true,
  "result_types": ["Organic", "AI Sources"]
}
```

| Field | Required | Meaning |
|---|---|---|
| `name` | yes | exactly the folder and file name (`my_analyzer`) |
| `display_name` | yes | the name researchers see on the study page and as the title of the dashboard card |
| `description` | no | the text below that name on the study page |
| `description_url` | no | a link to more information (`null` for none) |
| `display` | no (default `true`) | `false`: registered, but not offered on the study page |
| `result_types` | yes | the data the classifier works on (see below) |
| `register` | no (default `true`) | `false`: never registered (only for the template folder) |
| `dashboard` | no | how the analysis dashboard shows the values (section 4) |

**`result_types`** uses the names of the table `resulttype`:

| Name | Data |
|---|---|
| `Organic` | web results (saved page: HTML and screenshot) |
| `AI Sources` | pages cited in AI answers (saved page) |
| `AI` | AI overviews (text in `result["answer"]`) |
| `Chatbot` | chatbot answers (text) |
| `SERP` | search result pages |
| `image` | image results |
| `Snippets of Organic Results` | title and snippet of organic results |

Without a linked result type the backend gives the classifier no data at all. Classifiers that read the
saved page need `Organic` and / or `AI Sources`. An empty list is only right for a classifier that picks its
data itself (`universal_llm`).

---

## 4. `dashboard`: how the analysis dashboard shows the values

The optional `dashboard` block tells the analysis dashboard what the values of the classifier mean.
Without it, the dashboard guesses from the values (section 4.5). It has three optional parts:

```json
"dashboard": {
  "result": { ... },        how the value of the classifier is shown (classifier_result)
  "indicators": [ ... ],    indicators that get a view of their own (classifier_indicator)
  "top_domains": { ... }    a card with the top domains of the results whose value matches a condition
}
```

Unknown fields are refused with a message, so a typo does not go unnoticed.

### 4.1. `result`: the value of the classifier

`kind` is required. Choose the kind that describes the value `process_result()` returns:

| `kind` | For values like | The dashboard shows |
|---|---|---|
| `score` | 0 to 100 (or another fixed scale) | groups of equal width, the same in table and chart; with up to 10 results also the values themselves |
| `count` | 0, 1, 2, 3, ... (a number of things on a page) | how many results have at least one, then groups of numbers |
| `number` | any other number (length, time, ...) | groups of numbers you define |
| `boolean` | true / false, 1 / 0, yes / no | yes and no |
| `categories` | fixed levels or words (`low` / `high`, `PRO` / `CONTRA`) | one row per level |

Fields per kind (all optional unless marked):

| Field | Kinds | Meaning | Default |
|---|---|---|---|
| `label` | all | heading above the table | none |
| `min`, `max` | `score` | the scale | `0`, `100` |
| `bins` | `score` | number of groups of equal width (1 to 50) | `5` |
| `groups` | `count`, `number` (**required** for `number`) | ranges `[from, to]`, both included; `null` as `to`: no upper end | `count`: `[[0,0],[1,1],[2,5],[6,20],[21,null]]` |
| `yes_no` | `count`, `boolean` | texts for both sides: `{"yes": "with links", "no": "without links"}` | `count`: "at least one" / "none"; `boolean`: "Yes" / "No" |
| `values` | `categories` | the levels in the order of the table; levels that never occur are shown with 0 | most frequent first |
| `labels` | `categories` | readable names: `{"PRO": "In favour"}` | the values themselves |

Rules for `groups`: ranges in ascending order, not overlapping, and only the last one may be open
(`null`). Values outside every range are listed below the groups.

**Score groups**: with `min` 0, `max` 100 and 5 `bins` the groups are `0–20`, `>20–40`, `>40–60`,
`>60–80`, `>80–100`: 20 belongs to the first group, 20.5 to the second.

### 4.2. `indicators`: indicators with a view of their own

Every key your `get_indicators()` returns is stored as an indicator and is in the export. On the dashboard
only the indicators listed here appear, each below the result:

```json
"indicators": [
  {"key": "affiliate_links_per_network", "kind": "counter", "label": "Affiliate networks",
   "strip_prefix": "aff_link_", "top": 10}
]
```

| Field | Meaning |
|---|---|
| `key` | **required**: the name of the indicator, exactly as `get_indicators()` returns it |
| `kind` | **required**: `counter`, `number`, `boolean` or `categories` |
| `label` | heading; default: the key |
| `strip_prefix` | `counter`: removed from the names (`aff_link_amazon` → `amazon`) |
| `top` | `counter`, `categories`: number of rows (default 10); the rest is added up in one row |

`number`, `boolean` and `categories` take the same fields as in `result` (e.g. `groups`, `values`).

**`counter`** is for an indicator whose value is an object of names and counts per result, e.g.
`{"aff_link_amazon": 3, "aff_link_awin": 1}`. The dashboard shows how many results have at least one of the
names, then per name: the results that have it, their share and the total count.

### 4.3. `top_domains`: top domains of matching results

```json
"top_domains": {
  "where": {"min": 1},
  "label": "Top domains with affiliate links"
}
```

The dashboard then has an extra card with the top domains of the organic results and AI sources whose
classifier value matches `where`. Besides count, share and average rank it shows *Of domain*: the share of
all results of that domain that match.

| Field | Meaning |
|---|---|
| `label` | **required**: title of the card |
| `where` | **required**: at least one of the conditions below; several conditions must all be met |
| `where.min` | the value is a number of at least this (inclusive) |
| `where.max` | the value is a number of at most this (inclusive) |
| `where.equals` | the value is one of these: `["PRO"]` or `["PRO", "CONTRA"]` |

Results in process, failed or excluded never match. There is one `top_domains` card per classifier.

### 4.4. Values that are never counted

`in process`, `error`, `error_...`, `source_failed`, `classifier_error` and `excluded` are not values. The
dashboard counts them in a status line above the table ("38 items classified · 20 in process · 1 failed"),
and every share is a share of the classified results.

### 4.5. Without a `dashboard` block

The dashboard guesses the kind from the values:

* only whole numbers from 0 to 10, at most 10 different ones → `categories`, in numerical order;
* other numbers from 0 to 100 → `score` on 0–100 with 5 groups;
* numbers outside 0 to 100 → `categories`, in numerical order;
* texts that are long (on average over 40 characters) or mostly different from each other → free text:
  the number of different answers and three examples, no chart;
* other texts → `categories`, the most frequent first (15 rows, the rest added up).

LLM tasks (`universal_llm`) always work this way: they are configured per study, not in
`classifier.json`, and their answers stay free. For an answer in JSON each field is guessed on its own
(e.g. `stance` → categories, `reasoning` → free text).

---

## 5. Registering: what is written to the database

```bash
cd rat-frontend
flask --app app classifier-register my_analyzer
```

The command reads `classifier.json`, checks it and brings the database in line with it:

| Database | Written from `classifier.json` |
|---|---|
| table `classifier`, one row per classifier | `name`, `display_name`, `description`, `description_url`, `display` and `dashboard` (column `dashboard`, as JSON text) |
| table `classifier_resulttype` | one row per entry in `result_types` |

So yes: the whole configuration, including the `dashboard` block, is stored in the database. The
frontend reads it from there on every page view. After registering, the dashboard shows the new
configuration at the next page load; neither the frontend nor the backend needs a restart for that (the
backend only needs one for new or changed **code**).

Before it writes, the command checks:

* that `name` is the folder name and `<name>.py` exists,
* that `display_name` and `result_types` are given and every result type exists in the database,
* the whole `dashboard` block (section 8 lists the messages).

If anything is wrong, it writes nothing for that classifier and says what to fix.

What the command does **not** do:

* It never deletes a classifier, its results or indicators.
* A result type that is linked in the database but no longer in `classifier.json` is only reported;
  `--prune` removes the link.
* It does not run any classification. Results that were already classified keep their values.

The classifiers that come with RAT (`readability_score`, `seo_score`, `geo_score`, `affiliate_links`) get
their `dashboard` block from the database migration `0025` as well, so an existing installation shows
them correctly after `flask db upgrade` even before anyone registers them.

---

## 6. Reading all `classifier.json` files at once

```bash
cd rat-frontend
flask --app app classifier-register --all --dry-run    # first: only show what would change
flask --app app classifier-register --all              # then: write it to the database
```

`--all` takes every folder in `rat-backend/classifier/classifiers/` that has a `classifier.json`:

* folders with `"register": false` (the template) are skipped;
* folders with a `<name>.py` but no `classifier.json` are listed, so you can see what is not described;
* each classifier gets one line: `up to date`, or what was changed (`display_name: ... -> ...`,
  `dashboard: ... -> ...`, `works on AI Sources`).

Running it again changes nothing that is already right, so it is safe to run after every update.

**Frontend and backend on different servers**: the command needs the folders with the `classifier.json`
files and the `.py` files on the frontend server. Copy them there and pass the path:

```bash
flask --app app classifier-register --all --dir /path/to/classifiers
# or set it once: CLASSIFIERS_DIR=/path/to/classifiers
```

**A classifier that is in the database but has no `classifier.json` yet**: write the file from the
database, then edit it:

```bash
flask --app app classifier-register --write-json my_old_classifier
```

---

## 7. Changing a classifier later

| You change | Then |
|---|---|
| texts, `display`, `dashboard` in `classifier.json` | register again (`classifier-register <name>`); the dashboard shows it at the next page load |
| `result_types` | register again; new types are linked at once, removed ones only with `--prune` |
| the code (`<name>.py`) | restart the classifier process; if the values mean something new, set `SCORE_VERSION` (README, 3.5) |
| the code, and old results should be computed again | `flask --app app reclassify <study id> --classifier <name>` |

If you remove the `dashboard` block from `classifier.json` and register, the column is emptied and the
dashboard guesses again (section 4.5).

---

## 8. Error messages and what they mean

All messages start with the path of the file. A selection:

| Message | Fix |
|---|---|
| `"name" must be the folder name` | `name` and folder name differ |
| `no <name>.py in the folder` | the code file is missing or named differently |
| `unknown result type(s) ['AI Source']; known: [...]` | a typo in `result_types`; the message lists the valid names |
| `dashboard.result.kind must be one of score, count, number, boolean, categories` | a missing or misspelt `kind` |
| `dashboard.result: unknown field(s) ['colour']` | a field that does not exist (typo?) |
| `dashboard.result: "groups" (...) is required for number` | `kind` `number` needs `groups` |
| `dashboard.result.groups: [3, 10] overlaps the range before it` | ranges must be ascending and must not overlap |
| `dashboard.result.groups: a range after an open one (...) is never reached` | only the last range may end in `null` |
| `dashboard.result.yes_no needs the texts "yes" and "no"` | give both texts |
| `dashboard.result: "values" (...) is only for kind categories` | `values` with another kind |
| `dashboard.indicators[0]: "key" (the name of the indicator) is missing` | each indicator needs `key` |
| `dashboard.indicators[1]: indicator "x" is listed twice` | each indicator only once |
| `dashboard.top_domains: "label" (the title of the card) is missing` | give the card a title |
| `dashboard.top_domains.where needs min, max and / or equals` | give at least one condition |

---

## 9. Complete examples

**A score from 0 to 100** (`readability_score`):

```json
{
  "name": "readability_score",
  "display_name": "Readability Score: Calculation of the readability from 0 - 100 for a search result",
  "description": "Flesch Reading Ease of the main text, from 0 (very hard) to 100 (very easy). (shortened)",
  "description_url": null,
  "display": true,
  "result_types": ["Organic", "AI", "Chatbot", "AI Sources"],
  "dashboard": {
    "result": {"kind": "score", "label": "Flesch Reading Ease (0 = very hard, 100 = very easy)"}
  }
}
```

**A count with an indicator and top domains** (`affiliate_links`):

```json
{
  "name": "affiliate_links",
  "display_name": "Affiliate Links: Extract the number of affiliate links from a search result.",
  "description": "Finds affiliate links in a page and returns how many there are.",
  "description_url": null,
  "display": true,
  "result_types": ["Organic", "AI Sources"],
  "dashboard": {
    "result": {
      "kind": "count",
      "label": "Affiliate links per page",
      "yes_no": {"yes": "with affiliate links", "no": "without affiliate links"},
      "groups": [[0, 0], [1, 1], [2, 5], [6, 20], [21, null]]
    },
    "indicators": [
      {"key": "affiliate_links_per_network", "kind": "counter", "label": "Affiliate networks",
       "strip_prefix": "aff_link_", "top": 10}
    ],
    "top_domains": {"where": {"min": 1}, "label": "Top domains with affiliate links"}
  }
}
```

**Categories in a fixed order** (a classifier that returns `PRO`, `CONTRA` or `NEUTRAL`):

```json
"dashboard": {
  "result": {
    "kind": "categories",
    "label": "Stance towards the search query",
    "values": ["PRO", "CONTRA", "NEUTRAL"],
    "labels": {"PRO": "In favour", "CONTRA": "Against", "NEUTRAL": "Neutral"}
  },
  "top_domains": {"where": {"equals": ["PRO"]}, "label": "Top domains in favour"}
}
```

**A rating on another scale** (values from 1 to 5, in 4 groups):

```json
"dashboard": {
  "result": {"kind": "score", "min": 1, "max": 5, "bins": 4, "label": "Rating (1-5)"},
  "top_domains": {"where": {"min": 4}, "label": "Top domains rated 4 or 5"}
}
```

**Any other number with your own ranges** (e.g. words of the main text) and a yes/no indicator:

```json
"dashboard": {
  "result": {
    "kind": "number",
    "label": "Words of the main text",
    "groups": [[0, 299], [300, 999], [1000, 2999], [3000, null]]
  },
  "indicators": [
    {"key": "has_author", "kind": "boolean", "label": "Author named",
     "yes_no": {"yes": "with author", "no": "without author"}}
  ]
}
```
