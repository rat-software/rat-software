# RAT Browser Extension: Installation and Operation

This guide is for researchers who download the extension from RAT ("Download" on the dashboard or a
study page). It covers:

1. [Install on your own computer](#1-install-on-your-own-computer)
2. [Update to a new version without losing data](#2-update-to-a-new-version-without-losing-data)
3. [Back up and restore your data](#3-back-up-and-restore-your-data)
4. [Run studies unattended on a second Windows PC or VM](#4-run-studies-unattended-on-a-second-windows-pc-or-vm)
5. [Run studies unattended on a Linux server with Docker](#5-run-studies-unattended-on-a-linux-server-with-docker)
6. [Troubleshooting](#6-troubleshooting)

How to create studies, use proxies and export results is described in [README.md](README.md).

> **Where is my data?** Studies and results are stored **inside the browser profile** in which the
> extension runs, not in RAT and not in the extension folder. Removing the extension, loading it from
> a different folder or deleting the browser profile removes them. Export results regularly
> (section 3).

---

## 1. Install on your own computer

You need Google Chrome (or Chromium / Microsoft Edge, which work the same way).

1. **Download** `rat-extension.zip` from RAT.
2. **Unzip** it to a folder that stays where it is, e.g. `Documents\RAT-Extension`.
   Do not use the Downloads folder or a temporary folder: Chrome loads the extension from this
   folder every time, and the folder decides which data the extension sees (section 2).
3. Open `chrome://extensions` in the address bar.
4. Switch on **Developer mode** (top right).
5. Click **Load unpacked** and select the unzipped folder (the one that contains `manifest.json`).
6. Pin the extension: puzzle icon in the toolbar → pin **Result Assessment Tool - Scraper**. A click on
   the icon opens the side panel.

Recommended: use a **separate Chrome profile** for RAT (profile icon top right → *Add*), without your
personal logins. Search engines show results depending on cookies, language and login; a clean profile
gives more neutral results and keeps your own browsing out of the study.

Chrome may show a banner "*… started debugging this browser*" while a study runs with
*Trusted input*. That is expected: the extension uses Chrome's debugger interface for real mouse and
keyboard events and for screenshots.

---

## 2. Update to a new version without losing data

Chrome identifies an unpacked extension **by its folder**. If you load a new version from a
**different** folder, Chrome treats it as a new extension and your studies are not visible there.

1. **Back up** first: side panel → **Backup All** (section 3). Let running studies finish or pause them.
2. Download the new `rat-extension.zip` from RAT.
3. Unzip it and **replace the files in your existing extension folder** (overwrite all files; keep the
   folder itself).
4. `chrome://extensions` → Result Assessment Tool - Scraper → **reload** (circular arrow). The card shows
   the new version number.
5. Open the side panel and check that your studies are still listed.

Version 2.3 stores page results and screenshots in a new, more compact way. The first start after
the update converts existing studies automatically; with very large studies this can take a minute.

If you loaded the new version from another folder by mistake: remove that copy, update the old
folder as above, or restore your backup in the new copy (section 3).

---

## 3. Back up and restore your data

In the side panel:

| Button | What it does |
| --- | --- |
| **Backup All** | All studies with their results, screenshots and HTML, plus scraping templates and logs. Saved in `Downloads/RAT-Backup/` as `RAT_FULL_BACKUP_<date>_<time>.zip`. |
| **Restore** | Select **all ZIP files of one backup at once**. Studies with the same ID are replaced, other studies stay. Backups of older versions (one ZIP) can be restored too. |
| Download Results (per study) | CSV, screenshots, HTML and log of one study for upload into RAT. Saved in `Downloads/RAT-Export/` as `RAT_Export_<study>_<date>_<time>.zip`. |
| Export Study Design | Only the study set-up (queries, engines, options), without results, proxies or webhook. |

**Large studies are split into several ZIP files.** Below the backup buttons you set the file size
(default 250 MB). The extension writes one file, saves it and frees the memory before it starts the
next one, so even studies with thousands of SERPs with screenshots can be saved. Earlier versions
built one huge ZIP in memory and could crash at this point.

* A backup consists of all files with the same name (`..._part01.zip`, `..._part02.zip`, ...). Keep them
  together; to restore, select all of them in one go.
* Each file of a results download is complete in itself (`rat_results.csv` with the rows of its
  pages plus their screenshots and HTML). In RAT (study page → *Upload Extension Archive*) select all
  files of the export at once; RAT uploads and imports them one by one and shows the progress. A page is
  never split across two files.
* HTML and CSV in the ZIP files are compressed; the file size you set refers to the data before
  compression, so the files are usually smaller.

Make a **Backup All** before every update, before you remove the extension and regularly during long
studies. Keep the ZIPs outside the browser (they are normal files in your Downloads folder).

**How much space is used?** Below the list of studies the side panel shows the size of the local
data. Above 5 GB it suggests clearing up: download the results of finished studies (and make a
backup), check the files, then delete those studies in the extension. A SERP page with screenshot
and HTML needs roughly 1 MB; logs are limited to the newest 20,000 lines per study.

---

## 4. Run studies unattended on a second Windows PC or VM

For long studies a separate machine is useful: it keeps running while you work, and its IP address
is not yours.

**Preparation (once)**

1. Copy the unzipped extension folder to the machine, e.g. `C:\RAT\rat-extension`.
2. Install a browser that can load the extension automatically:
   [Chrome for Testing](https://googlechromelabs.github.io/chrome-for-testing/) or Chromium.
   Regular Google Chrome (version 137 and later) ignores the automatic loading; it works too, but
   then you load the extension once by hand (step 4).
3. Start the browser with the launcher (PowerShell, in the extension folder):

   ```powershell
   powershell -ExecutionPolicy Bypass -File deploy\start-windows.ps1 -Chrome "C:\path\to\chrome.exe"
   ```

   It uses its own profile (`%LOCALAPPDATA%\RAT-Scraper-Profile`), so studies on this machine are
   kept apart from everything else, and it keeps Windows from going to sleep while the browser runs.
4. Only with regular Google Chrome: in the opened window go to `chrome://extensions`, switch on
   Developer mode and **Load unpacked** the extension folder. The profile remembers it.

**Running a study**

1. Start the browser with the launcher (step 3), open the side panel, create or import the study and
   press **Start**. Optional: a *Webhook* in the study options tells you when the study is finished or
   needs attention (captcha).
2. Leave the machine running:
   * The screen may switch off, but **do not lock the session, log off or minimise the browser
     window**: Windows then slows the browser down and pages may not load completely.
   * Set the power plan so the PC never sleeps or hibernates (*Settings → System → Power*).
   * On a VM or via remote desktop: keep the session open. Closing an RDP window can lock or
     minimise the session; tools like VNC or the VM console are safer.
3. Captchas: with proxies the extension switches IP and continues. Without proxies the study pauses
   and waits until someone solves the captcha in the open tab.
4. After the study: export the results (section 3) and copy the files to your computer.

To update this machine, replace the files in its extension folder and reload the extension (section 2).

---

## 5. Run studies unattended on a Linux server with Docker

The folder `deploy/` contains a container with Chromium, a virtual screen and a web viewer (noVNC),
so you can watch and operate the browser from your own computer.

**Requirements:** a Linux server with Docker and the Docker Compose plugin, about 2 GB RAM per container,
and SSH access to the server.

**Set up (once)**

1. Copy the unzipped extension folder to the server, e.g. `~/rat-extension`.
2. Set a password for the viewer: open `deploy/docker-compose.yml` and enter it at `VNC_PASSWORD`.
   The viewer is only reachable on the server itself (`127.0.0.1`); you connect through SSH (step 4).
3. Build and start (in the extension folder):

   ```bash
   docker compose -f deploy/docker-compose.yml up -d --build
   ```

4. On **your** computer, open an SSH tunnel and keep it open:

   ```bash
   ssh -L 6080:localhost:6080 user@your-server
   ```

5. Open <http://localhost:6080/vnc.html> in your browser and connect with the password from step 2.
   You see Chromium with the RAT side panel.

**Running a study**

Create or import the study in the viewer, press **Start** and close the viewer (the tunnel can be
closed too). The study keeps running; Chromium restarts automatically if it crashes, and the extension
continues the study. Use a *Webhook* to be notified when it is finished or needs attention.

**Getting results out**

Exports and backups are saved inside the container (Chromium's download folder, usually
`/home/rat/Downloads`). Copy them to the server, then to your computer:

```bash
docker cp rat-scraper:/home/rat/Downloads ./rat-downloads
```

**Back up the browser profile** (all studies and results). Find the volume name with
`docker volume ls` (usually `deploy_rat-profile`), then:

```bash
docker run --rm -v deploy_rat-profile:/data -v "$PWD":/backup debian:bookworm-slim \
  tar czf /backup/rat-profile-$(date +%F).tgz -C /data .
```

**Update** to a new extension version: back up first, replace the files in `~/rat-extension`
(keep the folder), then

```bash
docker compose -f deploy/docker-compose.yml up -d --build
```

The extension keeps its fixed path inside the container, so studies and results stay available.

**Useful commands**

| Command | Purpose |
| --- | --- |
| `docker logs -f rat-scraper` | log of the container (Chromium restarts, viewer) |
| `docker compose -f deploy/docker-compose.yml restart` | restart the browser |
| `docker compose -f deploy/docker-compose.yml down` | stop (data stays in the volume) |

Do not publish port 6080 on a public interface: anyone who reaches the viewer controls the browser.

---

## 6. Troubleshooting

| Problem | What to do |
| --- | --- |
| "Manifest file is missing or unreadable" | You selected the ZIP or a parent folder. Select the folder that directly contains `manifest.json`. |
| Backup or download stops with an error | Free disk space in the Downloads folder? Try a smaller file size (e.g. 100 MB) below the backup buttons. Files already saved stay valid. |
| "Local data" shows several GB | Normal for big studies with screenshots. Download results and a backup of finished studies, then delete those studies (section 3). |
| Studies are gone after an update | The new version was loaded from another folder (section 2). Load the old folder again, or restore your backup. |
| The side panel does not open | `chrome://extensions` → check the extension is on and has no errors; reload it. |
| Errors on `chrome://extensions` | Click *Errors*, copy the text and send it to the RAT team together with the version number. |
| Many captchas | Use fewer queries per hour (longer delays), residential proxies instead of datacenter proxies, a clean browser profile. |
| Pages on the unattended PC load incompletely | The session was locked or the window minimised (section 4). |
| Viewer (Docker) does not connect | Is the SSH tunnel open? Is the container running (`docker ps`)? |

The extension never solves captchas or "verify you are human" checks by itself; it waits for a person
or switches to another proxy.
