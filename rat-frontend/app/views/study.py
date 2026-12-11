"""
Study management module for the RAT application.

This module provides the core backend functionality for configuring, modifying, and monitoring 
research studies. It handles dataset imports (CSV/ZIP), parses generative AI text layouts, 
calculates overall scraping and classifier completion progress, processes LLM API tests, 
and manages all settings associated with the evaluation workspace and search index mappings.
"""

from .. import app, db
from ..utils.net import server_side_url
from ..utils.access import study_access_required, get_study_or_403, can_access_study, is_super_admin
from ..forms import StudyForm, ConfirmationForm, StudySettingsForm, UploadResultsForm, ConfirmUploadForm
from ..models import (Study, Query, Answer, User,
                      Result, Classifier, RangeStudy, 
                      ResultAi, ResultAiSource, ResultAiSegment, ResultSource, ResultChatbot, Serp, ClassifierResult, ClassifierIndicator, ResultImage, AnalyticsEvent)
from flask import Blueprint, render_template, flash, redirect, url_for, request, Response, send_file, jsonify, current_app, abort, session
from markupsafe import Markup
from sqlalchemy.orm import raiseload, joinedload
from sqlalchemy import or_, and_, text, func
from flask_security import login_required, current_user, roles_accepted
from datetime import datetime
import pandas as pd
from io import BytesIO, StringIO
import json
import csv
import zipfile
import io
import os
import uuid
import base64
import html 
import re   
from werkzeug.utils import secure_filename
from urllib.parse import urlsplit, urlunsplit, parse_qs, urlencode

import requests
import urllib.parse
import time
import platform
import tempfile
import traceback

from sqlalchemy.orm import joinedload



def upload_to_storage(file_data, filename):
    """
    Transfers captured assets (such as HTML or screenshot ZIPs) to the remote or local storage service.
    """
    base_url = server_side_url(app.config.get('STORAGE_BASE_URL'))
    
    if "127.0.0.1" in base_url or "localhost" in base_url:
        api_url = f"{base_url.rstrip('/')}/upload"
    else:
        if "/storage" not in base_url:
            api_url = f"{base_url.rstrip('/')}/storage/upload"
        else:
            api_url = f"{base_url.rstrip('/')}/upload"
            
    headers = {'X-API-Key': app.config.get('API_UPLOAD_KEY')}
    files = {'file': (filename, file_data, 'application/zip')}
    
    try:
        response = requests.post(api_url, headers=headers, files=files, timeout=30)
        
        if response.status_code == 200:
            return response.json().get('filename')
        else:
            print(f"❌ Server rejected the upload. Status: {response.status_code}")
            print(f"Details: {response.text}")
            return None
            
    except requests.exceptions.Timeout:
        print(f"❌ Timeout error during upload of {filename}. File might be too large or connection too slow.")
        return None
    except Exception as e:
        print(f"❌ Critical error during remote upload of {filename}: {e}")
        return None

TRACKING_PARAMS_TO_REMOVE = [
    'utm_source', 'utm_medium', 'utm_campaign', 'utm_term', 'utm_content',
    'gclid', 'dclid', 'fbclid', '_hsenc', '_hsmi', 'mkt_tok', 'msclkid',
    'mc_cid', 'mc_eid', 'trk', 'onwewe', 'srsltid'
]

UPLOAD_FOLDER = os.path.join(app.root_path, 'static', 'tmp_uploads')
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

def normalize_url(url: str) -> str:
    if not isinstance(url, str) or not url.strip(): return ""
    try:
        parts = urlsplit(url)
        query_params = parse_qs(parts.query, keep_blank_values=True)
        filtered_params = {k: v for k, v in query_params.items() if k.lower() not in TRACKING_PARAMS_TO_REMOVE}
        new_query = urlencode(filtered_params, doseq=True)
        scheme = 'https'
        netloc = parts.netloc.lower()
        if netloc.startswith('www.'): netloc = netloc[4:]
        path = parts.path
        if path != '/' and path.endswith('/'): path = path[:-1]
        return urlunsplit((scheme, netloc, path, new_query, parts.fragment))
    except Exception: return url

def get_main_domain(url: str) -> str:
    if not isinstance(url, str) or not url.strip(): return ""
    try:
        parts = urlsplit(url)
        if parts.scheme and parts.netloc:
            return f"{parts.scheme}://{parts.netloc}/"
        return ""
    except Exception:
        return ""

def own_text_html(text):
    """AI or chatbot answer from the researcher's own file: Markdown (lists, bold, links ...), line breaks kept."""
    from .. import render_markdown
    return str(render_markdown(text, line_breaks=True))


def dialogue_html(turns, query_text):
    """A chatbot answer, or a dialogue of several turns [(turn, prompt, answer)], as HTML. No words in it (the
    participant pages may be in any language): the prompts and answers are told apart by icons and layout."""
    if len(turns) == 1 and turns[0][1] in ('', query_text):
        return own_text_html(turns[0][2])
    parts = ['<div class="rat-dialogue">']
    for _, prompt, answer in turns:
        if prompt:
            parts.append('<div class="rat-turn rat-turn-user"><i class="fa-solid fa-user" aria-hidden="true"></i>'
                         f'<div>{html.escape(prompt)}</div></div>')
        parts.append('<div class="rat-turn rat-turn-bot"><i class="fa-solid fa-robot" aria-hidden="true"></i>'
                     f'<div>{own_text_html(answer)}</div></div>')
    parts.append('</div>')
    return ''.join(parts)


def read_own_table(filepath):
    """CSV or Excel (first sheet, or the sheet "results") of the researcher's own data."""
    if filepath.lower().endswith('.xlsx'):
        with pd.ExcelFile(filepath) as book:
            sheet = 'results' if 'results' in book.sheet_names else book.sheet_names[0]
            return book.parse(sheet)
    return pd.read_csv(filepath, on_bad_lines='skip')


def format_ai_text_to_html(text):
    if not text:
        return ""
    safe_text = html.escape(str(text))
    if '•' in safe_text:
        parts = safe_text.split('•')
        intro = parts[0].strip()
        intro = re.sub(r'\s{3,}', '<br><strong>', intro)
        if '<strong>' in intro: intro += '</strong>'
        list_html = "<ul>"
        for item in parts[1:]:
            clean_item = item.strip()
            clean_item = re.sub(r'\s{3,}', '</li></ul><br><strong>', clean_item)
            if '<strong>' in clean_item: clean_item += '</strong><ul><li>'
            list_html += f"<li>{clean_item}</li>"
        list_html += "</ul>"
        final_html = f"<p>{intro}</p>{list_html}"
        final_html = final_html.replace("<ul></ul>", "").replace("<strong></strong>", "")
        return final_html
    else:
        return f"<p>{safe_text.replace(chr(10), '<br>').replace(chr(13), '')}</p>"

def check_and_update_status(study):
    """Study status from the collection progress (app/utils/collection.py, same number as on the analysis page)."""
    from ..utils.collection import collection_progress
    status_changed = False
    c = collection_progress(study.id)
    total_tasks, finished_tasks, progress_percent = c['total'], c['finished'], c['percent']
    has_data = total_tasks > 0 or any(
        db.session.query(m.id).filter(m.study_id == study.id).first() is not None
        for m in (ResultAi, ResultChatbot, Serp, ResultImage))

    # Only update status automatically if the study isn't manually archived (Status 4)
    if study.status != 4:
        if total_tasks > 0 and finished_tasks < total_tasks:
            # If there are unfinished tasks, force status back to In Progress (1)
            if study.status != 1:
                study.status = 1
                status_changed = True
        elif total_tasks > 0 and finished_tasks >= total_tasks:
            # All tasks finished
            if study.status != 2:
                study.status = 2
                status_changed = True
        elif total_tasks == 0 and has_data:
            # No dynamic tasks, but static data exists
            if study.status != 2:
                study.status = 2
                status_changed = True
        elif total_tasks == 0 and not has_data:
            # Completely empty
            if study.status != 0:
                study.status = 0
                status_changed = True

    # Override progress ONLY if the study is permanently archived
    if study.status == 4:
        progress_percent = 100

    if status_changed:
        db.session.commit()
        
    return study.status, progress_percent

OWN_DATA_MARK = ' (own data)'


def device_counts(study):
    """Items per device of the search, {'serp' | 'organic' | 'ai' | 'ai_source': {'desktop': n, 'mobile': n}}, only
    for a study with results of both devices (the collected data summary shows them); else {}."""
    from sqlalchemy import func
    out = {}
    for key, model in (('serp', Serp), ('organic', Result), ('ai', ResultAi), ('ai_source', ResultAiSource)):
        rows = db.session.query(model.device, func.count(model.id)).filter(model.study_id == study.id)             .group_by(model.device).all()
        out[key] = {(d or 'desktop'): n for d, n in rows}
    return out if {d for v in out.values() for d in v} >= {'desktop', 'mobile'} else {}


def row_search_device(row, engine, has_column):
    """Device of the search a row comes from: the extension's column "device" (2.5+), else the engine name
    ("Google (mobile)"); own data without either is desktop. The result page is saved in this version
    (docs/study-setup.md#result-pages-on-phones)."""
    if has_column:
        value = str(row['device']).strip().lower() if pd.notna(row['device']) else ''
        if value in ('mobile', 'desktop'):
            return value
    return 'mobile' if '(mobile)' in str(engine or '').lower() else 'desktop'


def web_address(value):
    """
    The web address of an imported result, or "" if it is none. Older extension versions also exported links
    inside the search engine ("/s?tbm=map&..."); they are no web pages and are left out. Protocol-relative
    links get https, an address without a scheme ("example.org/page", own data) gets https:// in front.
    """
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    url = str(value).strip()
    if url.startswith('//'):
        url = 'https:' + url
    elif not re.match(r'https?://', url, re.I):
        if not url or url[0] in '/?#' or ' ' in url or '.' not in url.split('/')[0]:
            return ""
        url = 'https://' + url
    # a host needs a dot: "https://null/" (a missing link written as text by the page) is no web page
    host = urllib.parse.urlparse(url).hostname or ''
    return url if '.' in host else ""


