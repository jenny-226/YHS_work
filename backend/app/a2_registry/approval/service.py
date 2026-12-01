"""정밀검사 실적 판정일자 자동 조회. 담당: YHS [개선] A2-2 (기존 도구 inspection.py, precise.py)

흐름: 검사성적서 → 접수번호(실적번호, 숫자 12자리) → 통지번호 → 유니패스 검사검역내역(API004)
      → 판정일자 → 검증 → 만료일(records/service.py: 판정일자 + 5년, 설정값) → 알림(alerts/service.py)

통지번호 찾기(A → B → C, 찾으면 멈춤). 찾은 통지번호는 실적번호별로 저장하고 다시 찾지 않는다.
  A. 검역이력: 실적접수번호 칸이 이 번호인 승인된 행의 승인번호(형식·연도·뒤 8자리 일치) — 조회 없음
  B. 화물통관진행정보(UNIPASS_CARGO_API_KEY, 선택): 같은 실적번호를 쓴 행의 화물관리번호·B/L로 조회,
     식품 검사 이벤트에서 뒤 8자리가 같은 통지번호. 키가 없으면 건너뜀
  C. 맞혀 보기: 저장해 둔 앞 3글자(많이 나온 순) × 숫자 0~9 → 둘째 B,C,A,D,E,F,G … 순서. 차수 01 tCnt>0이면 정답.
     한 번 실행에 MAX_GUESS_PER_RUN번까지 부르고 위치를 저장해 다음 실행에 이어 본다.
  C까지 끝내 못 찾으면 그날을 miss_on으로 남기고 MISS_RETRY_DAYS일 동안 다시 찾지 않는다.
  통신·인증 오류는 '못 찾음'으로 기록하지 않는다. C 도중 통신 실패면 바로 멈추고 다음 실행에서 다시 한다.

판정일자 출처 우선순위: UNIPASS(API004) > PDF(원본 성적서 '판정일자' 라벨) > MANUAL(담당자 입력, 재조회해도 유지)
  > 없음 = '확인 필요'. 사용자는 날짜만 넣고 5년 계산은 늘 프로그램이 한다.
"""

from datetime import date, datetime, timedelta
from pathlib import Path

from app.a1_history.rows import service as rows_service
from app.a2_registry.approval import pdf_date, rules
from app.a2_registry.approval import store as astore
from app.a2_registry.approval import unipass_api as api
from app.a2_registry.approval.store import ApprovalInfo
from app.a2_registry.records import service as records
from app.core.config import get_settings
from app.core.schema.history import C_APPROVAL, C_BL, C_CARGO, C_RECORD, HistoryRow
from app.core.schema.record import Record
from app.core.storage import work_db_more as store

MISS_RETRY_DAYS = 7  # 끝까지 못 찾은 실적은 7일 동안 다시 찾지 않는다(HS 요청 12/01)
MAX_GUESS_PER_RUN = 300  # 맞혀 보기 한 번 실행 상한(넘으면 위치 저장 후 다음 실행에 이어서)
FOOD_WORDS = ("식품", "식약", "검사", "검역")


class Stop(Exception):
    """통신·인증 오류로 이번 실행을 멈춤(못 찾음 아님)."""


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def rows_for(record_no: str, shipper_id: str) -> list[HistoryRow]:
    if not shipper_id:
        return []
    out = []
    for r in rows_service.list_history(shipper_id):
        no, _ = records.parse_record_cell(r.text(C_RECORD))
        if no == record_no:
            out.append(r)
    return out


def from_history(record_no: str, rows: list[HistoryRow]) -> str:
    """A. 승인된 행의 승인번호가 이 접수번호의 통지번호 형식이면 그것."""
    for r in rows:
        cand = r.text(C_APPROVAL).strip().upper()
        if cand and rules.notice_matches(cand, record_no):
            return cand
    return ""


def from_cargo(record_no: str, rows: list[HistoryRow]) -> tuple[str, str]:
    """B. (통지번호, 오류). 키가 없으면 ('', '')."""
    if not api.cargo_ready():
        return "", ""
    seen: set[tuple[str, str]] = set()
    for r in rows:
        key = (r.text(C_BL).strip(), r.text(C_CARGO).strip())
        if not any(key) or key in seen:
            continue
        seen.add(key)
        try:
            texts = api.cargo_texts(bl_no=key[0], cargo_no=key[1])
        except (api.NetError, api.AuthError) as e:
            return "", str(e)
        food = [t for t in texts if any(w in t for w in FOOD_WORDS)]
        for t in food or texts:
            got = rules.find_notices_in_text(t, record_no)
            if got:
                return got[0], ""
    return "", ""


