"""Plain data carried between the extractors, the importer and the UI."""
from __future__ import annotations

from dataclasses import dataclass, field, fields

# Fields an extractor may fill, in the order shown in the UI.
META_FIELDS = (
    "patient_id", "name", "birth_date", "sex",
    "exam_date", "exam_time", "laterality", "modality",
    "device", "fov_deg", "study_uid", "description",
)

FIELD_LABELS = {
    "patient_id": "환자 ID", "name": "이름", "birth_date": "생년월일", "sex": "성별",
    "exam_date": "검사일", "exam_time": "검사 시각", "laterality": "눈 (OD/OS)",
    "modality": "촬영 종류", "device": "장비", "fov_deg": "화각(°)",
    "study_uid": "Study UID", "description": "설명",
}

MODALITY_LABELS = {
    "color": "컬러", "redfree": "Red-free", "af": "자가형광(AF)", "fa": "형광조영(FA)",
    "icg": "ICG", "ir": "적외선(IR)", "anterior": "전안부", "montage": "몽타주",
    "disc": "디스크 2장",   # optic disc pair sheet made by the viewer (discpair.py)
    "glaucoma": "녹내장 분석",   # analysis picture saved from the glaucoma window (glaucoma.py)
}

# where a value of a photo came from (``meta_json["sources"]``), as the screens name it
SOURCE_LABELS = {
    "dicom": "DICOM", "reticam": "RetiCam 데이터", "apollo": "APOLLO 데이터", "apollo-json": "APOLLO 환자 파일", "folder": "폴더 이름",
    "filename": "파일 이름", "exif": "EXIF", "jpeg-comment": "JPEG 주석", "png-text": "PNG 텍스트",
    "xmp": "XMP", "profile": "프로필 기본값", "file-time": "파일 시각", "disc-estimate": "시신경 위치로 추정", "fovea-estimate": "황반 위치로 추정",
    "manual": "직접 입력", "user": "가져올 때 직접 지정",
}


def source_label(src: str | None) -> str:
    if not src:
        return ""
    return SOURCE_LABELS.get(src, src.replace("sidecar", "부속 파일 "))


@dataclass
class PatientAssign:
    """The patient the user gave to photos while importing them (사진 가져오기 → 확인 창):
    it replaces what the file says, or fills in what the file does not say."""
    patient_id: str
    name: str | None = None
    birth_date: str | None = None   # YYYY-MM-DD
    sex: str | None = None          # M / F / O


@dataclass
class ExtractedMeta:
    patient_id: str | None = None
    name: str | None = None
    birth_date: str | None = None   # YYYY-MM-DD
    sex: str | None = None          # M / F / O
    exam_date: str | None = None    # YYYY-MM-DD
    exam_time: str | None = None    # HH:MM:SS
    laterality: str | None = None   # OD / OS / OU
    modality: str | None = None     # key of MODALITY_LABELS
    device: str | None = None
    fov_deg: float | None = None
    fov_type: str | None = None     # "external" (angle at the pupil) / "internal" (eye centre)
    projection: str | None = None   # overrides the profile's projection for this file
    study_uid: str | None = None
    description: str | None = None
    # field name -> where the value came from ("dicom", "filename", "exif", ...)
    sources: dict[str, str] = field(default_factory=dict)
    # Selected raw tags / strings, kept for display and troubleshooting.
    raw: dict[str, str] = field(default_factory=dict)

    def merge(self, other: "ExtractedMeta", source: str | None = None) -> "ExtractedMeta":
        """Fill fields that are still empty from ``other`` (earlier sources win)."""
        for name in META_FIELDS:
            if getattr(self, name) in (None, "") and getattr(other, name) not in (None, ""):
                setattr(self, name, getattr(other, name))
                self.sources[name] = source or other.sources.get(name, "?")
                if name == "fov_deg":  # the angle, its reference and projection travel together
                    self.fov_type = other.fov_type
                    self.projection = self.projection or other.projection
        for k, v in other.raw.items():
            self.raw.setdefault(k, v)
        return self

    def set(self, name: str, value, source: str) -> None:
        if value in (None, ""):
            return
        if getattr(self, name) in (None, ""):
            setattr(self, name, value)
            self.sources[name] = source

    def as_dict(self) -> dict:
        return {f.name: getattr(self, f.name) for f in fields(self)}

    @property
    def has_patient(self) -> bool:
        return bool(self.patient_id)
