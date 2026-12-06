"""정밀검사 실적 판정일자 자동 조회. 담당: YHS [개선] A2-2 (기존 도구 inspection.py, precise.py)

흐름: 검사성적서 → 접수번호(실적번호, 숫자 12자리) → 통지번호 → 유니패스 검사검역내역(API004)
      → 판정일자 → 검증 → 만료일(records/service.py: 판정일자 + 5년, 설정값) → 알림(alerts/service.py)

통지번호 찾기(A → 화물진행정보 → B, 찾으면 멈춤, HS 요청 12/02). 찾은 통지번호는 실적번호별로 저장하고 다시 찾지 않는다.
  형식: "2" + 글자 + 글자 + 접수번호 앞 4자리 + 숫자 + 접수번호 뒤 8자리(rules.notice_matches)
  A. 검역이력 표: 구글 시트(SPREADSHEET_ID)의 화주 탭에서 실적접수번호 칸이 이 번호인 행의 승인번호 중
     연도·뒤 8자리가 접수번호와 같은 것(+ 프로그램 검역이력 행도 같은 규칙) — 유니패스 조회 없음.
     시트가 설정되지 않았거나 구글 로그인 전이면 건너뛰고 경고만 남긴다.
  화물진행정보: 그 행들의 화물관리번호·B/L로 유니패스 화물통관진행정보(API001)를 조회해 응답에서
     형식이 맞는 통지번호를 찾고 검사검역내역으로 확인(cargo_notice.py). 키가 없으면 건너뛴다.
  B. 맞혀 보기: 모르는 3자리(글자·글자·숫자)를 바꿔 가며 검사검역내역 조회, 차수 01 tCnt>0이면 정답.
     전에 찾은 앞 3글자(많이 나온 순) × 숫자 0~9부터 → 둘째 B,C,A,D,E,F,G … 순서.
     한 번 실행에 MAX_GUESS_PER_RUN번까지 부르고 위치를 저장해 다음 실행에 이어 본다.
  B까지 끝내 못 찾으면 그날을 miss_on으로 남기고 MISS_RETRY_DAYS일 동안 다시 찾지 않는다.
  통신·인증 오류는 '못 찾음'으로 기록하지 않는다. B 도중 통신 실패면 바로 멈추고 다음 실행에서 다시 한다.

검증(rules.verify): 판정일자 없음 · 판정일자 < 접수일자 · 불합격이면 '확인 필요'(만료일 비움).
만료일 = 판정일자 + 5년(RECORD_VALID_YEARS). 접수일자(rqstDt)로는 계산하지 않는다.

판정일자 출처 우선순위: UNIPASS(API004) > PDF(원본 성적서 '판정일자' 라벨)
  > DECL(구글 드라이브 수입신고서 JSON의 수리일자 accepted_date — 정밀검사 합격 뒤 수리되므로 판정일자 대신 씀)
  > 없음 = '확인 필요'. MANUAL(담당자 입력)은 재조회해도 유지.
  유니패스가 mock이거나 키가 없으면 PDF·DECL만 본다(가상 검사검역내역은 만들지 않는다). 사용자는 날짜만 넣고 5년 계산은 늘 프로그램이 한다.
"""

import json
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from app.a1_history.rows import service as rows_service
from app.a2_registry.approval import cargo_notice, impfood_hist, pdf_date, rules
from app.a2_registry.approval import store as astore
from app.a2_registry.approval import unipass_api as api
from app.a2_registry.approval.store import ApprovalInfo
from app.a2_registry.drive_sync.service import shipper_folder_names
from app.a2_registry.records import service as records
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.schema.history import C_APPROVAL, C_BL, C_CARGO, C_RECORD, HistoryRow
from app.core.schema.record import Record
from app.core.storage import sheets
from app.core.storage import work_db_more as store

MISS_RETRY_DAYS = 7  # 끝까지 못 찾은 실적은 7일 동안 다시 찾지 않는다(HS 요청 12/01)
MAX_GUESS_PER_RUN = 300  # 맞혀 보기 한 번 실행 상한(넘으면 위치 저장 후 다음 실행에 이어서)
SHEET_CACHE_SEC = 600  # 검역이력 시트는 10분 동안 다시 읽지 않는다(실적마다 시트 전체를 읽지 않게)
HEADER_SCAN_ROWS = 10  # 머리글 줄을 찾을 위쪽 줄 수
_sheet_cache: dict[str, tuple[float, list[list[str]], str]] = {}


class Stop(Exception):
    """통신·인증 오류로 이번 실행을 멈춤(못 찾음 아님)."""


def _stamp(today: date) -> str:
    """조회 시각. 날짜는 조회 기준일(today)로 둔다(_skip이 같은 날인지 today와 비교하므로)."""
    return f"{today.isoformat()}T{datetime.now().strftime('%H:%M:%S')}"