def guess(info: ApprovalInfo) -> tuple[str, bool]:
    """C. (통지번호, 끝까지 다 봤나). 통신·인증 오류면 Stop."""
    no = info.receipt_no
    calls = 0
    known = rules.known_guesses(no, astore.prefixes(_record_prefixes()))
    tried = set(known)
    try:
        for cand in known:
            calls += 1
            if api.exists(cand):
                return cand, True
        pos = 0
        for cand in rules.full_guesses(no):
            if pos < info.guess_pos or cand in tried:
                pos += 1
                continue
            if calls >= MAX_GUESS_PER_RUN:
                info.guess_pos = pos
                return "", False
            calls += 1
            if api.exists(cand):
                return cand, True
            pos += 1
    except (api.NetError, api.AuthError) as e:
        raise Stop(str(e)) from None
    info.guess_pos = 0
    return "", True


def _record_prefixes() -> list[str]:
    return [
        r.ntfc_no[:3] for r, _ in store.list_records() if rules.NOTICE_RE.fullmatch(r.ntfc_no or "")
    ]


def report_pdfs(rec: Record, shipper_id: str) -> list[Path]:
    """이 실적의 원본 성적서 PDF(등록 때 DATA_DIR/registry/<화주>/<doc_id>_파일명으로 저장)."""
    folder = get_settings().data_path / "registry" / shipper_id
    out: list[Path] = []
    for e in rec.evidence:
        if e.source != "TEST_REPORT" or not e.ref:
            continue
        out += [p for p in sorted(folder.glob(f"{e.ref}_*")) if p.suffix.lower() == ".pdf"]
    return out


def _apply_pdf(info: ApprovalInfo, rec: Record, shipper_id: str, today: date) -> bool:
    """PDF '판정일자'를 출처로. 성공하면 True(검증 결과는 info.state)."""
    for path in report_pdfs(rec, shipper_id):
        got = pdf_date.read_pdf(path)
        if not got["approved_on"]:
            continue
        applied = info.applied_on or got["applied_on"]
        state, reasons, warnings = rules.verify(
            info.receipt_no, "", applied, got["approved_on"], "", "", today, source="PDF"
        )
        info.applied_on = applied
        info.approved_on, info.date_source = got["approved_on"], "PDF"
        info.state, info.reasons = state, reasons
        info.warnings = list(dict.fromkeys([*info.warnings, *warnings]))
        return True
    return False


def _skip(info: ApprovalInfo, today: date) -> bool:
    """이번 실행에서 건너뛸지(force가 아닐 때)."""
    if info.date_source == "MANUAL":
        return True  # 담당자 입력은 재조회해도 덮어쓰지 않는다
    if info.date_source == "UNIPASS" and info.state == rules.OK:
        return True
    if info.miss_on:
        try:
            if today < date.fromisoformat(info.miss_on) + timedelta(days=MISS_RETRY_DAYS):
                return True
        except ValueError:
            pass
    if info.state == rules.PENDING and info.checked_at[:10] == today.isoformat():
        return True  # 판정 전: 다음 날 다시
    return False


def lookup(record_no: str, force: bool = False, today: date | None = None) -> ApprovalInfo:
    """실적 1건 판정일자 조회 → 검증 → 저장 → 실적에 반영(만료일은 records가 계산)."""
    today = today or date.today()
    got = store.get_record(record_no)
    info = astore.get(record_no) or ApprovalInfo(receipt_no=record_no)
    if not got:
        return info
    rec, sid = got
    if not info.report_applied_on and rec.applied_on:
        info.report_applied_on = rec.applied_on  # 성적서·서류에 적힌 접수일(대조용)
    if not rules.valid_receipt(record_no):
        info.state, info.reasons = rules.CHECK, ["접수번호 형식이 숫자 12자리가 아님"]
        info.checked_at = _now()
        return _finish(info, rec, sid)
    if not force and _skip(info, today):
        return info
    manual = info.date_source == "MANUAL"
    info.error = ""
    if not api.live_ready():
        # 유니패스를 부를 수 없으면(키 없음·mock) PDF만. 가상 검사검역내역은 만들지 않는다
        if not manual and not _apply_pdf(info, rec, sid, today):
            info.state = info.state or rules.CHECK
            info.reasons = info.reasons or [
                "유니패스 검사검역내역 키 없음(UNIPASS_MODE=live 필요), PDF 판정일자 없음"
            ]
        info.checked_at = _now()
        return _finish(info, rec, sid)

    try:
        notice, exhausted = _notice(info, record_no, sid)
    except Stop as e:
        info.error, info.checked_at = str(e), _now()
        return _finish(info, rec, sid)
    if not notice:
        if exhausted:
            info.miss_on = today.isoformat()
        if not manual and not _apply_pdf(info, rec, sid, today):
            info.state = rules.CHECK
            info.reasons = ["통지번호를 찾지 못함" + ("" if exhausted else "(다음 실행에 이어서)")]
        info.checked_at = _now()
        return _finish(info, rec, sid)

    try:
        ins = api.fetch_inspection(notice)
    except (api.NetError, api.AuthError) as e:
        info.error, info.checked_at = str(e), _now()
        return _finish(info, rec, sid)
    info.checked_at = _now()
    if ins is None:
        info.miss_on = today.isoformat()
        if not manual and not _apply_pdf(info, rec, sid, today):
            info.state, info.reasons = rules.CHECK, [f"통지번호 {notice} 검사검역내역 없음"]
        return _finish(info, rec, sid)
    info.notice_no, info.miss_on = notice, ""
    info.applied_on, info.result, info.office = ins.applied_on, ins.result, ins.office
    info.models = ins.models
    info.items = [i.model_dump() for i in ins.items]
    if manual:  # 날짜는 담당자 값 유지, 나머지(접수일자·합격·모델)만 갱신
        return _finish(info, rec, sid)
    state, reasons, warnings = rules.verify(
        record_no, notice, ins.applied_on, ins.approved_on, ins.result,
        info.report_applied_on, today, source="UNIPASS",
    )  # fmt: skip
    info.state, info.reasons, info.warnings = state, reasons, warnings
    if ins.approved_on:
        info.approved_on, info.date_source = ins.approved_on, "UNIPASS"
    elif not _apply_pdf(info, rec, sid, today):  # 판정 전: PDF가 있으면 그것, 없으면 다음 날 다시
        info.approved_on, info.date_source = "", ""
    return _finish(info, rec, sid)