def process_upload_file(study_id, filepath, wave=None, progress=None):
    """
    Imports one results file into a study, into wave ``wave`` (default: the current wave, see utils/waves.py).
    What is already in that wave is not imported twice (organic results by search query, engine and rank,
    AI answers by search query and engine, ...); other waves are not looked at.
    ``progress(done, total)``, if given, is called with the number of rows done (for the progress bar of the
    import page).
    """
    study = Study.query.get(study_id)
    if not study: return False, "Study not found"
    from ..utils.waves import current_wave, ensure_wave
    wave_no = int(wave) if wave else current_wave(study)

    try:
        is_zip = filepath.lower().endswith('.zip')
        df = None
        zip_ref = None

        if is_zip:
            if not zipfile.is_zipfile(filepath): return False, "Invalid ZIP file."
            zip_ref = zipfile.ZipFile(filepath, 'r')
            if 'rat_results.csv' not in zip_ref.namelist():
                zip_ref.close()
                return False, "rat_results.csv not found in ZIP"
            with zip_ref.open('rat_results.csv') as csvfile:
                df = pd.read_csv(csvfile, on_bad_lines='skip') 
        else:
            try: df = read_own_table(filepath)
            except Exception: return False, "Invalid CSV or Excel file."

        if 'url' in df.columns and 'query' not in df.columns:
            df['query'] = 'Manual Import'
            df['engine'] = 'manual'
            df['country'] = 'xx'
            df['lang'] = 'xx'
            df['type'] = 'organic'
            df['rank'] = df.index + 1
            df['title'] = df['url']
            df['snippet'] = ''
            df['page'] = 1

        required_cols = ['query', 'engine', 'country', 'lang']
        if not all(col in df.columns for col in required_cols):
            if zip_ref: zip_ref.close()
            return False, f"Missing required columns in CSV. Needed: {required_cols}"

        query_cache = {}  
        serp_cache = {}   
        ai_parent_cache = {} 
        ai_conflicts = 0     # AI answers that differ from the one already in this wave (with their sources): not imported
        ensure_wave(study, wave_no)

        results_added = 0
        chatbot_added = 0
        dialogues = {}      # (query id, engine) -> [(turn, prompt, answer)]: chatbot answers, one result per dialogue
        ai_added = 0
        ai_sources_added = 0
        segments_added = 0
        images_added = 0

        total_rows = len(df)
        for done_rows, (index, row) in enumerate(df.iterrows()):
            if progress:
                progress(done_rows, total_rows)
            img_fn = row['screenshot_file'] if 'screenshot_file' in df.columns and pd.notna(row['screenshot_file']) else None
            html_fn = row['html_file'] if 'html_file' in df.columns and pd.notna(row['html_file']) else None

            # engine, country and language; empty cells are left out (before: "nan_nan_nan (own data)")
            engine_str = '_'.join(str(row.get(k)).strip() for k in ('engine', 'country', 'lang')
                                  if pd.notna(row.get(k)) and str(row.get(k)).strip()).lower()
            if not is_zip:
                # a CSV file is the researcher's own data (the extension delivers ZIP files): marked as such in the
                # search engine column, so the export, the analysis and the methods record show it
                engine_str = (engine_str + OWN_DATA_MARK).strip()
            
            query_text = row['query']
            if query_text not in query_cache:
                q = db.session.query(Query).filter_by(study_id=study.id, query=query_text).first()
                if not q:
                    q = Query(study_id=study.id, query=query_text, limit=10, created_at=datetime.now(), source_type='extension')
                    db.session.add(q)
                    db.session.flush()
                query_cache[query_text] = q.id
            query_id = query_cache[query_text]

            page_num = int(row['page']) if 'page' in row and pd.notna(row['page']) else 1
            serp_key = f"{query_id}_{engine_str}_{page_num}"

            if serp_key not in serp_cache:
                has_content = False
                img_match = None
                html_match = None
                
                if zip_ref:
                    query_clean = re.sub(r'[^a-z0-9]', '', str(row['query']).lower())
                    engine_clean = re.sub(r'[^a-z0-9]', '', str(row['engine']).lower())
                    
                    if img_fn: 
                        img_fn_clean = str(img_fn).lower().replace('\\', '/')
                        img_match = next((f for f in zip_ref.namelist() if f.lower().replace('\\', '/').endswith(img_fn_clean)), None)
                        
                    if not img_match:
                        for f in zip_ref.namelist():
                            fl_clean = re.sub(r'[^a-z0-9]', '', f.lower())
                            if f.lower().endswith(('.jpg', '.jpeg', '.png')):
                                if (query_clean[:20] in fl_clean) and (engine_clean in fl_clean) and (f"p{page_num}j" in fl_clean or f"p{page_num}p" in fl_clean):
                                    img_match = f
                                    break
                                    
                    if html_fn:
                        html_fn_clean = str(html_fn).lower().replace('\\', '/')
                        html_match = next((f for f in zip_ref.namelist() if f.lower().replace('\\', '/').endswith(html_fn_clean)), None)
                        
                    if not html_match:
                        for f in zip_ref.namelist():
                            fl_clean = re.sub(r'[^a-z0-9]', '', f.lower())
                            if f.lower().endswith('.html'):
                                if (query_clean[:20] in fl_clean) and (engine_clean in fl_clean) and (f"p{page_num}h" in fl_clean):
                                    html_match = f
                                    break
                                
                    if img_match or html_match:
                        has_content = True

                if has_content:
                    serp = db.session.query(Serp).filter_by(study_id=study.id, query_id=query_id, page=page_num, engine_text=engine_str, wave=wave_no).first()
                    if not serp:
                        serp = Serp(study_id=study.id, query_id=query_id, page=page_num, created_at=datetime.now(), progress=0, engine_text=engine_str, result_type_text="serp", wave=wave_no)
                        db.session.add(serp)
                        db.session.flush()
                    # extension 2.5+: column "device" (desktop / mobile) of the collected page
                    if 'device' in df.columns and str(row['device']).strip().lower() == 'mobile':
                        serp.device = 'mobile'
                    
                    if not serp.file_path:
                        serp_zip_buffer = io.BytesIO()
                        with zipfile.ZipFile(serp_zip_buffer, 'w', zipfile.ZIP_DEFLATED) as sz:
                            if img_match: sz.writestr('screenshot.jpg', zip_ref.read(img_match))
                            if html_match: sz.writestr('source.html', zip_ref.read(html_match))
                        
                        serp_zip_buffer.seek(0)
                        remote_fn = upload_to_storage(serp_zip_buffer.read(), f"serp_{uuid.uuid4()}.zip")
                        if remote_fn:
                            serp.file_path = remote_fn
                            serp.progress = 1 
                        else:
                            flash(f"The screenshot of the search results page for '{row['query']}' could not be saved (storage not reachable). The results were imported; upload the file again later to add the screenshot.", "warning")

                    db.session.flush()
                    serp_cache[serp_key] = serp.id
                else:
                    serp_cache[serp_key] = None

            serp_id = serp_cache[serp_key]
            res_type = str(row['type']).lower().strip()
            row_device = row_search_device(row, engine_str, 'device' in df.columns)
            
            if res_type == 'organic':
                url = web_address(row['url'])
                title = row['title'] if pd.notna(row['title']) else ""
                snippet = row['snippet'] if pd.notna(row['snippet']) else ""
                rank = int(row['rank']) if pd.notna(row['rank']) else 0
                if url:
                    existing_res = db.session.query(Result).filter_by(study_id=study.id, query_id=query_id, position=rank, engine_text=engine_str, wave=wave_no).first()
                    if not existing_res:
                        norm_url = normalize_url(url)
                        new_res = Result(study_id=study.id, query_id=query_id, serp_id=serp_id, url=url, normalized_url=norm_url, title=title, description=snippet, position=rank, created_at=datetime.now(), imported=True, result_type_text=res_type, engine_text=engine_str, device=row_device, wave=wave_no)
                        db.session.add(new_res)
                        db.session.flush()
                        db.session.add(ResultSource(result_id=new_res.id, progress=0, counter=0))
                        results_added += 1

            elif 'ai' in res_type and 'overview' in res_type:
                ai_text = row['ai_full_text'] if pd.notna(row['ai_full_text']) else ""
                if not ai_text and pd.notna(row.get('snippet')): ai_text = row['snippet']
                if ai_text:
                    existing_ai = db.session.query(ResultAi).filter_by(study_id=study.id, query_id=query_id, engine_text=engine_str, wave=wave_no).first()
                    if not existing_ai:
                        # the extension's text keeps its layout; own texts may use Markdown
                        formatted_html = format_ai_text_to_html(ai_text) if is_zip else own_text_html(ai_text)
                        new_ai = ResultAi(study_id=study.id, query_id=query_id, answer=ai_text, answer_html=formatted_html, created_at=datetime.now(), result_type_text=res_type, engine_text=engine_str, device=row_device, wave=wave_no)
                        db.session.add(new_ai)
                        db.session.flush()
                        ai_parent_cache[f"{query_id}_{engine_str}"] = new_ai.id
                        ai_added += 1
                    elif ' '.join(str(existing_ai.answer or '').split()) == ' '.join(str(ai_text).split()):
                        ai_parent_cache[f"{query_id}_{engine_str}"] = existing_ai.id      # the same answer again
                    else:
                        # another answer than the one in this wave (another collection): its sources and segments
                        # must not be added to the answer that is there (before, the waves got mixed)
                        ai_parent_cache[f"{query_id}_{engine_str}"] = None
                        ai_conflicts += 1

            elif 'ai' in res_type and 'source' in res_type:
                url = web_address(row['url'])
                title = row['title'] if pd.notna(row['title']) else ""
                parent_ai_id = ai_parent_cache.get(f"{query_id}_{engine_str}")
                source_type_val = str(row['source_type']).lower().strip() if 'source_type' in df.columns and pd.notna(row['source_type']) else 'carousel'
                if url and parent_ai_id:
                    existing_src = db.session.query(ResultAiSource).filter_by(study_id=study.id, result_ai_id=parent_ai_id, url=url).first()
                    if not existing_src:
                        main_domain = get_main_domain(url)
                        new_ai_source = ResultAiSource(
                            study_id=study.id, query_id=query_id, result_ai_id=parent_ai_id, 
                            url=url, title=title, main=main_domain, created_at=datetime.now(), 
                            progress=0, counter=0, result_type_text=res_type, engine_text=engine_str,
                            source_type=source_type_val, device=row_device, wave=wave_no
                        )
                        db.session.add(new_ai_source)
                        db.session.flush() 
                        ai_sources_added += 1
                        
            elif 'ai' in res_type and 'segment' in res_type:
                segment_text = str(row['snippet']) if pd.notna(row['snippet']) else ""
                cited_urls_raw = str(row['url']) if pd.notna(row['url']) else ""
                position = int(row['rank']) if pd.notna(row['rank']) else 0
                
                parent_ai_id = ai_parent_cache.get(f"{query_id}_{engine_str}")
                
                if segment_text and parent_ai_id:
                    existing_seg = db.session.query(ResultAiSegment).filter_by(result_ai_id=parent_ai_id, position=position).first()
                    if not existing_seg:
                        new_segment = ResultAiSegment(
                            result_ai_id=parent_ai_id,
                            text=segment_text,
                            position=position
                        )
                        
                        if cited_urls_raw:
                            urls = [u.strip() for u in cited_urls_raw.split('|') if u.strip()]
                            for u in urls:
                                source = db.session.query(ResultAiSource).filter_by(result_ai_id=parent_ai_id, url=u).first()
                                if source:
                                    new_segment.sources.append(source)
                        
                        db.session.add(new_segment)
                        segments_added += 1                        

            elif res_type == 'chatbot':
                # own chatbot answers; several rows with "turn" 1, 2, ... (and the "prompt" of each turn) form a dialogue
                answer_text = str(row['ai_full_text']) if 'ai_full_text' in df.columns and pd.notna(row['ai_full_text']) else ''
                if answer_text.strip():
                    turn = int(row['turn']) if 'turn' in df.columns and pd.notna(row['turn']) else 1
                    prompt = str(row['prompt']).strip() if 'prompt' in df.columns and pd.notna(row['prompt']) else ''
                    if not prompt and turn == 1:
                        prompt = str(query_text)
                    dialogues.setdefault((query_id, engine_str, str(query_text)), []).append((turn, prompt, answer_text))

            elif res_type == 'image':
                img_url = str(row['image_url']) if 'image_url' in df.columns and pd.notna(row['image_url']) else ""
                src_url = str(row['url']) if pd.notna(row['url']) else ""
                title = str(row['title']) if pd.notna(row['title']) else ""
                snippet = str(row['snippet']) if pd.notna(row['snippet']) else ""
                rank = int(row['rank']) if pd.notna(row['rank']) else 0
                
                if img_url:
                    existing_img = db.session.query(ResultImage).filter_by(
                        study_id=study.id, query_id=query_id, image_url=img_url, engine_text=engine_str, wave=wave_no
                    ).first()
                    if not existing_img:
                        new_img = ResultImage(
                            study_id=study.id, query_id=query_id, source_url=src_url,
                            image_url=img_url, title=title, source_name=snippet,
                            position=rank, created_at=datetime.now(),
                            result_type_text=res_type, engine_text=engine_str, wave=wave_no
                        )
                        db.session.add(new_img)
                        db.session.flush()
                        images_added += 1

        for (query_id, engine_str, query_text), turns in dialogues.items():
            if db.session.query(ResultChatbot.id).filter_by(study_id=study.id, query_id=query_id, engine_text=engine_str, wave=wave_no).first():
                continue
            turns.sort(key=lambda t: t[0])
            plain = '\n\n'.join((f'> {p}\n\n' if p else '') + a for _, p, a in turns)
            db.session.add(ResultChatbot(study_id=study.id, query_id=query_id, answer=plain,
                                         answer_html=dialogue_html(turns, query_text), created_at=datetime.now(),
                                         result_type_text='chatbot', engine_text=engine_str, wave=wave_no))
            chatbot_added += 1

        if progress:
            progress(total_rows, total_rows)
        db.session.commit()
        hint = None
        if zip_ref:
            from ..utils.extension import collection_of_upload, outdated_hint, remember_collection, version_of_upload
            hint = outdated_hint(version_of_upload(zip_ref))
            collection = collection_of_upload(zip_ref)
            remember_collection(study, collection)
            from ..utils.waves import collected_at_of
            ensure_wave(study, wave_no, collected_at_of(collection))
            db.session.commit()
            zip_ref.close()
        parts = [(results_added, 'organic results'), (ai_added, 'AI Overviews'), (chatbot_added, 'chatbot answers'),
                 (ai_sources_added, 'AI sources'),
                 (segments_added, 'AI segments'), (images_added, 'images')]
        added = ', '.join(f'{n} {label}' for n, label in parts if n)
        in_wave = f" into wave {wave_no}" if wave_no > 1 else ""
        message = (f"Import complete: {added} imported{in_wave}." if added
                   else f"Import complete: nothing new (these results were already in {'wave ' + str(wave_no) if wave_no > 1 else 'the study'}).")
        if ai_conflicts:
            message += (f" {ai_conflicts} AI answer(s) differ from those already in {'wave ' + str(wave_no) if wave_no > 1 else 'the study'} "
                        f"and were left out with their sources: a new collection of the same search queries belongs into a new wave.")
        return True, message + (' ' + hint if hint else '')
    except Exception as e:
        db.session.rollback()
        if zip_ref: zip_ref.close()
        current_app.logger.exception('Import of results into study %s failed', study_id)
        return False, ("the file could not be processed. Please check that it is a ZIP or CSV file exported by "
                       "the RAT browser extension and was not changed in Excel. (Details are in the log.)")

