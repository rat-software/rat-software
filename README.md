[![DOI](zenodo.19453057.svg)](https://doi.org/10.5281/zenodo.14049810)

# RAT

The Result Assessment Tool (RAT) is the Free Open-Source Research Toolbox for Collecting, Analyzing and Evaluating Search Results. Identify search queries, collect the matching search results from various search systems, such as Google and Bing, analyze them, and have them evaluated by jurors. RAT can help you with all these tasks and more. It is developed by the research group Search Studies at the Hamburg University of Applied Sciences in Germany. The RAT project is funded by the German Research Foundation (DFG –Deutsche Forschungsgemeinschaft) from 2021 until 2024, project number 460676551 and from 2024 - 2028, project number 557366357.

## Repository Structure

* [rat_backend](./rat-backend): The core API and logic of the tool.
* [rat_frontend](./rat-frontend): The web-based user interface.
* [rat_storage](./rat-storage): Service for handling web data and PDF storage (Required).
* [rat_extension](./rat-extension): Browser extension for scraping search results.

## Contributors to RAT

- #### Project Lead: [Professor Dirk Lewandowski](https://searchstudies.org/team/dirk-lewandowski/) - https://github.com/dirklew
- #### Lead Software Engineer and Developer: [Sebastian Sünkler](https://searchstudies.org/team/sebastian-suenkler/) - https://github.com/sebsuenkler
- #### Software Engineer and Developer: Björn Quast - https://github.com/bjoern-quast
- #### Current Frontend Developer and Assistant: [Tuhina Kumar](https://searchstudies.org/team/tuhina-kumar/) - https://github.com/tuhinak
- #### Former Frontend Developer: Nurce Yagci - https://github.com/yagci
- #### Usability and User Experience Specialist: [Sebastian Schultheiß](https://searchstudies.org/team/schultheiss/) - https://github.com/SebastianSchultheiss
- #### Marketing Manager: [Oliver Koop](https://searchstudies.org/team/oliver-koop/) - https://github.com/oliverkoop-haw
- #### Student Assistant for Software Engineering: [Sophia Bosnak](https://searchstudies.org/team/sophia-bosnak/) - https://github.com/kyuja

## Running your own RAT

RAT is open source (GPL-3.0): any university or research institute can run its own RAT, independent of the
RAT project's servers, with its own domain, accounts and data.

**Recommended: Docker.** The server only needs Docker; one command (`docker/rat`) sets up, starts, updates and
backs up RAT. The guide [docker/README.md](docker/README.md) goes step by step through the domain, e-mail,
reCAPTCHA, the server and a first test study, and covers what your institution sets for itself (privacy
policy, legal notice, contact address), the optional query sampler (Google Ads) and usage figures in a Google
Sheet.

| You want to | Read |
|---|---|
| install RAT on a new server (or try it on your computer) | [docker/README.md](docker/README.md) |
| move an existing RAT to a new server | [docker/MIGRATION.md](docker/MIGRATION.md) |
| run a staging server and deploy updates from GitHub | [DEPLOYMENT.md](DEPLOYMENT.md) |
| update an older installation without Docker | [UPGRADE.md](UPGRADE.md) |

Questions and problems: [GitHub issues](https://github.com/rat-software/rat-software/issues).

---

# Manual installation without Docker

For development and for existing installations without Docker; for a new server, Docker (above) is simpler.
You can install all applications on a single server or split them across several (e.g. dedicated backend
scraping servers and a separate frontend server).

## 🏗️ Architecture Overview

The RAT ecosystem consists of four core components:

* **Storage Service:** A microservice handling file uploads (HTML, PDFs, screenshots).
* **Frontend (Web Interface):** A Flask application for user, study, and data management.
* **Backend Engine:** A data engine managing web scraping, query sampling, and classification.
* **Browser Extension:** A Manifest V3 Chrome extension for client-side search engine scraping.

---

## 🛠️ 1. Global Prerequisites & Database Setup

Before installing individual components, ensure your server environment is properly configured.

### System Requirements
* **python3 3.12**
* **Google Chrome / Chromium** (required for the Backend scraper)
* **PostgreSQL** (the central database where all results are stored)

### Database Initialization
Create the database and import the base schema shared by all ecosystem applications. Replace the placeholders (`<HOST>`, `<PORT>`, `<USER>`, `<DB_NAME>`) with your actual connection details:

```bash
# 1. Create a new, empty database
createdb -h <HOST> -p <PORT> -U <USER> <DB_NAME>

# 2. Import the base schema
psql -h <HOST> -p <PORT> -U <USER> -d <DB_NAME> -f install-database/rat-db-install.sql
```

> 💡 **Tip for Windows Users:** If the `createdb` or `psql` commands are not recognized in your command prompt or PowerShell, you need to provide the full path to your PostgreSQL installation (e.g., `"C:\Program Files\PostgreSQL\17\bin\psql.exe"`).
>

## Database migrations (Flask & PostgreSQL)

Schema changes are versioned in `rat-frontend/migrations/versions/` and are part of the repository. Every change to `models.py` that affects the database comes with a migration file, so all installations end up with exactly the same schema.

All commands below are run inside `rat-frontend/` with the virtual environment active.

### New installation
After importing `install-database/rat-db-install.sql` (see above), bring the schema to the current version:
```bash
flask --app app db upgrade
```

### Existing installation, first time with versioned migrations
Databases that were set up or updated before the migrations were versioned may differ from `models.py`. Check and repair them once, then hand them over to the migrations:
```bash
flask --app app schema-check          # lists missing tables and columns, changes nothing
flask --app app schema-check --fix    # adds them (existing data is kept)
flask --app app db upgrade
```
If you followed the old procedure (local `flask db init` / `migrate`), delete your local `rat-frontend/migrations/` changes first and run `DROP TABLE IF EXISTS alembic_version;` in the database, then run the three commands above.

### After pulling new code
```bash
flask --app app db upgrade
```
For larger updates, [UPGRADE.md](UPGRADE.md) lists all steps in order (settings, services, backend);
`flask --app app check-setup` checks the installation afterwards.
`flask --app app db current` shows the version of your database.

### Changing `models.py` (developers)
1. Change the model.
2. Generate a migration and **review it** (renames, defaults for new `NOT NULL` columns):
   ```bash
   flask --app app db migrate -m "short description"
   ```
3. Apply it locally with `flask --app app db upgrade` and commit the new file in `migrations/versions/` together with the model change.

Never delete or edit migrations that are already on `main`; add a new one instead.

---

## 📦 2. Option A: Full Monolithic Installation

If you intend to host all modules on a single server, you can configure the entire environment at once. 

### Automated Setup
Run the automated script from the root folder:
```bash
chmod +x setup.sh && ./setup.sh
```

### Manual Setup
Alternatively, you can install the global requirements manually:
```bash
python3 -m venv venv_rat
source venv_rat/bin/activate
python3 -m pip install -r requirements.txt
```

> 💡 **Next Step:** After completing the global setup, navigate to the individual component directories to configure their specific environment files and systemd services as outlined below.

---

## 🧩 3. Option B: Component-by-Component Installation

Use this approach for custom, distributed deployments or to manually configure specific layers of the monolithic setup.

### 📄 3a. Storage Service Installation
The Storage Service manages all scraped data and must be network-accessible by both the Frontend and Backend.

#### Setup & Configuration
irst, run the setup script to create the directory structure and the Python virtual environment:

```bash
chmod +x setup.sh
./setup.sh

```

### Configuration (.env)

The service now uses a `.env` file for all critical settings. Create a file named `.env` in the root directory and fill in your server-specific details:

```bash
# Database (used by clean_orphans.py)
SQLALCHEMY_DATABASE_URI=postgresql://user:password@localhost:5432/db 

# Storage Service Configuration
STORAGE_BASE_URL=http://localhost:5001 
API_UPLOAD_KEY=your-secure-key-here 
STORAGE_FOLDER=/var/www/rat/storage 

```

## ⚙️ Deployment (Linux Service)

To ensure the app starts automatically on boot and restarts if it crashes, configure it as a **systemd** service using the provided configuration.

### Step 1: Change the User and the paths to the WorkingDirectory, Environment and ExecStarts according to your system and install the Service File 

For Example
```bash
[Unit]
Description=Gunicorn instance to serve RAT Storage Service
After=network.target

[Service]
User=test
Group=www-data
WorkingDirectory=/home/test/rat-storage
Environment="PATH=/home/test/rat-storage/venv_rat_storage/bin"
ExecStart=/home/test/rat-storage/venv_rat_storage/bin/gunicorn --workers 3 --bind 0.0.0.0:5001 storage_service:app

[Install]
WantedBy=multi-user.target
```

Copy the service file to the system directory:

```bash
sudo cp rat-storage.service /etc/systemd/system/rat-storage.service

```

### Enable and Start

Run the following to recognize the new file and start the service:

```bash
# Reload systemd
sudo systemctl daemon-reload

# Enable on boot
sudo systemctl enable rat-storage.service

# Start now
sudo systemctl start rat-storage.service

```

---

### 🖥️ 3b. Frontend (Web Interface) Installation
The web interface connects to the PostgreSQL database and the Storage Service to manage research studies.

#### Environment Setup
```bash
python3 -m venv venv_rat-frontend
source venv_rat-frontend/bin/activate
python3 -m pip install -r requirements_rat_frontend.txt
```

#### Configuration (`.env`)
Configure your `.env` file with the following required parameters:
* `SQLALCHEMY_DATABASE_URI`: Your PostgreSQL connection string.
* `STORAGE_BASE_URL` / `API_UPLOAD_KEY`: Must match the Storage Service URL and API key defined in step 3a.
* `MAIL_SERVER` / `MAIL_PORT`: Essential for user registration. The environment defaults to **Resend** (`smtp.resend.com` on port `465`), but any valid SMTP provider works. Ensure the sender email is declared via `SECURITY_EMAIL_SENDER` (e.g., `admin@yourdomain.com`).

#### Bypass SMTP / Manual User Creation
If you are developing locally or do not want to configure an SMTP server, you can bypass email confirmation and create active, pre-confirmed users directly via the CLI:
```bash
python3 add_rat_user.py
```

#### Database Initialization & Production Deployment
```bash
# Bring the database schema to the current version (see "Database migrations")
flask --app app db upgrade
```

Create a systemd service file at `/etc/systemd/system/rat-frontend.service` using **Gunicorn** to serve the `wsgi:app` entry point, then run:
```bash
sudo systemctl enable --now rat-frontend.service
```

#### Recomputing classifier results

Every classifier result stores the version of the scoring rules it was computed with (export column
"Score Version"; empty = 1). SEO and GEO score version 2 corrected rule errors (unreachable robots.txt
counted as present, nofollow mostly not found, two tool bonuses never applied). Existing results are
not changed automatically; to compute a study again with the current rules:
```bash
flask --app app reclassify <study id> --classifier seo_score --older-than 2
```
The classifiers then compute the removed results again. Without `--classifier` / `--older-than` all
classifier results of the study are recomputed.

#### Background exports (`rat-export-worker`)

Study reports are built in the background by `rat-frontend/export_worker.py`, so that large
studies do not run into web-request timeouts. The export page queues the export; the worker
writes a ZIP (Excel file with the selected sheets + every raw-data table as CSV), sends the
researcher an e-mail with a link and deletes the file after `EXPORT_RETENTION_DAYS`.
Without the worker, exports stay "Waiting".

Run it on the frontend server, as the same user as the web app:
```bash
# edit User, WorkingDirectory and paths, then:
sudo cp rat-frontend/rat-export-worker.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now rat-export-worker.service
journalctl -u rat-export-worker -f      # watch it
```

Optional settings in `rat-frontend/.env`:

| Variable | Default | Meaning |
|---|---|---|
| `EXPORT_FOLDER` | `rat-frontend/exports` | where the export files are kept (must be writable by the web app and the worker) |
| `EXPORT_RETENTION_DAYS` | `7` | days until an export is deleted |
| `EXPORT_MIN_FREE_MB` | `1024` | an export does not start with less free disk space |
| `RAT_BASE_URL` | `https://` + `SERVER_NAME` | public address of RAT for the link in the e-mail |

Optionally the export includes an **archive** of the captured pages (screenshots and source code of
SERP pages and result pages, unpacked into folders with `archive/index.csv`). The worker reads these
files from `STORAGE_FOLDER` if the storage service runs on the same server, otherwise from the storage
service's `/download` endpoint with `STORAGE_BASE_URL` and `API_UPLOAD_KEY` (update the storage
service to this version for that endpoint).

The e-mail uses the normal mail settings (`MAIL_SERVER`, ...). For a one-off run, e.g. for
testing: `python export_worker.py --once`.

---

### 🌐 3c. Nginx Reverse Proxy & SSL Setup
When running the Frontend and Storage services on the same server, use Nginx to cleanly route external traffic.

* **Frontend** runs locally on port `5000`
* **Storage Service** runs locally on port `5001`

#### Nginx Configuration Block
Configure your server block to map the locations, ensuring you increase the maximum body size to handle large payload ZIP files:

```nginx
server {
    server_name your_domain.com;

    # Frontend Web Interface
    location / {
        proxy_pass http://127.0.0.1:5000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        # uploads of result ZIPs and recapture results (nginx default: 1 MB)
        client_max_body_size 1G;
        proxy_read_timeout 300s;
    }

    # Storage Service
    location /storage {
        proxy_pass http://127.0.0.1:5001/;
        proxy_set_header Host $host;
        client_max_body_size 100M;
    }
}
```

#### SSL Encryption
Secure your web traffic using Let's Encrypt Certbot:
```bash
sudo certbot --nginx -d your_domain.com
```

---

### 🚀 3d. Backend Engine Installation
The backend handles heavy-lifting operations. It utilizes a Unified Controller to manage the Scraper, Query Sampler, and Classifier.

#### Environment Setup
```bash
python3 -m venv venv_rat_backend
source venv_rat_backend/bin/activate
python3 -m pip install -r requirements_rat_backend.txt
```
> ⚠️ **Dependency Note:** Ensure that `chromium-chromedriver` is installed and explicitly available on your system's global environment path.

#### Configuration
Update the configuration templates located inside the `/config` directory:
* **`config_db.ini`**: Set your PostgreSQL connection credentials.
* **`config_sources.ini`**: Define your job server metadata and storage API keys.
* **`google-ads.yaml`**: Update with developer tokens for the Query Sampler module.

#### Production Deployment
Create a systemd service file (`/etc/systemd/system/rat-backend.service`). Ensure your service directives are explicitly configured to handle process lifecycles cleanly:
* Set `ExecStart` to point to `backend_controller_start.py`.
* Set `ExecStop` to point to `backend_controller_stop.py` to safely terminate Chromium processes and clear orphaned backend jobs during restarts.

```bash
sudo systemctl enable --now rat-backend.service
```

---

### 🧩 3e. Browser Extension Setup (Client-Side)
For crowdsourced or user-driven data collection, RAT leverages a high-performance Manifest V3 Chrome extension.

1. Download or clone the extension repository to your local machine.
2. Open Google Chrome and navigate to `chrome://extensions/`.
3. Toggle **Developer mode** on in the top-right corner.
4. Click **Load unpacked** in the top-left corner.
5. Select the root directory containing the extension's `manifest.json` file.
6. Click the extension icon in your browser toolbar to open the RAT Scraper sidepanel to configure target studies and proxy pools.

## RAT Extensions

The repository provides an overview of extensions created by our developer community: [rat-extensions (RAT extensions) · GitHub](https://github.com/rat-extensions)

- **Imprint Crawler**: A web crawler that is able to automatically extract legal notice information from websites while taking German legal aspects into account: [GitHub - rat-extensions/imprint-crawler · GitHub](https://github.com/rat-extensions/imprint-crawler). Developed by Marius Messer - [MnM3 · GitHub](https://github.com/MnM3)
- **Readability Score**: A python3 tool that extracts the main text content of a web document and analyzes its readability: [GitHub - rat-extensions/readability-score: A python3 tool that extracts the main text content of a web document and analysis it readability. · GitHub](https://github.com/rat-extensions/readability-score). Developey by Mohamed Elnaggar - [mohamedsaeed21 · GitHub](https://github.com/mohamedsaeed21)
- **Forum Scraper**: An extension to extract comments from German online news services: [https://github.com/rat-software/forum-scraper](https://github.com/rat-extensions/forum-scraper). Developed by Paul Kirch - [g1thub-4cc0unt · GitHub](https://github.com/g1thub-4cc0unt)
- **EI_Logger_BA**: A browser extension for conducting interactive information retrieval studies. With this extension, study participants can work on search tasks with search engines of their choice and both the search queries and the clicks on search results are saved: [GitHub - rat-extensions/EI_Logger_BA · GitHub](https://github.com/rat-extensions/EI_Logger_BA). Developed by Hossam Al Mustafa - [Samustafa (Hossam Al Mustafa) · GitHub](https://github.com/Samustafa)
- **Identifying affiliate links in webpages**: [GitHub - rat-extensions/Identifying-affiliate-links-in-webpages: A python3 tool that extracts all affiliate links of a web document and scores this webpage according to its number and prominence of affiliate links. Database: · GitHub](https://github.com/rat-extensions/Identifying-affiliate-links-in-webpages). Developed by Philipp Krueger - [PhilippUDE · GitHub](https://github.com/PhilippUDE)
- **App Reviews Scraper**: [GitHub - rat-extensions/app-reviews-scraper: As a part of my Bachelor thesis I developed these app reviews scrapers, that will visit designated URLs of a set of applications and export the scraped reviews and relevant information. This is to be served as an extension to the Result Assessment Tool (RAT) and explicitly for research purposes only. · GitHub](https://github.com/rat-extensions/app-reviews-scraper). Developed by Tanveer Ahmed - [https://github.com/PhilippUDE](https://github.com/tanveerx/)
- **Visualizations of IR measures**: [GitHub - rat-extensions/ir-evaluation: Visualizations of IR measures · GitHub](https://github.com/rat-extensions/ir-evaluation). Developed by Ritu Suhas Shetkar - [ritushetkar · GitHub](https://github.com/ritushetkar)
- **Scraping News Articles**: [GitHub - rat-extensions/NewsArticlesScraper: This python3 tool retrieves the homepages of given news portals and scrapes the HTML text of the articles found. · GitHub](https://github.com/rat-extensions/NewsArticlesScraper). Developed by Esther von der Weiden - [EstherKuerbis · GitHub](https://github.com/EstherKuerbis/)

---

## 📜 License

GNU GENERAL PUBLIC LICENSE Version 3, 29 June 2007
