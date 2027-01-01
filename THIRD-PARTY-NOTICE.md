# OmniForge 소스·저작권 고지

OmniForge 자체 코드(`src/`, `native/`, `scripts/`, `tests/`)는 **GNU Affero General Public License v3.0 or later**(`LICENSE`)로 배포합니다. 앱에 들어 있는 PDF 처리 부품 PyMuPDF가 AGPL이기 때문입니다.

앱(`OmniForge.app`)에는 아래 제삼자 구성 요소가 함께 들어 있고, 각 구성 요소에는 **원래 라이선스가 그대로 적용**됩니다. 기존 저작권·라이선스·고지는 지우거나 바꾸지 않았습니다.

이 문서는 포함 파일의 출처와 준비 상태를 적은 기록입니다. 전체 법적 적합성, 특허 허가, 모든 제삼자 대응 소스의 완전성, 같은 바이너리를 다시 만들 수 있는지를 확인했다는 뜻은 아닙니다. **제삼자 전체 목록 감사(정적 의존성·폰트·코덱 등)는 아직 끝나지 않았습니다.**

## 앱 안에서 찾는 곳

앱 안 경로는 `OmniForge.app/Contents/Resources/` 기준입니다.

| 구성 요소 | 라이선스 | 고지·소스 |
|---|---|---|
| OmniForge Python·웹 코드 | AGPL-3.0-or-later | `candidate/`, 이 저장소 |
| OmniForge 네이티브 껍데기(Swift) | AGPL-3.0-or-later | `build-source/product-native/OmniForge.swift`, 이 저장소 `native/` |
| PyMuPDF 1.27.2 | AGPL-3.0 | 원본 소스 `build-source/pymupdf-1.27.2.tar.gz` |
| MuPDF 1.27.2 | AGPL-3.0 | 원본 소스 `build-source/mupdf-1.27.2-source.tar.gz` (17개 thirdparty 디렉터리와 그 고지 포함) |
| Temurin(OpenJDK) 26.0.1+8 | GPL-2.0 with Classpath Exception 등 | 고지 `runtime/java/Contents/Home/legal/`, 전체 소스 `build-source/OpenJDK26U-jdk-sources_26.0.1_8.tar.gz` |
| LibreOfficeDev 26.8.0.0 | MPL-2.0 / LGPL 등 | 고지 `runtime/libreoffice/LibreOfficeDev.app/Contents/Resources/LICENSE`, 소스는 아래 |
| Python, Node.js, OpenDataLoader PDF, Kordoc, AnyDoc, Tesseract OCR와 보조 라이브러리 | 각 구성 요소의 라이선스 | `runtime/` 안의 원래 고지. 공식 내려받기 주소와 SHA-256은 `portable-payload.json`의 `sources` |
| 이름 찾기 모델 veil-pii-ko-lite(`1T/veil-pii-ko-lite`, 바탕 모델 KoELECTRA base v3) | Apache-2.0 | 고지 `runtime/name-model/licenses/Apache-2.0.txt`, 출처와 커밋은 아래 |
| onnxruntime 1.32.0 | MIT | 고지 `runtime/name-model/site/onnxruntime/LICENSE`, `ThirdPartyNotices.txt` |
| NumPy 2.3.5 | BSD-3-Clause 등 | 고지 `runtime/name-model/site/numpy-2.3.5.dist-info/` |
| tokenizers 0.22.2, flatbuffers 26.12.11 | Apache-2.0 | 고지 `runtime/name-model/licenses/Apache-2.0.txt` |
| tokenizers의 Rust 라이브러리 117개(빌드 때만 도는 매크로 포함)와 Rust 기본 라이브러리 1.92.0 | 대부분 MIT 또는 Apache-2.0, 일부 BSD·Unicode 등 | 고지 `runtime/name-model/licenses/tokenizers-rust.txt`, `rust-standard-library.html` |

소스 묶음의 SHA-256과 공식 주소는 `build-source/SOURCE-ARCHIVES.json`, 라이선스 원문을 받은 공식 주소는 `build-source/OFFICIAL-LICENSE-PROVENANCE.json`에 있습니다.

AGPL·GPL 대응 소스(PyMuPDF, MuPDF, OpenJDK)는 앱 안에 **직접 넣어** 제공합니다. 앞으로 몇 년간 소스를 따로 보내 주겠다는 약속(서면 제공 약속)으로 대신하지 않습니다.

opendataloader-pdf에 들어 있는 JJ2000 고지는 저작권·표준 적합성·특허에 관한 별도 조항입니다. 단순한 Apache-2.0 허가로 합쳐 설명하지 않습니다.

## 이름 찾기 모델

