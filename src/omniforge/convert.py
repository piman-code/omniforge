"""One-PDF local CLI; no network services, installer, sandbox overrides, or plugin."""
import argparse
import datetime
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from . import engine_approvals
from .quality import assess
from .layout import improve_layout
from .tables import improve_tables
from .evidence import coordinate_evidence, image_evidence
from .list_markers import preserve_list_symbols

PROJECT = Path(__file__).resolve().parent.parent
# Default input folder for the developer CLI/UI. The app and batch runs pass --synthetic-input-root instead.
DATA_ROOT = Path(os.environ.get("OMNIFORGE_DATA_ROOT") or Path.home() / "OmniForge-inputs")
ENGINE_VERSION = engine_approvals.BUNDLED_VERSIONS["opendataloader-pdf"]
RUNTIME = PROJECT / ".local-runs/tools" / f"opendataloader-pdf-{ENGINE_VERSION}"
JAVA = Path("/Library/Java/JavaVirtualMachines/temurin-26.jdk/Contents/Home/bin/java")
JAR = RUNTIME / "jar/opendataloader-pdf-cli.jar"
# Bundled JAR from the official wheel, checked against PyPI's wheel SHA-256.
JAR_SHA256 = "aa427a02425da5c070b63630d4d2a2b023f6617df84c8b9af5d98f81724f2124"
PDF01 = "7ebc04e0bd207844480ea710a2b14b32c015911f886497c0ac91813a42a0ecf2"
RESULT_SCHEMA = "omniforge.single-pdf.v2"
OPTIONS = {"format": "markdown,json", "image_output": "external",
           "include_header_footer": True, "hybrid": False,
           "markdown_page_separator": "<!-- page: %page-number% -->",
           "presentation_revision": "table-layout-list-v2",
           "page_recovery_revision": "odl-single-page-all-or-nothing-v1"}
# Keep the PDF child bounded well inside the document's owned-tree stop
# threshold (library_limits). These limits apply only to this invocation, not system Java.
JVM_OPTIONS = ("-Xms32m", "-Xmx320m", "-XX:+UseSerialGC", "-XX:MaxDirectMemorySize=64m")


def load_installed_runtime():
    """Select a verified shared engine at startup, never during conversion.

    Each queue CLI process keeps this snapshot. The local server calls this only
    after installation completes while PDF worker startup is blocked.
    A changed selected engine is an error, never an implicit fallback/download.
    """
    global ENGINE_VERSION, RUNTIME, JAVA, JAR, JAR_SHA256
    from .tools import selected_odl
    receipt = selected_odl()
    if receipt is not None:
        version = receipt["version"]
        jar = Path(receipt["jar_path"])
        java = Path(receipt["java_path"])
        expected = receipt["jar_sha256"]
        ENGINE_VERSION, RUNTIME = version, Path(receipt["path"])
        JAVA, JAR, JAR_SHA256 = java, jar, expected


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def validate_runtime():
    """Use only the verified local engine; never download or fall back at runtime."""
    if not JAVA.is_file() or not JAR.is_file():
        raise FileNotFoundError("EXISTING_CONVERTER_MISSING")
    if digest(JAR) != JAR_SHA256:
        raise ValueError("CONVERTER_INTEGRITY_MISMATCH")
    return ENGINE_VERSION