# --- ROUTES ---

@app.route('/study/download_template/manual_results')
@login_required
def download_manual_template():
    si = StringIO()
    cw = csv.writer(si)
    cw.writerow(OWN_DATA_COLUMNS)
    for row in OWN_DATA_EXAMPLES:
        cw.writerow(row)
    output_string = si.getvalue()
    si.close()
    return Response(output_string.encode('utf-8'), mimetype="text/csv", headers={"Content-disposition": "attachment; filename=rat_results_template.csv"})

OWN_DATA_COLUMNS = ['query', 'engine', 'country', 'lang', 'page', 'type', 'rank', 'title', 'url', 'snippet',
                    'ai_full_text', 'source_type', 'image_url', 'turn', 'prompt']
OWN_DATA_EXAMPLES = [
    ['how does photosynthesis work', 'own', 'us', 'en', 1, 'organic', 1, 'Photosynthesis - Wikipedia',
     'https://en.wikipedia.org/wiki/Photosynthesis', 'Encyclopedia article on photosynthesis.', '', '', '', '', ''],
    ['how does photosynthesis work', 'own', 'us', 'en', 1, 'ai_overview', '', '', '', '',
     '**Photosynthesis** turns light energy into chemical energy.\n\nIt has two stages:\n\n- the light-dependent '
     'reactions\n- the Calvin cycle', '', '', '', ''],
    ['how does photosynthesis work', 'own', 'us', 'en', 1, 'ai_source', 1, 'Photosynthesis - Wikipedia',
     'https://en.wikipedia.org/wiki/Photosynthesis', '', '', 'inline', '', '', ''],
    ['plan a weekend in Rome', 'chatbot-a', 'us', 'en', 1, 'chatbot', '', '', '', '',
     'Day 1: the Colosseum and the Forum. Day 2: the Vatican Museums and St. Peter\'s Basilica.', '', '', 1,
     'Plan a weekend in Rome for me.'],
    ['plan a weekend in Rome', 'chatbot-a', 'us', 'en', 1, 'chatbot', '', '', '', '',
     'Then swap the museums for a walk through Trastevere and a picnic in the Villa Borghese gardens.', '', '',
     2, 'I do not like museums. What else?'],
    ['photosynthesis', 'own', 'us', 'en', 1, 'image', 1, 'Leaf in sunlight', 'https://example.org/article',
     'example.org', '', '', 'https://example.org/leaf.jpg', '', ''],
]
OWN_DATA_HELP = [
    ('query', 'required', 'The search query (or the topic of a chatbot dialogue). Participants see it.'),
    ('engine', 'required', 'Where the result comes from, e.g. own, google, chatgpt. Shown in the export, marked "(own data)".'),
    ('country', 'required', 'Two letters, e.g. us, de. Use xx if it does not matter.'),
    ('lang', 'required', 'Two letters, e.g. en, de. Use xx if it does not matter.'),
    ('page', 'optional', 'Result page number, usually 1.'),
    ('type', 'required', 'organic = web page; ai_overview = AI answer of a search engine (text in ai_full_text); '
                         'ai_source = page cited by the AI answer of the same query; chatbot = chatbot answer (text in '
                         'ai_full_text); image = image result (with image_url).'),
    ('rank', 'organic, ai_source, image', 'Position in the result list (1 = first).'),
    ('title', 'organic, ai_source, image', 'Title of the result.'),
    ('url', 'organic, ai_source', 'Web address. RAT saves the page (not in Live Link mode).'),
    ('snippet', 'optional', 'Short text under the title (organic); source name (image).'),
    ('ai_full_text', 'ai_overview, chatbot', 'The answer. Markdown works: **bold**, lists with "- ", links [text](https://...). '
                                             'Line breaks are kept.'),
    ('source_type', 'optional', 'For ai_source: inline (cited in the text) or carousel (shown next to the answer).'),
    ('image_url', 'image', 'Web address of the image file.'),
    ('turn', 'optional', 'Chatbot dialogues: 1, 2, 3 ... Rows with the same query and engine form one dialogue that '
                         'participants rate as a whole.'),
    ('prompt', 'optional', 'Chatbot dialogues: what was asked in this turn. Empty in turn 1 = the query.'),
]


