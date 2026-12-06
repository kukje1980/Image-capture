# 안저 사진 뷰어 (Fundus Viewer)

Windows 10 / 11용 안저카메라 전용 뷰어입니다. **감시 폴더에 사진 파일이 떨어지면** 파일에서
환자 ID·이름 등 환자 정보를 추출해 뷰어 데이터베이스로 가져오고, 2D로 보거나 **광각 사진을
실제 안구처럼 입체(3D) 모델**로 돌려 볼 수 있습니다. Mac용은 0.13.13에서 멈췄고 새로 만들지 않습니다.

**버전 0.13.39** — [변경 내역](docs/release_notes.md)

우선 회사 초광각 모델 **SYSEYE RetiCam 3100 Plus (1회 176° · 몽타주 220°)** 에 맞춰
만들었고, **Microclear APOLLO (WA 135° / UWA 165°)**, **Kowa VK-2 / VK-2s** (nonmyd·VX
시리즈) 출력과 일반 안저카메라 파일도 읽습니다.
PACS가 없는 병원에서는 **환자 입력**(Ctrl+N)과 **EMR 연동**(실행 인자 · URL · 환자 파일 · 화면 읽기)으로 환자를 정합니다
([설치와 연결](docs/설치와_연결.md#emr-연동-pacs가-없는-병원)).
병원 전산과는 DICOM으로도 이어집니다 — **워크리스트**에서 그날 예약된 환자를 열고, 사진을 **PACS로 전송**합니다
([설치와 연결](docs/설치와_연결.md#dicom-전송-pacs--워크리스트)).

| Detail (큰 사진 · 황반 · 시신경 유두) | 3D 안구 — 간단히 |
|---|---|
| ![main](docs/overview.jpg) | ![simple](docs/3d_simple.jpg) |
| **3D 안구 — 자세히 (절개 보기)** | **3D 안구 — 자세히 (닫힌 안구)** |
| ![3d](docs/3d_outside.jpg) | ![closed](docs/3d_closed.jpg) |
| **3D 안구 — 내부(망막 시점)** | **2D — 후극부 확대와 미니맵** |
| ![inside](docs/3d_inside.jpg) | ![zoom](docs/2d_zoom.jpg) |

**슬릿 스캔** — 안구를 옆에서 반으로 자른 단면에 화각(안구 중심각)을 보이고, 슬릿이 사진을 위에서 아래로
(또는 아래에서 위로) 훑는 동안 빛이 동공을 지나 같은 망막 위치에 닿는 모습을 보여 준 뒤, 사진을 입힌 3D 안구로
돌아갑니다. 좌우 방향은 앞을 연 안구의 망막 위로, **상하좌우**는 네 방향을 차례로 보여 줍니다
([사용 설명](docs/사용설명.md#슬릿-스캔--세로-단면--망막-투시)).

![slit scan](docs/3d_slit_scan.gif)

**자세히** 보기는 실제 해부 구조대로 그립니다.

| 각막·홍채 (굴절·반사광) | 앞쪽 절개 70 — 섬모체 돌기·소대·수정체 |
|---|---|
| ![iris](docs/3d_iris.jpg) | ![anterior](docs/3d_anterior.jpg) |
| **안구벽 단면 — 공막·맥락막·RPE·망막층** | **외안근 부착부와 시신경** |
| ![section](docs/3d_section.jpg) | ![muscles](docs/3d_muscles.jpg) |

> 화면의 사진과 환자는 모두 `fundusview/demo.py`가 만든 **합성(가상) 데이터**입니다.

## 빠른 시작

```bat
pip install -r requirements.txt
python run_viewer.py --demo
```

`--demo`는 빈 라이브러리에 가상 환자 사진(RetiCam·APOLLO·VK-2·DICOM 형식)을 넣어 바로 써 볼
수 있게 합니다. `--home D:\FundusViewer`를 주면 설정과 라이브러리를 그 폴더 하나에 둡니다(휴대용).

**내려받기 (Windows 10 / 11):**
https://github.com/kukje1980/Image-capture/releases/download/fundus-viewer-latest/FundusViewer-windows.zip
— 로그인 없이 받아지며 항상 최신 빌드입니다. 압축을 풀고 `FundusViewer\FundusViewer.exe`를 실행합니다
("Windows의 PC 보호" 창이 뜨면 **추가 정보 → 실행**).

**Mac용**은 0.13.13이 마지막 빌드이고 새로 만들지 않습니다 — 내려받기와 설치 방법은 [변경 내역](docs/release_notes.md)에 있습니다.

**직접 빌드:** Windows는 `build_windows.bat` 실행 → `dist\FundusViewer\FundusViewer.exe` (폴더째 복사해
사용). GitHub Actions(`fundus-viewer` 워크플로)가 커밋마다 Linux에서 시험(3D 안구 OpenGL 렌더링 포함)하고 Windows exe를
빌드·시험하며, 기본 브랜치(`fundus-viewer`)의 빌드만 위 주소(릴리스 `fundus-viewer-latest`)에 올립니다(다른
브랜치·PR은 빌드·시험만). Mac 앱을 만드는 파일(`build_mac.sh` · `macos_bundle.py`)은 0.13.35에서 지웠습니다.

**3D 안구 미리보기 (웹 페이지):** `web3d/eye3d.html` 하나를 브라우저(Chrome·Edge·Safari·Firefox)로 열면 프로그램의
3D 안구를 설치 없이 돌려 볼 수 있습니다. 새 3D 기능은 여기서 먼저 확인한 뒤 프로그램에 넣습니다. 자세한 내용은
[기술 문서](docs/기술문서.md#3d-안구-미리보기-웹-페이지).

## 설명서

| 문서 | 누구를 위한 것 | 내용 |
|---|---|---|
| **[사용 설명](docs/사용설명.md)** | 의사 · 직원 | 사용 흐름, 화면 구성, 환자 목록, 병변 핀, 진료실 설명 모드, 환자용 요약, 변화 지도, 질환 샘플, 녹내장 분석, 몽타주, 3D 안구 |
| **[설치와 연결](docs/설치와_연결.md)** | 전산 담당 | 데이터베이스 · 사진 백업, 오류 기록 · 진단 파일, 여러 컴퓨터에서 함께 쓰기, DICOM(PACS · 워크리스트), 장비별 폴더 |
| **[기술 문서](docs/기술문서.md)** | 개발 | 구조, 테스트, 3D 안구 미리보기 웹 페이지 |
| **[변경 내역](docs/release_notes.md)** | 모두 | 버전마다 바뀐 것, 내려받기 |

## 알려진 한계와 다음 단계

* **RetiCam 투영 보정의 기본값은 잠정값**입니다. 근거는 몽타주 샘플 한 장의 측정과 해부학적 유두 위치뿐입니다.
  **설정 → 카메라 각도 보정**으로 쌓인 사진에서 중심부의 각도는 다시 맞출 수 있지만, 가장자리가 정말 176°인지는
  그대로 남습니다. 보정을 확정하려면 둘 중 하나가 필요합니다.
  * SYSEYE에서 투영·왜곡 자료나 DICOM 적합성 문서를 받기
  * 격자 시험판을 찍은 사진으로 맞추기
  그때까지 3D 화면에서 투영을 "등거리"로 바꿔 비교할 수 있고, 영상별 "화각·투영 저장"도 됩니다.
  주변부 고정 촬영(fixation) 사진의 회전 정보는 아직 쓰지 않습니다(사진에서 찾은 황반·유두로 위치를 정합니다).
* **VK-2 원본 DB 연동**: `vk3x.mde`(Access) 스키마가 문서화되어 있지 않아, 원본 저장소
  사진의 환자 연결은 아직 하지 않습니다. 샘플 `.mde`로 테이블 구조를 확인한 뒤 읽기 전용
  커넥터를 추가할 수 있습니다. VK-2 전용 무손실 형식 `.dlt`는 읽지 못합니다.
* **APOLLO 단일 모드 파일**(IR / RF / FFA / AF / ICGA+FFA)의 JSON에는 환자 경로가 없습니다. 이런
  파일은 `PatientCapture\<ID>_<이름>` 폴더 구조에서 환자를 찾습니다. ICGA 단독의 `ImgType` 값은 아직
  확인하지 못했습니다. PNG 내보내기의 바이너리 헤더는 SKY 샘플 하나로만 확인했습니다.
* 3D 매핑은 1차 광학 모델입니다(카메라 왜곡과 안축장 차이는 반영하지 않음). 측정·진단용이 아닌
  시각화 용도입니다.
* 이 뷰어는 의료기기 인증을 받은 소프트웨어가 아닙니다. DB에는 환자 이름이 저장되므로 PC 접근
  권한을 관리하세요.
