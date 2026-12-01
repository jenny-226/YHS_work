"""실적 유효기간·만료 판정, 실적 조회·수정. 담당: YHS [개선] A2-2

정밀검사 실적 유효기간: 판정일자 + 5년, 그날까지 사용 가능
(SAMC 실무 규칙, 기존 도구 MAINTENANCE.md 8장 2026-11-05 확정)
근거 법령: 수입식품안전관리 특별법 시행규칙 — 해당 조항 최신본 확인 필요
연수는 설정값(RECORD_VALID_YEARS)을 쓴다. 만료 실적은 지우지 않고 status=만료로 남긴다(RULES 11-8).
판정일자(approved_on, 유니패스 inscQuanDtrmDt)만 만료 기준이다. 접수일자(applied_on, rqstDt)는 표시만 한다(HS 요청 12/01).
화면·판단에 내보내는 approved_on은 approval/에서 검증을 통과한 값(UNIPASS·PDF·MANUAL)뿐이다. 없으면 비우고
만료일도 비운다(= 확인 필요). 서류에서 읽은 옛 승인일(신고수리일 등)은 저장만 두고 계산에 쓰지 않는다.

공개 함수(다른 영역은 이것만): parse_record_cell, format_record_cell, expires_on, is_expired,
record_status, approval_state, list_records, get_record, update_record, valid_records, is_dummy, record_is_dummy,
missing_fields, from_drive, product_from_drive (탭 2 화면은 드라이브 자료만 보인다)
"""

import re
from datetime import date

from app.a2_registry.approval import store as approval_store
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.schema.history import HistoryRow
from app.core.schema.record import Record, RecordStatus, RecordUse
from app.core.storage import work_db_more as store

ACTIVE = "사용 가능"
# 더미(가상·시연) 자료 표시: 화면 조회에서 뺀다(HS 요청 11/30). 기존 정리 스크립트 remove_virtual_all.py와 같은 표시
DUMMY_MARKS = ("VIRTUAL", "가상", "BLTEST", "TEST TRADING", "DEMO", "MOCK TOWN", "samples")
RECORD_RE = re.compile(r"(?P<no>\d{6,})\s*(?:\((?P<date>\d{4}[.\-/]\d{1,2}[.\-/]\d{1,2})\))?")
EDITABLE = {
    "factory_code",
    "factory_name",
    "factory_address",
    "materials",
    "spec_class",
    "applied_on",
    "approved_on",
    "products",
    "product_names",
    "memo",
}


def parse_record_cell(value: str) -> tuple[str, date | None]:
    """'202300233982 (2023.04.25)' → ('202300233982', date(2023,4,25))"""
    m = RECORD_RE.search(value or "")
    if not m:
        return "", None
    d = None
    if m["date"]:
        y, mo, dd = (int(x) for x in re.split(r"[.\-/]", m["date"]))
        d = date(y, mo, dd)
    return m["no"], d


def to_date(value: str | None) -> date | None:
    m = re.match(r"(\d{4})[.\-/]?(\d{1,2})[.\-/]?(\d{1,2})", value or "")
    if not m:
        return None
    try:
        return date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return None


def format_record_cell(record_no: str, approved_on: str | None) -> str:
    """칸 값 형식: `202300233982 (2023.04.25)` (RULES 11-8)."""
    d = to_date(approved_on)
    return f"{record_no} ({d:%Y.%m.%d})" if d else record_no


def expires_on(approved_on: date, years: int | None = None) -> date:
    """만료일 = 판정일자 + N년(설정값). 2월 29일이면 2월 28일."""
    y = years if years is not None else get_settings().record_valid_years
    try:
        return approved_on.replace(year=approved_on.year + y)
    except ValueError:  # 2월 29일
        return approved_on.replace(year=approved_on.year + y, day=28)


def is_expired(approved_on: date, today: date | None = None, years: int | None = None) -> bool:
    """만료일 당일까지는 유효(RULES 11-8)."""
    return (today or date.today()) > expires_on(approved_on, years)


def record_status(rec: Record, today: date | None = None) -> RecordStatus:
    """판정일자가 없으면 '유효'(core RecordStatus에 '확인 필요'가 없어 화면은 approval_state로 보인다).
    만료 임박 = 가장 이른 알림 단계(90일) 안."""
    approved = to_date(rec.approved_on)
    if not approved:
        return "유효"
    today = today or date.today()
    if is_expired(approved, today):
        return "만료"
    days = (expires_on(approved) - today).days
    stages = get_settings().alert_days
    return "만료 임박" if stages and days <= max(stages) else "유효"


def refresh(rec: Record, today: date | None = None) -> Record:
    """화면·판단용 사본: approved_on = 검증된 판정일자(없으면 None), 만료일·상태 계산. 저장 값은 바꾸지 않는다."""
    rec = rec.model_copy(deep=True)
    rec.approved_on = approval_store.verified_date(rec.record_no)
    info = approval_store.get(rec.record_no)
    if info and info.applied_on:
        rec.applied_on = info.applied_on  # 접수일자(rqstDt). 표시만
    approved = to_date(rec.approved_on)
    rec.expires_on = expires_on(approved).isoformat() if approved else None
    rec.status = record_status(rec, today)
    return rec


def approval_state(rec: Record) -> str:
    """화면 상태: 판정일자가 확인되면 유효·만료 임박·만료, 아니면 '판정 전'·'확인 필요'."""
    if rec.approved_on:
        return rec.status
    info = approval_store.get(rec.record_no)
    return "판정 전" if info and info.state == "판정 전" else "확인 필요"


