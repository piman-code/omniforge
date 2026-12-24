"""Single bounded JVM batch leaf; no native PDF reader or network services."""
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import urllib.parse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from omniforge.bounded_output import write_json_new
from omniforge.quality import check_assets, check_structure, text_metrics
from omniforge.bundles import image_references

LIMIT = 64 * 1024**2


def digest(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        while part := stream.read(1024**2): value.update(part)
    return value.hexdigest()


def bounded_files(root):
    rows, total = [], 0
    for path in Path(root).rglob('*'):
        if path.is_symlink(): raise ValueError('OUTPUT_SYMLINK')
        if path.is_file():
            total += path.stat().st_size
            if total > LIMIT: raise ValueError('OUTPUT_LIMIT')
            rows.append(path)
    return rows


def move_new(source, target):
    if target.exists() or target.is_symlink(): raise ValueError('OUTPUT_ALREADY_EXISTS')
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    source.rename(target)  # only newly generated, privately staged engine files


class _HtmlImageReferences(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.references = set()

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == 'img' and attrs.get('src'):
            self.references.add(attrs['src'])
        elif tag == 'image':
            value = attrs.get('href') or attrs.get('xlink:href')
            if value: self.references.add(value)
        if tag == 'img' and attrs.get('srcset'):
            for item in attrs['srcset'].split(','):
                self.references.add(item.strip().split()[0])


def all_image_assets(markdown, document, payload, *, html_output=None):
    """Verify both visible Markdown/HTML and structured image references."""
    references = set(image_references(markdown))
    if html_output is not None:
        parser = _HtmlImageReferences(); parser.feed(html_output); parser.close()
        references.update(parser.references)
    def visit(value):
        if isinstance(value, dict):
            if value.get('type') == 'image':
                source = value.get('source')
                if not isinstance(source, str) or not source:
                    raise ValueError('STRUCTURED_IMAGE_SOURCE_MISSING')
                references.add(source)
            for child in value.values(): visit(child)
        elif isinstance(value, list):
            for child in value: visit(child)
    visit(document)
    assets = []
    for reference in sorted(references):
        parsed = urllib.parse.urlsplit(reference)
        relative = Path(urllib.parse.unquote(parsed.path))
        if (parsed.scheme or parsed.netloc or parsed.query or not parsed.path
                or relative.is_absolute() or '..' in relative.parts or '\\' in parsed.path):
            raise ValueError('IMAGE_SOURCE_NOT_LOCAL')
        path = payload / relative
        if (path.is_symlink() or not path.is_file() or not path.stat().st_size
                or not path.resolve().is_relative_to(payload.resolve())):
            raise ValueError('IMAGE_SOURCE_NOT_PRESERVED')
        assets.append({'path': relative.as_posix(), 'bytes': path.stat().st_size, 'sha256': digest(path)})
    return assets


def main(request_file):
    request = json.loads(Path(request_file).read_text())
    jobs, root = request['jobs'], Path(request['output_root'])
    # The version of the engine that ran is the one the request's receipt named, written into every record.
    version = request.get('version')
    if request.get('schema') != 'omniforge.odl-batch-request.v1' or not 1 <= len(jobs) <= 8 or not isinstance(version, str):
        raise ValueError('REQUEST_INVALID')
    if digest(request['java']) != request['java_sha256'] or digest(request['jar']) != request['jar_sha256']:
        raise ValueError('ENGINE_CHANGED')
    for row in jobs:
        if digest(row['source']) != row['source_sha256']: raise ValueError('SOURCE_COPY_MISMATCH')
    # Engine invocation requires positive native admission. An unknown page
    # count cannot be made safe by truncating output or calling it validation.
    # Malformed, encrypted, complex-route and >128-page sources remain held.
    sent = [row for row in jobs if row['admission_verified'] is True]
    command = [request['java'], *request['jvm_options'], '-XX:-UsePerfData', '-Djava.awt.headless=true',
        '-Dapple.awt.UIElement=true', '-Djava.io.tmpdir=' + str(root / 'tmp'), '-Duser.home=' + str(root / 'tmp'),
        '-jar', request['jar'], '--hybrid', 'off', '--format', 'markdown,json,html', '--image-output', 'external',
        '--markdown-with-html', '--include-header-footer', '--pages', '1-128',
        '--markdown-page-separator', '<!-- page: %page-number% -->', '--output-dir', str(root / 'raw'),
        *[row['source'] for row in sent]]
    process, exit_code = None, None
    diagnostic_bytes = {'stdout': 0, 'stderr': 0}
    if sent:
        # Java logs Author/Title metadata even for successful PDFs. Drain its
        # pipes without retaining content; public evidence contains byte counts
        # and exit identity only, not original names or document metadata.
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env={k: v for k, v in os.environ.items() if k in {'PATH', 'HOME', 'TMPDIR', 'LANG'}}, shell=False)
        def drain(name, pipe):
            with pipe:
                while data := pipe.read(16384): diagnostic_bytes[name] += len(data)
        drains = [threading.Thread(target=drain, args=(name, pipe), daemon=True)
                  for name, pipe in [('stdout', process.stdout), ('stderr', process.stderr)]]
        for thread in drains: thread.start()
        exit_code = process.wait(timeout=request['timeout'])
        for thread in drains: thread.join(timeout=5)
        if any(thread.is_alive() for thread in drains): raise ValueError('ENGINE_DIAGNOSTIC_DRAIN_INCOMPLETE')
    bounded_files(root / 'raw')
    records = []
    for row in jobs:
        payload = Path(row['output']); base = Path(row['source']).stem
        md, structured, html_file = (root / 'raw' / (base + suffix) for suffix in ('.md', '.json', '.html'))
        record = {'id': row['id'], 'source_sha256': row['source_sha256'], 'engine': 'opendataloader-pdf',
            'version': version, 'worker_pid': process.pid if process else None, 'status': 'held',
            'quality_status': 'needs_review', 'meaning_verified': False, 'raw_candidate': True,
            'postprocessing': 'single_document_layout_table_source_image_pipeline_not_run',
            'hosted_ocr': False, 'hybrid': False, 'model_download': False,
            'source_preserved': True, 'reason': row['inspection_reason']}
        if row['admission_verified']:
            if not md.is_file() or not structured.is_file() or not html_file.is_file():
                record.update(status='failed', reason='NATIVE_BATCH_DOCUMENT_OUTPUT_MISSING')
            else:
                try:
                    markdown = md.read_text(encoding='utf-8')
                    html_output = html_file.read_text(encoding='utf-8')
                    document = json.loads(structured.read_text())
                    if not markdown.strip(): raise ValueError('EMPTY_MARKDOWN')
                    structure = check_structure(document, row['pages'], markdown)
                    # Preserve original per-input namespace and all its images.
                    files = bounded_files(root / 'raw')
                    owned = [path for path in files if path.name in {base + '.md', base + '.json', base + '.html'}
                             or path.relative_to(root / 'raw').parts[0].startswith(base + '_')]
                    for path in owned:
                        relative = path.relative_to(root / 'raw')
                        target = payload / ('source.md' if relative.as_posix() == base + '.md' else
                                            'source.json' if relative.as_posix() == base + '.json' else
                                            'source.html' if relative.as_posix() == base + '.html' else relative.as_posix())
                        move_new(path, target)
                    check_assets(markdown, payload)
                    assets = all_image_assets(markdown, document, payload, html_output=html_output)
                    reference = json.loads((payload / 'source-reference.local.json').read_text())
                    record.update(status='candidate_created', reason=None, pages=row['pages'],
                        images=assets, structure_signal=structure,
                        output_formats=['markdown', 'json', 'html'], html_scope='raw_download_only_not_browser_rendered',
                        text_signal=text_metrics('\n'.join(reference['page_texts']), markdown))
                except (ValueError, OSError, UnicodeError, KeyError) as exc:
                    record.update(status='held', reason='NATIVE_BATCH_OUTPUT_VERIFICATION_FAILED', error_type=type(exc).__name__)
        write_json_new(payload / 'extension-outcome.json', record)
        records.append(record)
    write_json_new(root / 'group-outcome.json', {'schema': 'omniforge.engine-group.v1',
        'engine': 'opendataloader-pdf', 'version': version, 'jobs': records,
        'process_count': 1 if process else 0, 'worker_pid': process.pid if process else None,
        'count_scope': 'engine_jvm_excludes_guardian_and_python_orchestrator',
        'worker_reused': len(sent) > 1, 'native_batch': True, 'engine_exit_code': exit_code,
        'admitted_jobs': [row['id'] for row in sent],
        'output_formats': ['markdown', 'json', 'html'], 'html_scope': 'raw_download_only_not_browser_rendered',
        'diagnostic_bytes': diagnostic_bytes, 'diagnostic_contents_saved': False,
        'max_jobs': 8, 'raw_candidate': True, 'quality_status': 'needs_review', 'meaning_verified': False,
        'hosted_ocr': False, 'hybrid': False, 'model_download': False})


if __name__ == '__main__':
    try:
        main(sys.argv[1])
    except Exception as exc:
        # Keep exceptions and document paths/words out of public status/logs.
        print(json.dumps({'status': 'failed', 'error_type': type(exc).__name__, 'code': 'ODL_BATCH_WORKER_FAILED'}), file=sys.stderr)
        sys.exit(1)
