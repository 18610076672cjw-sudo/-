#!/usr/bin/env python3
"""Backend server for XSY AIGC artist website with admin panel."""

import json
import os
import uuid
import tempfile
from pathlib import Path
from flask import Flask, request, jsonify, send_from_directory, abort

BASE_DIR = Path(__file__).parent
UPLOAD_DIR = BASE_DIR / 'uploads'
DATA_FILE = BASE_DIR / 'data.json'
UPLOAD_DIR.mkdir(exist_ok=True)

ALLOWED_IMAGE_EXT = {'.jpg', '.jpeg', '.png', '.gif', '.webp', '.svg', '.avif'}
ALLOWED_VIDEO_EXT = {'.mp4', '.webm', '.mov', '.avi', '.mkv'}
CHUNK_DIR = BASE_DIR / 'chunks'
CHUNK_DIR.mkdir(exist_ok=True)

app = Flask(__name__, static_folder=str(BASE_DIR), static_url_path='')
app.config['MAX_CONTENT_LENGTH'] = 50 * 1024 * 1024  # 50MB per request (chunks are small)
app.config['MAX_FORM_MEMORY_SIZE'] = 50 * 1024 * 1024


def load_data():
    if DATA_FILE.exists():
        with open(DATA_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {'gallery': [], 'videos': [], 'cases': []}


def save_data(data):
    with open(DATA_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


@app.route('/')
def index():
    return send_from_directory(str(BASE_DIR), 'index.html')


@app.route('/admin')
def admin():
    return send_from_directory(str(BASE_DIR), 'admin.html')


@app.route('/uploads/<path:filename>')
def serve_upload(filename):
    return send_from_directory(str(UPLOAD_DIR), filename)


# ---- API: Content ----
@app.route('/api/content', methods=['GET'])
def get_content():
    return jsonify(load_data())


# ---- API: Gallery ----
@app.route('/api/gallery', methods=['GET'])
def get_gallery():
    data = load_data()
    return jsonify(data.get('gallery', []))


@app.route('/api/gallery', methods=['POST'])
def add_gallery():
    if 'file' not in request.files:
        return jsonify({'error': 'No file provided'}), 400
    f = request.files['file']
    ext = Path(f.filename).suffix.lower()
    if ext not in ALLOWED_IMAGE_EXT:
        return jsonify({'error': f'Invalid file type: {ext}'}), 400

    filename = f'{uuid.uuid4().hex}{ext}'
    f.save(str(UPLOAD_DIR / filename))

    item = {
        'id': uuid.uuid4().hex[:12],
        'file': filename,
        'title': request.form.get('title', ''),
        'title_en': request.form.get('title_en', ''),
        'title_cn': request.form.get('title_cn', ''),
    }
    data = load_data()
    data['gallery'].append(item)
    save_data(data)
    return jsonify(item), 201


@app.route('/api/gallery/reorder', methods=['POST'])
def reorder_gallery():
    """Reorder gallery items. Expects JSON: { "ids": ["id1","id2",...] }"""
    body = request.get_json(force=True)
    ids = body.get('ids', [])
    if not ids:
        return jsonify({'error': 'No ids provided'}), 400
    data = load_data()
    gallery = data.get('gallery', [])
    # Build lookup
    lookup = {g['id']: g for g in gallery}
    # Reorder: items in ids first, then any remaining
    reordered = [lookup[gid] for gid in ids if gid in lookup]
    remaining = [g for g in gallery if g['id'] not in {gid for gid in ids}]
    data['gallery'] = reordered + remaining
    save_data(data)
    return jsonify({'ok': True, 'count': len(data['gallery'])})


@app.route('/api/gallery/<item_id>', methods=['PUT'])
def update_gallery(item_id):
    data = load_data()
    gallery = data.get('gallery', [])
    item = next((g for g in gallery if g['id'] == item_id), None)
    if not item:
        return jsonify({'error': 'Not found'}), 404
    # Update text fields
    body = request.get_json(force=True)
    for key in ('title', 'title_en', 'title_cn'):
        if key in body:
            item[key] = body[key]
    save_data(data)
    return jsonify(item)


@app.route('/api/gallery/<item_id>', methods=['DELETE'])
def delete_gallery(item_id):
    data = load_data()
    gallery = data.get('gallery', [])
    item = next((g for g in gallery if g['id'] == item_id), None)
    if not item:
        return jsonify({'error': 'Not found'}), 404
    # Remove file
    fpath = UPLOAD_DIR / item['file']
    if fpath.exists():
        fpath.unlink()
    data['gallery'] = [g for g in gallery if g['id'] != item_id]
    save_data(data)
    return jsonify({'ok': True})


# ---- API: Videos ----
@app.route('/api/videos', methods=['GET'])
def get_videos():
    data = load_data()
    return jsonify(data.get('videos', []))


@app.route('/api/videos', methods=['POST'])
def add_video():
    title = request.form.get('title', '')
    title_en = request.form.get('title_en', '')
    title_cn = request.form.get('title_cn', '')
    desc = request.form.get('desc', '')
    desc_en = request.form.get('desc_en', '')
    desc_cn = request.form.get('desc_cn', '')
    url = request.form.get('url', '')

    item = {
        'id': uuid.uuid4().hex[:12],
        'title': title,
        'title_en': title_en,
        'title_cn': title_cn,
        'desc': desc,
        'desc_en': desc_en,
        'desc_cn': desc_cn,
        'url': url,
        'file': '',
        'poster': '',
    }

    # Video file upload — stream to disk for large files
    if 'file' in request.files and request.files['file'].filename:
        f = request.files['file']
        ext = Path(f.filename).suffix.lower()
        if ext not in ALLOWED_VIDEO_EXT:
            return jsonify({'error': f'Invalid video type: {ext}'}), 400
        filename = f'{uuid.uuid4().hex}{ext}'
        dest = str(UPLOAD_DIR / filename)
        # Stream save in chunks to handle large files
        with open(dest, 'wb') as out:
            while True:
                chunk = f.stream.read(8 * 1024 * 1024)  # 8MB chunks
                if not chunk:
                    break
                out.write(chunk)
        item['file'] = filename

    # Poster/thumbnail upload
    if 'poster' in request.files and request.files['poster'].filename:
        p = request.files['poster']
        ext = Path(p.filename).suffix.lower()
        if ext in ALLOWED_IMAGE_EXT:
            pname = f'{uuid.uuid4().hex}{ext}'
            p.save(str(UPLOAD_DIR / pname))
            item['poster'] = pname

    data = load_data()
    data['videos'].append(item)
    save_data(data)
    return jsonify(item), 201


@app.route('/api/videos/<item_id>', methods=['PUT'])
def update_video(item_id):
    data = load_data()
    videos = data.get('videos', [])
    item = next((v for v in videos if v['id'] == item_id), None)
    if not item:
        return jsonify({'error': 'Not found'}), 404
    body = request.get_json(force=True)
    for key in ('title', 'title_en', 'title_cn', 'desc', 'desc_en', 'desc_cn', 'url', 'featured'):
        if key in body:
            item[key] = body[key]
    save_data(data)
    return jsonify(item)


@app.route('/api/videos/<item_id>', methods=['DELETE'])
def delete_video(item_id):
    data = load_data()
    videos = data.get('videos', [])
    item = next((v for v in videos if v['id'] == item_id), None)
    if not item:
        return jsonify({'error': 'Not found'}), 404
    for key in ('file', 'poster'):
        if item.get(key):
            fpath = UPLOAD_DIR / item[key]
            if fpath.exists():
                fpath.unlink()
    data['videos'] = [v for v in videos if v['id'] != item_id]
    save_data(data)
    return jsonify({'ok': True})


# ---- API: Cases ----
@app.route('/api/cases', methods=['GET'])
def get_cases():
    data = load_data()
    return jsonify(data.get('cases', []))


@app.route('/api/cases', methods=['POST'])
def add_case():
    item = {
        'id': uuid.uuid4().hex[:12],
        'title_en': request.form.get('title_en', ''),
        'title_cn': request.form.get('title_cn', ''),
        'desc_en': request.form.get('desc_en', ''),
        'desc_cn': request.form.get('desc_cn', ''),
        'category': request.form.get('category', ''),
        'tags': request.form.get('tags', ''),
        'date': request.form.get('date', ''),
        'cover': '',
        'images': [],
    }

    # Cover image
    if 'cover' in request.files and request.files['cover'].filename:
        f = request.files['cover']
        ext = Path(f.filename).suffix.lower()
        if ext in ALLOWED_IMAGE_EXT:
            fname = f'{uuid.uuid4().hex}{ext}'
            f.save(str(UPLOAD_DIR / fname))
            item['cover'] = fname

    # Detail images (multiple)
    detail_files = request.files.getlist('images')
    for f in detail_files:
        if f and f.filename:
            ext = Path(f.filename).suffix.lower()
            if ext in ALLOWED_IMAGE_EXT:
                fname = f'{uuid.uuid4().hex}{ext}'
                f.save(str(UPLOAD_DIR / fname))
                item['images'].append(fname)

    data = load_data()
    if 'cases' not in data:
        data['cases'] = []
    data['cases'].insert(0, item)
    save_data(data)
    return jsonify(item), 201


@app.route('/api/cases/<item_id>', methods=['PUT'])
def update_case(item_id):
    data = load_data()
    cases = data.get('cases', [])
    item = next((c for c in cases if c['id'] == item_id), None)
    if not item:
        return jsonify({'error': 'Not found'}), 404
    body = request.get_json(force=True)
    for key in ('title_en', 'title_cn', 'desc_en', 'desc_cn', 'category', 'tags', 'date'):
        if key in body:
            item[key] = body[key]
    save_data(data)
    return jsonify(item)


@app.route('/api/cases/<item_id>', methods=['DELETE'])
def delete_case(item_id):
    data = load_data()
    cases = data.get('cases', [])
    item = next((c for c in cases if c['id'] == item_id), None)
    if not item:
        return jsonify({'error': 'Not found'}), 404
    # Remove cover
    if item.get('cover'):
        fpath = UPLOAD_DIR / item['cover']
        if fpath.exists():
            fpath.unlink()
    # Remove detail images
    for img in item.get('images', []):
        fpath = UPLOAD_DIR / img
        if fpath.exists():
            fpath.unlink()
    data['cases'] = [c for c in cases if c['id'] != item_id]
    save_data(data)
    return jsonify({'ok': True})


# ---- API: Chunked Upload (for large files) ----
@app.route('/api/upload/init', methods=['POST'])
def upload_init():
    """Initialize a chunked upload session. Returns an upload_id."""
    body = request.get_json(force=True)
    filename = body.get('filename', 'file.bin')
    total_chunks = body.get('totalChunks', 1)
    file_size = body.get('fileSize', 0)
    ext = Path(filename).suffix.lower()

    if ext not in ALLOWED_VIDEO_EXT and ext not in ALLOWED_IMAGE_EXT:
        return jsonify({'error': f'File type not allowed: {ext}'}), 400

    upload_id = uuid.uuid4().hex
    upload_dir = CHUNK_DIR / upload_id
    upload_dir.mkdir(exist_ok=True)

    # Save metadata
    meta = {
        'filename': filename,
        'ext': ext,
        'totalChunks': total_chunks,
        'fileSize': file_size,
        'receivedChunks': [],
    }
    with open(upload_dir / 'meta.json', 'w') as f:
        json.dump(meta, f)

    return jsonify({'upload_id': upload_id, 'totalChunks': total_chunks})


@app.route('/api/upload/chunk', methods=['POST'])
def upload_chunk():
    """Receive a single chunk of a file."""
    upload_id = request.form.get('upload_id', '')
    chunk_index = int(request.form.get('chunk_index', 0))

    upload_dir = CHUNK_DIR / upload_id
    if not upload_dir.exists():
        return jsonify({'error': 'Invalid upload_id'}), 400

    if 'chunk' not in request.files:
        return jsonify({'error': 'No chunk data'}), 400

    chunk_file = request.files['chunk']
    chunk_path = upload_dir / f'chunk_{chunk_index:06d}'
    chunk_file.save(str(chunk_path))

    # Update metadata
    meta_path = upload_dir / 'meta.json'
    with open(meta_path, 'r') as f:
        meta = json.load(f)
    if chunk_index not in meta['receivedChunks']:
        meta['receivedChunks'].append(chunk_index)
    with open(meta_path, 'w') as f:
        json.dump(meta, f)

    return jsonify({
        'ok': True,
        'chunk_index': chunk_index,
        'received': len(meta['receivedChunks']),
        'total': meta['totalChunks'],
    })


@app.route('/api/upload/complete', methods=['POST'])
def upload_complete():
    """Assemble all chunks into a single file. Returns the final filename."""
    body = request.get_json(force=True)
    upload_id = body.get('upload_id', '')

    upload_dir = CHUNK_DIR / upload_id
    if not upload_dir.exists():
        return jsonify({'error': 'Invalid upload_id'}), 400

    meta_path = upload_dir / 'meta.json'
    with open(meta_path, 'r') as f:
        meta = json.load(f)

    total = meta['totalChunks']
    if len(meta['receivedChunks']) < total:
        return jsonify({
            'error': f'Missing chunks: received {len(meta["receivedChunks"])}/{total}'
        }), 400

    # Assemble chunks into final file
    ext = meta['ext']
    final_name = f'{uuid.uuid4().hex}{ext}'
    final_path = UPLOAD_DIR / final_name

    with open(final_path, 'wb') as out:
        for i in range(total):
            chunk_path = upload_dir / f'chunk_{i:06d}'
            with open(chunk_path, 'rb') as cp:
                while True:
                    data = cp.read(8 * 1024 * 1024)
                    if not data:
                        break
                    out.write(data)

    # Cleanup chunks
    import shutil
    shutil.rmtree(str(upload_dir), ignore_errors=True)

    return jsonify({'ok': True, 'filename': final_name})


@app.route('/api/videos/chunked', methods=['POST'])
def add_video_chunked():
    """Create a video entry using a previously uploaded chunked file."""
    body = request.get_json(force=True)
    item = {
        'id': uuid.uuid4().hex[:12],
        'title': body.get('title', ''),
        'title_en': body.get('title_en', ''),
        'title_cn': body.get('title_cn', ''),
        'desc': body.get('desc', ''),
        'desc_en': body.get('desc_en', ''),
        'desc_cn': body.get('desc_cn', ''),
        'url': body.get('url', ''),
        'file': body.get('file', ''),
        'poster': body.get('poster', ''),
    }
    data = load_data()
    data['videos'].append(item)
    save_data(data)
    return jsonify(item), 201


@app.errorhandler(413)
def request_entity_too_large(e):
    return jsonify({'error': 'File too large for single upload. Use chunked upload.'}), 413


if __name__ == '__main__':
    # threaded=True for handling concurrent requests during large uploads
    app.run(host='0.0.0.0', port=8080, debug=False, threaded=True)
