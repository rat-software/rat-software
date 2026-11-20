# Central backend log, see rat-backend/rat_logging.py
import os as _os
import sys as _sys
_RAT_BACKEND = _os.path.abspath(_os.path.join(_os.path.dirname(__file__), "..", ".."))
if _RAT_BACKEND not in _sys.path:
    _sys.path.insert(0, _RAT_BACKEND)
from rat_logging import get_logger as _get_logger
rat_log = _get_logger("classifier")

from flask import json
import os
import inspect
import sys
from bs4 import BeautifulSoup

# Import path setup from original script
currentdir = os.path.dirname(os.path.abspath(inspect.getfile(inspect.currentframe())))
sys.path.append(currentdir + "/../libs/")

from lib_helper import Helper


class Classifier:
    def __init__(self, classifier_id: int = None, db=None, job_server: str = None):
        self.helper = Helper()
        self.classifier_id = classifier_id
        self.db = db
        self.job_server = job_server

    def page_skip_reason(self, result):
        """
        Why the saved page of a result cannot be classified, or None if it can.

        The classifier only gets pages the sources step accepted (progress 1). Their status_code and error_code
        are no reason to skip: error_code also holds notes such as "Captured manually in the browser with the
        RAT extension" or "Content found despite status code 403", and the page was saved all the same.
        """
        if result.get("fk_column", "result") in ('result', 'result_ai_source'):
            file_path = result.get("file_path")
            if not file_path or file_path == "error":
                return "No saved page"
        return None

    def extract_clean_text(self, result, helper):
        """
        Dynamically extracts and cleans text content based on the result type.
        Handles both organic HTML files and AI plain-text database entries.
        
        Returns:
            tuple: (clean_text, exclusion_reason) - If clean_text is None, exclusion_reason contains the error.
        """
        fk_column = result.get("fk_column", "result")
        clean_text = ""

        if fk_column in ['result', 'result_ai_source']:
            file_path = result.get("file_path")
            skip = self.page_skip_reason(result)
            if skip:
                return None, skip

            raw_code = helper.decode_code(file_path) if file_path else None
            if not raw_code:
                return None, "No content in file"

            soup = BeautifulSoup(raw_code, "html.parser")
            for s in soup(["script", "style", "noscript", "svg"]): 
                s.extract()
            clean_text = soup.get_text(separator=' ', strip=True)

        elif fk_column in ['result_ai', 'result_chatbot']:
            answer_text = result.get("answer")
            
            if not answer_text:
                return None, "AI answer is empty"
                
            if "<" in answer_text:
                soup = BeautifulSoup(answer_text, "html.parser")
                clean_text = soup.get_text(separator=' ', strip=True)
            else:
                clean_text = answer_text

            clean_text = clean_text.replace('\n', '. ').replace('*', '')
            
        else:
            return None, f"Unknown result type: {fk_column}"

        # Validierung des finalen Textes
        if not clean_text or not str(clean_text).strip():
            return None, "No readable text content"

        return clean_text, None

    def insert_indicator(self, key, value, result_id):
        """Insert an indicator into the database"""
        db = self.db
        classifier_id = self.classifier_id
        job_server = self.job_server
        db.insert_indicator(key, value, classifier_id, result_id, job_server)
    
    def classify_results(self, results, helper):
        """Classify results and update database with scores and indicators"""
        
        # ==========================================
        # 🐛 GLOBAL Debug
        # ==========================================
        rat_log.info(f"\n{'='*50}")
        rat_log.info(f"🔍 [GLOBAL DEBUG] Classifier ID {self.classifier_id} gestartet!")
        rat_log.info(f"📦 Empfangene Datensätze von der DB: {len(results)}")
        
        for r in results:
            r_id = r.get('id')
            fk_col = r.get('fk_column')
            f_path = r.get('file_path', 'NULL')
            source = r.get('source', 'NULL')
            #print(f"  -> ID: {r_id} | Typ: {fk_col} | Source-ID: {source} | File: {f_path}")
        #print(f"{'='*50}\n")
        # ==========================================

        result_counter = len(results)

        for result in results:
            data = {k: v for k, v in result.items()}
            result_id = data["id"]

            result_counter -= 1
            rat_log.info(f"Remaining: {result_counter} | ID: {result_id}")

            try:
                try:
                    # 🐛 Debugging für die Text-Extraktion
                    clean_text, extraction_error = self.extract_clean_text(data, helper)
                    if extraction_error:
                        rat_log.warning(f"⚠️ [DEBUG] Extraktions-Warnung für {result_id}: {extraction_error}")
                
                    indicators = self.get_indicators(data, helper)

                    if indicators:
                        for key, value in indicators.items():
                            if isinstance(value, (list, dict)):
                                value_str = json.dumps(value)
                            else:
                                value_str = str(value)
                            self.db.insert_indicator(key, value_str, self.classifier_id, result_id, self.job_server)
                            
                        if indicators.get('excluded'):
                            self.db.update_classification_result('excluded', result_id, self.classifier_id)
                            self.db.insert_indicator('exclusion_reason', indicators.get('reason', 'Unknown reason'),
                                                self.classifier_id, result_id, self.job_server)
                            continue
                            
                    classification_value = self.process_result(result, indicators)
                    if classification_value is None:
                        # never store NULL: it counts neither as finished nor as to be retried (stuck at 99 %)
                        rat_log.warning(f"No classification result for {result_id}; stored as error and retried")
                        classification_value = 'error'
                    rat_log.info(f"✅ Classification result for {result_id}: {classification_value}")
                    self.db.update_classification_result(classification_value, result_id, self.classifier_id)

                except Exception as e:
                    rat_log.error(f"❌ Error in classification logic: {str(e)}")
                    self.db.update_classification_result('error', result_id, self.classifier_id)

            except Exception as e:
                rat_log.error(f"❌ General error processing result {result_id}: {str(e)}")
                self.db.update_classification_result('error', result_id, self.classifier_id)
    
    def process_result(self, result, indicators=None):
        raise NotImplementedError("This method should be implemented by subclasses.")
    
    def get_indicators(self, result, helper) -> dict:
        indicators = {}
        return indicators