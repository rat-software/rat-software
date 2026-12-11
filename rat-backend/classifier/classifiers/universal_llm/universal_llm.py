"""
Universal LLM Classifier for RAT
Final Release: Fully schema-compatible, optimized batch processing.
Includes robust timeout handling, prompt flexibility, dynamic support for Ollama & Cloud APIs.
Optimized for sequential execution to maximize GPU efficiency.
"""

# Central backend log, see rat-backend/rat_logging.py
import os as _os
import sys as _sys
_RAT_BACKEND = _os.path.abspath(_os.path.join(_os.path.dirname(__file__), "..", "..", ".."))
if _RAT_BACKEND not in _sys.path:
    _sys.path.insert(0, _RAT_BACKEND)
from rat_logging import get_logger as _get_logger
rat_log = _get_logger("classifier.universal_llm")


import bs4
from bs4 import BeautifulSoup
import hashlib
import requests
import openai
from openai import OpenAI
import os
import inspect
import sys
import json
import re

from datetime import datetime, timedelta

currentdir = os.path.dirname(os.path.abspath(inspect.getfile(inspect.currentframe())))
sys.path.append(currentdir + "/libs/")
sys.path.append(currentdir + "/../")

from classifier import *
from local_llm import is_local_base_url, LocalLlmBackend

# Input formats of a task: the visible text of the source (default) or its HTML code, cleaned for the model
INPUT_FORMAT_TEXT = "text"
INPUT_FORMAT_HTML = "html"
INPUT_FORMATS = (INPUT_FORMAT_TEXT, INPUT_FORMAT_HTML)

# Cleaned HTML: what the model needs to see links, images and the structure of the page, without what fills the
# input length and says nothing about the content (the raw HTML of a page is often 100 KB to several MB, and its
# first thousands of characters are the <head> with scripts and styles)
HTML_DROP_TAGS = ("head", "script", "style", "noscript", "svg", "template", "iframe", "canvas", "object", "embed",
                  "link", "meta", "base")
HTML_KEEP_ATTRS = ("href", "rel", "src", "alt", "title", "target")
HTML_KEEP_EMPTY = ("a", "img", "br", "hr", "input", "video", "audio", "source", "picture")


