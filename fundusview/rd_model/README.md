# 망막박리 판별 모델 (detach.onnx)

3D 탭 **망막박리 (추정) → 자동으로 찾기**가 쓰는 모델입니다 — 사진이 망막박리로 보이는지, 보인다면 어디인지를
답합니다. `fundusview/rdnet.py`가 OpenCV(`cv2.dnn`)로 실행합니다. 만든 방법과 측정 수치: `docs/detach_learn.md`,
다시 만들기: `tools/train_detach.py`.

## 들어 있는 것과 출처

* **앞부분 (특징 추출)** — MobileNetV2의 앞 층(입력 → `block_13_expand_relu`, 가중치 약 62만 개). ImageNet으로 학습해
  공개된 Keras Applications의 가중치를 그대로 썼습니다(고치지 않음).
  Sandler 외, *MobileNetV2: Inverted Residuals and Linear Bottlenecks*, CVPR 2018.
  라이선스: [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0) (TensorFlow / Keras 저작자) —
  전문은 이 폴더의 `LICENSE-Apache-2.0.txt`. 바꾼 점: 뒤쪽 층을 떼어 내고 ONNX 형식으로 옮겼습니다.
* **뒷부분 (판별)** — 위 특징 576개에 붙인 작은 2층 신경망(576 → 432 → 1, 가중치 약 25만 개 — 시작값을 바꿔 따로 학습한
  576 → 48 → 1 아홉 개를 나란히 놓고 답을 평균한 것). 이 프로그램을 위해 새로 학습했습니다(0.13.71은 선형 층 하나였고 JSIEC만으로, 0.13.84는
  JSIEC · RFMiD 2.0 · Eye Disease의 GitHub 묶음으로, **0.13.92는 상업적 이용이 허락된 아래 사진만으로**). 학습에 쓴 사진
  (모두 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)):
  * **RFMiD 2.0** — Sachin Panchal, Ankita Naik, Manesh Kokare, Samiksha Pachade, Rushikesh Naigaonkar, Prerana Phadnis,
    Archana Bhange, [Retinal Fundus Multi-disease Image Dataset 2.0](https://zenodo.org/records/7505822)
    (doi:10.5281/zenodo.7505822). 망막박리 17장과 그 밖의 사진 747장.
  * **Eye Disease Image Dataset** — Rashid M.R., Sharmin S., Khatun T., Hasan M.Z., Uddin M.S., Mendeley Data
    (doi:10.17632/s9bfhswzjb.1), 원본 사진(`Original Dataset`). "Retinal Detachment" 125장을 한 장씩 눈으로 가려 박리가
    뚜렷한 68장을 박리로(`tools/detach_review_eyedisease.json`), 다른 안저 부류 8가지(정상 · 당뇨망막병증 · 녹내장 · 근시 ·
    황반 흉터 · 중심장액맥락망막병증 · 시신경유두부종 · 망막색소변성)에서 부류마다 100장씩 800장을 "박리 아님"으로.
  * **FD3611** — *FD3611: A Multi-Class Color Fundus Image Dataset for Retinal Disease Classification*, figshare
    (doi:10.6084/m9.figshare.32086296.v1; 스마트폰 안저 카메라). 정상 · 당뇨망막병증 · 근시성 망막병증 · 시신경 유두 질환에서
    100장씩 400장과 **뿌옇게 흐린 사진(Media_Hazy) 464장 전부**를 "박리 아님"으로.
  * **프로그램이 그린 안저 240장** — `fundusview/demo.py`가 그린 정상 안저(대기 화면 · 아이콘 · 시험의 그림)를 "박리 아님"으로.
  * **JSIEC 안저 사진 1000장**(Joint Shantou International Eye Centre, [1000 Fundus images with 39 categories](https://zenodo.org/records/3477553),
    doi:10.5281/zenodo.3477553)은 Zenodo의 라이선스 표시가 "Other (Open)"로 분명하지 않아 **0.13.92부터 학습에 쓰지 않고
    시험에만** 씁니다(처음 보는 카메라에서 어떤지 재는 데).
  사진 자체는 이 폴더에 들어 있지 않습니다(모델에는 사진이 아니라 학습된 숫자만 들어 있습니다).

## 한계

진단 도구가 아니라 **환자 설명용 그림의 범위를 제안**하는 것입니다. 보통 화각(약 45°) 사진으로 학습했고, 초광각 사진의
실제 박리로는 확인하지 못했습니다. 박리를 놓칠 수 있고(그때는 범위를 직접 그립니다), 박리가 아닌 곳을 잡을 수 있습니다 —
특히 학습 사진에 없던 카메라 · 소견의 사진에서(`docs/detach_learn.md`의 "한 묶음을 통째로 빼고").

---

# 병변 판별 모델 (lesions.onnx · lesions.json) — 0.13.91

Detail의 **Suspicious** 칸(의심 부위 자동 표시)이 쓰는 모델입니다 — 사진의 0.8° 칸마다 **미세동맥류 · 출혈 · 경성삼출물 ·
면화반**처럼 보이는 정도를 답합니다(같은 칸의 **망막박리**는 위의 `detach.onnx`가 찾습니다). `fundusview/lesions.py`가 OpenCV(`cv2.dnn`)로 실행합니다. 만든 방법과 측정 수치:
`docs/lesion_learn.md`, 다시 만들기: `tools/train_lesions.py`. `lesions.json`은 축척(1°에 20 px)과 병변별 기준(로짓 2.0)입니다.

## 들어 있는 것과 출처

* **앞부분 (특징 추출)** — 위 `detach.onnx`와 같은 MobileNetV2의 앞 층(ImageNet 가중치, 고치지 않음,
  [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0), 전문은 `LICENSE-Apache-2.0.txt`).
* **이웃 평균** — 둘레 3 × 3 칸의 특징 평균(화상 원 안의 칸만). 학습한 숫자가 없는 계산입니다.
* **뒷부분 (판별)** — 1152 → 64 → 4의 2층 신경망(가중치 약 7만 4천 개). 이 프로그램을 위해 새로 학습했습니다. 학습에 쓴 사진:
  * **IDRiD** — Prasanna Porwal, Samiksha Pachade, Ravi Kamble, Manesh Kokare, Girish Deshmukh, Vivek Sahasrabuddhe,
    Fabrice Meriaudeau, *Indian Diabetic Retinopathy Image Dataset (IDRiD)*, IEEE Dataport, 2018 (doi:10.21227/H25W98,
    [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)). 병변을 손으로 그린 분할 사진 81장(IDRiD_59 제외 80장)과
    "당뇨망막병증 없음" 등급 사진 168장.
  * **프로그램이 그린 안저 80장** — `fundusview/demo.py`의 정상 안저를 "병변 아님"으로.
  * 위 사진들에 **아티팩트**(먼지 · 빛 반사 · 가장자리 번쩍임 · 속눈썹 그림자)를 그려 넣은 것 — "병변 아님"으로
    (`tools/lesion_artifacts.py`).
  사진 자체는 이 폴더에 들어 있지 않습니다(모델에는 학습된 숫자만 들어 있습니다). 비상업 라이선스의 병변 사진 묶음(DDR · FGADR)은
  쓰지 않았습니다.

## 한계

진단 도구가 아니라 **다시 볼 곳을 짚어 주는 것**입니다. 한 카메라(화각 50°)의 사진으로 배웠고, 네 병변 밖의 소견은 찾지 않으며,
병변을 놓치거나(작은 점 하나하나는 상당수) 정상인 곳을 짚을 수 있습니다 — 교차검증에서 정상 사진의 31 %에 틀이 하나 이상
생겼습니다(`docs/lesion_learn.md`).

---

# 질환 의심 모델 (diseases.onnx · diseases.json) — 0.13.91

Detail의 **Suspicious** 칸 위에 한 줄로 나오는 **질환 의심**(병적 근시 · 망막색소변성 · 시신경유두부종)이 쓰는 모델입니다 —
사진 **전체**를 보고 질환마다 점수 하나를 냅니다(자리를 짚지 않음). `fundusview/diseasenet.py`가 OpenCV(`cv2.dnn`)로
실행합니다. 만든 방법과 측정 수치: `docs/lesion_learn.md`의 "질환 의심", 다시 만들기: `tools/train_diseases.py`.
`diseases.json`은 질환별 기준(학습한 "그 질환이 아닌" 사진의 95 %가 그 아래인 점수)과 점수의 분위(툴팁의 "몇 %보다 높음"),
학습에 쓴 묶음별 사진 수입니다.

## 들어 있는 것과 출처

* **앞부분 (특징 추출)** — 위 `detach.onnx`와 같은 MobileNetV2의 앞 층(ImageNet 가중치, 고치지 않음,
  [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0)).
* **모으기** — 안저가 보이는 칸들의 특징 평균과 최대(1,152값). 학습한 숫자가 없는 계산입니다.
* **뒷부분 (판별)** — 질환마다 로지스틱 회귀 하나(1,152 → 1). 이 프로그램을 위해 새로 학습했습니다. 학습에 쓴 사진(모두
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)):
  * **RFMiD 2.0** — Sachin Panchal, Ankita Naik, Manesh Kokare, Samiksha Pachade, Rushikesh Naigaonkar, Prerana Phadnis,
    Archana Bhange, *Retinal Fundus Multi-disease Image Dataset 2.0*, Zenodo (doi:10.5281/zenodo.7505822). 854장.
  * **FD3611** — *FD3611: A Multi-Class Color Fundus Image Dataset for Retinal Disease Classification*, figshare
    (doi:10.6084/m9.figshare.32086296.v1). 3,611장(스마트폰 안저 카메라).
  * **Eye Disease Image Dataset** — Rashid M.R., Sharmin S., Khatun T., Hasan M.Z., Uddin M.S., Mendeley Data
    (doi:10.17632/s9bfhswzjb.1). 4,834장(같은 파일 지움).
  * **BMRD** — Ema R.R., *Bangladesh Multi-Disease Retinal Dataset*, Mendeley Data (doi:10.17632/959whsbc6v.1), 와
    **A Multi-Class Retinal Fundus Image Dataset** — Hayder M.T., Hossan M.F., Sagor S., Mendeley Data
    (doi:10.17632/z227d626vm.1). 합쳐서 7,093장(같은 병원들 — 한 묶음으로).
  * **CSC 묶음** — Yoo T.K., *Deep-learning-based Segmentation of Fundus Photographs to Detect Central Serous
    Chorioretinopathy*, Mendeley Data (doi:10.17632/4k64fwnp4k.5). 287장.

  병적 근시는 RFMiD 2.0 · FD3611로만 배웠습니다(Eye Disease의 근시 라벨을 넣으면 다른 카메라에서 나빠짐). 망막색소변성 ·
  시신경유두부종은 다섯 묶음 전부로 배웠습니다. **JSIEC**(라이선스 표기가 분명하지 않음)는 학습에 쓰지 않고 **시험**에만
  썼습니다. 사진 자체는 이 폴더에 들어 있지 않습니다(모델에는 학습된 숫자만).

## 한계

진단 도구가 아니라 **한 번 더 볼 질환을 알려 주는 것**입니다. 그 질환이 없는 사진도 약 20장에 1장은 "의심"으로 나오고(처음 보는
카메라에서는 5 ~ 10 %), 그 질환 사진의 10 ~ 15 %는 놓칩니다(학습하지 않은 JSIEC에서: 근시 93 % · 색소변성 86 % ·
유두부종 85 %를 찾음). 화각 약 60°보다 넓은 사진(초광각)은 판정하지 않습니다. 녹내장 · 황반변성 · 당뇨망막병증 · 정맥폐쇄 ·
중심장액은 다른 카메라로 넘어가지 못해 넣지 않았습니다.