def conversion_profile(source=None, *, markdown_with_html=False, split_pdf=False, pdf_chunk_pages=40, split_small=False):
    from .conversion_options import validate
    selected_options = validate(markdown_with_html, split_pdf, pdf_chunk_pages)
    if source is not None and split_pdf:
        from .pdf_chunks import conversion_profile as chunk_profile
        profile = chunk_profile(source, markdown_with_html=markdown_with_html, pdf_chunk_pages=pdf_chunk_pages, split_small=split_small)
        if profile is not None:
            return profile
    # Verify the pinned local engine before inspecting any document.
    version = validate_runtime()
    from .source_image import profile as preservation_profile
    from .source_image import pdf_admission
    admission = pdf_admission(source) if source is not None else None
    if admission and admission['route']=='bounded_source_text_and_image':
        preservation = preservation_profile()
        modules=('convert.py','conversion_options.py','source_image.py','quality.py')
        return {'schema':RESULT_SCHEMA,
                'engine':{'name':'PyMuPDF bounded source text and image preservation','version':preservation['pymupdf_version']},
                'options':{'format':'source_text_markdown_and_verified_regions','hybrid':False,
                           'ocr':False,'jvm_calls':0,'resource_admission':admission,
                           'source_image_preservation':preservation, **selected_options},
                'implementation_sha256':{name:digest(PROJECT/'omniforge'/name) for name in modules}}
    modules = ("convert.py", "conversion_options.py", "pdf_scan_ocr.py", "pdf_scan_ocr_worker.py", "vision_text.py", "pdf_html_tables.py", "quality.py", "layout.py", "tables.py", "evidence.py", "list_markers.py", "pdf_page_recovery.py", "note_package.py", "obsidian_export.py", "markdown_privacy.py", "source_image.py", "word_boundaries.py", "pdf_image_fragments.py")
    return {"schema": RESULT_SCHEMA,
            "engine": {"name": "OpenDataLoader PDF", "version": version,
                       "jar_sha256": digest(JAR), "java_sha256": digest(JAVA)},
            "options": {**OPTIONS, **selected_options, "html_table_postprocessing": "preserve_engine_tables" if markdown_with_html else "repair_merged_tables", "jvm_options": list(JVM_OPTIONS), "source_image_preservation": preservation_profile()},
            "implementation_sha256": {name: digest(PROJECT / "omniforge" / name) for name in modules}}