@app.route('/study/download_template/own_data.xlsx')
@login_required
def download_own_data_excel():
    """Excel template for own data: sheet "results" (with examples) and sheet "How to fill in"."""
    out = BytesIO()
    import xlsxwriter
    book = xlsxwriter.Workbook(out, {'in_memory': True})
    bold = book.add_format({'bold': True, 'bg_color': '#e9ecef'})
    wrap = book.add_format({'text_wrap': True, 'valign': 'top'})
    sheet = book.add_worksheet('results')
    sheet.write_row(0, 0, OWN_DATA_COLUMNS, bold)
    for i, row in enumerate(OWN_DATA_EXAMPLES, start=1):
        sheet.write_row(i, 0, row, wrap)
    sheet.set_column(0, 0, 28)
    sheet.set_column(1, 9, 14)
    sheet.set_column(10, 10, 50)
    sheet.set_column(14, 14, 30)
    sheet.freeze_panes(1, 0)
    info = book.add_worksheet('How to fill in')
    info.write_row(0, 0, ['Column', 'Needed for', 'What to enter'], bold)
    for i, row in enumerate(OWN_DATA_HELP, start=1):
        info.write_row(i, 0, row, wrap)
    n = len(OWN_DATA_HELP) + 2
    for j, line in enumerate([
            'One row per result. Delete the example rows and fill in your own; keep the first row (column names).',
            'Upload the file on the study page under Data Collection & Upload. Check the preview, then confirm.',
            'Everything from this file is marked "(own data)" in the export and in the methods record.',
            'Showing your own texts as real AI answers or search results is deception: describe it in your ethics '
            'application, debrief participants at the end and in your methods section.']):
        info.write(n + j, 0, line)
    info.set_column(0, 0, 16)
    info.set_column(1, 1, 24)
    info.set_column(2, 2, 100, wrap)
    book.close()
    return Response(out.getvalue(), mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-disposition': 'attachment; filename=rat_own_data_template.xlsx'})


@app.route('/study/download_template/<template_type>')
@login_required
def download_template(template_type):
    if template_type == 'manual_results': return download_manual_template()
    si = StringIO()
    cw = csv.writer(si)
    if template_type == 'urls': cw.writerow(['url'])
    elif template_type == 'queries': cw.writerow(['query'])
    output_string = si.getvalue()
    si.close()
    return Response(output_string.encode('utf-8'), mimetype="text/csv", headers={"Content-disposition": f"attachment; filename={template_type}_template.csv"})

#
# Upload of extension results: one or several files (large studies come as several ZIP files).
#   1. upload: the files go into a batch folder UPLOAD_FOLDER/<batch>/ (32 hex characters), which is
#      remembered in the session for this study. With JavaScript the page sends one file per request
#      (nginx allows 1 GB and 300 s per request); without, all files come in one request.
#   2. preview of all files of the batch
#   3. confirm: every file is imported on its own (with JavaScript one file per request again), then
#      the batch folder is removed. Only the batch of this session and study is ever read or deleted.
#
BATCH_RE = re.compile(r'^[0-9a-f]{32}$')
RESULT_EXTENSIONS = ('.zip', '.csv', '.xlsx')   # ZIP from the extension, or own data (CSV or Excel)


def _is_fetch():
    return request.headers.get('X-Requested-With') == 'fetch'


def _pending_batch(study_id):
    batch = session.get('pending_uploads', {}).get(str(study_id))
    return batch if isinstance(batch, str) and BATCH_RE.match(batch) else None


def _set_pending_batch(study_id, batch):
    pending = dict(session.get('pending_uploads', {}))
    if batch:
        pending[str(study_id)] = batch
    else:
        pending.pop(str(study_id), None)
    session['pending_uploads'] = pending


def _batch_dir(batch):
    return os.path.join(UPLOAD_FOLDER, batch)


def _batch_files(batch):
    """Stored file names of a batch in upload order ('01_<name>', '02_<name>', ...)."""
    folder = _batch_dir(batch)
    if not os.path.isdir(folder):
        return []
    return sorted(n for n in os.listdir(folder) if os.path.isfile(os.path.join(folder, n)))


def _original_name(stored):
    return stored.split('_', 1)[1] if '_' in stored else stored


def _progress_file(batch, stored):
    """Where the import of one file of a batch notes how far it is (in a sub folder: not a file of the batch)."""
    return os.path.join(_batch_dir(batch), '.progress', secure_filename(stored) + '.json')


def _progress_writer(batch, stored, every=0.5):
    """progress(done, total) for process_upload_file: writes the numbers at most every ``every`` seconds."""
    path = _progress_file(batch, stored)
    last = [0.0]

    def report(done, total):
        now = time.time()
        if done < total and now - last[0] < every:
            return
        last[0] = now
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path + '.tmp', 'w') as f:
                json.dump({'done': int(done), 'total': int(total)}, f)
            os.replace(path + '.tmp', path)
        except OSError:
            pass            # only the progress bar misses a step
    return report


def _remove_old_batches(max_age_hours=24):
    """Batches that were uploaded but never confirmed (preview left with Cancel)."""
    import shutil
    limit = time.time() - max_age_hours * 3600
    for name in os.listdir(UPLOAD_FOLDER):
        path = os.path.join(UPLOAD_FOLDER, name)
        if BATCH_RE.match(name) and os.path.isdir(path) and os.path.getmtime(path) < limit:
            shutil.rmtree(path, ignore_errors=True)


def _read_results_frame(path):
    if path.lower().endswith('.zip'):
        with zipfile.ZipFile(path, 'r') as z:
            if 'rat_results.csv' not in z.namelist():
                return None
            with z.open('rat_results.csv') as f:
                return pd.read_csv(f)
    return read_own_table(path)


@app.route('/study/<id>/upload_results', methods=['POST'])
@login_required
@study_access_required()
def upload_study_results(id):
    study = Study.query.get_or_404(id)
    form = UploadResultsForm()
    files = [f for f in request.files.getlist('results_file') if f and f.filename]
    bad = [f.filename for f in files if not f.filename.lower().endswith(RESULT_EXTENSIONS)]
    if bad:
        message = 'ZIP, Excel or CSV files only: ' + ', '.join(bad)
        if _is_fetch():
            return jsonify({'ok': False, 'error': message}), 400
        flash(message, 'danger')
        return redirect(url_for('study', id=id))
    if not form.validate_on_submit() or not files:
        if _is_fetch():
            return jsonify({'ok': False, 'error': 'No file or the form has expired; reload the page.'}), 400
        flash('Please choose the file(s) the extension created.', 'warning')
        return redirect(url_for('study', id=id))

    # with JavaScript the 2nd, 3rd ... file is added to the batch of the first one
    batch = request.form.get('batch') or ''
    if not (batch and BATCH_RE.match(batch) and batch == _pending_batch(study.id) and os.path.isdir(_batch_dir(batch))):
        _remove_old_batches()
        batch = uuid.uuid4().hex
        os.makedirs(_batch_dir(batch))
        _set_pending_batch(study.id, batch)
    number = len(_batch_files(batch))
    for f in sorted(files, key=lambda f: f.filename):
        number += 1
        f.save(os.path.join(_batch_dir(batch), f"{number:02d}_{secure_filename(f.filename) or 'upload.zip'}"))
    if _is_fetch():
        return jsonify({'ok': True, 'batch': batch,
                        'preview': url_for('preview_study_upload', id=study.id, batch=batch)})
    return redirect(url_for('preview_study_upload', id=study.id, batch=batch))


@app.route('/study/<id>/upload_results/<batch>')
@login_required
@study_access_required()
def preview_study_upload(id, batch):
    study = Study.query.get_or_404(id)
    if batch != _pending_batch(study.id) or not _batch_files(batch):
        flash('Session expired. Please upload again.', 'warning')
        return redirect(url_for('study', id=id))
    stored = _batch_files(batch)
    frames, unreadable = [], []
    for name in stored:
        try:
            df = _read_results_frame(os.path.join(_batch_dir(batch), name))
        except Exception as e:
            df, err = None, str(e).splitlines()[0][:200]
        else:
            err = 'rat_results.csv not found in the ZIP'
        if df is None:
            unreadable.append(f'{_original_name(name)}: {err}')
        else:
            frames.append(df)
    if not frames:
        flash('The file(s) could not be read. ' + ' '.join(unreadable), 'danger')
        return redirect(url_for('study', id=id))
    df = pd.concat(frames, ignore_index=True)
    if 'url' in df.columns and 'query' not in df.columns:
        df['type'] = 'organic'
        df['rank'] = df.index + 1

    preview_rows = []
    if 'type' in df.columns:
        types = df['type'].astype(str)
        preview_rows.extend(df[types.str.lower() == 'organic'].head(5).to_dict(orient='records'))
        preview_rows.extend(df[types.str.contains('ai_overview', case=False, na=False)].head(3).to_dict(orient='records'))
        preview_rows.extend(df[types.str.contains('ai_source', case=False, na=False)].head(3).to_dict(orient='records'))
        preview_rows.extend(df[types.str.lower() == 'chatbot'].head(4).to_dict(orient='records'))
        preview_rows.extend(df[types.str.lower() == 'image'].head(3).to_dict(orient='records'))
    else:
        preview_rows = df.head(10).to_dict(orient='records')

    # plain summary for the preview: search queries and results per type
    summary = []
    if 'query' in df.columns:
        summary.append((int(df['query'].nunique()), 'search queries'))
    if 'type' in df.columns:
        t = df['type'].astype(str).str.lower()
        for label, mask in [('organic results', t == 'organic'),
                            ('AI Overviews', t.str.contains('ai') & t.str.contains('overview')),
                            ('AI sources', t.str.contains('ai') & t.str.contains('source')),
                            ('AI segments', t.str.contains('ai') & t.str.contains('segment')),
                            ('images', t == 'image')]:
            if int(mask.sum()):
                summary.append((int(mask.sum()), label))
        chat = df[t == 'chatbot']
        if len(chat):                                       # a dialogue (several turns) is one answer
            keys = [c for c in ('query', 'engine') if c in chat.columns]
            n = int(chat.drop_duplicates(subset=keys).shape[0]) if keys else len(chat)
            summary.append((n, 'chatbot answers' + (f' ({len(chat)} turns)' if len(chat) > n else '')))
    for row in preview_rows:                               # 1.0 -> 1
        for k, v in list(row.items()):
            if isinstance(v, float):
                row[k] = '' if v != v else (int(v) if v.is_integer() else v)

    # waves: a file whose results are mostly in the current wave already is a new collection of the same queries
    from ..utils.waves import NEW_WAVE_OVERLAP, current_wave, file_overlap, has_results
    wave_choice = None
    if has_results(study):
        current = current_wave(study)
        is_zip = any(n.lower().endswith('.zip') for n in stored)
        hits, total = file_overlap(study, df, is_zip, current)
        wave_choice = {'current': current, 'new': current + 1, 'hits': hits, 'total': total,
                       'suggest_new': bool(total) and hits / total >= NEW_WAVE_OVERLAP}

    confirm_form = ConfirmUploadForm()
    confirm_form.filename.data = batch
    return render_template('studies/preview_import.html', study=study, preview_rows=preview_rows,
                           columns=df.columns.tolist(), row_count=len(df), confirm_form=confirm_form,
                           files=[(n, _original_name(n)) for n in stored], unreadable=unreadable, batch=batch,
                           summary=summary, wave_choice=wave_choice)


