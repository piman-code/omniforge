"""Explicit, selected-page preservation for math PDFs; no OCR or formula guesses."""
import argparse
import datetime
import json
from pathlib import Path

from .convert import DATA_ROOT, PROJECT, allocate_run, digest, safe_path, write_new

MAX_SELECTED_PAGES = 8


def parse_pages(value):
    """One-based, explicit page numbers. Do not silently expand to a whole PDF."""
    try:
        pages = [int(part.strip()) for part in value.split(",")]
    except (ValueError, AttributeError) as exc:
        raise ValueError("EXPLICIT_PAGE_NUMBERS_REQUIRED") from exc
    if not pages or len(pages) > MAX_SELECTED_PAGES or len(set(pages)) != len(pages) or any(n < 1 for n in pages):
        raise ValueError("SELECT_ONE_TO_EIGHT_DISTINCT_PAGES")
    return pages


def preserve_pdf(source, pages, runs, dpi=216):
    """Create a new local run with portable page images and separate raw extraction.

    Reading Markdown deliberately contains no reconstructed formulas. Embedded
    PDF text is retained verbatim for review and is never claimed as correct OCR.
    Full-page rendering retains blank boxes, graph axes, and reading order.
    """
    import pymupdf

    source = safe_path(Path(source), DATA_ROOT)
    if not source.is_file() or source.suffix.lower() != ".pdf":
        raise ValueError("PDF_FILE_REQUIRED")
    if not isinstance(dpi, int) or not 72 <= dpi <= 300:
        raise ValueError("DPI_MUST_BE_72_TO_300")
    pages = parse_pages(",".join(str(n) for n in pages))
    with source.open("rb") as handle:
        if handle.read(5) != b"%PDF-":
            raise ValueError("PDF_SIGNATURE_REQUIRED")
    source_hash = digest(source)
    with pymupdf.open(source) as document:
        if document.needs_pass:
            raise ValueError("PASSWORD_REQUIRED")
        if any(n > len(document) for n in pages):
            raise ValueError("PAGE_OUT_OF_RANGE")
        run = allocate_run(runs)
        results = run / "results"
        results.mkdir(mode=0o700)
        (results / "source_images").mkdir(mode=0o700)
        (results / "extracted").mkdir(mode=0o700)
        records = []
        markdown = [
            "# 수학 자료 원문 보존", "",
            "> 명시적 원문 보존 모드입니다. 수식·숫자·빈칸·그래프를 추측하여 복원하지 않았습니다.",
            "> 아래 이미지는 원본 PDF의 선택 페이지를 렌더한 것입니다. 검색 가능한 수식 복원이 완료된 결과가 아닙니다.",
            "", "[출처·품질 안내](QUALITY.md)", "",
        ]
        selected_pdf = pymupdf.open()
        for selected_pdf_page, original_page in enumerate(pages, start=1):
            page = document[original_page - 1]
            selected_pdf.insert_pdf(document, from_page=original_page - 1, to_page=original_page - 1, links=False, annots=True)
            image_ref = f"source_images/page-{original_page:03d}.png"
            text_ref = f"extracted/page-{original_page:03d}.txt"
            raw = page.get_text("text", sort=False)
            pixmap = page.get_pixmap(matrix=pymupdf.Matrix(dpi / 72, dpi / 72), alpha=False)
            write_new(results / image_ref, pixmap.tobytes("png"))
            write_new(results / text_ref, raw)
            decoded = pymupdf.Pixmap(str(results / image_ref))
            if (decoded.width, decoded.height) != (pixmap.width, pixmap.height):
                raise ValueError("PAGE_IMAGE_DECODE_MISMATCH")
            record = {
                "original_page": original_page,
                "selected_pdf_page": selected_pdf_page,
                "pdf_page_label": page.get_label(),
                "image": image_ref, "raw_extraction": text_ref,
                "image_pixels": [pixmap.width, pixmap.height],
                "image_sha256": digest(results / image_ref),
                "raw_extraction_sha256": digest(results / text_ref),
                "raw_text_characters": len(raw),
                "raw_private_use_characters": sum(0xE000 <= ord(c) <= 0xF8FF or 0xF0000 <= ord(c) <= 0xFFFFD or 0x100000 <= ord(c) <= 0x10FFFD for c in raw),
                "formula_search_reconstruction_complete": False,
                "needs_review": True,
            }
            records.append(record)
            markdown.extend([
                f"<!-- page: {original_page} -->", "",
                f"## 원본 PDF {original_page}쪽", "",
                f"[원본 {original_page}쪽 PDF 보기](selected-pages.pdf#page={selected_pdf_page}) · [이미지 크게 보기]({image_ref}) · [추출 원문 보기]({text_ref})", "",
                f"![원본 PDF {original_page}쪽: 수식·그래프·빈칸 원문 보존]({image_ref})", "",
                "추출 원문은 별도 검토 자료입니다. 문자 분절이나 잘못 매핑된 글자가 남을 수 있으므로 수식 확인에는 위 원문 이미지를 사용하세요.", "",
            ])
        write_new(results / "selected-pages.pdf", selected_pdf.tobytes(garbage=3, deflate=True))
        selected_pdf.close()
        with pymupdf.open(results / "selected-pages.pdf") as copied:
            for selected_page, original_page in enumerate(pages):
                expected = document[original_page - 1].get_pixmap(matrix=pymupdf.Matrix(dpi / 72, dpi / 72), alpha=False)
                actual = copied[selected_page].get_pixmap(matrix=pymupdf.Matrix(dpi / 72, dpi / 72), alpha=False)
                if (actual.width, actual.height, actual.samples) != (expected.width, expected.height, expected.samples):
                    raise ValueError("SELECTED_PDF_RENDER_MISMATCH")
        if digest(source) != source_hash:
            raise ValueError("SOURCE_CHANGED_DURING_PRESERVATION")
        manifest = {
            "schema": "omniforge.math-preservation.v1",
            "status": "preserved_needs_review",
            "mode": "explicit_source_page_preservation",
            "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "source_pdf_path": str(source), "source_filename": source.name,
            "source_sha256": source_hash, "source_total_pages": len(document),
            "source_id": "sha256:" + source_hash,
            "engine": {"name": "PyMuPDF page preservation", "version": pymupdf.VersionBind},
            "quality": {"status": "needs_review", "review_reasons": ["formula_search_reconstruction_not_performed"]},
            "preservation": {"mode": "explicit_source_page_preservation", "selected_pages": pages,
                             "formula_search_reconstruction_complete": False, "ocr_used": False},
            "selected_pages": pages, "renderer": "PyMuPDF", "renderer_version": pymupdf.VersionBind,
            "dpi": dpi, "ocr_used": False, "formula_search_reconstruction_complete": False,
            "selected_pdf": "selected-pages.pdf", "selected_pdf_sha256": digest(results / "selected-pages.pdf"),
            "selected_pdf_render_matches_source": True,
            "pages": records,
        }
        write_new(results / "source.md", "\n".join(markdown))
        write_new(results / "page-map.json", {"source_id": "sha256:" + source_hash,
            "source_filename": source.name, "source_total_pages": len(document), "pages": records})
        write_new(results / "QUALITY.md", "\n".join([
            "# 출처·품질 안내", "",
            "- `source.md`: 페이지 단위 읽기용 Markdown. 손상 수식 텍스트나 그래프를 격자 표로 재작성하지 않았습니다.",
            "- `source_images/`: 원본 PDF 선택 페이지의 렌더 이미지. 상대 경로로 묶여 이동해도 연결됩니다.",
            "- `extracted/`: PDF 문자 계층에서 변경 없이 추출한 원문. OCR 결과가 아니며 수식 정확성을 보장하지 않습니다.",
            "- `selected-pages.pdf`: 선택한 원본 페이지만 복사한 PDF. Markdown 링크의 PDF 쪽 번호와 원본 쪽 번호 대응은 manifest에 기록됩니다.",
            "- `page-map.json`: 원본 이름·SHA-256, 원본 쪽 번호와 선택 PDF 쪽 번호, 렌더 및 품질 상태.", "",
            f"원본 PDF 총 {len(document)}쪽 중 {', '.join(map(str, pages))}쪽만 보존했습니다. 전체 문서 OCR은 실행하지 않았습니다.", "",
            "이미지로 보존한 수식·그래프는 검색 가능한 수식 복원 완료가 아닙니다. 이미지에서 직접 읽고 확인해야 합니다.",
            "원문 페이지의 수식·숫자·빈칸을 추가하거나 임의 문자로 치환하지 않았습니다.",
            "문서의 검색·편집·보조공학 활용성에는 제한이 남습니다. 확정 문서로 사용하기 전에 원문 페이지를 검토하세요.", "",
        ]))
        manifest['artifacts'] = [{'path': str(p.relative_to(results)), 'bytes': p.stat().st_size,
                                  'sha256': digest(p)} for p in sorted(results.rglob('*')) if p.is_file()]
        write_new(results / "manifest.json", manifest)
        write_new(run / "completed.json", {"status": "completed", "result_status": "preserved_needs_review", "manifest_sha256": digest(results / "manifest.json")})
    return run


