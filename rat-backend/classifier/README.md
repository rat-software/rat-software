# RAT: Classifier Module

The Classifier is the analytical heart of the RAT backend. It processes the data captured by the Scraper (HTML and screenshots) to generate structured insights and indicators, such as SEO scores or content classifications.

## 🚀 Features

* **Modular Analysis**: Easily add new classification logic by creating a dedicated folder and script.
* **Database Integrated**: Automatically retrieves pending results and stores findings in dedicated indicator tables.
* **Automatic Recovery**: Includes a reset utility to handle jobs interrupted by server restarts or crashes.
* **SEO Scorer Included**: Comes pre-packaged with a comprehensive SEO scoring engine.

---

## 🛠️ 0. Prerequisites

Before installing the backend, ensure your server has the following:
* **python3 3.12**

---

## 🛠 1. Installation & Setup

### Step 1: Prepare the Environment
Transfer the backend files to your server and set up a Python virtual environment:
```bash
python3 -m venv venv_rat_classifier
source venv_rat_classifier/bin/activate
```

### Step 2: Install Dependencies
```bash
python3 -m pip install --upgrade pip
python3 -m pip install -r requirements.txt
```

### Configuration
* **Database**: Edit `rat-backend/config/config_db.ini` to connect to your PostgreSQL instance.
* **Job Settings**: Edit `rat-backend/config/config_sources.ini` to define your `job_server` name.

---

## 🗄 2. Database Structure

The Classifier interacts with several key tables to perform its duties:

* **`result`**: The source of imported or scraped URLs.
* **`source`**: Contains the raw HTML and screenshots retrieved by the scraper.
* **`classifier_indicator`**: Stores specific data points identified during analysis (e.g., meta tags, page load speed).
* **`classifier_result`**: Stores the final classification or score for a specific URL.

---

## 🧪 3. Adding a Custom Classifier

RAT uses dynamic importing to execute your code. The easiest way to build a new classifier is to use the provided template files.

**In short**, for a classifier called `my_analyzer`:

1. Copy `classifiers/classifier_template/` to `classifiers/my_analyzer/`, rename `classifier_template.py`
   to `my_analyzer.py` and the class to `MyAnalyzer` (3.1, 3.2).
2. Write your rules in `get_indicators()` and `process_result()` and test them without a database (3.3 to 3.5).
3. Fill in `classifiers/my_analyzer/classifier.json`: name, the texts researchers see and the result types
   it works on (3.6).
4. Register it in the database, from the `rat-frontend` folder (3.7):
   ```bash
   flask --app app classifier-register my_analyzer
   ```
5. Restart the classifier (section 4). Researchers can now choose it on the study page.

### 3.1. The Template Folder (Your Starting Point)
Start from `classifiers/classifier_template/`:
*   **`classifier_template.py`**: a complete, runnable classifier with comments on every step.
*   **`classifier.json`**: the description for the database (3.6). It has `"register": false`, so the
    template itself is never registered.
*   **`example_for_classifier_01.html` / `_02.html`**: two pages for testing your rules without a database.

### 3.2. Architecture & Folder Structure
RAT imports `classifiers/<name>/<name>.py` and creates the class with the CamelCase form of the name.
Folder, file and class name must match, and so must `"name"` in `classifier.json`.

To create a new tool called `my_analyzer`:
1. Copy the folder `classifiers/classifier_template/` to `classifiers/my_analyzer/`.
2. Rename `classifier_template.py` to `my_analyzer.py`.
3. Rename the class `ClassifierTemplate` to `MyAnalyzer`.
4. In `classifier.json`, set `"name": "my_analyzer"` and remove `"register": false`.

```text
rat-backend/classifier/
└── classifiers/
    └── my_analyzer/
        ├── my_analyzer.py      # class MyAnalyzer(Classifier)
        └── classifier.json     # name, texts, result types (for the database)
```

### 3.3. How RAT Runs a Classifier
1. `db.get_results()` picks up to 10 open results of a study and marks them `in process`. This happens
   under a database lock, so several classifier processes or servers never get the same result.
   It only picks results of the **result types linked to the classifier** (3.6): without them the
   classifier gets no data at all.
2. The runner creates `MyAnalyzer(classifier_id=..., db=..., job_server=...)` and calls
   `classify_results(results, helper)` of the base class (`classifiers/classifier.py`). For every result it
   * calls your **`get_indicators(result, helper)`** and stores each returned key/value as an indicator
     (`classifier_indicator`),
   * stores `excluded` (with the reason) if the indicators contain `{'excluded': True, 'reason': ...}`,
   * otherwise calls your **`process_result(result, indicators)`** and stores its return value as the
     classification result (`classifier_result`); an exception stores `error`.

You only write these two methods. Locking, retries, failed captures (`source_failed`) and resets are
handled by RAT.

### 3.4. The Input Data
Each result is a dictionary, e.g. `url`, `main`, `query`, `position`, `title`, `description`,
`status_code`, `error_code`, `file_path`, `fk_column` (result type: `result`, `result_ai_source`,
`result_ai`, `result_chatbot`) and `answer` (text of AI overviews and chatbot answers).
Use `result["id"]` (e.g. `result:123`) when you store extra indicators with `self.insert_indicator(...)`.

The captured page is stored in the storage service; decode it with the `helper`:
```python
html_source = helper.decode_code(result["file_path"])      # HTML as text
screenshot = helper.decode_picture(result["file_path"])    # image bytes
```
For text-based rules, `self.extract_clean_text(result, helper)` returns the visible text of a page or an
AI answer, or a reason why there is none (failed capture, HTTP error, empty page).