def _import_summary(results):
    """Flash text for the import of several files: [(original name, success, message)]."""
    ok = [r for r in results if r[1]]
    lines = [f'{len(ok)} of {len(results)} file(s) imported.']
    lines += [f'{name}: {message}' for name, success, message in results]
    return ' '.join(lines)


@app.route('/study/<id>/confirm_upload', methods=['POST'])
@login_required
@study_access_required()
def confirm_study_upload(id):
    study = Study.query.get_or_404(id)
    form = ConfirmUploadForm()
    batch = form.filename.data if form.validate_on_submit() else None
    # The batch comes back from the browser: accept only the batch uploaded for this study in this session.
    if not batch or batch != _pending_batch(study.id) or not os.path.isdir(_batch_dir(batch)):
        if _is_fetch():
            return jsonify({'ok': False, 'error': 'Session expired. Please upload again.',
                            'redirect': url_for('study', id=id)}), 400
        flash('Session expired. Please upload again.', 'warning')
        return redirect(url_for('study', id=id))
    import shutil

    from ..utils.waves import current_wave
    try:
        wave = int(request.form.get('wave') or 0)
    except ValueError:
        wave = 0
    wave = wave if 1 <= wave <= current_wave(study) + 1 else None      # the current wave or a new one

    def import_file(stored):
        path = os.path.join(_batch_dir(batch), stored)
        report = _progress_writer(batch, stored)
        success, message = process_upload_file(id, path, wave, progress=report)
        try:
            os.remove(path)
        except OSError:
            pass
        return success, message

    def finish(results):
        shutil.rmtree(_batch_dir(batch), ignore_errors=True)
        _set_pending_batch(study.id, None)
        if any(success for _, success, _ in results):
            check_and_update_status(study)
            db.session.add(AnalyticsEvent(event_type='data_upload', user_id=current_user.id, study_id=study.id))
            db.session.commit()
            # a very large upload: warn if the backend cannot save all pages before they are given up
            from ..utils.save_capacity import save_estimate, warning_text
            try:
                capacity_warning = warning_text(save_estimate(study))
            except Exception:
                current_app.logger.exception('Estimate for saving the pages failed')
                capacity_warning = None
            if capacity_warning:
                flash(capacity_warning, 'warning')
        if len(results) == 1:
            _, success, message = results[0]
            flash(message if success else f'Import failed: {message}', 'success' if success else 'danger')
        elif results:
            flash(_import_summary(results), 'success' if all(r[1] for r in results) else 'warning')

    if _is_fetch():
        # one file per request; the last request (finish=1) brings the results and cleans up
        if request.form.get('finish'):
            try:
                raw = json.loads(request.form.get('results') or '[]')
                results = [(str(r['name'])[:200], bool(r['ok']), str(r['message'])[:500]) for r in raw][:500]
            except (ValueError, KeyError, TypeError):
                results = []
            finish(results)
            return jsonify({'ok': True, 'redirect': url_for('study', id=id)})
        stored = request.form.get('file') or ''
        if stored not in _batch_files(batch):
            return jsonify({'ok': False, 'message': 'file not found (already imported?)'})
        success, message = import_file(stored)
        return jsonify({'ok': success, 'message': message})

    results = []
    for stored in _batch_files(batch):
        success, message = import_file(stored)
        results.append((_original_name(stored), success, message))
    finish(results)
    return redirect(url_for('study', id=id))


@app.route('/study/<id>/import_progress')
@login_required
@study_access_required()
def study_import_progress(id):
    """How far the import of one file of the pending batch is (polled by the import page every second)."""
    batch = _pending_batch(id)
    stored = request.args.get('file') or ''
    if not batch or not stored:
        return jsonify({'done': 0, 'total': 0})
    try:
        with open(_progress_file(batch, stored)) as f:
            data = json.load(f)
        return jsonify({'done': int(data.get('done', 0)), 'total': int(data.get('total', 0))})
    except (OSError, ValueError, TypeError, AttributeError):
        return jsonify({'done': 0, 'total': 0})          # not started yet (the file is still being read)


@app.route('/study/preview_csv', methods=['POST'])
@login_required
def preview_csv():
    if 'file' not in request.files: return jsonify({'success': False}), 400
    return jsonify({'success': True}) 

@app.route('/study/<int:id>/progress')
@login_required
@study_access_required()
def study_progress(id):
    """
    Progress numbers for the study page (polled by the page while collection or classification runs;
    the page stops polling once both are finished).
    """
    study = Study.query.get_or_404(id)
    status, progress_percent = check_and_update_status(study)

    from ..utils.collection import classification_progress, study_counts
    n = study_counts(study)
    has_classifiers = bool(study.classifier)
    clf = classification_progress(study, n)
    if clf is None:
        clf_progress_percent = 0
    elif clf['expected'] > 0:
        clf_progress_percent = clf['percent']
    else:
        clf_progress_percent = 0 if progress_percent < 100 else 100

    from ..utils.collection import failed_sites, pages_in_work
    in_work, in_work_minutes = pages_in_work(study)
    # pages saved as HTML only (no screenshot): classifiers use their HTML, but participants assess screenshots
    # only, so in a study with an assessment they count as not saved
    from ..utils.collection import needed_page_types
    from ..utils.recapture import html_only_count
    assessed = needed_page_types(study, for_assessment_only=True)
    html_only = html_only_count(study.id, only=assessed) if assessed else 0
    failed_count = n['failed_organic'] + n['failed_ai_source'] + n['failed_image'] + html_only
    failed = failed_sites(study, html_only=bool(html_only)) if failed_count else ([], 0)
    from ..utils.collection import save_deadline
    deadline = save_deadline(study)
    open_pages = deadline[1] if deadline else 0          # pages not saved or given up yet
    return jsonify({
        'status': status,
        'progress_percent': progress_percent,
        'in_work': in_work,
        'in_work_minutes': in_work_minutes,
        'has_classifiers': has_classifiers,
        'clf_progress_percent': clf_progress_percent,
        'results': n['organic'],
        'results_ai': n['ai'],
        'results_chatbot': n['chatbot'],
        'results_serp': n['serp_files'],
        'ai_source_count': n['ai_source'],
        'results_image': n['image'],
        'failed_scrape_count': failed_count,
        'failed_sites': failed[0],
        'failed_sites_more': failed[1],
        'expired_count': n['expired'],
        'html_only_count': html_only,
        'open_pages': open_pages,
    })

@app.route('/studies', methods=['GET', 'POST'])
@login_required
def studies():
    # The list of all studies is for super admins only.
    if not is_super_admin():
        abort(403)
    page = request.args.get('page', 1, type=int)
    pagination = db.session.query(Study).order_by(Study.id.desc()).paginate(page=page, per_page=10)
    return render_template('studies/studies.html', pagination=pagination)