def rows_for(record_no: str, shipper_id: str) -> list[HistoryRow]:
    if not shipper_id:
        return []
    out = []
    for r in rows_service.list_history(shipper_id):
        no, _ = records.parse_record_cell(r.text(C_RECORD))
        if no == record_no:
            out.append(r)
    return out


def _norm(text: str) -> str:
    return "".join((text or "").split())


def approvals_from_table(table: list[list[str]]) -> dict[str, list[str]]:
    """시트 탭 값(줄 목록) → {실적번호: [승인번호…]}. 머리글 줄은 위쪽 HEADER_SCAN_ROWS줄에서
    실적접수번호·승인번호 칸 이름(core/schema/history 상수)으로 찾는다. 없으면 {}. 순수 함수."""
    want_rec, want_appr = _norm(C_RECORD), _norm(C_APPROVAL)
    heads = [[_norm(c) for c in row] for row in table[:HEADER_SCAN_ROWS]]
    h = next((i for i, n in enumerate(heads) if want_rec in n and want_appr in n), -1)
    if h < 0:
        return {}
    ri, ai = heads[h].index(want_rec), heads[h].index(want_appr)
    out: dict[str, list[str]] = {}
    for row in table[h + 1 :]:
        rec_cell = row[ri] if ri < len(row) else ""
        appr = (row[ai] if ai < len(row) else "").strip().upper()
        no, _ = records.parse_record_cell(rec_cell)
        if no and appr and appr not in out.setdefault(no, []):
            out[no].append(appr)
    return out


def cargo_keys_from_table(table: list[list[str]]) -> dict[str, dict[str, list[str]]]:
    """시트 탭 값 → {실적번호: {"cargo": [화물관리번호…], "bl": [B/L…]}}. 머리글은 approvals_from_table과
    같은 방법(실적접수번호 칸이 있는 줄)으로 찾는다. 없으면 {}. 순수 함수."""
    want_rec, want_cargo, want_bl = _norm(C_RECORD), _norm(C_CARGO), _norm(C_BL)
    heads = [[_norm(c) for c in row] for row in table[:HEADER_SCAN_ROWS]]
    h = next((i for i, n in enumerate(heads) if want_rec in n), -1)
    if h < 0:
        return {}
    ri = heads[h].index(want_rec)
    ci = heads[h].index(want_cargo) if want_cargo in heads[h] else -1
    bi = heads[h].index(want_bl) if want_bl in heads[h] else -1
    out: dict[str, dict[str, list[str]]] = {}
    for row in table[h + 1 :]:
        no, _ = records.parse_record_cell(row[ri] if ri < len(row) else "")
        if not no:
            continue
        slot = out.setdefault(no, {"cargo": [], "bl": []})
        for idx, kind in ((ci, "cargo"), (bi, "bl")):
            v = (row[idx] if 0 <= idx < len(row) else "").strip()
            if v and v not in slot[kind]:
                slot[kind].append(v)
    return out


def _sheet_table(shipper_id: str) -> tuple[list[list[str]], str]:
    """검역이력 구글 시트(SPREADSHEET_ID)의 화주 탭 값과 못 읽은 이유. 10분 캐시.
    화주 탭 = 드라이브 화주 폴더 이름과 같은 가명(shipper_folder_names). 시트 값은 로그에 남기지 않는다."""
    hit = _sheet_cache.get(shipper_id)
    if hit and time.monotonic() - hit[0] < SHEET_CACHE_SEC:
        return hit[1], hit[2]
    table: list[list[str]] = []
    why = ""
    try:
        names = sheets.tabs("history")
        tab = next((n for n in shipper_folder_names(shipper_id) if n in names), "")
        if tab:
            table = sheets.read("history", f"'{tab}'!A1:AZ")
        else:
            why = "검역이력 시트에 이 화주 탭이 없음"
    except AppError as e:
        why = f"검역이력 시트를 읽지 못함({e.message})"
    _sheet_cache[shipper_id] = (time.monotonic(), table, why)
    return table, why


def sheet_approvals(shipper_id: str) -> tuple[dict[str, list[str]], str]:
    """검역이력 시트 화주 탭 → ({실적번호: [승인번호…]}, 못 읽은 이유)."""
    table, why = _sheet_table(shipper_id)
    return approvals_from_table(table), why


def cargo_keys(
    record_no: str, rows: list[HistoryRow], shipper_id: str
) -> tuple[list[str], list[str]]:
    """이 실적으로 신고한 행들의 (화물관리번호들, B/L 번호들). 프로그램 검역이력 행 + 시트 화주 탭."""
    cargo = [r.text(C_CARGO) for r in rows]
    bl = [r.text(C_BL) for r in rows]
    if shipper_id:
        table, _ = _sheet_table(shipper_id)
        got = cargo_keys_from_table(table).get(record_no, {})
        cargo += got.get("cargo", [])
        bl += got.get("bl", [])
    return [c for c in cargo if c], [b for b in bl if b]


