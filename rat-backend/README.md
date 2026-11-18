# ⚙️ RAT: Backend Installation & Management

The **RAT Backend** is a multi-service engine responsible for data acquisition and analysis. It consists of three primary modules managed by a **Unified Backend Controller**, allowing you to start and stop the entire ecosystem with single commands.

## 🏗️ Backend Architecture

| Module | Role | Key Technology |
| :--- | :--- | :--- |
| **Sources Scraper** | Web content and screenshot capture. | Selenium / Chromium |
| **Query Sampler** | Google Ads API keyword discovery. | Google Ads python3 Client |
| **Classifier** | Data analysis and SEO scoring. | BeautifulSoup / SQL |
| **Unified Controller** | Master management and process cleanup. | python3 Threading / psutil |

---

## 🛠️ 0. Prerequisites

Before installing the backend, ensure your server has the following:
* **python3 3.12**
* **Google Chrome / Chromium**: Required for the Sources Scraper.
* **PostgreSQL**: The central database where all results are stored[cite: 1].

---

## 🚀 1. Installation Steps

### Step 1: Prepare the Environment
Transfer the backend files to your server and set up a python3 virtual environment:
```bash
python3 -m venv venv_rat_backend
source venv_rat_backend/bin/activate
```

### Step 2: Install Dependencies
```bash
python3 -m pip install --upgrade pip
python3 -m pip install -r requirements.txt
```

### Step 3: Module-Specific System Setup
* **Sources Scraper**: Ensure `chromium-chromedriver` is installed on your system path.
* **Query Sampler**: You must generate your refresh token before the first run:
    ```bash
    python3 query_sampler/generate_user_credentials.py --client_secrets_path=client.json
    ```

---

## ⚙️ 2. Configuration

All backend components share a central `/config` directory. Copy the respective .ini.tpl files to just .ini and update these templates with your credentials:

1.  **`config_db.ini`**: Set your PostgreSQL connection details.
2.  **`config_sources.ini`**: Define your `job_server` name, storage API key, and scraping timeouts.
3.  **`google-ads.yaml`**: Copy .yaml.tpl to just .yaml and update with your developer token and OAuth2 credentials in the `query_sampler/` folder.

---

## 🖥️ 3. Deployment & Operation

The backend uses a two-tier approach to reliability: **Individual Resets** for runtime errors and **Controller Stops** for service termination.

### Individual Job Resets (Automatic)
You do **not** need to stop the service to fix stuck jobs. The Scraper and Classifier modules run dedicated "reset" threads alongside the main workers.
* These threads automatically re-queue jobs that are stuck in "progress" without killing other active processes.

### Production: Running as a System Service
When deploying via `systemd`, the `ExecStop` should only be used for intentional maintenance or full service shutdowns.

**Service File Location**: `/etc/systemd/system/rat-backend.service`
```ini
[Unit]
Description=RAT Unified Backend Controller
After=network.target postgresql.service

[Service]
User=your_username
Group=www-data
WorkingDirectory=/path/to/rat/backend
Environment="PATH=/path/to/rat/backend/venv_rat_backend/bin"

# Launches Scraper, Classifier, and Query Sampler threads
ExecStart=/path/to/rat/rat-backend/venv_rat_backend/bin/python3 backend_controller_start.py

# ONLY for full service termination. 
# This kills all browsers and wipes pending jobs from the DB for this server.
ExecStop=/path/to/rat/rat/venv_rat_backend/bin/python3 backend_controller_stop.py

# Use a conservative restart to avoid frequent DB resets during crash loops
Restart=on-failure
RestartSec=30 

[Install]
WantedBy=multi-user.target
```

---

## 🧹 4. Maintenance Notes
* **Full Stop (The "Nuclear" Option)**: Running `backend_controller_stop.py` is a heavy operation. It kills all `chromium`, `chrome`, and `uc_driver` processes and deletes "in-progress" entries from the `result_source` table for the current `job_server`.
* **Zombie Processes**: If server RAM usage is unexpectedly high and the service is **stopped**, run the stop controller manually to ensure no detached browser instances remain.
* **Safety Buffer**: The stop script includes a 60-second wait period to ensure browser processes have fully exited before the final database cleanup occurs.

---

## 📝 5. Logging

All backend modules (sources scraper, classifier, query sampler, reset jobs) write to **one central log file per day**:

```
rat-backend/logs/rat-backend_YYYY-MM-DD.log
```

Every line has the same structure, so it can be filtered with `grep`:

```
2026-11-11 14:32:05 | WARNING  | sources               | scraper-01 | pid 4711 | Timeout after 300 s: https://...
2026-11-11 14:32:07 | ERROR    | classifier.seo_score  | scraper-01 | pid 4790 | robots.txt could not be fetched
```

* **Component**: `sources`, `classifier`, `classifier.<name>`, `query_sampler`.
* **Server**: the `job_server` value from `config_sources.ini` (or the host name).
* **Credentials are masked** (`user:***@host`, `api_key=***`, `Bearer ***`).
* Many processes write at the same time; a lock file (`logs/.rat-backend.lock`) keeps lines intact.
* Files older than the retention period are deleted automatically.

Useful commands:

```bash
tail -f logs/rat-backend_$(date +%F).log              # follow live
grep "| ERROR" logs/rat-backend_$(date +%F).log        # errors only
grep "| classifier" logs/rat-backend_$(date +%F).log   # one component
```

Optional settings in `config/config_sources.ini` (environment variables override them):

| Key | Environment variable | Default | Meaning |
| :--- | :--- | :--- | :--- |
| `log_level` | `RAT_LOG_LEVEL` | `INFO` | Minimum level written to the file (`DEBUG`, `INFO`, `WARNING`, `ERROR`) |
| `log_console_level` | `RAT_LOG_CONSOLE_LEVEL` | `WARNING` | Minimum level also shown in the terminal |
| `log_dir` | `RAT_LOG_DIR` | `logs` | Log directory (relative to `rat-backend/` or absolute) |
| `log_retention_days` | `RAT_LOG_RETENTION_DAYS` | `30` | Days to keep old log files (`0` = keep forever) |
| `db_log` | `RAT_DB_LOG` | `true` | Also write the lines into the table `log_entry` of the RAT database |
| `db_log_level` | `RAT_DB_LOG_LEVEL` | `INFO` | Minimum level written to the database |
| `db_log_retention_days` | `RAT_DB_LOG_RETENTION_DAYS` | `30` | Days to keep lines in the database (`0` = keep forever) |

**Central log in the database.** Besides the file, every process writes its lines into the table
`log_entry` (connection from `config/config_db.ini`), so the log page of the frontend (`/admin/logs`,
super admins) shows the logs of all backend servers and of the frontend together. Lines are collected in
memory and written every 2 seconds by a background thread; logging never waits for the database. If the
database is unreachable, the lines are kept and retried (up to 10,000 per process) and are in the log
file in any case; a process that ends while the database is down waits at most 5 seconds for it. Without
the table (migration `0010_log_entry` of the frontend not run yet) a process logs to its file only.

---

## 📜 License

GNU GENERAL PUBLIC LICENSE Version 3, 29 June 2007