@app.route('/study/<id>', methods=['GET'])
@login_required
@study_access_required()
def study(id):
    study = Study.query.get_or_404(id)
    status, progress_percent = check_and_update_status(study)
    
    results = db.session.query(Result).filter(Result.study_id == id).count()
    results_ai = db.session.query(ResultAi).where(ResultAi.study_id == id).count()
    results_chatbot = db.session.query(ResultChatbot).where(ResultChatbot.study_id == id).count()
    results_serp = db.session.query(Serp).filter(Serp.study_id == id, Serp.file_path.isnot(None)).count()    
    ai_source_count = db.session.query(ResultAiSource.id).filter(ResultAiSource.study_id == id).count()
    results_image = db.session.query(ResultImage).filter_by(study_id=id).count()

    recent_queries = db.session.query(Query).filter_by(study_id=id).order_by(Query.id.asc()).limit(5).all()
    total_queries = db.session.query(Query).filter_by(study_id=id).count()

    engine_rows = db.session.query(Serp.engine_text).filter(Serp.study_id == id, Serp.engine_text.isnot(None)).distinct().all()
    imported_engines = []
    for row in engine_rows:
        parts = row[0].split('_')
        if len(parts) >= 3:
            imported_engines.append(f"{parts[0].capitalize()} ({parts[1].upper()} / {parts[2].upper()})")
        else:
            imported_engines.append(row[0].replace('_', ' ').title())


    answers = Answer.query.filter(Answer.study == study, Answer.status != 0).count()
    max_answers = Answer.query.filter(Answer.study == study).count()
    a_pct = round(answers / max_answers * 100) if max_answers != 0 else 0

    upload_form = UploadResultsForm()
    settings_form = StudySettingsForm(obj=study)
    
    available_types = set()
    for model in [Result, ResultAi, ResultChatbot, Serp, ResultAiSource, ResultImage]:
        for r in db.session.query(model.result_type_text).filter_by(study_id=id).distinct():
            if r[0]: 
                available_types.add(r[0])
    if db.session.query(Serp.id).filter_by(study_id=id).first(): 
        available_types.add('serp')

    type_labels = {
        'serp': 'SERP (Search Engine Result Page)',
        'organic': 'Organic Results (Standard Links)',
        'ai_overview': 'AI Overview (Generative AI Answer)',
        'chatbot': 'Chatbot Answer',
        'ai_source': 'AI Sources (Citations / Source Links)',
        'image': 'Image Search Results'
    }

    settings_form.classifiers.choices = [(c.id, c.display_name) for c in Classifier.query.filter_by(display=True).all()]
    settings_form.assessment_result_types.choices = [
        (t, type_labels.get(t, t.replace('_', ' ').title())) 
        for t in sorted(list(available_types))
    ]
    settings_form.classifiers.data = [c.id for c in study.classifier]
    
    if study.assessable_result_types_text:
        settings_form.assessment_result_types.data = study.assessable_result_types_text.split(',')

    existing_ranges = RangeStudy.query.filter_by(study=study.id).all()
    if not request.form:
        while len(settings_form.ranges) > 0: settings_form.ranges.pop_entry()
        for r in existing_ranges: 
            settings_form.ranges.append_entry(data={'start_range': r.range_start, 'end_range': r.range_end})
            
    all_classifiers = Classifier.query.options(joinedload(Classifier.resulttypes)).filter_by(display=True).order_by(Classifier.display_name.asc()).all()

    from ..utils.i18n import CATALOGS as participant_text_catalogs, SOURCE_TEXTS as participant_text_sources
    from ..utils.i18n import text_sections
    participant_text_groups = [(page, [participant_text_sources.index(t) for t in texts]) for page, texts in text_sections()]
    from ..utils.readiness import readiness, summary as readiness_summary
    from ..utils.collection import collection_progress, needed_page_types, save_deadline
    has_data = any((results, results_ai, ai_source_count, results_image, results_chatbot, results_serp))
    needed_types = needed_page_types(study)
    assess_pages = collection_progress(study.id, only=needed_page_types(study, for_assessment_only=True))
    if assess_pages.get('failed') is not None and assess_pages.get('pages_total'):
        from ..utils.recapture import html_only_count
        assess_pages['failed'] += html_only_count(study.id, only=needed_page_types(study, for_assessment_only=True))
    ready_items = readiness(study, has_data, progress_percent)
    # the lists of the other scenarios: shown at once when another one is chosen in the menu (before saving)
    from ..utils.readiness import MODES
    saved_mode = study.study_mode or 'unselected'
    ready_variants = []
    for m in MODES:
        items = ready_items if m == saved_mode else readiness(study, has_data, progress_percent, mode=m)
        ready_variants.append((m, items, readiness_summary(study, items, mode=m)))
    deadline = save_deadline(study)
    # how long saving the open pages takes at the backend's speed (only while pages are open)
    from ..utils.save_capacity import save_estimate
    estimate = save_estimate(study) if deadline else None
    return render_template('studies/study.html', study=study, participant_text_sources=participant_text_sources,
                           ready_items=ready_items, ready_summary=readiness_summary(study, ready_items),
                           ready_variants=ready_variants,
                           needed_types=needed_types, assess_pages=assess_pages, save_deadline=deadline, save_estimate=estimate,
                           question_counts=question_counts(study),
                           llm_cut_offs=llm_cut_offs(study),
                           page_retention=study_page_retention(study),
                           screenshot_info=study_screenshot_state(study),
                           save_pages_days=app.config.get('SAVE_PAGES_DAYS', 14), now=datetime.now(),
                           participant_text_catalogs=participant_text_catalogs,
                           participant_text_groups=participant_text_groups,  
                           progress_percent=progress_percent,
                           results=results, results_ai=results_ai, ai_source_count=ai_source_count,
                           results_image=results_image,  
                           results_chatbot=results_chatbot, results_serp=results_serp,
                           device_counts=device_counts(study),
                           recent_queries=recent_queries, total_queries=total_queries, imported_engines=imported_engines,
                           answers=answers, max_answers=max_answers, a_pct=a_pct, 
                           upload_form=upload_form, settings_form=settings_form, base=request.url_root,
                           all_classifiers=all_classifiers)

def _form_error_text(form):
    """Flash text naming the fields that are wrong, e.g. 'Max results per participant: Number must be at least 0.'"""
    parts = []
    for name, errors in form.errors.items():
        if name == 'csrf_token':
            return 'Settings not saved: the page was open too long. Please reload the page and save again.'
        field = getattr(form, name, None)
        label = field.label.text if field is not None and getattr(field, 'label', None) else name.replace('_', ' ').capitalize()
        flat = []
        for e in errors if isinstance(errors, (list, tuple)) else [errors]:
            if isinstance(e, dict):
                flat += [str(v[0] if isinstance(v, list) else v) for v in e.values()]
            else:
                flat.append(str(e))
        parts.append(f"{label}: {' '.join(flat)}")
    return 'Settings not saved. Please correct: ' + ' | '.join(parts) if parts else 'Settings not saved. Please try again.'


def study_page_retention(study):
    """How long the saved pages of the study are kept (None: kept forever), see app/utils/page_retention.py."""
    from ..utils.page_retention import study_state
    try:
        return study_state(study, is_admin=is_super_admin(current_user))
    except Exception:
        app.logger.exception('Retention state of study %s', study.id)
        return None


def study_screenshot_state(study):
    """Removed screenshots of pages only classifiers use (app/utils/page_retention.py), for the study page."""
    from ..utils.page_retention import screenshot_state
    try:
        return screenshot_state(study)
    except Exception:
        app.logger.exception('Screenshot state of study %s', study.id)
        return None


@app.route('/study/<id>/keep-pages', methods=['POST'])
@login_required
@study_access_required()
def extend_page_retention(id):
    """Keep the saved pages STORAGE_RETENTION_MONTHS longer: researchers once, super admins always."""
    from ..utils.page_retention import extend, study_state
    study = db.get_or_404(Study, int(id))
    state = study_state(study, is_admin=is_super_admin(current_user))
    if not state or not state.get('deadline'):
        flash('This study has no saved pages that are removed after a retention period.', 'info')
    elif not state['can_extend']:
        flash('The retention period was already extended once. Export the study with its saved pages, '
              'or ask the RAT administrators.', 'warning')
    else:
        until = extend(study)
        flash(f'The saved pages are now kept until {until:%Y-%m-%d}.', 'success')
    return redirect(url_for('study', id=study.id))


def llm_cut_offs(study):
    """
    LLM tasks: answers per task and how many ran into the answer length limit, by limit:
    {"LLM_<task>": {"answers": n, "cut_off": {"250": n, ...}}}. The study page warns at the task when answers
    ran into the limit that is set now (answers from before a change of the limit do not count).
    """
    from ..models import ClassifierIndicator
    rows = db.session.query(ClassifierIndicator.indicator, ClassifierIndicator.cut_off_at,
                            func.count(ClassifierIndicator.id)) \
        .filter(ClassifierIndicator.study_id == study.id, ClassifierIndicator.indicator.startswith('LLM_', autoescape=True),
                ClassifierIndicator.value != 'in process') \
        .group_by(ClassifierIndicator.indicator, ClassifierIndicator.cut_off_at).all()
    out = {}
    for indicator, limit, n in rows:
        entry = out.setdefault(indicator, {'answers': 0, 'cut_off': {}})
        entry['answers'] += n
        if limit is not None:
            entry['cut_off'][str(limit)] = entry['cut_off'].get(str(limit), 0) + n
    return out


def question_counts(study):
    """Number of questions per set for the study page (main questions, pre- and post-survey)."""
    from ..utils import questions as qs
    return {'main': len(study.questions), 'pre': len(qs.survey_questions(study, 'pre')),
            'post': len(qs.survey_questions(study, 'post'))}


@app.route('/study/<id>/survey/<kind>', methods=['POST'])
@login_required
@study_access_required()
def save_survey(id, kind):
    """
    Save the pre- or post-survey of a study as a JSON text (kept for scripts; the study page uses the shared
    question editor, see views/question.py). Body: {"survey": "<JSON list>", "delete_answered": false}.
    """
    from ..utils import questions as qs
    if kind not in ('pre', 'post'):
        abort(404)
    study = Study.query.get_or_404(id)
    body = request.get_json(silent=True) or {}
    try:
        saved = qs.save_survey(study, kind, qs.from_text(body.get('survey'), kind), bool(body.get('delete_answered')))
    except ValueError as e:
        db.session.rollback()
        return jsonify({'ok': False, 'error': str(e)}), 400
    current_app.logger.info('Study %s: %s-survey saved (%s question(s))', study.id, kind, len(saved))
    return jsonify({'ok': True, 'count': len(saved)})


