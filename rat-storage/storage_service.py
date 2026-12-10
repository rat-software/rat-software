from flask import Flask, request, send_file
import os, zipfile, io, time  # <--- Added time import here
from werkzeug.utils import secure_filename
from itsdangerous import URLSafeSerializer, BadSignature
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)

app.config['API_KEY'] = os.getenv('API_UPLOAD_KEY', 'your_api_key_here')  
app.config['STORAGE_FOLDER'] = os.getenv('STORAGE_FOLDER', 'your_storage_folder')  
app.config['SESSION_COOKIE_NAME'] = 'rat_storage_session'
app.config['SESSION_COOKIE_PATH'] = '/storage'

PLACEHOLDER_KEYS = {'', 'your_api_key_here'}


def _authorized():
    """The request carries the configured API key (never true while no real key is configured)."""
    key = app.config.get('API_KEY') or ''
    return key not in PLACEHOLDER_KEYS and request.headers.get('X-API-Key') == key


@app.after_request
def isolate_archived_pages(response):
    """
    Archived pages are third-party HTML served from RAT's own address (/storage/view/...).
    The sandbox makes the browser treat them as a separate, script-less origin, so a stored
    page cannot run JavaScript with access to RAT (cookies, forms, the researcher's session).
    """
    response.headers['X-Content-Type-Options'] = 'nosniff'
    if response.mimetype in ('text/html', 'image/svg+xml', 'application/xhtml+xml'):
        response.headers['Content-Security-Policy'] = 'sandbox'
    return response


@app.route('/')
def index():
    return "RAT Storage Service is running!", 200

@app.route('/upload', methods=['POST'])
def upload():
    if not _authorized():
        return {"error": "Unauthorized"}, 401
    
    if 'file' not in request.files:
        return {"error": "No file part"}, 400

    file = request.files['file']
    filename = secure_filename(file.filename)
    
    os.makedirs(app.config['STORAGE_FOLDER'], exist_ok=True)
    file.save(os.path.join(app.config['STORAGE_FOLDER'], filename))
    
    return {"message": "Upload OK", "filename": filename}, 200

@app.route('/delete', methods=['POST'])
def delete_files():
    """
    Delete stored files, e.g. when a study is deleted in the frontend.
    Body: {"filenames": ["a.zip", "b.zip", ...]} (max. 1000 per request).
    Only plain file names inside STORAGE_FOLDER are accepted.
    """
    if not _authorized():
        return {"error": "Unauthorized"}, 401

    names = (request.get_json(silent=True) or {}).get('filenames')
    if not isinstance(names, list) or len(names) > 1000:
        return {"error": "Expected a JSON list 'filenames' with at most 1000 entries"}, 400

    folder = os.path.realpath(app.config['STORAGE_FOLDER'])
    deleted, missing = 0, 0
    for name in names:
        safe = secure_filename(str(name))
        path = os.path.realpath(os.path.join(folder, safe))
        if not safe or not path.startswith(folder + os.sep):
            continue
        if os.path.isfile(path):
            os.remove(path)
            deleted += 1
        else:
            missing += 1
    return {"deleted": deleted, "missing": missing}, 200

@app.route('/compact', methods=['POST'])
def compact_files():
    """
    Make saved pages smaller (compact.py): store the screenshot again as JPEG quality 85, or with
    "strip_screenshot": true remove it (pages only classifiers use; the frontend decides which).
    Body: {"filenames": ["a.zip", ...], "strip_screenshot": false} (max. 200 per request).
    """
    if not _authorized():
        return {"error": "Unauthorized"}, 401
    body = request.get_json(silent=True) or {}
    names = body.get('filenames')
    if not isinstance(names, list) or len(names) > 200:
        return {"error": "Expected a JSON list 'filenames' with at most 200 entries"}, 400
    import sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from compact import compact_zip

    folder = os.path.realpath(app.config['STORAGE_FOLDER'])
    done, missing, failed, saved = 0, 0, 0, 0
    for name in names:
        safe = secure_filename(str(name))
        path = os.path.realpath(os.path.join(folder, safe))
        if not safe or not path.startswith(folder + os.sep):
            continue
        if not os.path.isfile(path):
            missing += 1
            continue
        try:
            before, after, _ = compact_zip(path, strip_screenshot=bool(body.get('strip_screenshot')))
            done += 1
            saved += before - after
        except Exception:
            app.logger.exception("Could not compact %s", safe)
            failed += 1
    return {"done": done, "missing": missing, "failed": failed, "saved_bytes": saved}, 200