def is_preservation_complete(run):
    """Verify committed selected-page artifacts without calling them converted."""
    try:
        run = safe_path(run, PROJECT)
        receipt = json.loads(safe_path(run / "completed.json", run).read_text())
        results = safe_path(run / "results", run)
        manifest_path = safe_path(results / "manifest.json", results)
        if receipt.get("status") != "completed" or digest(manifest_path) != receipt.get("manifest_sha256"):
            return False
        manifest = json.loads(manifest_path.read_text())
        if manifest.get("schema") != "omniforge.math-preservation.v1" or manifest.get("status") != "preserved_needs_review":
            return False
        if manifest.get("formula_search_reconstruction_complete") is not False or manifest.get("ocr_used") is not False:
            return False
        if not manifest.get('artifacts'):
            return False
        for artifact in manifest['artifacts']:
            if digest(safe_path(results / artifact['path'], results)) != artifact['sha256']:
                return False
        if digest(safe_path(results / manifest["selected_pdf"], results)) != manifest["selected_pdf_sha256"]:
            return False
        for record in manifest["pages"]:
            for name, hash_name in (("image", "image_sha256"), ("raw_extraction", "raw_extraction_sha256")):
                if digest(safe_path(results / record[name], results)) != record[hash_name]:
                    return False
        from .quality import check_assets
        check_assets(safe_path(results / "source.md", results).read_text(), results)
        return True
    except (OSError, ValueError, KeyError, TypeError):
        return False


def main(argv=None):
    parser = argparse.ArgumentParser(description="수학 PDF의 명시적으로 선택한 대표 페이지만 원문 이미지로 보존")
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--pages", required=True, help="원본 PDF 쪽 번호, 예: 2,5 (1부터, 최대 8쪽)")
    parser.add_argument("--runs", type=Path, default=PROJECT / ".local-runs/math-preservation")
    parser.add_argument("--dpi", type=int, default=216)
    args = parser.parse_args(argv)
    try:
        run = preserve_pdf(args.source, parse_pages(args.pages), args.runs, args.dpi)
    except (ValueError, OSError) as exc:
        parser.exit(1, f"원문 보존 실패: {exc}\n")
    print(json.dumps({"run": str(run), "status": "preserved_needs_review"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
