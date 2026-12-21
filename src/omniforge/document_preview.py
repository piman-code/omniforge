"""Bounded read-only source previews. No source rendering, writes or HTML execution."""
import hashlib
import io
import os
from pathlib import Path
import zipfile

MAX_SOURCE_BYTES = 32 * 1024**2
MAX_THUMBNAIL_BYTES = 4 * 1024**2
MAX_ARCHIVE_FILES = 12000


def _image_type(data):
    if data.startswith(b'\x89PNG\r\n\x1a\n'): return 'image/png'
    if data.startswith(b'\xff\xd8\xff'): return 'image/jpeg'
    return None


def _verified_image(data, *, thumbnail=False):
    from PIL import Image, UnidentifiedImageError
    if not (_image_type(data) or thumbnail and data.startswith(b'BM')): return None
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.width > 8192 or image.height > 8192 or image.width * image.height > 4_000_000:
                return None
            if image.format == 'BMP' and thumbnail:
                out = io.BytesIO()
                image.convert('RGB').save(out, format='PNG')
                return out.getvalue(), 'image/png'
            mime = _image_type(data)
            if image.format not in {'PNG', 'JPEG'} or mime is None: return None
            image.verify()
            return data, mime
    except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError):
        return None


def read_preview(descriptor, suffix):
    """Use the already snapshot-checked descriptor; reject active image formats."""
    if os.fstat(descriptor).st_size > MAX_SOURCE_BYTES:
        return {'kind': 'unsupported', 'reason': 'SOURCE_PREVIEW_SIZE_LIMIT'}, None
    with os.fdopen(os.dup(descriptor), 'rb') as reader:
        reader.seek(0)
        data = reader.read(MAX_SOURCE_BYTES + 1)
    if len(data) > MAX_SOURCE_BYTES:
        return {'kind': 'unsupported', 'reason': 'SOURCE_PREVIEW_SIZE_LIMIT'}, None
    source_sha = hashlib.sha256(data).hexdigest()
    meta = {'source_sha256': source_sha}
    if suffix == '.pdf':
        if not data[:1024].lstrip().startswith(b'%PDF-'):
            return {**meta, 'kind':'unsupported','reason':'SOURCE_PREVIEW_PDF_INVALID'}, None
        return {**meta,'kind':'pdf','content_type':'application/pdf','fidelity':'original_bytes'}, data
    if suffix in {'.png','.jpg','.jpeg'}:
        image = _verified_image(data)
        if image:
            data, mime = image
            return {**meta,'kind':'image','content_type':mime,'fidelity':'original_bytes'}, data
        return {**meta,'kind':'unsupported','reason':'SOURCE_PREVIEW_IMAGE_INVALID'}, None
    if suffix in {'.hwpx','.hwp','.docx','.pptx','.xlsx'}:
        thumbnail = None
        embedded_text = None
        if suffix == '.hwp':
            try:
                import olefile
                with olefile.OleFileIO(io.BytesIO(data)) as archive:
                    if archive.exists('PrvImage') and archive.get_size('PrvImage') <= MAX_THUMBNAIL_BYTES:
                        thumbnail = archive.openstream('PrvImage').read(MAX_THUMBNAIL_BYTES+1)
                    if archive.exists('PrvText') and archive.get_size('PrvText') <= 256 * 1024:
                        embedded_text = archive.openstream('PrvText').read(256 * 1024 + 1)
            except (OSError, ValueError, ImportError):
                thumbnail = None
        else:
            try:
                with zipfile.ZipFile(io.BytesIO(data)) as archive:
                    if len(archive.infolist()) > MAX_ARCHIVE_FILES:
                        return {**meta,'kind':'unsupported','reason':'SOURCE_PREVIEW_CONTAINER_LIMIT'}, None
                    choices = ('Preview/PrvImage.png','Preview/PrvImage.jpg') if suffix == '.hwpx' else ('docProps/thumbnail.png','docProps/thumbnail.jpeg','docProps/thumbnail.jpg')
                    for name in choices:
                        matches=[entry for entry in archive.infolist() if entry.filename==name]
                        if len(matches)==1 and not matches[0].flag_bits & 1 and matches[0].file_size <= MAX_THUMBNAIL_BYTES:
                            with archive.open(matches[0]) as member:
                                thumbnail=member.read(MAX_THUMBNAIL_BYTES+1)
                            break
                    text_entries=[entry for entry in archive.infolist() if entry.filename=='Preview/PrvText.txt']
                    if len(text_entries)==1 and not text_entries[0].flag_bits & 1 and text_entries[0].file_size <= 256 * 1024:
                        with archive.open(text_entries[0]) as member:
                            embedded_text=member.read(256 * 1024 + 1)
            except (zipfile.BadZipFile, RuntimeError, OSError, ValueError):
                thumbnail=None
        image = _verified_image(thumbnail, thumbnail=True) if thumbnail and len(thumbnail)<=MAX_THUMBNAIL_BYTES else None
        if image:
            thumbnail, mime = image
            return {**meta,'kind':'image','content_type':mime,'fidelity':'embedded_thumbnail','reason':'SOURCE_PREVIEW_THUMBNAIL_ONLY'}, thumbnail
        if embedded_text is not None and len(embedded_text) <= 256 * 1024:
            try:
                encoding = 'utf-16' if embedded_text.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-16le' if suffix=='.hwp' else 'utf-8-sig'
                text = embedded_text.decode(encoding, errors='strict')
                if not any(ord(char)<32 and char not in '\n\r\t' for char in text):
                    return {**meta,'kind':'text','preview_text':text,'fidelity':'embedded_text','reason':'SOURCE_PREVIEW_FIRST_PAGE_TEXT_ONLY'}, None
            except UnicodeError: pass
        return {**meta,'kind':'unsupported','reason':'SOURCE_PREVIEW_LOCAL_RENDER_UNAVAILABLE'}, None
    return {**meta,'kind':'unsupported','reason':'SOURCE_PREVIEW_FORMAT_UNSUPPORTED'}, None