@app.route('/study/<id>/update_settings', methods=['POST'])
@login_required
@study_access_required()
def update_study_settings(id):
    study = Study.query.get_or_404(id)
    form = StudySettingsForm(request.form)
    
    available_types = set()
    for model in [Result, ResultAi, ResultChatbot, Serp, ResultAiSource, ResultImage]:
        for r in db.session.query(model.result_type_text).filter_by(study_id=id).distinct():
            if r[0]: 
                available_types.add(r[0])
    if db.session.query(Serp.id).filter_by(study_id=id).first(): 
        available_types.add('serp')
            
    type_labels = {
        'serp': 'SERP (Search Engine Result Page)',
        'organic': 'Organic Results (Standard Links)',
        'ai_overview': 'AI Overview (Generative AI Answer)',
        'chatbot': 'Chatbot Answer',
        'ai_source': 'AI Sources (Citations / Source Links)',
        'image': 'Image Search Results'
    }

    form.classifiers.choices = [(c.id, c.display_name) for c in Classifier.query.filter_by(display=True).all()]
    form.assessment_result_types.choices = [
        (t, type_labels.get(t, t.replace('_', ' ').title())) 
        for t in sorted(list(available_types))
    ]

    if form.validate_on_submit():
        # Sections hidden by the chosen workflow scenario are disabled in the browser and not sent; their
        # saved values are kept (before, switching e.g. Hybrid -> Classification wiped the surveys,
        # texts and ranges, and Hybrid -> Human the classifiers and LLM tasks with their API keys).
        sent = set(request.form.getlist('sections_sent'))
        update_design = 'design' in sent or not sent          # not sent at all: page without markers
        update_classifiers = 'classifiers' in sent or not sent
        study.study_mode = request.form.get('study_mode', 'unselected')
        # Live Link mode only in "Human Assessment": classifiers need saved pages. Its switch is hidden in the other
        # scenarios (in classification also not sent, so a new study kept the default "on" and nothing was saved).
        no_live = study.study_mode in ('algorithmic', 'hybrid')
        if no_live:
            study.live_link_mode = False
        key_encryption_failed = False
        keyless_tasks = []
        llm_error = None
        if update_design:
            study.assessable_result_types_text = ",".join(form.assessment_result_types.data) if form.assessment_result_types.data else ""
        
            study.live_link_mode = form.live_link_mode.data and not no_live
        
            if study.live_link_mode:
                study.show_urls = True  
            else:
                study.show_urls = form.show_urls.data 
            
            study.task = request.form.get('task_description', '')
            study.show_ai_sources = form.show_ai_sources.data
            study.assess_failed = form.assess_failed.data

            is_query_limit_active = 'limit_by_query' in request.form
        
            study.group_by_query = is_query_limit_active
            study.limit_by_query = is_query_limit_active
        
            limit_by_query = is_query_limit_active

            limit_search_depth = 'limit_search_depth' in request.form

            if limit_search_depth:
                val_rc = request.form.get('result_count', '').strip()
                try:
                    study.result_count = int(val_rc) if val_rc else None
                except ValueError:
                    study.result_count = None
            else:
                study.result_count = None        
        
            if limit_by_query:
                per_query = (request.form.get('max_items_per_query') or '').strip()
                study.max_items_per_query = int(per_query) if per_query.isdigit() and int(per_query) > 0 else None
                val = request.form.get('max_queries_per_participant', '').strip()
                try:
                    study.max_queries_per_participant = int(val) if val else 0
                except ValueError:
                    study.max_queries_per_participant = 0
            else:
                study.max_queries_per_participant = -1

            study.limit_per_participant = form.limit_per_participant.data
            if study.limit_per_participant:
                study.max_results_per_participant = form.max_results_per_participant.data
            else:
                study.max_results_per_participant = 0
            

            study.global_duplicate_filtering = form.global_duplicate_filtering.data
        
            RangeStudy.query.filter_by(study=study.id).delete()
            for r_data in form.ranges.data:
                if r_data['start_range'] and r_data['end_range']:
                    db.session.add(RangeStudy(study=study.id, range_start=r_data['start_range'], range_end=r_data['end_range']))
                
            study.show_description_after_join = form.show_description_after_join.data
            study.participant_description = form.participant_description.data
            # the pre- and post-survey are saved from the question editor (views/question.py), not here
            study.completion_text = form.completion_text.data
        
        url_warning = None
        if 'panel_completion_url' in request.form:
            url = request.form.get('panel_completion_url', '').strip()
            if url and not re.match(r'^https?://\S+$', url):
                url_warning = 'The completion link was not saved: it must be a web address starting with https:// or http:// (copy it from the panel).'
            else:
                study.panel_completion_url = url or None
        if 'consent_text' in request.form:
            study.consent_text = request.form.get('consent_text', '').strip() or None
        from ..utils.i18n import LANGUAGES, parse_texts
        if 'participant_title' in request.form:
            study.participant_title = (request.form.get('participant_title') or '').strip()[:255] or None
        if request.form.get('participant_language') in LANGUAGES:
            study.participant_language = request.form['participant_language']
        if 'participant_texts' in request.form:
            texts = parse_texts(request.form.get('participant_texts') or '{}')
            study.participant_texts = json.dumps(texts, ensure_ascii=False) if texts else None
        if 'ratings_per_item' in request.form:
            try:
                n = int(request.form.get('ratings_per_item', '').strip() or 0)
            except ValueError:
                n = 0
            study.ratings_per_item = n if n > 0 else None
        if not update_classifiers:
            # the scenario has no classifiers: none of them run, but the LLM tasks (with their keys) stay
            # saved and come back when a scenario with classifiers is chosen again
            study.classifier = []
        if update_classifiers:
            universal_clf = Classifier.query.filter_by(name='universal_llm').first()
            had_llm = bool(universal_clf and universal_clf in study.classifier)
            study.classifier = [Classifier.query.get(cid) for cid in form.classifiers.data]

            try:
                old_tasks = json.loads(study.llm_classifiers_json) if study.llm_classifiers_json else []
            except ValueError:
                old_tasks = []
                current_app.logger.warning('Study %s: stored LLM tasks are not valid JSON; they are replaced', study.id)
            old_names = {t.get('id'): t.get('display_name') for t in old_tasks}

            llm_config_raw = request.form.get('llm_classifiers_json', '').strip()
            tasks = None
            if llm_config_raw:
                try:
                    tasks = json.loads(llm_config_raw)
                    if not isinstance(tasks, list) or not all(isinstance(t, dict) and t.get('id') for t in tasks):
                        raise ValueError('not a list of tasks')
                except ValueError as e:
                    llm_error = str(e)
            else:
                tasks = []

            if tasks is None:
                # keep the saved LLM tasks as they are
                if had_llm and universal_clf not in study.classifier:
                    study.classifier.append(universal_clf)
                current_app.logger.error('Study %s: LLM tasks not saved, invalid configuration: %s', study.id, llm_error)
            else:
                # the placeholder "keep the stored key" is never stored as a key (utils/llm_keys.py)
                from ..utils.llm_keys import merge_task_keys
                keyless_tasks, key_encryption_failed = merge_task_keys(tasks, old_tasks)

                # results of deleted or renamed tasks (column LLM_<name>) are removed - of THIS study only
                new_names = {t.get('id'): t.get('display_name') for t in tasks}
                gone = [f"LLM_{name}" for tid, name in old_names.items()
                        if name and (tid not in new_names or new_names[tid] != name)]
                gone = [g for g in gone if g not in {f"LLM_{n}" for n in new_names.values()}]
                if gone and universal_clf:
                    in_study = or_(
                        ClassifierIndicator.result_id.in_(db.session.query(Result.id).filter(Result.study_id == study.id)),
                        ClassifierIndicator.result_ai_id.in_(db.session.query(ResultAi.id).filter(ResultAi.study_id == study.id)),
                        ClassifierIndicator.result_ai_source_id.in_(
                            db.session.query(ResultAiSource.id).filter(ResultAiSource.study_id == study.id)),
                        ClassifierIndicator.result_image_id.in_(
                            db.session.query(ResultImage.id).filter(ResultImage.study_id == study.id)),
                    )
                    db.session.query(ClassifierIndicator).filter(
                        ClassifierIndicator.classifier_id == universal_clf.id,
                        ClassifierIndicator.indicator.in_(gone), in_study
                    ).delete(synchronize_session=False)

                study.llm_classifiers_json = json.dumps(tasks) if tasks else None
                if universal_clf:
                    if tasks and universal_clf not in study.classifier:
                        study.classifier.append(universal_clf)
                    elif not tasks and universal_clf in study.classifier:
                        study.classifier.remove(universal_clf)

        db.session.commit()
        if url_warning:
            flash(url_warning, 'warning')
        if llm_error:
            flash('The other settings were saved, but the LLM analysis tasks were not changed: their configuration '
                  'could not be read. Please open the LLM task again, check it and save once more.', 'warning')
        else:
            flash('Study settings updated successfully.', 'success')
        if key_encryption_failed:
            flash('The LLM API key could not be saved because LLM_SECRET_KEY is missing in the .env file. '
                  'Add it (with the same value as on the classifier server), restart the app and enter the key again.', 'danger')
        elif keyless_tasks:
            flash('No API key is stored for the LLM task(s) ' + ', '.join(f'"{n}"' for n in keyless_tasks) +
                  ': they cannot run. Open the task, enter the key and save the study settings again.', 'warning')

    else:
        current_app.logger.info('Study %s: settings not saved, invalid input: %s', study.id, form.errors)
        flash(_form_error_text(form), 'danger')
        return redirect(url_for('study', id=id))

    # "Save and continue": the researcher clicked a link (e.g. add a question) with unsaved settings
    nxt = request.form.get('next') or ''
    if nxt.startswith('/') and not nxt.startswith('//') and '\\' not in nxt:
        return redirect(nxt)
    return redirect(url_for('study', id=id))

@app.route('/study/new', methods=['GET'])
@login_required
def new_study():
    # with getting-started help: the setup assistant, unless the researcher prefers to start empty
    # (?start=assistant / ?start=empty choose explicitly)
    start = request.args.get('start')
    if start == 'assistant' or (start != 'empty' and current_user.show_guidance and not current_user.prefers_blank_setup):
        from .setup import assistant_page
        return assistant_page()
    form = StudyForm()
    return render_template('studies/new_study.html', form=form, title="Create new study")

@app.route('/study/new/create/', methods=['POST'])
@login_required
def create_new_study():
    name = request.form.get("name")
    description = request.form.get("description")
    study_id_raw = request.form.get("id", "0")
    try: study_id = int(study_id_raw)
    except: study_id = 0

    if study_id == 0:
        study = Study(name=name, description=description, status=0, created_at=datetime.now(), result_count=None)
        study.users.append(current_user)
        db.session.add(study)
        current_user.prefers_blank_setup = True     # next time "Start empty" again
        db.session.commit()
        flash('Study created.', 'success')
        return redirect(url_for('study', id=study.id))
    else:
        study = get_study_or_403(study_id)
        study.name = name
        study.description = description
        study.updated_at = datetime.now()
        db.session.commit()
        flash('Study updated.', 'success')
        return redirect(url_for('study', id=study.id))

@app.route('/study/<id>/edit', methods=['GET'])
@login_required
@study_access_required()
def edit_study(id):
    study = Study.query.get_or_404(id)
    form = StudyForm(obj=study)
    form.id.data = study.id
    return render_template('studies/new_study.html', form=form, study=study, title=f"Edit study: {study.name}")