def from_history(record_no: str, rows: list[HistoryRow], sheet_values: list[str] = ()) -> str:
    """A. 검역이력의 승인번호 중 이 접수번호와 연도·뒤 8자리가 같은 통지번호. 시트 값을 먼저 본다."""
    for cand in [*sheet_values, *(r.text(C_APPROVAL) for r in rows)]:
        cand = (cand or "").strip().upper()
        if cand and rules.notice_matches(cand, record_no):
            return cand
    return ""


def guess(info: ApprovalInfo) -> tuple[str, bool]:
    """B. (통지번호, 끝까지 다 봤나). 통신·인증 오류면 Stop."""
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


def decl_dates(rec: Record, shipper_id: str) -> dict:
    """이 실적의 드라이브 수입신고서 JSON(등록 때 DATA_DIR/registry/<화주>/<doc_id>_파일명)에서
    접수일(receipt_date)·수리일자(accepted_date). 접수번호가 이 실적번호인 것만."""
    folder = get_settings().data_path / "registry" / shipper_id
    for e in rec.evidence:
        if e.source != "IMPORT_DECL" or not e.ref:
            continue
        for path in sorted(folder.glob(f"{e.ref}_*")):
            if path.suffix.lower() != ".json":
                continue
            try:
                body = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            data = body.get("data", body) if isinstance(body, dict) else {}
            if not isinstance(data, dict):
                continue
            no = str(data.get("receipt_no") or "").strip()
            if no and no != rec.record_no:
                continue
            accepted = rules.to_iso(str(data.get("accepted_date") or ""))
            if accepted:
                return {
                    "applied_on": rules.to_iso(str(data.get("receipt_date") or "")),
                    "approved_on": accepted,
                }
    return {"applied_on": "", "approved_on": ""}


def _apply_decl(info: ApprovalInfo, rec: Record, shipper_id: str, today: date) -> bool:
    """드라이브 수입신고서 수리일자를 출처(DECL)로. 성공하면 True(검증 결과는 info.state)."""
    got = decl_dates(rec, shipper_id)
    if not got["approved_on"]:
        return False
    applied = info.applied_on or got["applied_on"]
    state, reasons, warnings = rules.verify(
        info.receipt_no, "", applied, got["approved_on"], "", "", today, source="DECL"
    )
    info.applied_on = applied
    info.approved_on, info.date_source = got["approved_on"], "DECL"
    info.state, info.reasons = state, reasons
    info.warnings = list(dict.fromkeys([*info.warnings, *warnings]))
    return True


def _apply_impfood(info: ApprovalInfo, today: date) -> bool:
    """수입식품정보마루 상세 화면의 신고필증발급일자를 출처(IMPFOOD)로. 성공하면 True.
    12/03 B사 실적 3건에서 유니패스 판정일자와 같았다(impfood_hist.py). 통신 실패는 경고만 남기고 False."""
    try:
        got = impfood_hist.lookup(info.receipt_no)
    except impfood_hist.ImpfoodError as e:
        _warn(info, str(e))
        return False
    if not got:
        return False
    state, reasons, warnings = rules.verify(
        info.receipt_no, "", info.applied_on, got["issued_on"], "", "", today, source="IMPFOOD"
    )
    info.approved_on, info.date_source = got["issued_on"], "IMPFOOD"
    info.state, info.reasons = state, reasons
    info.warnings = list(dict.fromkeys([*info.warnings, *warnings]))
    return True


def _apply_docs(info: ApprovalInfo, rec: Record, shipper_id: str, today: date) -> bool:
    """유니패스 판정일자가 없을 때: 성적서 PDF '판정일자' → 드라이브 수입신고서 수리일자
    → 수입식품정보마루 신고필증발급일자(키 필요 없음, HS 요청 12/03) 순."""
    return (
        _apply_pdf(info, rec, shipper_id, today)
        or _apply_decl(info, rec, shipper_id, today)
        or _apply_impfood(info, today)
    )


