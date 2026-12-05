"""Local-only STL staging. No imports from, or calls to, printer control code."""
import math
import os
from pathlib import Path
import re
import struct
import tempfile
import threading
import uuid
from datetime import datetime, timezone

from flask import jsonify, request, send_file
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.utils import secure_filename

MAX_FILE_SIZE = 50 * 1024 * 1024
MAX_STORAGE = 1024 * 1024 * 1024
STORED_NAME = re.compile(r"^[a-f0-9]{32}--[A-Za-z0-9_.-]+\.stl$")
NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"
VECTOR = re.compile(r"(?:facet normal|vertex)\s+(" + NUMBER + r")\s+(" + NUMBER + r")\s+(" + NUMBER + r")$")


def validate_stl(path):
    """Check binary triangle framing or ASCII facet structure, not manifoldness."""
    size = path.stat().st_size
    if size >= 84:
        with path.open('rb') as f:
            header = f.read(84)
            count = struct.unpack('<I', header[80:84])[0]
            if count and size == 84 + 50 * count:
                for _ in range(count):
                    values = struct.unpack('<12fH', f.read(50))
                    if not all(math.isfinite(v) for v in values[:12]):
                        raise ValueError('STL coordinates must be finite numbers.')
                return
    try:
        stage, facets = 'solid', 0
        with path.open(encoding='ascii') as f:
            for raw in f:
                line = raw.strip()
                if not line:
                    continue
                if stage == 'solid' and (line == 'solid' or line.startswith('solid ')):
                    stage = 'facet'; continue
                if stage == 'facet' and (line == 'endsolid' or line.startswith('endsolid ')):
                    stage = 'done'; continue
                if stage in ('facet', 'v1', 'v2', 'v3'):
                    match = VECTOR.fullmatch(line)
                    prefix = 'facet normal' if stage == 'facet' else 'vertex'
                    if not match or not line.startswith(prefix) or not all(math.isfinite(float(v)) for v in match.groups()):
                        raise ValueError()
                    stage = {'facet': 'loop', 'v1': 'v2', 'v2': 'v3', 'v3': 'endloop'}[stage]
                elif stage == 'loop' and line == 'outer loop': stage = 'v1'
                elif stage == 'endloop' and line == 'endloop': stage = 'endfacet'
                elif stage == 'endfacet' and line == 'endfacet': stage = 'facet'; facets += 1
                else: raise ValueError()
        if stage == 'done' and facets:
            return
    except (UnicodeError, ValueError, OverflowError):
        pass
    raise ValueError('Not a valid ASCII or binary STL with at least one complete triangle.')


def register_stl_uploads(app, base):
    app.config.setdefault('STL_UPLOAD_DIR', str(Path(base) / 'uploads' / 'stl'))
    guard = threading.Lock()

    def folder():
        root = Path(app.config['STL_UPLOAD_DIR'])
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        return root

    def files():
        return [p for p in folder().iterdir() if STORED_NAME.fullmatch(p.name) and not p.is_symlink() and p.is_file()]

    def info(p):
        stat = p.stat()
        return dict(id=p.name, name=p.name.split('--', 1)[1], size=stat.st_size,
                    uploaded_at=datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat())

    @app.before_request
    def protect_staging():
        if request.path == '/api/stl' or request.path.startswith('/api/stl/'):
            request.max_content_length = MAX_FILE_SIZE + 1024 * 1024
            request.max_form_parts = 4
            if request.method in ('POST', 'DELETE'):
                # Custom header prevents cross-site form posts; no CORS is enabled.
                if request.headers.get('X-Staging-Request') != '1':
                    return jsonify(ok=False, error='Use the STL staging page to change files.'), 403
                origin = request.headers.get('Origin')
                if origin and origin != request.host_url.rstrip('/'):
                    return jsonify(ok=False, error='Cross-origin request refused.'), 403

    @app.errorhandler(RequestEntityTooLarge)
    def too_large(error):
        return jsonify(ok=False, error='Upload too large. Maximum STL size is 50 MiB.'), 413

    @app.get('/api/stl')
    def list_stl():
        with guard:
            result = sorted((info(p) for p in files()), key=lambda x: x['uploaded_at'], reverse=True)
        response = jsonify(ok=True, files=result, max_size=MAX_FILE_SIZE, storage_limit=MAX_STORAGE)
        response.headers['Cache-Control'] = 'no-store'
        return response

    @app.post('/api/stl')
    def upload_stl():
        uploads = request.files.getlist('file')
        if len(uploads) != 1 or set(request.files) != {'file'}:
            return jsonify(ok=False, error='Choose one STL file per upload.'), 400
        upload = uploads[0]
        original = (upload.filename or '').replace('\\', '/').split('/')[-1]
        if not original.lower().endswith('.stl'):
            return jsonify(ok=False, error='Only .stl models are accepted.'), 400
        stem = secure_filename(original[:-4])[:110].strip('._-') or 'model'
        name = stem + '.stl'
        temp = None
        try:
            with guard:
                root = folder()
                used = sum(p.stat().st_size for p in files())
                fd, temp = tempfile.mkstemp(prefix='.incoming-', dir=root)
                total = 0
                with os.fdopen(fd, 'wb') as output:
                    while True:
                        chunk = upload.stream.read(64 * 1024)
                        if not chunk: break
                        total += len(chunk)
                        if total > MAX_FILE_SIZE:
                            return jsonify(ok=False, error='Maximum STL size is 50 MiB.'), 413
                        if used + total > MAX_STORAGE:
                            return jsonify(ok=False, error='Staging storage is full (1 GiB). Delete older models.'), 507
                        output.write(chunk)
                if not total:
                    return jsonify(ok=False, error='The STL file is empty.'), 400
                validate_stl(Path(temp))
                dest = root / (uuid.uuid4().hex + '--' + name)
                os.replace(temp, dest)
                temp = None
                return jsonify(ok=True, file=info(dest), message='Staged locally for slicing. Nothing sent to the printer.'), 201
        except ValueError as error:
            return jsonify(ok=False, error=str(error)), 400
        except OSError:
            app.logger.exception('STL staging storage error')
            return jsonify(ok=False, error='Could not save model. Check local staging storage.'), 507
        finally:
            if temp:
                Path(temp).unlink(missing_ok=True)

    @app.route('/api/stl/<file_id>', methods=['GET', 'DELETE'])
    def staged_file(file_id):
        if not STORED_NAME.fullmatch(file_id):
            return jsonify(ok=False, error='Model not found.'), 404
        with guard:
            path = folder() / file_id
            if path.is_symlink() or not path.is_file():
                return jsonify(ok=False, error='Model not found.'), 404
            if request.method == 'DELETE':
                path.unlink()
                return jsonify(ok=True)
            response = send_file(path, as_attachment=True, download_name=file_id.split('--', 1)[1], mimetype='application/octet-stream')
            response.headers['X-Content-Type-Options'] = 'nosniff'
            response.headers['Cache-Control'] = 'no-store'
            return response
