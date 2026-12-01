"""수입신고서·시험성적서 판독 값과 등록 후보. 담당: YHS

판독 값 형식은 기존 도구 수입신고서.json / test_reports/<번호>.json과 같다(키 이름 유지).
"""

from typing import Literal

from pydantic import BaseModel
from pydantic import Field as PField


class DeclMaterial(BaseModel):
    code: str = ""  # 14자리 재질 코드
    name: str = ""  # 재질 코드명


class ImportDecl(BaseModel):
    receipt_no: str = ""
    receipt_date: str | None = None
    accepted_date: str | None = None  # 신고수리일
    inspection_type: str | None = None  # 정밀 · 서류 · 현장 …
    product_en: str | None = None
    product_ko: str | None = None
    materials: list[DeclMaterial] = PField(default_factory=list)
    maker_code: str | None = None
    maker_name: str | None = None
    maker_address: str | None = None


class TestSample(BaseModel):
    material: str = ""
    part: str = ""
    color: str = ""
    remark: str = ""


class TestReport(BaseModel):
    receipt_no: str = ""  # = 실적접수번호
    samples: list[TestSample] = PField(default_factory=list)
    approval_date: str | None = None
    applied_date: str | None = None
    maker_code: str | None = None
    maker_name: str | None = None
    models: list[str] = PField(default_factory=list)


class DiffItem(BaseModel):
    """기존 DB와 겹치는 후보의 칸 하나(HS 요청 12/01). 승인한 칸만 반영한다.
    target: product(수입신고서 등록 내역) · record(정밀검사 실적). change: filled(빈 칸을 새로 채움) · changed(값이 바뀜)."""

    target: Literal["product", "record"]
    field: str
    label: str
    old: str = ""
    new: str = ""
    change: Literal["filled", "changed"]


class Candidate(BaseModel):
    """등록 후보 1줄(DESIGN 6장 '등록 후보' 표). 칸마다 상태: ok · need_check · different(기존 등록과 다름).
    kind=검역이력: 기존 검역이력 시트 행에서 옮긴 후보(sheet_import). 빈 필수 칸은 missing → '보완 필요'."""

    cand_id: str
    kind: Literal["수입신고서", "시험성적서", "검역이력"]
    filename: str
    doc_id: str = ""  # 저장한 원본(로컬 사본) id
    sha256: str = ""  # 파일 내용 해시. 수동 올리기·드라이브 동기화 중복 등록 막기
    origin: Literal["manual", "drive"] = "manual"  # 화면으로 올림 · 구글 드라이브 동기화
    receipt_no: str = ""
    model: str = ""
    product_ko: str = ""
    product_en: str = ""
    materials: list[str] = PField(default_factory=list)
    material_codes: list[str] = PField(default_factory=list)
    maker_code: str = ""
    maker_name: str = ""
    maker_address: str = ""
    inspection_type: str = ""  # 정밀 · 서류
    applied_on: str = ""
    approved_on: str = ""
    sample_parts: list[TestSample] = PField(default_factory=list)
    colors: list[str] = PField(default_factory=list)  # 검역이력 시트 '색상'(B사 등 색상 규칙 화주)
    status: dict[str, str] = PField(default_factory=dict)  # 칸 이름 → ok|need_check|different
    previous: dict[str, str] = PField(default_factory=dict)  # 기존 등록 값(다를 때만)
    warnings: list[str] = PField(default_factory=list)
    parser: Literal["json", "llm", "none", "sheet"] = "json"
    existing: list[str] = PField(default_factory=list)  # 겹치는 기존 등록: product · record
    diff: list[DiffItem] = PField(default_factory=list)  # 기존 DB와 다른 칸(바뀐 값·새로 채운 값만)
    missing: list[str] = PField(default_factory=list)  # 빈 필수 칸(보완 필요)
