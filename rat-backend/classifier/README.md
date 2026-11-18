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

### 3.1. The Template Folder (Your Starting Point)
Start from `classifiers/classifier_template/`:
*   **`classifier_template.py`**: a complete, runnable classifier with comments on every step.
*   **`example_for_classifier_01.html` / `_02.html`**: two pages for testing your rules without a database.

### 3.2. Architecture & Folder Structure
RAT imports `classifiers/<name>/<name>.py` and creates the class with the CamelCase form of the name.
Folder, file and class name must match.

To create a new tool called `my_analyzer`:
1. Copy the folder `classifiers/classifier_template/` to `classifiers/my_analyzer/`.
2. Rename `classifier_template.py` to `my_analyzer.py`.
3. Rename the class `ClassifierTemplate` to `MyAnalyzer`.

```text
rat-backend/classifier/
└── classifiers/
    └── my_analyzer/
        └── my_analyzer.py      # class MyAnalyzer(Classifier)
```

### 3.3. How RAT Runs a Classifier
1. `db.get_results()` picks up to 10 open results of a study and marks them `in process`. This happens
   under a database lock, so several classifier processes or servers never get the same result.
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

### 3.6. Database Registration
Add your classifier to the `classifier` table and link the result types it handles:
```sql
INSERT INTO classifier (id, name, display_name, display, description)
VALUES (10, 'my_analyzer', 'My Analyzer: short description for researchers', true, 'Longer description');

INSERT INTO classifier_resulttype (classifier, resulttype)
SELECT 10, id FROM resulttype WHERE lower(name) IN ('organic');
```
*   **`name`**: exactly the folder and file name (`my_analyzer`).
*   **`display_name`**: the name researchers see when they choose classifiers for a study.
*   **`display`**: `false` hides the classifier in the frontend.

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