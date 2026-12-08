"""
Template for a new RAT classifier. Copy this folder, rename folder and file to the name of your
classifier (e.g. my_analyzer/my_analyzer.py) and rename the class to the CamelCase form of that
name (MyAnalyzer). Then fill in classifier.json (name, texts, result types, optionally how the analysis
dashboard shows the values) and register it from rat-frontend: flask --app app classifier-register my_analyzer.
See rat-backend/classifier/CLASSIFIER_GUIDE.md (classifier.json, registering) and README.md, section 3 (code).

How RAT runs it (classifier_runner.py):
1. db.get_results() picks up to 10 open results of a study and marks them 'in process'
   (claimed under a database lock, so several classifier processes never get the same result).
2. The runner creates  ClassName(classifier_id=..., db=..., job_server=...)  and calls
   classify_results(results, helper) of the base class (classifiers/classifier.py), which for
   every result
     - calls get_indicators(result, helper) and stores every indicator,
     - stores 'excluded' if the indicators say {'excluded': True, 'reason': ...},
     - otherwise calls process_result(result, indicators) and stores its return value as the
       classification result ('error' if an exception is raised).
   You only implement get_indicators and process_result.

Data of one result (dict):
    id            composite id, e.g. 'result:123' (use it for self.insert_indicator)
    fk_column     result type: result (organic), result_ai_source, result_ai, result_chatbot
    url, main     page URL and main URL of the website
    query         search query
    position      rank in the search engine
    title, description   snippet from the search engine
    file_path     stored capture: helper.decode_code(file_path) -> HTML,
                  helper.decode_picture(file_path) -> screenshot (JPEG/PNG bytes)
    status_code, error_code, content_type, final_url, ip
    answer        text of AI overviews / chatbot answers (result_ai, result_chatbot)

Optional: a module constant SCORE_VERSION = '1' is stored with every result
(classifier_result.version); raise it when you change the rules.

Test your logic without a database: python classifier_template.py (see the end of this file).
"""
import inspect
import os
import sys

currentdir = os.path.dirname(os.path.abspath(inspect.getfile(inspect.currentframe())))
sys.path.append(os.path.abspath(os.path.join(currentdir, '../..', 'libs')))
sys.path.append(currentdir + "/../")

from classifier import Classifier  # noqa: E402

SCORE_VERSION = '1'


def analyze(text, url, main, query):
    """
    Your rules, without any database code: indicators and the classification of one page.
    Example: is the page about the search query?
    """
    words = text.lower().split()
    query = (query or '').lower()
    indicators = {
        'query_mentions': words.count(query) if query else 0,
        'query_in_url': int(bool(query) and query in (url or '').lower()),
        'query_in_main_url': int(bool(query) and query in (main or '').lower()),
    }
    if indicators['query_mentions'] > 5 and (indicators['query_in_url'] or indicators['query_in_main_url']):
        classification = 'about the query'
    else:
        classification = 'not about the query'
    return classification, indicators


class ClassifierTemplate(Classifier):
    """Rename to the CamelCase form of your folder name (my_analyzer -> MyAnalyzer)."""

    def get_indicators(self, result, helper):
        # Text of the page (HTML without scripts and styles) or of the AI answer. The base class
        # handles failed captures, HTTP errors and empty pages; such results are stored as 'excluded'.
        text, reason = self.extract_clean_text(result, helper)
        if reason:
            return {'excluded': True, 'reason': reason}
        classification, indicators = analyze(text, result.get('url'), result.get('main'), result.get('query'))
        self._classification = classification
        return indicators          # every key/value is stored as a classifier indicator

    def process_result(self, result, indicators=None):
        # Return the classification result (a short string or number as text).
        return self._classification


# Local test without RAT: python classifier_template.py
if __name__ == "__main__":
    def read_file_content(name):
        with open(os.path.join(currentdir, name), encoding='utf-8', errors='ignore') as f:
            return f.read()

    from bs4 import BeautifulSoup
    examples = [
        ("https://searchstudies.org/research/rat/", "https://searchstudies.org/", "rat", "example_for_classifier_01.html"),
        ("https://www.haw-hamburg.de", "https://www.haw-hamburg.de", "rat", "example_for_classifier_02.html"),
    ]
    for url, main, query, page in examples:
        text = BeautifulSoup(read_file_content(page), "html.parser").get_text(" ", strip=True)
        print(url, *analyze(text, url, main, query))
