"""실적번호별 판정일자 조회 결과 저장. 담당: YHS [개선] A2-2

로컬 SQLite api_cache 표(core/storage/work_db_more.cache_get·cache_put)에 둔다. 새 표·core 변경 없음.
- "approval:<실적번호>" → ApprovalInfo
- "approval:prefixes"  → {앞 3글자: 찾은 횟수} (통지번호 맞혀 보기 순서)
records/service.py가 만료 계산 때 verified_date()만 읽는다(이 파일은 records를 import하지 않는다).
"""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel
from pydantic import Field as PField

from app.a2_registry.approval import rules
from app.core.storage import work_db_more as cache

KEY = "approval:"
PREFIX_KEY = "approval:prefixes"
# 기존 도구에서 확인된 통지번호 앞 글자(처음 순서). 찾을 때마다 횟수를 늘려 많이 나온 순으로 본다
DEFAULT_PREFIXES = ["2BB", "2BD", "2BH", "2CE", "2BC"]
# 판정일자 출처 우선순위: UNIPASS(검사검역내역) > PDF(성적서 '판정일자') > DECL(드라이브 수입신고서 수리일자) · MANUAL(담당자)은 덮어쓰지 않음
DateSource = Literal[
    "", "UNIPASS", "PDF", "DECL", "IMPFOOD", "MANUAL"
]  # IMPFOOD: 수입식품정보마루 신고필증발급일자


class ApprovalInfo(BaseModel):
    receipt_no: str
    notice_no: str = ""
    notice_from: str = ""  # 검역이력 · 화물진행정보 · 맞혀 보기
    applied_on: str = ""  # 접수일자(rqstDt) — 표시만
    approved_on: str = ""  # 판정일자(inscQuanDtrmDt) — 만료 계산 기준
    result: str = ""  # 합격 여부(inscQuanPsxaYn)
    office: str = ""  # 검사소(inscQuanIttNm)
    models: list[str] = PField(default_factory=list)  # 실적 인정 모델(품명규격 괄호 안)
    items: list[dict] = PField(default_factory=list)  # 차수별 품명규격·수량·중량·화물관리번호
    date_source: DateSource = ""
    state: str = ""  # 확인됨 · 확인 필요(판정 전이면 이유 rules.NO_DECISION)
    reasons: list[str] = PField(default_factory=list)  # 확인 필요 이유
    warnings: list[str] = PField(default_factory=list)
    report_applied_on: str = ""  # 성적서에 적힌 접수일(rqstDt와 대조, 다르면 경고만)
    checked_at: str = ""  # 마지막 조회 시각(ISO)
    miss_on: str = ""  # 통지번호를 끝까지 못 찾은 날 → 7일 동안 다시 찾지 않음
    guess_pos: int = 0  # 맞혀 보기 진행 위치(한 번에 다 못 보면 다음 실행에 이어서)
    error: str = ""  # 마지막 통신·인증 오류(못 찾음과 다름)


def get(record_no: str) -> ApprovalInfo | None:
    hit = cache.cache_get(KEY + record_no)
    return ApprovalInfo.model_validate(hit) if isinstance(hit, dict) else None


def put(info: ApprovalInfo) -> ApprovalInfo:
    cache.cache_put(KEY + info.receipt_no, info.model_dump())
    return info


def verified_date(record_no: str) -> str | None:
    """만료 계산에 쓸 판정일자. 검증을 통과한 UNIPASS·PDF·DECL·IMPFOOD·MANUAL 값만. 없으면 None(= 확인 필요)."""
    info = get(record_no)
    if info and info.state == rules.OK and info.date_source and info.approved_on:
        return info.approved_on
    return None


def mark_manual(record_no: str, approved_on: str | None, today: date | None = None) -> ApprovalInfo:
    """담당자가 판정일자를 직접 입력(MANUAL). 재조회해도 덮어쓰지 않는다. 빈 값이면 MANUAL을 푼다."""
    info = get(record_no) or ApprovalInfo(receipt_no=record_no)
    if not approved_on:
        if info.date_source == "MANUAL":
            info.date_source, info.approved_on, info.state = "", "", rules.CHECK
            info.reasons = ["판정일자 없음"]
        return put(info)
    state, reasons, warnings = rules.verify(
        record_no,
        info.notice_no,
        info.applied_on,
        approved_on,
        "",
        info.report_applied_on,
        today,
        source="MANUAL",
    )
    info.approved_on, info.date_source = approved_on, "MANUAL"
    info.state, info.reasons, info.warnings = state, reasons, warnings
    info.checked_at = datetime.now().isoformat(timespec="seconds")
    return put(info)


def prefixes(extra: list[str] | None = None) -> list[str]:
    """찾은 앞 3글자, 많이 나온 순. 처음엔 DEFAULT_PREFIXES 순서."""
    counts = cache.cache_get(PREFIX_KEY)
    counts = counts if isinstance(counts, dict) else {}
    base = list(dict.fromkeys([*DEFAULT_PREFIXES, *(extra or [])]))
    order = {p: i for i, p in enumerate(base)}
    allp = list(dict.fromkeys([*counts.keys(), *base]))
    return sorted(allp, key=lambda p: (-int(counts.get(p, 0)), order.get(p, len(order))))


def add_prefix(notice_no: str) -> None:
    counts = cache.cache_get(PREFIX_KEY)
    counts = counts if isinstance(counts, dict) else {}
    pre = notice_no[:3]
    counts[pre] = int(counts.get(pre, 0)) + 1
    cache.cache_put(PREFIX_KEY, counts)