def clean_html(raw_html):
    """
    HTML of the page for an LLM: the <title> and the <body> without scripts, styles, SVG graphics, frames and
    comments; of the attributes only href, rel, src, alt, title and target (links, their rel="nofollow" /
    "sponsored", images); embedded image data (src="data:...") shortened; empty layout elements removed;
    whitespace collapsed.
    """
    soup = BeautifulSoup(raw_html, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    root = soup.body or soup
    for comment in root.find_all(string=lambda t: isinstance(t, bs4.Comment)):
        comment.extract()
    for tag in root.find_all(HTML_DROP_TAGS):
        tag.decompose()
    for tag in [root] + root.find_all(True):
        tag.attrs = {k: v for k, v in tag.attrs.items() if k in HTML_KEEP_ATTRS}
        if str(tag.attrs.get("src", "")).startswith("data:"):
            tag.attrs["src"] = "data:..."
    # empty wrappers (layout <div>s without text, link or image) say nothing about the page
    for tag in reversed(root.find_all(True)):
        if tag.name not in HTML_KEEP_EMPTY and not tag.get_text(strip=True) and not tag.find(HTML_KEEP_EMPTY):
            tag.decompose()
    body = root.decode_contents() if root is soup.body else str(root)
    html = (f"<title>{title}</title>\n" if title else "") + body
    return re.sub(r"\s+", " ", html).strip()


def get_input_format(task):
    """Input format of a task; tasks without (or with an unknown) input_format use the text."""
    input_format = str(task.get('input_format') or INPUT_FORMAT_TEXT).strip().lower()
    return input_format if input_format in INPUT_FORMATS else INPUT_FORMAT_TEXT


def build_user_message(prompt, content, input_format):
    """User message for the LLM: the task prompt followed by the source content."""
    label = "HTML" if input_format == INPUT_FORMAT_HTML else "Text"
    return f"{prompt}\n\n{label}:\n{content}"

class UniversalLlm(Classifier):
    """Universal LLM Classifier for RAT"""
    
    def __init__(self, classifier_id: int = None, db=None, job_server: str = None):
        super().__init__(classifier_id, db, job_server)
        self.cached_configs = {}
        # NOTE: the reset of crashed tasks happens centrally 
        # in classifier_runner.py, to avoid deadlocks.

    def get_study_id(self, result_id):
        """Helper to extract the study_id dynamically based on the parsed composite ID."""
        fk_column, real_id = self.db._parse_id(result_id)
        with self.db.connect_to_db() as conn:
            cur = conn.cursor()
            cur.execute(f"SELECT study FROM {fk_column} WHERE id = %s", (real_id,))
            row = cur.fetchone()
            return row[0] if row else None

    def to_int_id(self, val):
        """Helper function to extract the integer ID from composite keys."""
        if isinstance(val, str) and ':' in val:
            return int(val.split(':')[-1])
        return int(val)

    def classify_results(self, initial_results, helper):
        """
        Overrides the base class method to allow incremental batch processing,
        multiple LLM indicator saves per result, and continuous queue processing.
        """
        results = initial_results
        
        if not results:
            return
            
        self.cached_configs = {} 
        
        # Pre-Load: Fetch existing indicators to avoid redundant API calls (RAM-Check)
        with self.db.connect_to_db() as conn:
            cur = conn.cursor()
            # tasks that failed with a retryable error (and have attempts left) are not done
            cur.execute("""SELECT result, result_ai, result_chatbot, result_ai_source, indicator FROM classifier_indicator
                           WHERE classifier = %s
                             AND NOT (value IN ('error', 'error_api', 'error_timeout', 'error_invalid_json', 'error_empty')
                                      AND COALESCE(retry_count, 0) < %s)""",
                        (self.classifier_id, self.db.max_counter))
            existing_indicators = set()
            for row in cur.fetchall():
                r, rai, rc, ras, ind = row
                if r: existing_indicators.add((f"result:{r}", ind))
                if rai: existing_indicators.add((f"result_ai:{rai}", ind))
                if rc: existing_indicators.add((f"result_chatbot:{rc}", ind))
                if ras: existing_indicators.add((f"result_ai_source:{ras}", ind))
                if r: existing_indicators.add((str(r), ind))

        # group results by study to batch the LLM models
        results_by_study = {}
        for result in results:
            result_id = str(result['id'])
            study_id = self.get_study_id(result_id)
            if not study_id:
                self.db.update_classification_result('error_no_study', result_id, self.classifier_id)
                continue
            
            if study_id not in results_by_study:
                results_by_study[study_id] = []
            results_by_study[study_id].append(result)

        for study_id, study_results in results_by_study.items():
            if study_id not in self.cached_configs:
                config_str = self.db.get_study_llm_config(study_id)
                self.cached_configs[study_id] = json.loads(config_str) if config_str else []
                
            llm_tasks = self.cached_configs[study_id]
            if not llm_tasks:
                for r in study_results:
                    self.db.update_classification_result('error_no_config', str(r['id']), self.classifier_id)
                continue

            for task in llm_tasks:
                if not task.get('active', True):
                    continue
                    
                indicator_name = f"LLM_{task.get('display_name')}"
                model_name = task['model']
                task_display_name = task.get('display_name', 'Unknown Task') 
                
                items_to_process = []
                for result in study_results:
                    result_id = str(result['id'])
                    fk_column, _ = self.db._parse_id(result_id)
                    target_type = task.get('target_type', 'all')
                    
                    if target_type != 'all':
                        if target_type == 'organic' and fk_column != 'result': continue
                        if target_type == 'ai_overview' and fk_column != 'result_ai': continue
                        if target_type == 'ai_source' and fk_column != 'result_ai_source': continue
                        if target_type == 'chatbot' and fk_column != 'result_chatbot': continue

                    if (result_id, indicator_name) in existing_indicators or (str(self.to_int_id(result_id)), indicator_name) in existing_indicators:
                        continue
                        
                    # === atomic lock (safe with several servers) ===
                    if not self.db.lock_llm_indicator(indicator_name, self.classifier_id, result_id, self.job_server):
                        # another server (or process) took this task in the same millisecond
                        continue
                        
                    existing_indicators.add((result_id, indicator_name))
                    items_to_process.append(result)
                    
                if not items_to_process:
                    continue
                # --------------------------------------------------------------------------------------
                
                base_url = task['base_url'].strip()

                # --- LOCAL IN-PROCESS BACKEND (MLX on macOS / Apple Silicon) ---
                is_local = is_local_base_url(base_url)
                local_backend = None
                if is_local:
                    rat_log.info(f"⚙️ Task: '{task_display_name}' | Loading Model: {model_name} (via Local/MLX in-process) for {len(items_to_process)} pending items...")
                    try:
                        local_backend = LocalLlmBackend(model_name)
                    except Exception as e:
                        rat_log.error(f"Local model could not be loaded: {type(e).__name__}: {str(e)[:300]}")
                        # release the claimed items, so they do not hang forever
                        for result in items_to_process:
                            self.insert_indicator(indicator_name, 'error_local_backend', str(result['id']))
                        continue

                base_url = base_url.replace("localhost", "127.0.0.1")
                if not is_local and not base_url.endswith('/v1'):
                    base_url = base_url.rstrip('/') + '/v1'
                is_ollama = not is_local and any(x in base_url.lower() for x in ['localhost', '127.0.0.1', '11434', 'ollama'])
                extra_headers = None if is_ollama else {"HTTP-Referer": "https://rat-software.org", "X-Title": "RAT Universal LLM"}
                
                # --- API KEY DECRYPTION ---
                raw_key = (task.get('api_key') or '').strip()
                api_key = None
                
                if raw_key:
                    if raw_key.startswith('gAAAA'):
                        try:
                            import base64
                            from cryptography.fernet import Fernet
                            from dotenv import load_dotenv, find_dotenv
                            
                            load_dotenv(find_dotenv())
                            
                            master_key = os.environ.get('LLM_SECRET_KEY')
                            
                            if not master_key:
                                rat_log.warning("LLM_SECRET_KEY is missing in the .env of this worker server")
                            else:
                                key_bytes = hashlib.sha256(master_key.encode('utf-8')).digest()
                                fernet_key = base64.urlsafe_b64encode(key_bytes)
                                
                                f = Fernet(fernet_key)
                                api_key = f.decrypt(raw_key.encode('utf-8')).decode('utf-8')
                            
                        except Exception as e:
                            rat_log.warning(f"Standalone worker: decrypting the API key failed: {e}")
                            api_key = raw_key
                    else:
                        api_key = raw_key
                        
                if api_key and api_key.startswith('gAAAA'):
                    rat_log.error("Standalone worker could not decrypt the API key (check LLM_SECRET_KEY)")
                    api_key = "API_KEY_DECRYPTION_FAILED"

                if api_key and api_key.strip() == "PLACEHOLDER_EXISTING_KEY":
                    # an error of the task dialog before 2026-12-11 stored this placeholder instead of the key
                    # (rat-frontend/app/utils/llm_keys.py): the provider would only answer "invalid key"
                    rat_log.error(f"LLM task '{task_display_name}' (study {study_id}) has no API key stored, only "
                                  "the placeholder of an older RAT version: the researchers enter the key again")
                    api_key = None

                if not api_key:
                    api_key = "ollama-dummy-key" if (is_ollama or is_local) else "API_KEY_MISSING"

                client = None
                if not is_local:
                    rat_log.info(f"⚙️ Task: '{task_display_name}' | Loading Model: {model_name} (via {'Local/Ollama' if is_ollama else 'Cloud'}) for {len(items_to_process)} pending items...")
                    client = OpenAI(base_url=base_url, api_key=api_key, default_headers=extra_headers)

                for result in items_to_process:
                    result_id = str(result['id'])

                    # sign of life: the reset leaves the task alone for another 30 minutes; skip it if it was
                    # reset meanwhile and may be another server's now (no second LLM request)
                    if not self.db.start_llm_indicator(indicator_name, self.classifier_id, result_id, self.job_server):
                        rat_log.warning(f"Skipping {result_id} ({task_display_name}): no longer assigned to this server")
                        continue

                    # The same page as another result (e.g. found by two search engines): take over the
                    # other result's answer instead of asking the LLM again, but only a finished one.
                    twin_answer = self.finished_answer_of_twin(result, indicator_name)
                    if twin_answer is not None:
                        self.insert_indicator(indicator_name, twin_answer, result_id)
                        rat_log.info(f"  └ {result_id}: answer of a result with the same page taken over")
                        continue

                    # Source content (clean text or raw HTML, depending on the task)
                    input_format = get_input_format(task)
                    max_context = int(task.get('max_context', 3000))
                    llm_input = self.get_llm_input(result, helper, input_format, max_context)

                    if not llm_input:
                        self.insert_indicator(indicator_name, 'source_failed', result_id)
                        continue

                    # Execute LLM API Call
                    max_tokens = int(task.get('max_tokens', 500))
                    custom_system = task.get('system_prompt', '').strip()
                    # 1. stricter system instruction for stubborn models
                    
                    technical_guardrail = (
                        "You are a strict API data processor. You MUST output ONLY a valid JSON object. "
                        "NO greetings, NO reasoning text outside the JSON, NO markdown formatting. "
                        "Your entire response MUST start with '{' and end with '}'."
                    )

                    if custom_system:
                        final_system_prompt = f"{custom_system}\n\nCRITICAL INSTRUCTION:\n{technical_guardrail}"
                    else:
                        final_system_prompt = technical_guardrail

                    query_text = result.get('query', '')
                    if not query_text:
                        try:
                            query_text = result.get('query_', {}).get('query', '') if isinstance(result.get('query_'), dict) else getattr(result.get('query_'), 'query', '')
                        except:
                            query_text = "General Topic"

                    raw_prompt = task.get('prompt', '')
                    formatted_prompt = raw_prompt.replace('{query}', str(query_text))

                    max_retries = 3
                    final_answer = "error_api"
                    cut_off = False      # an attempt ran into max_tokens (shown on the study page)
                    
                    chat_messages = [
                        {"role": "system", "content": final_system_prompt},
                        {"role": "user", "content": build_user_message(formatted_prompt, llm_input, input_format)}
                    ]

                    for attempt in range(max_retries):
                        if is_local:
                            answer = ""
                            finish_reason = None
                            try:
                                answer, finish_reason = local_backend.chat(chat_messages, max_tokens=max_tokens, temperature=0.1)
                            except Exception as e:
                                rat_log.error(f"   ↳ Local LLM error: {type(e).__name__}: {str(e)[:300]}")
                                answer = "error_api"
                        else:
                            answer, finish_reason = self._call_api(client, model_name, chat_messages, max_tokens, is_ollama)

                        if finish_reason == 'length':
                            cut_off = True

                        if not answer or answer in ["error_api", "error_timeout"]:
                            if not answer:
                                answer = "error_empty"
                                rat_log.info(f"   ↳ Empty answer (finish_reason={finish_reason})")
                            final_answer = answer
                            rat_log.warning(f"Attempt {attempt+1}/{max_retries} failed with {final_answer}. Retrying...")
                            continue

                        # =========================================================
                        # 🛡️ strict JSON validation
                        # =========================================================
                        is_valid = False
                        clean_json_string = ""
                        
                        # 1. ignore everything outside { and }
                        match = re.search(r'\{.*\}', answer, re.DOTALL)

                        if match:
                            json_candidate = match.group(0) # exactly the {...} part
                            try:
                                # 2. is it valid JSON?
                                parsed_dict = json.loads(json_candidate)
                                
                                # 3. is it really an object (no numbers or arrays)?
                                if isinstance(parsed_dict, dict):
                                    # 4. write the JSON anew, so it is always well-formed
                                    clean_json_string = json.dumps(parsed_dict)
                                    is_valid = True
                            except json.JSONDecodeError:
                                pass # JSON syntax error

                        if is_valid:
                            final_answer = clean_json_string
                            break # success (or a final error): leave the retry loop
                        else:
                            # the model answered nonsense (e.g. "1.1" or missing brackets)
                            rat_log.warning(f"[JSON Error] Attempt {attempt+1}/{max_retries} failed. Output invalid (finish_reason={finish_reason}) -> {answer[:50].replace(chr(10), ' ')}...")
                            if finish_reason == 'length':
                                rat_log.info(f"   ↳ Answer was cut off: max_tokens ({max_tokens}) is too small for this model.")
                            final_answer = "error_invalid_json"
                            continue # next API attempt
                    
                    # store in the database (only valid JSON or an error code gets here)
                    self.insert_indicator(indicator_name, final_answer, result_id)
                    self.db.set_indicator_cut_off(indicator_name, self.classifier_id, result_id,
                                                  max_tokens if cut_off else None)
                    rat_log.info(f"  └ {model_name} -> {result_id}: {final_answer[:50]}...")

                if is_local:
                    # unload the model and free the unified memory for the next task
                    local_backend.unload()
                    local_backend = None
                    continue

                # closes the connection right after the 10 items (prevents hanging)
                try:
                    client.close()
                except:
                    pass

                if is_ollama:
                    try:
                        requests.post(base_url.replace('/v1', '/api/generate'), json={"model": model_name, "keep_alive": 0}, timeout=10)
                    except: pass

            # Determine final status for all results in this study batch
            for result in study_results:
                result_id = str(result['id'])
                successful_count = self.db.count_indicators(result_id, self.classifier_id)

                fk_column, _ = self.db._parse_id(result_id)
                expected_tasks = 0
                for task in llm_tasks:
                    if not task.get('active', True):
                        continue
                    tt = task.get('target_type', 'all')
                    if tt == 'all': expected_tasks += 1
                    elif tt == 'organic' and fk_column == 'result': expected_tasks += 1
                    elif tt == 'ai_overview' and fk_column == 'result_ai': expected_tasks += 1
                    elif tt == 'ai_source' and fk_column == 'result_ai_source': expected_tasks += 1
                    elif tt == 'chatbot' and fk_column == 'result_chatbot': expected_tasks += 1

                status = f"Progress: {successful_count}/{expected_tasks}"

                if expected_tasks > 0 and successful_count >= expected_tasks:
                    status = "Finished"
                elif expected_tasks == 0:
                    status = "Finished"

                self.db.update_classification_result(status, result_id, self.classifier_id)

            rat_log.info(f"✅ Batch for Study {study_id} finished!")

    @staticmethod
    def is_finished_answer(value):
        """An answer another result with the same page can take over: not 'in process' and no error
        (errors are tried again). 'source_failed' counts: the page is the same, so its text is missing too."""
        v = str(value or '').strip().lower()
        return bool(v) and v != 'in process' and not v.startswith('error')

    def finished_answer_of_twin(self, result, indicator_name):
        """
        The finished answer of the task ``indicator_name`` for another organic result with the same saved page
        (result_source.source), or None. Twins are often claimed in the same batch: then the other one is still
        'in process' and must not be copied (both would stay 'in process' for good); this result asks the LLM,
        and the twin, processed after it, takes over its answer.
        """
        source_id = result.get('source')
        if not source_id:
            return None
        own_id = str(result['id'])            # composite: an AI source 1615 is not the organic result 1615
        for r_id_dict in self.db.get_results_result_source(source_id):
            raw_r_id = r_id_dict['result'] if isinstance(r_id_dict, dict) else r_id_dict[0]
            if own_id in (f"result:{raw_r_id}", str(raw_r_id)):   # a plain id is an organic result
                continue
            for ind in self.db.get_indicators(f"result:{raw_r_id}"):
                if (ind['indicator'] == indicator_name and ind['classifier'] == self.classifier_id
                        and self.is_finished_answer(ind['value'])):
                    return ind['value']
        return None

    def extract_html(self, result, helper):
        """
        The HTML code of a result for the model, cleaned with clean_html() (links, images and structure;
        no scripts, styles or <head>). For AI answers and chatbot transcripts (stored in the database, not
        as a file), the stored answer is returned unchanged.

        Returns:
            tuple: (html, exclusion_reason) - If html is None, exclusion_reason contains the error.
        """
        fk_column = result.get("fk_column", "result")

        if fk_column in ['result', 'result_ai_source']:
            skip = self.page_skip_reason(result)        # the same checks as for the text
            if skip:
                return None, skip
            file_path = result.get("file_path")
            raw_html = helper.decode_code(file_path) if file_path else None
            if not raw_html or not str(raw_html).strip():
                return None, "No content in file"
            html = clean_html(raw_html)
            if not html:
                return None, "No content in file"
            return html, None

        if fk_column in ['result_ai', 'result_chatbot']:
            answer_text = result.get("answer")
            if not answer_text or not str(answer_text).strip():
                return None, "AI answer is empty"
            return answer_text, None

        return None, f"Unknown result type: {fk_column}"

    def get_llm_input(self, result, helper, input_format, max_context):
        """
        Source content passed to the LLM, cut to max_context characters.

        The content is extracted once per result and input format and cached untruncated in the
        result, so several tasks of a study can use different formats and input lengths.

        Returns:
            str: The content, or "" if the source has none.
        """
        cache = result.setdefault('_llm_input', {})
        if input_format not in cache:
            if input_format == INPUT_FORMAT_HTML:
                content, _ = self.extract_html(result, helper)
            else:
                content, _ = self.extract_clean_text(result, helper)
            cache[input_format] = content or ""
        return cache[input_format][:max_context]

    def _call_api(self, client, model_name, chat_messages, max_tokens, is_ollama):
        """Executes one OpenAI-compatible API request. Returns (answer, finish_reason)."""
        api_kwargs = {
            "model": model_name,
            "messages": chat_messages,
            "temperature": 0.1,
            "timeout": 30,
            "response_format": {"type": "json_object"},
            "max_tokens": max_tokens
        }

        if is_ollama:
            api_kwargs["extra_body"] = {"keep_alive": "5m"}

        answer = ""
        finish_reason = None
        try:
            response = client.chat.completions.create(**api_kwargs)
            raw_content = response.choices[0].message.content
            finish_reason = response.choices[0].finish_reason
            answer = raw_content.strip() if raw_content else ""
            if not answer:
                raise ValueError("Empty response")

        except (openai.BadRequestError, openai.APIConnectionError, openai.InternalServerError, ValueError) as e:
            rat_log.warning(f"[Fallback] API error or empty answer; trying a plain request ({type(e).__name__}: {str(e)[:300]})")
            if "response_format" in api_kwargs: del api_kwargs["response_format"]
            try:
                response = client.chat.completions.create(**api_kwargs)
                raw_content = response.choices[0].message.content
                finish_reason = response.choices[0].finish_reason
                answer = raw_content.strip() if raw_content else ""
            except Exception as fallback_error:
                rat_log.warning(f"   ↳ Fallback failed: {type(fallback_error).__name__}: {str(fallback_error)[:300]}")
                answer = "error_api"

        except openai.APITimeoutError:
            answer = "error_timeout"
        except Exception as e:
            rat_log.error(f"   ↳ API error: {type(e).__name__}: {str(e)[:300]}")
            answer = "error_api"

        return answer, finish_reason

    def get_indicators(self, result, helper):
        """Not used in UniversalLlm due to custom classify_results override."""
        pass

    def process_result(self, result, indicators=None):
        """Not used in UniversalLlm due to custom classify_results override."""
        pass