def _notice(info: ApprovalInfo, record_no: str, sid: str) -> tuple[str, bool]:
    """저장된 통지번호 → A → B → C. (통지번호, 끝까지 다 봤나). 통신·인증 오류면 Stop."""
    if rules.notice_matches(info.notice_no, record_no):
        return info.notice_no, True
    rows = rows_for(record_no, sid)
    found = from_history(record_no, rows)
    how = "검역이력"
    cargo_err = ""
    if not found:
        found, cargo_err = from_cargo(record_no, rows)
        how = "화물진행정보"
    if not found:
        found, exhausted = guess(info)
        how = "맞혀 보기"
        if not found:
            # 화물진행정보가 통신·인증 오류였으면 '못 찾음'으로 확정하지 않는다
            if cargo_err:
                info.error = cargo_err
            return "", exhausted and not cargo_err
    info.notice_no, info.notice_from, info.guess_pos = found, how, 0
    astore.add_prefix(found)
    return found, True


def _finish(info: ApprovalInfo, rec: Record, sid: str) -> ApprovalInfo:
    """저장 + 실적에 반영. 실적 approved_on은 검증을 통과한 판정일자만(아니면 비움 → 만료일 비움)."""
    astore.put(info)
    if info.notice_no:
        rec.ntfc_no = info.notice_no
    if info.applied_on:
        rec.applied_on = info.applied_on
    for m in info.models:
        if m not in rec.products:
            rec.products.append(m)
    if info.state == rules.OK and info.date_source and info.approved_on:
        rec.approved_on = info.approved_on
    memo = memo_text(info)
    if memo:
        rec.memo = memo
    records.save(rec, sid)
    return info


def memo_text(info: ApprovalInfo) -> str:
    if info.error:
        return f"판정일자 조회 중단: {info.error} - 다음 실행에서 다시"
    if info.state == rules.OK:
        src = {"UNIPASS": "유니패스 검사검역내역", "PDF": "성적서 PDF", "MANUAL": "담당자 입력"}
        tail = f" {info.notice_no}" if info.notice_no else ""
        office = f" ({info.office})" if info.office else ""
        return f"판정일자 출처: {src.get(info.date_source, '')}{tail}{office}"
    if info.state:
        return f"{info.state}: {'; '.join(info.reasons)}"
    return ""


def check_all(
    shipper_id: str | None = None, force: bool = False, today: date | None = None
) -> dict:
    """구글 드라이브에서 가져온 실적(더미 제외)만 차례로 조회. 통신 오류가 나면 거기서 멈춘다."""
    counts = {"확인됨": 0, "판정 전": 0, "확인 필요": 0, "건너뜀": 0, "오류": 0}
    stopped = ""
    for rec, _sid in store.list_records(shipper_id):
        if not records.from_drive(rec) or records.record_is_dummy(rec):
            continue
        before = astore.get(rec.record_no)
        if before and not force and _skip(before, today or date.today()):
            counts["건너뜀"] += 1
            continue
        info = lookup(rec.record_no, force=force, today=today)
        if info.error:
            counts["오류"] += 1
            stopped = info.error
            break
        counts[info.state or "확인 필요"] = counts.get(info.state or "확인 필요", 0) + 1
    return {"counts": counts, "stopped": stopped, "live": api.live_ready()}


def view(record_no: str) -> dict:
    """화면용 조회 정보(통지번호·접수일자·판정일자·출처·상태·이유·인정 모델)."""
    info = astore.get(record_no)
    if not info:
        return {"state": rules.CHECK, "reasons": ["판정일자 조회 전"], "date_source": ""}
    body = info.model_dump(exclude={"items", "guess_pos"})
    body["degrees"] = len({i.get("degree") for i in info.items})
    return body