def _skip(info: ApprovalInfo, today: date) -> bool:
    """이번 실행에서 건너뛸지(force가 아닐 때)."""
    if info.date_source == "MANUAL":
        return True  # 담당자 입력은 재조회해도 덮어쓰지 않는다
    if info.date_source == "UNIPASS" and info.state == rules.OK:
        return True
    if not api.live_ready() and info.state and info.checked_at[:10] == today.isoformat():
        return True  # 유니패스 없이 서류만 보는 경우: 하루 한 번이면 충분(새 실적은 info가 없어 바로 조회)
    if info.miss_on:
        try:
            if today < date.fromisoformat(info.miss_on) + timedelta(days=MISS_RETRY_DAYS):
                return True
        except ValueError:
            pass
    if rules.NO_DECISION in info.reasons and info.checked_at[:10] == today.isoformat():
        return True  # 판정일자 없음(판정 전일 수 있음): 다음 날 다시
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
        info.checked_at = _stamp(today)
        return _finish(info, rec, sid)
    if not force and _skip(info, today):
        return info
    manual = info.date_source == "MANUAL"
    info.error = ""
    if not api.live_ready():
        # 유니패스를 부를 수 없으면(키 없음·mock) PDF만. 가상 검사검역내역은 만들지 않는다
        if not manual and not _apply_docs(info, rec, sid, today):
            info.state = info.state or rules.CHECK
            info.reasons = info.reasons or [
                "유니패스 검사검역내역 키 없음(UNIPASS_MODE=live 필요), 성적서 판정일자·수입신고서 수리일자·수입식품정보마루 날짜 없음"
            ]
        info.checked_at = _stamp(today)
        return _finish(info, rec, sid)

    try:
        notice, exhausted = _notice(info, record_no, sid)
    except Stop as e:
        info.error, info.checked_at = str(e), _stamp(today)
        return _finish(info, rec, sid)
    if not notice:
        if exhausted:
            info.miss_on = today.isoformat()
        if not manual and not _apply_docs(info, rec, sid, today):
            info.state = rules.CHECK
            info.reasons = ["통지번호를 찾지 못함" + ("" if exhausted else "(다음 실행에 이어서)")]
        info.checked_at = _stamp(today)
        return _finish(info, rec, sid)

    try:
        ins = api.fetch_inspection(notice)
    except (api.NetError, api.AuthError) as e:
        info.error, info.checked_at = str(e), _stamp(today)
        return _finish(info, rec, sid)
    info.checked_at = _stamp(today)
    if ins is None:
        info.miss_on = today.isoformat()
        if not manual and not _apply_docs(info, rec, sid, today):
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
    elif not _apply_docs(
        info, rec, sid, today
    ):  # 판정 전: 서류 날짜가 있으면 그것, 없으면 다음 날 다시
        info.approved_on, info.date_source = "", ""
    return _finish(info, rec, sid)


def _warn(info: ApprovalInfo, text: str) -> None:
    if text not in info.warnings:
        info.warnings.append(text)


def _from_cargo(info: ApprovalInfo, record_no: str, rows: list[HistoryRow], sid: str) -> str:
    """화물진행정보에서 통지번호. 키 없음·행 없음·인증 오류면 경고만 남기고 ''. 통신 실패면 Stop."""
    if not cargo_notice.ready():
        if api.live_ready():
            _warn(info, "화물진행정보 키 없음(UNIPASS_CARGO_API_KEY) - 화물진행정보 찾기 건너뜀")
        return ""
    cargo, bl = cargo_keys(record_no, rows, sid)
    if not cargo and not bl:
        return ""
    try:
        return cargo_notice.find(record_no, cargo, bl)
    except api.AuthError:
        _warn(info, "화물진행정보 인증 오류(키 확인 필요) - 화물진행정보 찾기 건너뜀")
        return ""
    except api.NetError as e:
        raise Stop(str(e)) from None


def _notice(info: ApprovalInfo, record_no: str, sid: str) -> tuple[str, bool]:
    """저장된 통지번호 → A(검역이력) → 화물진행정보 → B(맞혀 보기). (통지번호, 끝까지 다 봤나).
    통신 오류·검사검역내역 인증 오류면 Stop. 화물진행정보 키 문제는 경고만 남기고 B로 간다."""
    if rules.notice_matches(info.notice_no, record_no):
        return info.notice_no, True
    sheet_map, sheet_why = sheet_approvals(sid) if sid else ({}, "")
    if sheet_why and sheet_why not in info.warnings:
        info.warnings.append(sheet_why)
    rows = rows_for(record_no, sid)
    found = from_history(record_no, rows, sheet_map.get(record_no, []))
    how = "검역이력"
    if not found:
        found, how = _from_cargo(info, record_no, rows, sid), "화물진행정보"
    if not found:
        found, exhausted = guess(info)
        how = "맞혀 보기"
        if not found:
            return "", exhausted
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
        src = {
            "UNIPASS": "유니패스 검사검역내역",
            "PDF": "성적서 PDF",
            "DECL": "수입신고서 수리일자",
            "IMPFOOD": "수입식품정보마루 신고필증발급일자",
            "MANUAL": "담당자 입력",
        }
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
    counts = {"확인됨": 0, "확인 필요": 0, "건너뜀": 0, "오류": 0}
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
