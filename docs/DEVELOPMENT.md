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
| `build-inputs/macos-arm64-v2/` | 빌드 재료 자체(Python·Java·Node·LibreOffice·OCR·엔진·이름 찾기 모델, 약 1.7GB). git에 넣지 않습니다. 받는 방법은 아직 정리 중입니다. `macos-arm64-v1`(모델 없는 예전 재료)에 `scripts/add_name_model.py`로 모델과 라이브러리를 더해 만듭니다. 이 스크립트는 내려받지 않으며, 미리 받아 둔 wheel 4개, 모델 파일, Rust 라이브러리 원본(`scripts/rust_notices.py`에 적힌 것, 고지를 모으는 데만 씀)의 SHA-256을 확인합니다. |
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
| `OMNIFORGE_NAME_MODEL` | 이름 찾기 모델 폴더(`model/`에 모델 파일, `site/`에 numpy·onnxruntime·tokenizers·flatbuffers). 개발할 때만 씁니다. 만든 앱은 이 값을 무시하고 항상 앱 안의 `runtime/name-model/`을 씁니다. 모델이 없으면 규칙으로만 찾고 화면에 알립니다. |
| `OMNIFORGE_TEST_NAME_MODEL` | 진짜 모델로 도는 시험 2개(`test_name_model.py`)가 쓰는 같은 모양의 폴더. 보통 `build-inputs/macos-arm64-v2/Contents/Resources/runtime/name-model`. 없으면 그 시험은 건너뛰고, 정규 검증은 건너뛴 시험을 받아 주지 않습니다. 다른 시험은 모델 없이 돕니다. |
| `OMNIFORGE_LIBREOFFICE_APP` | 문서 그림을 만들 `LibreOfficeDev.app` 경로. 없으면 앱 안에서는 `runtime/libreoffice/`, 개발 checkout에서는 `build-inputs/` 안의 것을 씁니다. |

## 명령줄: 폴더를 가려서 사본 만들기

Markdown 폴더 전체를 가려서 다른 폴더에 사본으로 씁니다. 화면 없이 도는 명령이고, 앱의 ② 개인정보 가리기와 같은 규칙(`apply_mask_rules`)을 씁니다. `src/`에서 실행합니다.

```sh
python3 -B -m omniforge.mask_folder --src <원본 폴더> --dst <사본 폴더> --names-xlsx <명단.xlsx>          # 미리보기
python3 -B -m omniforge.mask_folder --src <원본 폴더> --dst <사본 폴더> --names-xlsx <명단.xlsx> --apply  # 실제로 쓰기
```

- `--apply`가 없으면 아무것도 쓰지 않습니다. 원본은 어느 경우에도 바꾸지 않고, 사본 폴더에서 아무것도 지우지 않습니다. 이번 실행에서 원본과 맞춰 보지 못한 사본(원본이 없어졌거나, 건너뛰었거나, 실패한 문서의 옛 사본)은 `dst_only`로 알려 주기만 합니다.
- 가릴 것이 없는 문서도 사본으로 씁니다. 다시 실행하면 가린 결과가 사본과 다른 문서만 다시 씁니다(상태 파일 없음).
- `--kinds`(쉼표로 구분)의 기본값은 `phone,rrn,card,email,account,address,student_id,id_number`이고, 명단을 주면 `name_list`가 더해집니다. 평범한 낱말을 가릴 수 있는 `name,school,document_number,birth_date,secret,vehicle`은 직접 적어야 켜집니다. `--style`은 `type`(`(이름)`, `010-****-****`, 기본)과 `all`(`(가림)`)입니다.
- 명단 이름은 링크·코드·태그 안에 있어도 가립니다(`[[홍길동]]` → `[[(이름)]]`). 사본에서 그 링크는 끊어집니다. 다른 종류는 앱과 같이 링크·코드·HTML·수식 문법 안에서는 건드리지 않습니다.
- 문서는 NFC(완성형 한글)로 읽어 가립니다. 자모가 풀려 적힌 이름(맥 파일 이름을 붙여 넣은 링크 등)도 같은 이름으로 찾고, 그런 문서의 사본은 NFC로 써집니다. 그 밖의 줄바꿈·BOM은 그대로 둡니다.
- `.md`만 다룹니다. 심볼릭 링크, 점으로 시작하는 폴더·파일(`.obsidian`, `.trash`), UTF-8이 아닌 문서, 64MB가 넘는 문서는 건너뛰고 경로와 사유를 알려 줍니다.
- 명단은 메모리에서만 쓰고, 사본 말고는 어떤 파일도 남기지 않습니다. 출력에는 개수와 경로만 나오고 이름이나 가려진 값은 나오지 않습니다.
- 종료 코드: `0` 정상(건너뛴 문서가 있어도), `1` 읽거나 쓰지 못한 문서·폴더가 있음(나머지는 처리합니다), `2` 인자·경로·명단 파일 문제.
- `--json`을 붙이면 요약을 한 줄로 냅니다: `mode`(`preview`·`apply`), `kinds`, `style`, `documents`, `changed`(사본과 달라 써야 하는 문서), `written`(실제로 쓴 문서), `unchanged`, `skipped`·`failed`(`[{path, reason}]`), `masked`(`{종류: 개수}`), `names_in_syntax`, `dst_only`. 경로·명단 문제로 종료 코드 2일 때는 `{"error": "<코드>"}`입니다(인자 자체를 잘못 적으면 사용법이 stderr로 나옵니다).

한계: 파일·폴더 이름은 가리지 않습니다(경로는 출력에도 그대로 나옵니다). 명단 이름은 명단에 적힌 글자 그대로만 찾습니다(성을 뺀 이름, 별명, 사이에 띄어쓰기나 줄바꿈이 낀 이름, URL로 인코딩된 이름은 찾지 못합니다). 한 글자 이름이 명단에 있으면 그 글자가 나오는 곳이 모두 가려집니다. 모든 개인정보를 찾는다고 보장하지 않으니 밖에 나누기 전에 결과를 확인하세요.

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
