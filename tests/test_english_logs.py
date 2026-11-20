"""
Log and console messages are English: researchers run their own RAT instance and read these logs.
Participant texts (i18n catalogs) are the only translated texts.
"""
import os
import re
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GERMAN = re.compile(r"[äöüÄÖÜß]|\b(für|Fehler|fehlgeschlagen|gestartet|Starte|Sekunden|erfolgreich|Datensätze|Datenbank|"
                    r"nicht|wurde|wurden|keine|gefunden|Studie|verarbeitet|Ergebnis|Warnung|WARNUNG|Versuche)\b")
CALL = re.compile(r"(rat_log\.\w+|logger\.\w+|logging\.\w+|print|console\.\w+|flash)\((.*)")


def _files():
    out = subprocess.run(['git', 'ls-files', 'rat-backend', 'rat-frontend/app', 'rat-storage', 'rat-extension'],
                         cwd=ROOT, capture_output=True, text=True).stdout.split()
    for f in out:
        if not f.endswith(('.py', '.js', '.html')) or 'i18n' in f or '.min.' in f or '/lib/' in f:
            continue
        if f.startswith('rat-extension/') and f.endswith('.html'):
            continue
        yield f


def test_no_german_in_log_and_console_messages():
    found = []
    for rel in _files():
        path = os.path.join(ROOT, rel)
        if not os.path.isfile(path):
            continue
        for i, line in enumerate(open(path, encoding='utf-8', errors='replace'), 1):
            m = CALL.search(line)
            if not m:
                continue
            # only the text of the message: string literals inside the call
            literals = ' '.join(re.findall(r"""(?:f|r)?(['"])(.*?)(?<!\\)\1""", m.group(2)) and
                                [t for _, t in re.findall(r"""(?:f|r)?(['"])(.*?)(?<!\\)\1""", m.group(2))])
            if GERMAN.search(literals):
                found.append(f"{rel}:{i}: {line.strip()[:120]}")
    assert found == [], "German log messages:\n" + "\n".join(found)
