# OmniForge 개발 안내

아래 명령은 모두 저장소 맨 위에서 실행합니다.

## 폴더

| 폴더·파일 | 내용 |
|---|---|
| `src/omniforge/`, `src/run_omniforge.py` | Python 서버와 웹 화면. 앱을 만들 때 그대로 `Contents/Resources/candidate/`로 들어갑니다. |
| `native/OmniForge.swift` | 맥 앱 껍데기(AppKit·WebKit). 빌드할 때 컴파일합니다. |
| `tests/` | 합성 자료만 쓰는 회귀 시험(Python·Node). 실제 사용자 문서를 쓰지 않습니다. |
| `scripts/` | 시험 실행(`test_product.py`), 정규 검증(`verify_product.py`), 앱 조립(`build_app.py`). |
| `build-inputs.json` | 빌드 재료(런타임 묶음)의 파일 목록과 SHA-256. |
| `build-inputs/macos-arm64-v1/` | 빌드 재료 자체(Python·Java·Node·LibreOffice·OCR·엔진, 약 1.5GB). git에 넣지 않습니다. 받는 방법은 아직 정리 중입니다. |
| `build-inputs/libreoffice-sources/` | 앱에 함께 넣는 LibreOffice 라이브러리 원본 소스 4개. git에 넣지 않습니다. `scripts/build_app.py`의 `LIBREOFFICE_SOURCES`에 적힌 파일을 `LIBREOFFICE_SOURCE_URL`(LibreOffice 공식 미러)에서 받아 두면, 빌드가 SHA-256을 확인한 뒤 앱의 `build-source/libreoffice-sources/`에 넣습니다. 없거나 다르면 빌드가 멈춥니다. |

## 커밋 전 검사

clone한 뒤 한 번 켜 두세요. 개인 이메일이나 이 맥의 홈 폴더 경로(`/Users/<이름>/`)가 든 변경, GitHub noreply가 아닌 작성자 이메일로 만든 커밋을 막습니다.

```sh
git config core.hooksPath .githooks
git config user.email <id>+<login>@users.noreply.github.com
```

## 버전

버전은 `src/omniforge/__init__.py`의 `__version__` 한 곳에서 정합니다. 빌드가 이 값을 앱의 `CFBundleShortVersionString`에 넣습니다. 화면 아래 줄(`workspace.html`의 `of-app-version`)도 같은 값이어야 하고, `tests/test_version_single_source.py`가 이를 확인합니다.

## 시험

```sh
python3 -B scripts/test_product.py
```

Python만 돌리거나 한 묶음만 돌릴 수도 있습니다.

```sh
python3 -B scripts/test_product.py --python-only --pattern test_storage_contracts.py
```

Node 시험은 빌드 재료 안의 Node를 씁니다. 화면 시험의 브라우저 부분을 돌리려면 두 환경변수가 필요합니다.

- `OMNIFORGE_FIXTURE_CHROMIUM`: Playwright Chromium(headless shell) 실행 파일 경로
- `OMNIFORGE_BROWSER_MODULES`: Playwright가 든 `node_modules` 경로

`test_product.py`에서는 둘 중 하나라도 없으면 브라우저 부분이 `SKIPPED`로 기록되고, 정규 검증은 그 보고를 받지 않습니다. 건너뛴 시험은 통과로 세지 않습니다.

## 개발용 환경변수

| 변수 | 쓰임 |
|---|---|
| `OMNIFORGE_DATA_ROOT` | 개발용 서버·CLI의 기본 입력 폴더. 없으면 `~/OmniForge-inputs`. 앱은 실행 인자로 따로 정합니다. |
| `OMNIFORGE_ENGINE_REGISTRY` | 이미 설치·검증된 엔진 영수증 폴더. Kordoc이 있어야 도는 시험 3개가 이것을 읽습니다(설치·내려받기는 하지 않음). 없으면 그 시험은 건너뛰고, 정규 검증은 건너뛴 시험이 있는 보고를 받지 않습니다. |
| `OMNIFORGE_LIBREOFFICE_APP` | 문서 그림을 만들 `LibreOfficeDev.app` 경로. 없으면 앱 안에서는 `runtime/libreoffice/`, 개발 checkout에서는 `build-inputs/` 안의 것을 씁니다. |

## 앱 만들기

빌더는 정규 검증을 통과한 결과만 받습니다. 출력 경로는 매번 새로 정하고, 이미 있는 결과를 덮어쓰지 않습니다.

```sh
python3 -B scripts/verify_product.py \
  --output .local-runs/my-verification/run-001/evidence \
  --quality-run src/.local-runs/my-quality/run-001
python3 -B scripts/build_app.py \
  --manifest build-inputs.json \
  --output .local-runs/my-build/run-001/build/OmniForge.app \
  --build 20261221.1 \
  --verification .local-runs/my-verification/run-001/evidence/VERIFICATION.json
```

빌더가 하는 일:
- 빌드 재료를 복제하되, 쓰지 않는 Codex 런타임과 옛 작업 스크립트는 넣지 않습니다.
- `build-source/`에는 라이선스, AGPL·GPL 대응 원본 소스 묶음(PyMuPDF·MuPDF·OpenJDK), LibreOffice 라이브러리 원본 소스 4개(`libreoffice-sources/`), 출처 기록, `THIRD-PARTY-NOTICE.md`, 이번 빌드 기록만 넣습니다.
- 기록 안의 `/Users/<이름>/` 경로는 `~/`로 바꿉니다. OCR 설치 영수증 2개처럼 런타임 안에서 로컬 경로가 든 파일은 고쳐 쓰고 `portable-payload.json`에 다시 고정합니다.
- 마지막에 만든 앱 전체에서 `/Users/<이름>/` 경로를 찾습니다. 런타임을 만든 외부 빌드 서버 계정(`THIRD_PARTY_BUILD_USERS`)이 아닌 이름이 하나라도 나오면 빌드를 멈춥니다. 압축된 원본 소스 묶음 속은 보지 않습니다.
- ad-hoc 서명을 하고, 앱 스스로 설정·런타임 목록을 검사(`--portable-config-check`, `--portable-payload-check`)합니다. 설치는 하지 않습니다.