@app.route('/study/<id>/delete', methods=['GET', 'POST'])
@login_required
@study_access_required()
def delete_study(id):
    study = Study.query.get_or_404(id)
    form = ConfirmationForm()
    form.submit.label.text = 'Delete study'
    
    if form.validate_on_submit():
        from ..utils.study_deletion import (delete_study_completely, deletion_state, count_study_rows,
                                            start_background_deletion, BACKGROUND_THRESHOLD)
        app_obj = current_app._get_current_object()
        study_name, study_id = study.name, study.id

        # A deletion is already under way (or was interrupted): show it / resume it.
        state = deletion_state(study)
        if state == 'running':
            flash(f'The study "{study_name}" is already being deleted. The dashboard shows the progress.', 'info')
            return redirect(url_for('dashboard'))
        if state in ('stalled', 'failed'):
            db.session.close()
            start_background_deletion(app_obj, db, study_id)
            flash(f'The deletion of "{study_name}" has been resumed. The dashboard shows the progress.', 'info')
            return redirect(url_for('dashboard'))

        # Very large studies would exceed the web server timeout: delete them in the
        # background, in steps, with a progress bar on the dashboard.
        rows = count_study_rows(db.session.connection(), study_id)
        if rows > BACKGROUND_THRESHOLD:
            db.session.close()
            start_background_deletion(app_obj, db, study_id, total_rows=rows)
            flash(f'The study "{study_name}" is very large ({rows:,} data rows) and is being deleted in the '
                  f'background. The dashboard shows the progress; you can keep working meanwhile.', 'info')
            return redirect(url_for('dashboard'))

        # Everything else is deleted directly in this request, in one transaction:
        # on failure nothing is deleted.
        db.session.close()
        try:
            stats = delete_study_completely(current_app._get_current_object(), db, study_id)
        except Exception:
            flash(f'The study "{study_name}" could not be deleted. Nothing was removed; '
                  f'the error has been logged.', 'danger')
            return redirect(url_for('dashboard'))

        details = (f"{stats.get('results', 0)} results, {stats.get('answers', 0)} answers, "
                   f"{stats.get('participants', 0)} participants, {stats.get('files', 0)} files")
        flash(f'The study "{study_name}" has been deleted completely ({details}).', 'success')
        return redirect(url_for('dashboard'))

    counts = {
        'queries': db.session.query(func.count(Query.id)).filter(Query.study_id == study.id).scalar() or 0,
        'results': sum(db.session.query(func.count(m.id)).filter(m.study_id == study.id).scalar() or 0
                       for m in (Result, ResultAi, ResultAiSource, ResultChatbot, ResultImage, Serp)),
        'answers': db.session.query(func.count(Answer.id)).filter(Answer.study_id == study.id, Answer.status == 1).scalar() or 0,
        'participants': len(study.participants),
    }
    return render_template('studies/delete_study.html', form=form, study=study, counts=counts)


@app.route('/study/<int:id>/deletion_status')
@login_required
def study_deletion_status(id):
    """Progress of a background deletion, polled by the dashboard (JSON)."""
    from ..utils.study_deletion import deletion_progress
    study = db.session.get(Study, id)
    if study is not None and not can_access_study(study):
        abort(403)
    return jsonify(deletion_progress(db, id))


@app.route('/study/<id>/close', methods=['POST'])
@login_required
@study_access_required()
def close_study(id):
    """Archive: participants can no longer work on the study; results and export stay available."""
    study = Study.query.get_or_404(id)
    study.status = 4
    db.session.commit()
    flash('Study archived. Participants can no longer open it; you can still view and export everything, '
          'and reopen it on this page.', 'success')
    return redirect(url_for("study", id=id))


@app.route('/study/<id>/copy', methods=['POST'])
@login_required
@study_access_required()
def copy_study_view(id):
    """New study with the same design (app/utils/study_copy.py), owned by the current user."""
    from ..utils.study_copy import copy_study
    study = Study.query.get_or_404(id)
    name = (request.form.get('name') or '').strip()[:200] or f'Copy of {study.name}'
    new = copy_study(study, db.session.get(User, current_user.id), name,
                     with_queries=request.form.get('with_queries') == '1')
    flash(f'"{new.name}" was created with the design of "{study.name}" (settings, texts, surveys, questions'
          f'{", search queries" if request.form.get("with_queries") == "1" else ""}). '
          'It has no results, participants or answers yet.', 'success')
    return redirect(url_for('study', id=new.id))


@app.route('/study/<id>/reopen', methods=['POST'])
@login_required
@study_access_required()
def reopen_study(id):
    """Undo the archiving: the status follows the collection progress again."""
    study = Study.query.get_or_404(id)
    if study.status == 4:
        study.status = 1
        db.session.commit()
        check_and_update_status(study)
        flash('Study reopened. Participants can continue with the invitation link.', 'success')
    return redirect(url_for("study", id=id))

@app.route('/study/download_extension')
@login_required
def download_extension():
    log_file_path = os.path.join(app.root_path, 'extension_downloads.csv')
    file_exists = os.path.isfile(log_file_path)
    
    with open(log_file_path, mode='a', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        if not file_exists:
            writer.writerow(['Timestamp', 'User_ID', 'User_Email'])
        
        writer.writerow([
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            current_user.id,
            current_user.email
        ])

    # --- NEW: Track the Extension Download Event in Database ---
    db.session.add(AnalyticsEvent(event_type='extension_download', user_id=current_user.id))
    db.session.commit()

    extension_path = os.path.join(app.root_path, 'static', 'rat-extension.zip')
    return send_file(extension_path, as_attachment=True)
    
@app.route('/study/test_llm_connection', methods=['POST'])
@login_required
def test_llm_connection():
    # Never log request.data here: it contains the plaintext API key.
    data = request.get_json(silent=True)

    if data is None:
        return jsonify({
            'success': False, 
            'message': 'Data transmission error: Invalid JSON format received from the frontend.'
        }), 400

    base_url = data.get('base_url', '').strip()
    api_key = data.get('api_key', '').strip()
    model = data.get('model', '').strip()
    study_id = data.get('study_id')
    task_id = data.get('task_id')

    # Local in-process models (MLX on macOS / Apple Silicon) run inside the classifier
    # worker, not behind an HTTP endpoint - they cannot be tested from the frontend.
    if base_url.lower().startswith(('mlx://', 'local://')):
        if not model:
            return jsonify({'success': False, 'message': 'Model parameter is required (Hugging Face repo id or local path).'})
        return jsonify({
            'success': True,
            'message': f"Local MLX model '{model}' configured. It will be loaded in-process by the classifier worker (macOS / Apple Silicon with mlx-lm required)."
        })

    if not api_key or api_key == "PLACEHOLDER_EXISTING_KEY":
        # the stored key of the task; it may only be used by researchers of that study
        from ..utils.llm_keys import STATE_MESSAGES, _keyless, key_state
        study = Study.query.get(study_id) if study_id else None
        if study is not None and not can_access_study(study):
            return jsonify({'success': False, 'message': 'Access denied.'}), 403
        try:
            tasks = json.loads(study.llm_classifiers_json) if study and study.llm_classifiers_json else []
        except ValueError:
            tasks = []
        task = next((t for t in tasks if isinstance(t, dict) and t.get('id') == task_id), None)
        if task is None and task_id:
            return jsonify({'success': False, 'message': STATE_MESSAGES['unsaved']})
        state, api_key = key_state(task.get('api_key')) if task else ('missing', None)
        if task and state != 'ok':
            if not _keyless({'base_url': base_url}):
                return jsonify({'success': False, 'message': STATE_MESSAGES[state]})
            api_key = 'ollama'                      # local models need no key; the client needs one

    # LLM_SECRET_KEY is the master key for encrypting stored API keys and must
    # never be sent to an external endpoint, so there is no fallback here.
    if not api_key:
        return jsonify({
            'success': False,
            'message': 'Connection failed: No API key provided for this task.'
        })
    
    if not base_url or not model:
        print("❌ ERROR: Missing required configuration parameters (base_url or model).")
        return jsonify({
            'success': False, 
            'message': 'Connection failed: Base URL and Model parameters are strictly required.'
        })

    try:
        from openai import OpenAI
        
        if not base_url.endswith('/v1'):
            base_url = base_url.rstrip('/') + '/v1'

        print(f"Connecting to Endpoint: {base_url} using Model: {model}")

        client = OpenAI(
            base_url=base_url, 
            api_key=api_key,
            default_headers={
                "HTTP-Referer": "http://localhost:5000",
                "X-Title": "RAT Research Tool"
            }
        )
        
        client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": "Test connection. Reply exactly with: OK"}],
            max_tokens=5,
            temperature=0
        )
        
        print("✅ SUCCESS: LLM connection test passed successfully!")
        return jsonify({
            'success': True, 
            'message': 'Connection successful! The LLM endpoint responded correctly.'
        })

    except Exception as e:
        error_msg = str(e)
        print(f"❌ LLM Connection Test failed with exception: {error_msg}")
        
        low = error_msg.lower()
        if "401" in error_msg:
            user_message = "The API key was not accepted. Please check that it is complete and still valid."
        elif "404" in error_msg:
            user_message = f"The model '{model}' was not found at this address. Check the model name (exactly as the provider writes it) and the API Base URL."
        elif "429" in error_msg or "rate limit" in low:
            user_message = "The provider refuses requests for the moment (too many requests or the free quota is used up). Try again later or check your account."
        elif "402" in error_msg or "insufficient" in low or "quota" in low or "credit" in low:
            user_message = "The provider account has no credit left. Please check billing with the provider."
        elif "connection" in low or "refused" in low or "resolve" in low or "timed out" in low or "timeout" in low:
            user_message = ("No server answers at this address. Check the API Base URL; for a local model, check that "
                            "Ollama is running (and reachable from the RAT server).")
        else:
            user_message = f"The test failed: {error_msg[:200]}"
        
        return jsonify({
            'success': False, 
            'message': user_message
        })