- 모델: https://huggingface.co/1T/veil-pii-ko-lite 커밋 `a8343030ef774ad78d6f0481a6877a971cef759d`. 가중치(`model.int8.onnx`), `config.json`, `tokenizer.json`, `veil.py` 네 파일을 고치지 않고 넣었습니다.
- 라이브러리 네 개는 PyPI의 공식 wheel에서 시험 파일과 onnxruntime의 학습·변환 도구를 빼고 넣었습니다. 남긴 파일은 고치지 않았습니다. 받은 주소와 SHA-256은 `portable-payload.json`의 `name_model`에 있습니다.
- tokenizers 바이너리(`tokenizers.abi3.so`)에는 여러 Rust 라이브러리가 함께 묶여 있는데, 공식 wheel에 그 고지가 들어 있지 않습니다. 그래서 공식 소스의 `Cargo.lock`에 적힌 라이브러리 가운데 맥(arm64)용에 쓰이는 것의 원본을 crates.io에서 받아, 라이선스 파일과 소스 파일 머리에만 적힌 고지를 `scripts/rust_notices.py`로 모았습니다. Rust 기본 라이브러리 고지는 같은 버전의 공식 배포본에서 그대로 옮겼고, 그 고지에 빠져 있는 addr2line 0.25.0과 object 0.37.3은 crates.io 원본에서 따로 더했습니다.
- onnxruntime의 사용 기록 전송 기능은 불러오기 전에 끄고, 모델은 네트워크가 막힌 프로세스에서만 실행합니다.
- 모델을 학습한 자료의 권리 관계는 따로 확인하지 않았습니다. 모델 저장소에 적힌 라이선스를 따릅니다.

## LibreOffice

- 포함 빌드의 core commit: `2c87e51eeaa2b413ff4ae097b2705eea1995d8e5`
- 소스: https://github.com/LibreOffice/core/tree/2c87e51eeaa2b413ff4ae097b2705eea1995d8e5
- 압축 소스: https://github.com/LibreOffice/core/archive/2c87e51eeaa2b413ff4ae097b2705eea1995d8e5.tar.gz
- 앱에 함께 든 라이브러리 가운데 원본 소스를 함께 주는 4개(cairo 1.18.4, pixman 0.46.4, liblangtag 0.6.8, hyphen 2.8.8)는 앱 안 `build-source/libreoffice-sources/`에 **직접 넣었습니다**. 위 commit의 `download.lst`에 적힌 버전·SHA-256과 같은 파일이며, 받은 공식 주소는 같은 폴더의 `SOURCES.json`에 있습니다. cairo는 아래처럼 바이너리 하나를 바꿨기 때문에 특히 함께 둡니다.
- raptor2·rasqal·redland(LGPL-2.1/GPL/Apache-2.0 중 선택), libnumbertext(LGPL-3.0/BSD 중 선택) 등 여러 라이선스 중 고를 수 있는 라이브러리와 나머지 external은 위 commit의 `download.lst`가 가리키는 공식 소스(https://dev-www.libreoffice.org/src/)를 따릅니다.
- 전체 external 소스 묶음과 실제 빌드 옵션은 아직 재현해 보지 않았습니다.

### 배포 사본에서 바꾼 것

`runtime/libreoffice/LibreOfficeDev.app/Contents/Frameworks/libcairo-lo.2.dylib` 한 파일만 바꿨습니다. 쓰지 않는 원래 빌드 LC_RPATH 두 개를 지우고 그 파일에 ad-hoc 서명을 다시 했습니다. 렌더러 소스 코드를 고치거나 새로 컴파일하지는 않았습니다. 다만 바이너리 헤더와 서명이 달라졌으므로 "LibreOffice 수정 없음"이라고 표시하지 않습니다.

바꾸기 전과 후의 SHA-256은 `build-source/RENDERER-RELOCATION.json`에 있습니다(전 `060fcf9e…f0b`, 후 `930fc51a…32b`). 다른 서명 도구 환경에서 같은 SHA가 나온다는 보장은 없습니다. 같은 변경을 재현하는 방법은 다음과 같습니다. **따로 준비한 새 앱 사본의 `Resources`에서만** 실행하세요. 먼저 `otool`로 두 경로가 실제로 있고 `@rpath` 의존성이 없는지 확인합니다.

```sh
/usr/bin/otool -L ./runtime/libreoffice/LibreOfficeDev.app/Contents/Frameworks/libcairo-lo.2.dylib
/usr/bin/otool -l ./runtime/libreoffice/LibreOfficeDev.app/Contents/Frameworks/libcairo-lo.2.dylib
/usr/bin/install_name_tool -delete_rpath /Users/ec2-user/work/codex-native-deps/019f3b1a-3970-437c-a755-32fcbd55b719/libreoffice-headless/source/workdir/UnpackedTarball/fontconfig/src/.libs ./runtime/libreoffice/LibreOfficeDev.app/Contents/Frameworks/libcairo-lo.2.dylib
/usr/bin/install_name_tool -delete_rpath /Users/ec2-user/work/codex-native-deps/019f3b1a-3970-437c-a755-32fcbd55b719/libreoffice-headless/source/workdir/UnpackedTarball/pixman/builddir/pixman ./runtime/libreoffice/LibreOfficeDev.app/Contents/Frameworks/libcairo-lo.2.dylib
/usr/bin/codesign --force --sign - ./runtime/libreoffice/LibreOfficeDev.app/Contents/Frameworks/libcairo-lo.2.dylib
/usr/bin/codesign --verify --strict ./runtime/libreoffice/LibreOfficeDev.app/Contents/Frameworks/libcairo-lo.2.dylib
```

위 두 경로는 LibreOffice를 빌드한 외부 빌드 서버의 경로이며 이 프로젝트와는 관계없습니다.

## 넣지 않는 것

원본 문서, 변환 결과, 사용자 설정, 인증 정보, 대화 기록은 소스 제공 묶음에 넣지 않습니다.