### 3.5. Writing the Core Logic
```python
class MyAnalyzer(Classifier):

    def get_indicators(self, result, helper):
        text, reason = self.extract_clean_text(result, helper)
        if reason:
            return {'excluded': True, 'reason': reason}
        query = (result.get('query') or '').lower()
        return {'query_mentions': text.lower().split().count(query)}

    def process_result(self, result, indicators=None):
        return 'relevant' if indicators['query_mentions'] > 5 else 'not relevant'
```
Keep the rules in a plain function (see `analyze()` in the template); you can then test them with
`python my_analyzer.py` on the example pages, without RAT and without a database.

If you change the rules later, set a module constant `SCORE_VERSION = '2'`: every result stores the
version it was computed with (export column "Score Version").

### 3.6. The Description for the Database: `classifier.json`
A classifier needs two things in the database: a row in the table `classifier`, and one row in
`classifier_resulttype` for every result type it works on. Both are described in
`classifiers/<name>/classifier.json`:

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

| Field | Meaning |
|---|---|
| `name` | exactly the folder and file name (`my_analyzer`) |
| `display_name` | the name researchers see when they choose classifiers for a study |
| `description` | the text below that name on the study page |
| `description_url` | optional link to more information (`null` for none) |
| `display` | `false` registers the classifier but does not offer it on the study page |
| `result_types` | the data it works on, by the names in the table `resulttype`: `Organic` (web results), `AI Sources` (pages cited in AI answers), `AI` (AI overviews, as text), `Chatbot`, `SERP`, `image`, `Snippets of Organic Results` |
| `register` | optional; `false` means never register (used by the template folder) |
| `dashboard` | optional; how the analysis dashboard shows the values (see below) |

Classifiers that read the saved page (HTML or screenshot) need result types with pages: `Organic`
and `AI Sources`. Text rules can also work on `AI` and `Chatbot` (`result["answer"]`).
An empty list is only right for a classifier that chooses its data itself (`universal_llm`: per LLM task).

#### How the dashboard shows the values: `"dashboard"`
Without this block the analysis dashboard guesses from the values. With it, you say what the value means:

```json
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
  ]
}
```

| `kind` of `result` | For | The dashboard shows |
|---|---|---|
| `score` | a value on a fixed scale; `min` / `max` (default 0 / 100), `bins` (default 5) | groups of equal width, the same in table and chart; with up to 10 items also the values themselves |
| `count` | a number of things per page (0, 1, 2, ...); `groups` (default 0 / 1 / 2-5 / 6-20 / 21 or more) | how many items have at least one (`yes_no` names both sides), and the groups |
| `number` | any other number; `groups` is required | the groups |
| `boolean` | true / false (also 1 / 0, yes / no); optional `yes_no` | yes and no |
| `categories` | fixed levels or text; optional `values` (order; levels that never occur are shown with 0) and `labels` (`{"PRO": "In favour"}`) | one row per level |

`indicators` lists indicators that get a view of their own on the dashboard; `key` is the name your
`get_indicators()` uses. They can have the kinds `number`, `boolean` and `categories` as above, or
`counter`: an object of names and counts per item (`{"aff_link_amazon": 3}`), shown as the items that have
each name and the total count (`strip_prefix` is removed from the names, `top` rows are shown, default 10).
Indicators that are not listed stay out of the dashboard (they are still in the export).

`in process`, errors and `excluded` are never counted as values: the dashboard shows them in a status line,
and shares are shares of the classified items. `flask classifier-register --dry-run` checks the block.

### 3.7. Registering it: `flask classifier-register`
Run the command from the `rat-frontend` folder, with the frontend's database connection (`.env`):

```bash
flask --app app classifier-register my_analyzer             # one classifier (or several names)
flask --app app classifier-register --all                   # every folder with a classifier.json
flask --app app classifier-register --all --dry-run         # only show what would change
```

* A missing classifier is added; the database picks its id. The texts, `display` and the result types
  are brought in line with `classifier.json`. Running it again changes nothing that is already right.
* A result type that is linked in the database but not listed in `classifier.json` is only reported;
  `--prune` removes it.
* A typo in `result_types` stops with a message that lists the valid names, instead of silently linking
  nothing.
* `--all` also lists classifier folders without a `classifier.json`.
* For a classifier that is already in the database but has no `classifier.json` yet,
  `flask --app app classifier-register --write-json <name>` writes the file from the database.
* The command looks for the folders in `rat-backend/classifier/classifiers` of the same checkout. If the
  frontend runs on another server than the backend, point it to a copy of the folders with
  `--dir <path>` or the environment variable `CLASSIFIERS_DIR` (it reads the `classifier.json` files and
  checks that `<name>.py` exists).

**On a server**: deploy the new folder with the backend, run the command once on the frontend server,
then restart the classifier. No SQL by hand, and no database migration per classifier.

A classifier that is registered but has no runnable plugin (e.g. the former `seo_rule_based`) is skipped
with one warning in the backend log.

---

## ⚙️ 4. Management & Operation

### Standing on Its Own
If you prefer to run the Classifier independently of the other backend modules:
* **Start**: `nohup python3 classifier_controller_start.py &`.
* **Stop**: `python3 classifier_controller_stop.py`.

### Unified Backend Control
When using the master controller from the backend root directory:
* **Start All**: `python3 backend_controller_start.py` (This launches the Classifier in its own thread).
* **Stop & Reset**: `python3 backend_controller_stop.py` (Terminates the classifier and resets stuck jobs).

---

## 🧹 5. Troubleshooting & Resets

If analysis jobs appear "stuck" in the database:
1.  The `classifier_controller_start.py` automatically launches `classifier_reset.py` in the background.
2.  This reset script identifies jobs marked as "in progress" that haven't been updated recently and returns them to the queue for a fresh attempt.

---

## 📜 License

GNU GENERAL PUBLIC LICENSE Version 3, 29 June 2007.