def conversion_key(source_hash, profile):
    value = json.dumps({"source_sha256": source_hash, "profile": profile}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(value.encode()).hexdigest()


def write_new(path, value):
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    data = value.encode("utf-8") if isinstance(value, str) else value
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def copy_source(source, destination):
    """Exclusive durable input copy with bounded buffers and no symlinks."""
    with os.fdopen(os.open(source,os.O_RDONLY|os.O_NOFOLLOW),'rb') as original:
        fd=os.open(destination,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'wb') as copied:
            while chunk:=original.read(1024*1024):
                copied.write(chunk)
            copied.flush()
            os.fsync(copied.fileno())


def safe_path(path, root):
    path = Path(path).absolute()
    # realpath can retain spelling on case-insensitive macOS volumes. Compare
    # filesystem identities after resolving '..', then reject symlinks below.
    resolved = path.resolve()
    if not any(item.exists() and item.samefile(root.resolve())
               for item in (resolved, *resolved.parents)):
        raise ValueError("PATH_OUTSIDE_APPROVED_ROOT")
    for item in (path, *path.parents):
        if item.is_symlink():
            raise ValueError("SYMLINK_NOT_ALLOWED")
        if item == root:
            break
    return path


def select_pdf(source, fingerprint, *, source_root=None):
    source_root = Path(source_root) if source_root is not None else DATA_ROOT
    if source:
        path = safe_path(Path(source), source_root)
        if path.suffix.lower() != ".pdf" or not path.is_file():
            raise ValueError("PDF_FILE_REQUIRED")
        return path
    if not re.fullmatch(r"[a-f0-9]{64}", fingerprint):
        raise ValueError("INVALID_SOURCE_SHA256")
    matches = []
    for directory, dirs, names in os.walk(source_root, followlinks=False):
        dirs[:] = [n for n in dirs if not n.startswith(".") and not (Path(directory) / n).is_symlink()]
        for name in names:
            if name.lower().endswith(".pdf"):
                candidate = safe_path(Path(directory) / name, source_root)
                if digest(candidate) == fingerprint:
                    matches.append(candidate)
    if len(matches) != 1:
        raise ValueError("SOURCE_SHA256_MUST_MATCH_ONE_FILE")
    return matches[0]


def allocate_run(root):
    root = safe_path(root, PROJECT)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    for index in range(1, 100000):
        run = root / f"run-{index:03d}"
        try:
            run.mkdir(mode=0o700)
            return run
        except FileExistsError:
            continue
    raise ValueError("NO_NEW_RUN_DIRECTORY")


def read_reference(path):
    import pymupdf
    with pymupdf.open(path) as document:
        if document.needs_pass:
            raise ValueError("PASSWORD_REQUIRED")
        pages = [page.get_text("text", sort=True) for page in document]
        image_counts = [len(page.get_images(full=True)) for page in document]
        return pages, {"pages": len(document), "image_objects_per_page": image_counts,
                       "page_text_characters": [len(text.strip()) for text in pages],
                       "embedded_file_count": document.embfile_count(),
                       "reference_engine": "PyMuPDF", "reference_version": pymupdf.VersionBind}


def publish(payload, destination):
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("RESULT_ALREADY_EXISTS")
    os.rename(payload, destination)
    fd = os.open(destination.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def is_complete(run):
    """An output folder or exit code alone never means a committed result."""
    try:
        run = safe_path(run, PROJECT)
        receipt = json.loads(safe_path(run / "completed.json", run).read_text())
        manifest_path = safe_path(run / "results/manifest.json", run)
        if receipt.get("status") != "completed" or digest(manifest_path) != receipt.get("manifest_sha256"):
            return False
        manifest = json.loads(manifest_path.read_text())
        if manifest.get("status") != "converted":
            return False
        for artifact in manifest["artifacts"]:
            path = safe_path(run / "results" / artifact["path"], run / "results")
            if digest(path) != artifact["sha256"]:
                return False
        if manifest.get('processing',{}).get('pdf_reprocess'):
            from .pdf_reprocess import verify_working_inputs as verify_reprocess_inputs
            verify_reprocess_inputs(run/'results',manifest)
        if manifest.get('processing',{}).get('pdf_chunks'):
            from .pdf_chunks import verify_working_inputs
            verify_working_inputs(run/'results',manifest)
        return bool(manifest["artifacts"])
    except (OSError, ValueError, KeyError, TypeError):
        return False


def convert(source, root, timeout=120, *, cancelled=None, on_started=None,
            lock_fd=None, expected_source_hash=None, source_root=None, markdown_with_html=False,
            split_pdf=False, pdf_chunk_pages=40, split_small=False, page_range_child=False):
    from .process import Cancelled, run_process

    def checkpoint():
        if cancelled and cancelled():
            raise Cancelled("CANCELLED")

    checkpoint()
    source = safe_path(source, Path(source_root) if source_root is not None else DATA_ROOT)
    profile = conversion_profile(source, markdown_with_html=markdown_with_html,
                                 split_pdf=split_pdf, pdf_chunk_pages=pdf_chunk_pages, split_small=split_small)
    if profile['options'].get('pdf_chunks'):
        from .pdf_chunks import convert as convert_chunks
        return convert_chunks(source,root,timeout,cancelled=cancelled,on_started=on_started,
            lock_fd=lock_fd,expected_source_hash=expected_source_hash,source_root=source_root,
            markdown_with_html=markdown_with_html,pdf_chunk_pages=pdf_chunk_pages,profile=profile)
    source_stat = source.stat()
    source_hash = digest(source)
    if expected_source_hash is not None and source_hash != expected_source_hash:
        raise ValueError("SOURCE_CHANGED_BEFORE_RUN")
    run = allocate_run(root)
    for name in ("input", "staging", "logs", "tmp"):
        (run / name).mkdir(mode=0o700)
    payload = run / "staging/output"
    payload.mkdir(mode=0o700)
    record = {"schema": profile["schema"], "status": "running",
              "run_id": run.name, "source_id": "sha256:" + source_hash,
              "source_format": "pdf", "input_format": "pdf",
              "format_detection": {"original_extension": ".pdf", "detected_format": "pdf", "container": "pdf",
                                   "engine": "opendataloader-pdf", "extension_mismatch": False},
              "processing": {"actual_engine": "opendataloader-pdf", "ocr_used": False,
                             "intermediate_conversion": {"used": False},
                             "support_limits": {"content": "text layer only; scanned text OCR unsupported",
                                                "formatting": "heuristic relationships; original comparison required",
                                                "images": "engine-exposed embedded images"}},
              "validation_context": {"sample_kind": "not_declared", "quality_approved": False,
                                     "scope": "this input only; no format-wide quality claim"},
              "started_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
              "engine": profile["engine"], "conversion_profile": profile,
              "conversion_key": conversion_key(source_hash, profile),
              "implementation_sha256": {p.name: digest(p) for p in sorted((PROJECT / 'omniforge').glob('*.py'))},
              "options": profile["options"],
              "security": {"additional_sandbox": False, "network_service": None,
                           "scope": "application path checks; existing execution restrictions retained"}}
    write_new(run / "source-map.local.json", {"source_id": record["source_id"], "original_path": str(source)})
    write_new(run / "started.json", record)
    command = None
    try:
        if on_started:
            on_started(run, record)
        checkpoint()
        copy = run / "input/source.pdf"
        copy_source(source,copy)
        if digest(copy) != source_hash:
            raise ValueError("SOURCE_COPY_MISMATCH")
        checkpoint()
        from .native_inspection import inspect as inspect_native
        # Guardian cleanup is confirmed before this returns, releasing native
        # PDF text/font/image caches before the JVM converter is launched.
        pages, reference = inspect_native('read_reference',source=copy,
            work_root=run/'read-only-inspections',deadline_seconds=timeout,
            cancelled=cancelled,lock_fd=lock_fd)
        # The preservation route validates native ActualText before deciding
        # whether every page is empty. Sorted word reconstruction alone may
        # have dropped that text. Ordinary converter admission stays unchanged.
        if (not any(text.strip() for text in pages)
                and profile['options'].get('resource_admission',{}).get('route')!='bounded_source_text_and_image'):
            # A scan: no page has a text layer. It used to be refused here (OCR_REQUIRED_NO_EXTRACTABLE_TEXT).
            # Its pages are now read on this Mac, as a result that always needs review. A PDF with a text
            # layer on any page never takes this branch, so its conversion is unchanged.
            from . import pdf_scan_ocr
            if len(pages)>pdf_scan_ocr.MAX_PAGES:raise ValueError("OCR_REQUIRED_NO_EXTRACTABLE_TEXT")
            quality,recognition=pdf_scan_ocr.convert_scanned(copy,payload,run,page_count=len(pages),
                timeout=timeout,cancelled=cancelled,lock_fd=lock_fd,allow_unrecognized=page_range_child)
            record.update(quality=quality,reference={**reference,'reference_text_policy':'none: source has no text layer'},
                          result_kind='scanned_page_text_recognition',
                          source_unchanged=digest(source)==source_hash,
                          copy_unchanged=digest(copy)==source_hash)
            record['format_detection']['engine']='apple-vision-text-recognition'
            record['processing'].update(actual_engine='Apple Vision on-device text recognition',ocr_used=True,
                opendataloader_calls=0,jvm_calls=0,scan_text_recognition=recognition,
                implementation_sha256={name:digest(PROJECT/'omniforge'/name) for name in pdf_scan_ocr.modules()},
                support_limits={'content':'recognized text of scanned pages; candidate only, original comparison required',
                                'formatting':'reading order and table rows by position; headings and cells not reconstructed',
                                'images':'page images not included'})
            if not record['source_unchanged'] or not record['copy_unchanged']:raise ValueError('INPUT_CHANGED')
            write_new(payload/'quality.json',quality)
            record['artifacts']=[{'path':str(p.relative_to(payload)),'bytes':p.stat().st_size,'sha256':digest(p)}
                                 for p in sorted(payload.rglob('*')) if p.is_file()]
            record.update(status='converted',result_directory='results',markdown='source.md')
            write_new(payload/'manifest.json',record)
            checkpoint()
            publish(payload,run/'results')
            write_new(run/'completed.json',{'status':'completed','quality_status':'needs_review',
                'result_kind':'scanned_page_text_recognition',
                'manifest_sha256':digest(run/'results/manifest.json')})
            if not is_complete(run):raise ValueError('COMPLETION_READBACK_FAILED')
            return run,record
        if profile['options'].get('resource_admission',{}).get('route')=='bounded_source_text_and_image':
            from .source_image import preserve_complex_pdf
            _,quality,preservation=preserve_complex_pdf(copy,payload,pages,
                cancelled=cancelled,lock_fd=lock_fd,
                actualtext_pages=sorted(set(list(profile['options']['resource_admission'].get('actualtext_glyph_preservation',{}).get('pages',()))
                    + list(profile['options']['resource_admission'].get('actualtext_sort_preservation',{}).get('pages',())))))
            preserved_text=json.loads((payload/'text-evidence.json').read_text())
            reference={**reference,
                       'page_text_characters':[len(row['text'].strip()) for row in preserved_text['pages']],
                       'reference_text_policy':preserved_text['extraction_policy'],
                       'native_order_pages':[row['page'] for row in preserved_text['pages']
                           if row['text_extraction']['selected_order']=='native']}
            record.update(quality=quality,reference=reference,
                          result_kind='bounded_source_text_and_partial_images',
                          source_unchanged=digest(source)==source_hash,
                          copy_unchanged=digest(copy)==source_hash)
            record['format_detection']['engine']='pymupdf-source-text-preservation'
            record['processing'].update(actual_engine='PyMuPDF bounded source text and image preservation',
                opendataloader_calls=0,jvm_calls=0,
                resource_admission=profile['options']['resource_admission'],
                source_image_preservation={'status':preservation['status'],
                    'images':len(preservation['assets']),'blocked':len(preservation['blocked']),
                    'quality_approved':False,'normal_markdown_conversion_complete':False,
                    'normal_source_text_preserved':True})
            if profile['options']['resource_admission'].get('actualtext_glyph_preservation'):
                record['processing']['actualtext_glyph_preservation']=profile['options']['resource_admission']['actualtext_glyph_preservation']
                record['processing']['html_table_option_application']={
                    'requested':markdown_with_html,'applied':False,
                    'reason':'source_actualtext_and_original_page_images; editable table reconstruction not performed'}
            if not record['source_unchanged'] or not record['copy_unchanged']:raise ValueError('INPUT_CHANGED')
            write_new(payload/'quality.json',quality)
            record['artifacts']=[{'path':str(p.relative_to(payload)),'bytes':p.stat().st_size,'sha256':digest(p)}
                                 for p in sorted(payload.rglob('*')) if p.is_file()]
            record.update(status='converted',result_directory='results',markdown='source.md')
            write_new(payload/'manifest.json',record)
            checkpoint()
            publish(payload,run/'results')
            write_new(run/'completed.json',{'status':'completed','quality_status':'needs_review',
                'result_kind':'bounded_source_text_and_partial_images',
                'manifest_sha256':digest(run/'results/manifest.json')})
            if not is_complete(run):raise ValueError('COMPLETION_READBACK_FAILED')
            return run,record
        checkpoint()
        command = [str(JAVA), *JVM_OPTIONS, "-XX:-UsePerfData", "-Djava.awt.headless=true", "-Dapple.awt.UIElement=true",
                   "-Djava.io.tmpdir=" + str(run / "tmp"), "-Duser.home=" + str(run / "tmp"),
                   "-jar", str(JAR), "--hybrid", "off", "--format", OPTIONS["format"],
                   "--image-output", OPTIONS["image_output"],
                   "--markdown-page-separator", OPTIONS["markdown_page_separator"]]
        if markdown_with_html:
            command.append("--markdown-with-html")
        if OPTIONS["include_header_footer"]:
            command.append("--include-header-footer")
        command.extend(["--output-dir", str(payload), str(copy)])
        write_new(run / "logs/command.json", command)
        env = {"PATH": "/usr/bin:/bin", "TMPDIR": str(run / "tmp"), "LANG": "en_US.UTF-8"}
        process_started=time.monotonic()
        with (run / "logs/converter.stdout.txt").open("xb") as out, (run / "logs/converter.stderr.txt").open("xb") as err:
            try:
                exit_code = run_process(command, cwd=run, env=env, stdout=out, stderr=err,
                                        timeout=timeout, cancelled=cancelled, lock_fd=lock_fd, deny_network=True)
            except (Cancelled, subprocess.TimeoutExpired) as exc:
                write_new(run / "logs/process.json", {"exit_code": None,
                          "status": "cancelled" if isinstance(exc, Cancelled) else "timeout"})
                raise
        write_new(run / "logs/process.json", {"exit_code": exit_code})
        if exit_code != 0:
            from .pdf_page_recovery import jvm_memory_exhausted,recover
            if not jvm_memory_exhausted(run / "logs/converter.stderr.txt"):
                raise RuntimeError("CONVERTER_NONZERO_EXIT")
            payload,recovery= recover(copy,run,command,env,max(0,timeout-(time.monotonic()-process_started)),
                source_hash,pages,cancelled=cancelled,lock_fd=lock_fd)
            record['processing']['page_recovery']=recovery
            record['processing']['intermediate_conversion']={'used':True,'format':'single-page-pdf',
                'reason':'PDF_JVM_MEMORY_LIMIT','source_rewritten':False,'cross_page_relationships':'not_verified'}
        checkpoint()
        markdown_path = payload / "source.md"
        json_path = payload / "source.json"
        if not markdown_path.is_file() or not json_path.is_file():
            raise ValueError("MISSING_CONVERTER_OUTPUT")
        document = json.loads(json_path.read_text())
        if not document:
            raise ValueError("EMPTY_STRUCTURED_OUTPUT")
        markdown = markdown_path.read_text()
        # Tiled backgrounds can yield hundreds of thousands of tiny image
        # links; take them out before any check or note sees them.
        from .pdf_image_fragments import prune as prune_image_fragments
        markdown, document, fragment_report = prune_image_fragments(
            markdown, document, payload, run / "tmp/odl-image-fragments")
        if fragment_report["fragment_elements"]:
            markdown_path.write_text(markdown)
            json_path.write_text(json.dumps(document, ensure_ascii=False))
        record["processing"]["image_fragments"] = fragment_report
        write_new(payload / "source.odl.md", markdown)
        raw_quality = assess(pages, markdown, payload, document)
        write_new(payload / "quality.odl.json", raw_quality)
        # Collect the source's bounded visible glyph proof in its owned
        # inspector after JVM cleanup, before this interpreter imports native
        # PDF code. Apply spaces only after existing table/layout repairs.
        from .word_boundaries import inspect_plan,apply as apply_word_boundaries
        boundary_plan=inspect_plan(copy,payload,run/'word-boundary-inspections',
            timeout-(time.monotonic()-process_started),cancelled=cancelled,lock_fd=lock_fd)
        if markdown_with_html:
            # Engine HTML may include rowspan/colspan and repeated text. Running
            # paragraph/list replacement inside these blocks can corrupt them.
            from .pdf_html_tables import report as html_table_report
            table_report = html_table_report(markdown, document)
        else:
            markdown, table_report = improve_tables(markdown, document, only_merged=True)
        checkpoint()
        import pymupdf
        with pymupdf.open(copy) as source_document:
            if markdown_with_html:
                layout_report = {"regions": [], "changed_regions": 0, "method": "preserve_engine_html", "visual_confirmation": "not_performed"}
                list_report = {"status": "skipped_to_preserve_html", "changed_regions": 0}
            else:
                markdown, layout_report = improve_layout(markdown, document, source_document)
                markdown, list_report = preserve_list_symbols(markdown, document, source_document)
            write_new(payload/'source.word-boundaries.before.md',markdown)
            markdown, boundary_report=apply_word_boundaries(markdown,document,boundary_plan)
            write_new(payload/'word-boundaries.json',{'plan':boundary_plan,'application':boundary_report})
            record['processing']['word_boundaries']=boundary_report
            coordinates = coordinate_evidence(document, source_document)
        markdown_path.write_text(markdown)
        quality = assess(pages, markdown, payload, document)
        quality['dimensions']['execution'] = {'status': 'succeeded', 'converter_exit_code': exit_code,
                                               'nonempty_markdown_and_json': True}
        if record['processing'].get('page_recovery'):
            quality['dimensions']['execution'].update(initial_converter_exit_code=exit_code,
                converter_exit_code=0,page_recovery='all_pages_validated')
            quality['review_reasons'].append('pdf_page_recovery_cross_page_relationships_not_verified')
        quality['dimensions']['relationships'] = {'status': 'coordinate_checks_only',
            'tables': table_report, 'layout': layout_report, 'list_markers': list_report, 'word_boundaries':boundary_report,'pdf_cell_coordinates': coordinates,
            'semantic_review': 'not_performed'}
        if boundary_report['status']=='held':quality['review_reasons'].append('pdf_word_boundary_collection_held')
        if coordinates['mismatching_cells']:
            quality['review_reasons'].append('pdf_table_cell_text_difference')
        if table_report['issues'] or any(r['status']=='unchanged' for r in layout_report['regions']):
            quality['review_reasons'].append('relationship_repair_held')
        if table_report['tables_seen'] or layout_report['regions']:
            quality['review_reasons'].append('relationships_require_visual_review')
        from .source_image import apply as preserve_source_image
        markdown, source_image_evidence = preserve_source_image(copy, payload, markdown, quality,
            document=document, cancelled=cancelled, lock_fd=lock_fd)
        markdown_path.write_text(markdown)
        record['processing']['source_image_preservation'] = {
            'status': source_image_evidence['status'], 'images': len(source_image_evidence['assets']),
            'blocked': len(source_image_evidence['blocked']), 'quality_approved': False}
        for original in source_image_evidence['assets']:
            quality['assets'].append({'path': original['image'], 'sha256': original['image_sha256'],
                                     'bytes': (payload / original['image']).stat().st_size,
                                     'kind': 'verified_original_region'})
        for asset in quality["assets"]:
            image = pymupdf.Pixmap(payload / asset["path"])
            asset.update(width=image.width, height=image.height, decoded=True)
            if image.width <= 0 or image.height <= 0:
                raise ValueError("INVALID_IMAGE_DIMENSIONS")
        quality['dimensions']['images']['decode'] = 'passed' if quality['assets'] else 'no_assets'
        with pymupdf.open(copy) as source_document:
            quality['dimensions']['images']['pdf_pixel_comparison'] = image_evidence(source_document,quality['assets'],payload)
        if sum(reference["image_objects_per_page"]) and not quality["assets"]:
            quality["review_reasons"].append("source_has_images_but_no_markdown_assets")
        if reference["embedded_file_count"]:
            quality["review_reasons"].append("embedded_attachments_not_extracted")
        if quality["review_reasons"]:
            quality["status"] = "needs_review"
        record.update(reference=reference, quality=quality)
        record["source_unchanged"] = digest(source) == source_hash and source.stat().st_mtime_ns == source_stat.st_mtime_ns
        record["copy_unchanged"] = digest(copy) == source_hash
        if not record["source_unchanged"] or not record["copy_unchanged"]:
            raise ValueError("INPUT_CHANGED")
        checkpoint()
        write_new(payload / "quality.json", quality)
        record["artifacts"] = [{"path": str(p.relative_to(payload)), "bytes": p.stat().st_size, "sha256": digest(p)}
                               for p in sorted(payload.rglob("*")) if p.is_file()]
        record.update(status="converted", result_directory="results", markdown="source.md")
        write_new(payload / "manifest.json", record)
        for item in payload.rglob("*"):
            if item.is_symlink():
                raise ValueError("OUTPUT_SYMLINK")
            if item.is_file():
                with item.open("rb") as handle:
                    os.fsync(handle.fileno())
        checkpoint()
        publish(payload, run / "results")
        write_new(run / "completed.json", {"status": "completed", "quality_status": quality["status"],
                  "manifest_sha256": digest(run / "results/manifest.json")})
        if not is_complete(run):
            raise ValueError("COMPLETION_READBACK_FAILED")
        return run, record
    except (Exception, KeyboardInterrupt) as exc:
        try:
            source_unchanged = digest(source) == source_hash
        except OSError:
            source_unchanged = None
        failure = {"status": "cancelled" if isinstance(exc, (Cancelled, KeyboardInterrupt)) else "failed", "error_type": type(exc).__name__,
                   "error": str(exc) if isinstance(exc, (ValueError, RuntimeError)) else type(exc).__name__,
                   "result_directory_exists": (run / "results").is_dir(),
                   "source_unchanged": source_unchanged,
                   "command_record": "logs/command.json" if command else None}
        try:
            write_new(run / "failure.json", failure)
        except OSError as recording_error:
            if isinstance(exc, OSError) and exc.errno in (errno.ENOSPC, errno.EDQUOT):
                raise exc from recording_error
            raise
        print(json.dumps({"status": "failed", "run": str(run), "error": failure["error"]}), file=sys.stderr)
        raise


def main():
    parser = argparse.ArgumentParser(description="One local PDF to Markdown; existing tools only")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--source")
    group.add_argument("--source-sha256", default=PDF01)
    parser.add_argument("--runs", type=Path, default=PROJECT / ".local-runs/pdf-01")
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--markdown-with-html", action="store_true", help="Preserve PDF tables as HTML inside Markdown")
    args = parser.parse_args()
    try:
        source = select_pdf(args.source, args.source_sha256)
        run, record = convert(source, args.runs, args.timeout, markdown_with_html=args.markdown_with_html)
        print(json.dumps({"status": record["status"], "run": str(run),
                          "quality": record["quality"]["status"], "pages": record["reference"]["pages"],
                          "source_unchanged": record["source_unchanged"]}, ensure_ascii=False))
        return 0
    except (Exception, KeyboardInterrupt) as exc:
        print(json.dumps({"status": "failed", "error_type": type(exc).__name__}), file=sys.stderr)
        return 1


# No network or installation is performed here; resolve already verified files.
load_installed_runtime()