@app.route('/download/<filename>')
def download(filename):
    """
    The stored file as it is (e.g. for the study archive built by the frontend's export worker).
    Server-to-server only: requires the API key header.
    """
    if not _authorized():
        return {"error": "Unauthorized"}, 401
    folder = os.path.realpath(app.config['STORAGE_FOLDER'])
    safe = secure_filename(filename)
    path = os.path.realpath(os.path.join(folder, safe))
    if not safe or not path.startswith(folder + os.sep) or not os.path.isfile(path):
        return {"error": "File not found"}, 404
    return send_file(path, as_attachment=True, download_name=safe)

@app.route('/view/<filename>/<file_type>')
def view(filename, file_type):
    """
    Retrieve and serve specific content from stored files using an explicit expiration timestamp.
    """
    ticket = request.args.get('ticket')
    if not ticket:
        return "Missing ticket", 401

    if (app.config.get('API_KEY') or '') in PLACEHOLDER_KEYS:
        return "Storage service is not configured (API_UPLOAD_KEY)", 503
    serializer = URLSafeSerializer(app.config['API_KEY'])
    
    try:
        # 1. Decrypt ticket and verify cryptographic signature
        data = serializer.loads(ticket, salt='source-view')
        
        # 2. Prevent parameter tampering (verify filename matches)
        if data.get('filename') != filename:
            return "Access denied (Ticket mismatch)", 403
            
        # 3. Manually verify expiration using timezone-agnostic Unix Epoch time
        current_time = int(time.time())
        if current_time > data.get('expires_at', 0):
            return "Access denied (Ticket expired)", 403
            
    except BadSignature:
        return "Access denied (Invalid token or signature)", 403
    except Exception as e:
        return f"Access denied (Error: {type(e).__name__})", 403

    # Build absolute path to the archive file
    zip_path = os.path.join(app.config['STORAGE_FOLDER'], secure_filename(filename))
    if not os.path.exists(zip_path):
        return "File not found", 404

    if filename.lower().endswith('.pdf'):
        return send_file(zip_path, mimetype='application/pdf')

    try:
        with zipfile.ZipFile(zip_path, 'r') as z:
            files_in_zip = z.namelist()
            
            if file_type == 'screenshot':
                if 'screenshot.png' in files_in_zip:
                    target = 'screenshot.png'
                    mime = 'image/png'
                elif 'screenshot.gif' in files_in_zip:
                    target = 'screenshot.gif'
                    mime = 'image/gif'
                else:
                    target = 'screenshot.jpg'
                    mime = 'image/jpeg'
            else:
                if 'source.pdf' in files_in_zip:
                    target = 'source.pdf'
                    mime = 'application/pdf'
                else:
                    target = 'source.html'
                    mime = 'text/html'
                    
            if file_type != 'screenshot' and 'source.html' in files_in_zip:
                html_data = z.read('source.html')
                if html_data.strip() == b"pdf" and 'screenshot.jpg' in files_in_zip and 'source.pdf' not in files_in_zip:
                    target = 'screenshot.jpg'
                    mime = 'application/pdf'
            
            if target not in files_in_zip:
                return f"{target} not found in ZIP", 404
                
            data = z.read(target)
            response = send_file(io.BytesIO(data), mimetype=mime)
            
            if mime == 'text/html':
                response.headers['Content-Type'] = 'text/html; charset=utf-8'
                
            return response
            
    except Exception as e:
        return f"Error processing file: {str(e)}", 500

if __name__ == '__main__':
    app.run(port=5001)