def list_records(
    shipper_id: str | None = None,
    maker: str = "",
    model: str = "",
    status: str = "",
    today: date | None = None,
) -> list[Record]:
    out: list[Record] = []
    for rec, _sid in store.list_records(shipper_id):
        rec = refresh(rec, today)
        if maker and maker.lower() not in f"{rec.factory_name} {rec.factory_code}".lower():
            continue
        if model and not any(model.upper() in p.upper() for p in rec.products):
            continue
        if status == ACTIVE:  # 사용 가능 = 유효 + 만료 임박
            if rec.status == "만료":
                continue
        elif status and rec.status != status:
            continue
        out.append(rec)
    return out


def is_dummy(*texts: object) -> bool:
    """글자 중 하나라도 더미 표시가 있으면 True. 순수 함수."""
    up = " ".join(str(t) for t in texts if t).upper()
    return any(m.upper() in up for m in DUMMY_MARKS)


# 구글 드라이브(서류 접수 공유본)에서 가져온 자료 표시. 탭 2 화면·알림은 이 자료만 보여 준다(HS 요청 12/01).
# 실적: 근거(evidence) 메모가 이 글자로 시작 / 제품(수입신고서): data["origin"] == "drive"
DRIVE_NOTE = "구글 드라이브"
DRIVE_ORIGIN = "drive"


def from_drive(rec: Record) -> bool:
    return any(e.note.startswith(DRIVE_NOTE) for e in rec.evidence)


def product_from_drive(p: dict) -> bool:
    return p.get("origin") == DRIVE_ORIGIN


def record_is_dummy(rec: Record) -> bool:
    return is_dummy(
        rec.factory_name,
        rec.factory_address,
        rec.memo,
        *(f"{e.ref} {e.note}" for e in rec.evidence),
    )


def missing_fields(rec: Record) -> list[str]:
    """실적의 빈 필수 칸(화면 '보완 필요', HS 요청 12/01). 순수 함수."""
    out = []
    if not rec.factory_code:
        out.append("해외제조업소 코드")
    if not rec.materials:
        out.append("재질")
    if not rec.approved_on:
        out.append("판정일자")
    return out


def valid_records(shipper_id: str, today: date | None = None) -> list[Record]:
    """실적 고르기 후보(A3-2): 만료 제외 전부(만료 판정은 고르는 쪽이 신고일 기준으로 다시 한다)."""
    return [r for r in list_records(shipper_id, today=today)]


def get_record(record_no: str) -> Record:
    got = store.get_record(record_no)
    if not got:
        raise AppError("not_found", f"실적 {record_no}이(가) 없습니다.", 404)
    return refresh(got[0])


def update_record(record_no: str, changes: dict) -> Record:
    got = store.get_record(record_no)
    if not got:
        raise AppError("not_found", f"실적 {record_no}이(가) 없습니다.", 404)
    rec, sid = got
    bad = set(changes) - EDITABLE
    if bad:
        raise AppError("invalid_input", f"고칠 수 없는 칸: {', '.join(sorted(bad))}")
    changes = dict(changes)
    for key in ("applied_on", "approved_on"):  # 표에서 직접 고친 날짜: 형식 확인 후 YYYY-MM-DD로
        if key in changes:
            text = str(changes[key] or "").strip()
            d = to_date(text)
            if text and not d:
                raise AppError("invalid_input", f"날짜 형식이 아닙니다: {text} (YYYY-MM-DD)")
            changes[key] = d.isoformat() if d else None
    if "factory_code" in changes:
        changes["factory_code"] = str(changes["factory_code"] or "").strip().upper()
    if "materials" in changes:
        changes["materials"] = sorted(
            {str(m).strip() for m in changes["materials"] or [] if str(m).strip()}
        )
    if "approved_on" in changes:
        # 담당자가 판정일자를 직접 입력(MANUAL). 재조회해도 덮어쓰지 않는다. 5년 계산은 프로그램이 한다
        approval_store.mark_manual(record_no, changes["approved_on"])
    rec = rec.model_copy(update=changes)
    store.save_record(rec, sid)
    return refresh(rec)


def save(rec: Record, shipper_id: str) -> Record:
    rec.expires_on = None  # 만료일은 저장하지 않고 조회 때 검증된 판정일자로 계산한다
    store.save_record(rec, shipper_id)
    return refresh(rec)


def attach_uses(recs: list[Record], rows: list[HistoryRow]) -> list[Record]:
    """서류검사 내역: 검역이력에서 이 실적번호를 쓴 행(RULES 11-8). 정밀검사 신고 모델이면 '정밀'. 순수 함수."""
    by_no: dict[str, list[HistoryRow]] = {}
    for r in rows:
        no, _ = parse_record_cell(r.text("실적접수번호 (승인일)"))
        if no:
            by_no.setdefault(no, []).append(r)
    for rec in recs:
        rec.uses = [
            RecordUse(
                bl_no=r.text("B/L Number"),
                model=r.model + (" 부분품" if r.is_part else ""),
                kind="정밀"
                if (r.model.upper() in (p.upper() for p in rec.products) and not r.is_part)
                else "서류",
                row_id=r.row_id,
            )
            for r in by_no.get(rec.record_no, [])
        ]
    return recs
