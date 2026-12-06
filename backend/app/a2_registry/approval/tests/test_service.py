"""판정일자 조회 흐름: 통지번호 A·C, 오류 처리, 7일·다음 날 재조회, MANUAL 유지, 만료·알림 단계."""

from datetime import date

import httpx
import pytest

from app.a2_registry.approval import rules, service
from app.a2_registry.approval import store as astore
from app.a2_registry.approval import unipass_api as api
from app.core.schema.fields import Evidence
from app.core.schema.history import C_APPROVAL, C_RECORD
from app.core.schema.record import Record

RECEIPT = "202312345678"
NOTICE = "2CE2023712345678"
TODAY = date(2026, 12, 1)

XML_HEAD = """<?xml version="1.0" encoding="UTF-8"?><root><tCnt>{n}</tCnt>
<rqstDt>{applied}</rqstDt><inscQuanDtrmDt>{decided}</inscQuanDtrmDt><inscQuanPsxaYn>Y</inscQuanPsxaYn>
<inscQuanIttNm>경인식약청</inscQuanIttNm>
<xtrnUserInscQuanBrkdQryRsltVo><prnmStsz>전기밥솥(CRP-A1, CRP-B2)</prnmStsz><qty>10</qty><wght>12</wght>
<cargMtNo>23ABCD1234I-0001-001</cargMtNo></xtrnUserInscQuanBrkdQryRsltVo></root>"""


class Resp:
    def __init__(self, body: str):
        self.content = body.encode("utf-8")

    def raise_for_status(self) -> None:
        pass


class Row:
    def __init__(self, cells: dict):
        self.cells = cells

    def text(self, col: str) -> str:
        return self.cells.get(col, "")


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCAL_DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ALERT_DAYS_BEFORE", "90,30")
    monkeypatch.setenv("RECORD_VALID_YEARS", "5")
    monkeypatch.setenv("UNIPASS_MODE", "live")
    monkeypatch.setenv("UNIPASS_INSPECTION_API_KEY", "KEY123")
    monkeypatch.setenv("UNIPASS_CARGO_API_KEY", "")
    from app.core.config import get_settings

    get_settings.cache_clear()
    from app.core.storage import local_db
    from app.core.storage import work_db_more as store

    local_db.migrate()
    rec = Record(
        record_no=RECEIPT,
        factory_code="CN1",
        materials=["폴리프로필렌"],
        approved_on="2022-01-01",  # 서류에서 읽은 옛 승인일: 판정일자로 쓰지 않는다
        evidence=[Evidence(source="TEST_REPORT", ref="d1", note="구글 드라이브 시험성적서 r.json")],
    )
    store.save_record(rec, "A")
    monkeypatch.setattr(service.rows_service, "list_history", lambda sid: [])
    monkeypatch.setattr(service, "sheet_approvals", lambda sid: ({}, ""))  # 네트워크 금지
    # 수입식품정보마루 조회도 네트워크 금지(이 출처를 보는 테스트만 따로 바꾼다)
    monkeypatch.setattr(service.impfood_hist, "lookup", lambda no, force=False: None)
    service._sheet_cache.clear()
    yield store
    get_settings.cache_clear()


def _api(monkeypatch, decided="20230425", answer=NOTICE, calls=None, applied="20230410"):
    def fake_get(url, params=None, timeout=None):
        if calls is not None:
            calls.append(params["ntfcNo"])
        hit = params["ntfcNo"] == answer and params["dgcnt"] == "01"
        return Resp(XML_HEAD.format(n=1 if hit else 0, decided=decided, applied=applied))

    monkeypatch.setattr(api.httpx, "get", fake_get)


def test_old_document_date_not_used_until_verified(db):
    from app.a2_registry.records import service as records

    rec = records.get_record(RECEIPT)
    assert rec.approved_on is None and rec.expires_on is None
    assert records.approval_state(rec) == "확인 필요"


def test_guess_finds_notice_and_sets_expiry(db, monkeypatch):
    from app.a2_registry.records import service as records

    _api(monkeypatch)
    info = service.lookup(RECEIPT, today=TODAY)
    assert info.notice_no == NOTICE and info.notice_from == "맞혀 보기"
    assert (info.applied_on, info.approved_on, info.date_source) == (
        "2023-04-10",
        "2023-04-25",
        "UNIPASS",
    )
    assert info.state == rules.OK and info.models == ["CRP-A1", "CRP-B2"]
    rec = records.get_record(RECEIPT)
    assert rec.approved_on == "2023-04-25" and rec.expires_on == "2028-04-25"
    assert rec.applied_on == "2023-04-10" and rec.ntfc_no == NOTICE
    assert "2CE" == astore.prefixes()[0]  # 찾은 앞 3글자가 맨 앞으로
    # 저장된 통지번호는 다시 찾지 않는다
    calls: list[str] = []
    _api(monkeypatch, calls=calls)
    service.lookup(RECEIPT, force=True, today=TODAY)
    assert set(calls) == {NOTICE}


def test_history_approval_number_used_without_guessing(db, monkeypatch):
    rows = [Row({C_RECORD: f"{RECEIPT} (2023.04.25)", C_APPROVAL: NOTICE})]
    monkeypatch.setattr(service.rows_service, "list_history", lambda sid: rows)
    calls: list[str] = []
    _api(monkeypatch, calls=calls)
    info = service.lookup(RECEIPT, today=TODAY)
    assert info.notice_from == "검역이력" and set(calls) == {NOTICE}


def test_a_sheet_success(db, monkeypatch):
    """A 성공: 검역이력 시트 승인번호 중 연도·뒤 8자리가 맞는 것만 쓴다(맞혀 보기 없음)."""
    wrong_year = "2CE2022712345678"
    monkeypatch.setattr(
        service, "sheet_approvals", lambda sid: ({RECEIPT: [wrong_year, NOTICE]}, "")
    )
    calls: list[str] = []
    _api(monkeypatch, calls=calls)
    info = service.lookup(RECEIPT, today=TODAY)
    assert info.notice_no == NOTICE and info.notice_from == "검역이력"
    assert set(calls) == {NOTICE}  # 판정일자 조회만, 맞혀 보기 호출 없음
    assert info.approved_on == "2023-04-25"


def test_a_fail_then_b_success(db, monkeypatch):
    """A 실패(시트 승인번호 뒤 8자리 다름) → B 맞혀 보기로 찾음."""
    monkeypatch.setattr(
        service, "sheet_approvals", lambda sid: ({RECEIPT: ["2CE2023799999999"]}, "")
    )
    _api(monkeypatch)
    info = service.lookup(RECEIPT, today=TODAY)
    assert info.notice_no == NOTICE and info.notice_from == "맞혀 보기"


def test_a_and_b_fail(db, monkeypatch):
    """모두 실패: A에 맞는 번호 없음, B 끝까지 못 찾음 → 확인 필요, 만료일 없음, 7일 대기."""
    from app.a2_registry.records import service as records

    monkeypatch.setattr(service, "MAX_GUESS_PER_RUN", 100000)
    monkeypatch.setattr(
        service, "sheet_approvals", lambda sid: ({}, "검역이력 시트를 읽지 못함(x)")
    )
    _api(monkeypatch, answer="none")
    info = service.lookup(RECEIPT, today=TODAY)
    assert info.state == rules.CHECK and info.miss_on == TODAY.isoformat()
    assert "통지번호를 찾지 못함" in info.reasons[0]
    assert "검역이력 시트를 읽지 못함(x)" in info.warnings
    assert records.get_record(RECEIPT).expires_on is None


def test_expiry_from_decision_date_not_receipt_date(db, monkeypatch):
    """접수일자(2022-12-20)와 판정일자(2023-01-05)가 다르면 판정일자 + 5년."""
    from app.a2_registry.records import service as records

    _api(monkeypatch, decided="20230105", applied="20221220")
    info = service.lookup(RECEIPT, today=TODAY)
    assert (info.applied_on, info.approved_on) == ("2022-12-20", "2023-01-05")
    rec = records.get_record(RECEIPT)
    assert rec.expires_on == "2028-01-05"  # 접수일자 기준이면 2027-12-20


def test_approvals_from_table_finds_header_row():
    table = [
        ["검역 이력"],
        ["B/L Number", "실적접수번호\n(승인일)", "승인번호"],
        ["BL1", f"{RECEIPT} (2023.04.25)", NOTICE.lower()],
        ["BL2", f"{RECEIPT} (2023.04.25)", NOTICE],  # 같은 값은 한 번만
        ["BL3", "", "2CE2023700000000"],  # 실적번호 없는 행은 건너뜀
        ["BL4"],  # 짧은 줄
    ]
    assert service.approvals_from_table(table) == {RECEIPT: [NOTICE]}
    assert service.approvals_from_table([["다른 표"]]) == {}


def test_sheet_not_configured_is_warning_only(monkeypatch):
    from app.core.errors import AppError

    def no_sheet(key):
        raise AppError("sheet_not_configured", "검역 이력 (공유본) 시트 ID가 .env에 없습니다.", 409)

    service._sheet_cache.clear()
    monkeypatch.setattr(service.sheets, "tabs", no_sheet)
    got, why = service.sheet_approvals("A")
    assert got == {} and "시트 ID" in why
    service._sheet_cache.clear()


def test_network_error_stops_without_miss(db, monkeypatch):
    def boom(url, params=None, timeout=None):
        raise httpx.ConnectError(f"fail {url}?crkyCn={params['crkyCn']}")

    monkeypatch.setattr(api.httpx, "get", boom)
    info = service.lookup(RECEIPT, today=TODAY)
    assert info.error and not info.miss_on and "KEY123" not in info.error


def test_auth_error_is_not_miss(db, monkeypatch):
    body = "<root><tCnt>0</tCnt><ntceInfo>인증키가 유효하지 않습니다</ntceInfo></root>"
    monkeypatch.setattr(api.httpx, "get", lambda url, params=None, timeout=None: Resp(body))
    info = service.lookup(RECEIPT, today=TODAY)
    assert "인증" in info.error and not info.miss_on


def test_exhausted_guess_records_miss_and_waits_7_days(db, monkeypatch):
    monkeypatch.setattr(service, "MAX_GUESS_PER_RUN", 100000)
    _api(monkeypatch, answer="none")
    info = service.lookup(RECEIPT, today=TODAY)
    assert info.miss_on == TODAY.isoformat() and info.state == rules.CHECK
    calls: list[str] = []
    _api(monkeypatch, answer="none", calls=calls)
    service.lookup(RECEIPT, today=date(2026, 12, 7))
    assert calls == []  # 7일 안
    service.lookup(RECEIPT, today=date(2026, 12, 8))
    assert calls  # 7일 지나면 다시


def test_guess_resumes_across_runs(db, monkeypatch):
    monkeypatch.setattr(service, "MAX_GUESS_PER_RUN", 60)
    _api(monkeypatch, answer="none")
    info = service.lookup(RECEIPT, today=TODAY)
    assert not info.miss_on and info.guess_pos > 0  # 다 못 봤으면 못 찾음 아님, 위치 저장


def test_no_decision_is_check_and_rechecked_next_day(db, monkeypatch):
    _api(monkeypatch, decided="")
    info = service.lookup(RECEIPT, today=TODAY)
    assert info.state == rules.CHECK and info.reasons == [rules.NO_DECISION]
    assert info.date_source == "" and astore.verified_date(RECEIPT) is None
    calls: list[str] = []
    _api(monkeypatch, decided="", calls=calls)
    service.lookup(RECEIPT, today=TODAY)
    assert calls == []  # 같은 날은 다시 안 부름
    service.lookup(RECEIPT, today=date(2026, 12, 2))
    assert set(calls) == {NOTICE}  # 다음 날 다시(저장된 통지번호로만, 차수 01·02)


def test_manual_date_kept_on_relookup(db, monkeypatch):
    from app.a2_registry.records import service as records

    records.update_record(RECEIPT, {"approved_on": "2024-02-29"})
    _api(monkeypatch)
    service.lookup(RECEIPT, force=True, today=TODAY)
    rec = records.get_record(RECEIPT)
    assert rec.approved_on == "2024-02-29" and rec.expires_on == "2029-02-28"
    assert astore.get(RECEIPT).date_source == "MANUAL"


def test_failed_check_clears_expiry(db, monkeypatch):
    from app.a2_registry.records import service as records

    def fake_get(url, params=None, timeout=None):
        body = XML_HEAD.format(n=1, decided="20230425", applied="20230410").replace(
            "<inscQuanPsxaYn>Y", "<inscQuanPsxaYn>N"
        )
        return Resp(
            body
            if params["ntfcNo"] == NOTICE and params["dgcnt"] == "01"
            else "<r><tCnt>0</tCnt></r>"
        )

    monkeypatch.setattr(api.httpx, "get", fake_get)
    info = service.lookup(RECEIPT, today=TODAY)
    assert info.state == rules.CHECK and any("합격" in r for r in info.reasons)
    assert records.get_record(RECEIPT).expires_on is None


def test_pdf_fallback_when_unipass_off(db, monkeypatch, tmp_path):
    monkeypatch.setenv("UNIPASS_MODE", "mock")
    from app.core.config import get_settings

    get_settings.cache_clear()
    monkeypatch.setattr(service, "report_pdfs", lambda rec, sid: [tmp_path / "r.pdf"])
    monkeypatch.setattr(
        service.pdf_date,
        "read_pdf",
        lambda p: {"approved_on": "2023-04-25", "applied_on": "2023-04-10"},
    )
    info = service.lookup(RECEIPT, today=TODAY)
    assert info.date_source == "PDF" and info.state == rules.OK
    assert astore.verified_date(RECEIPT) == "2023-04-25"


def _decl(db, tmp_path, accepted="2022-01-03", receipt=RECEIPT, received="2021-12-27"):
    """드라이브 수입신고서 JSON(등록 때 저장 형식)을 두고 실적 근거에 연결."""
    import json

    folder = tmp_path / "data" / "registry" / "A"
    folder.mkdir(parents=True, exist_ok=True)
    body = {"data": {"receipt_no": receipt, "receipt_date": received, "accepted_date": accepted}}
    (folder / f"d2_{RECEIPT} 수입신고서.json").write_text(json.dumps(body), encoding="utf-8")
    rec, sid = db.get_record(RECEIPT)
    rec.evidence.append(Evidence(source="IMPORT_DECL", ref="d2", note="구글 드라이브 수입신고서"))
    db.save_record(rec, sid)


def _mock_mode(monkeypatch):
    monkeypatch.setenv("UNIPASS_MODE", "mock")
    from app.core.config import get_settings

    get_settings.cache_clear()


def test_decl_accepted_date_sets_expiry_when_unipass_off(db, monkeypatch, tmp_path):
    from app.a2_registry.records import service as records

    _mock_mode(monkeypatch)
    _decl(db, tmp_path, accepted="2022-01-03")
    info = service.lookup(RECEIPT, today=TODAY)
    assert info.date_source == "DECL" and info.state == rules.OK
    assert info.applied_on == "2021-12-27"
    rec = records.refresh(db.get_record(RECEIPT)[0], TODAY)
    assert rec.approved_on == "2022-01-03"
    assert rec.expires_on == "2027-01-03"  # 수리일자 + 5년
    assert rec.status == "만료 임박"  # 33일 남음 → 90일 단계 안
    assert records.approval_state(rec) == "만료 임박"


def test_decl_past_five_years_is_expired(db, monkeypatch, tmp_path):
    from app.a2_registry.records import service as records

    _mock_mode(monkeypatch)
    _decl(db, tmp_path, accepted="2021-11-29", received="2021-11-24")
    service.lookup(RECEIPT, today=TODAY)
    rec = records.refresh(db.get_record(RECEIPT)[0], TODAY)
    assert rec.expires_on == "2026-11-29" and rec.status == "만료"


def test_decl_of_other_receipt_is_ignored(db, monkeypatch, tmp_path):
    _mock_mode(monkeypatch)
    _decl(db, tmp_path, receipt="202399999999")
    info = service.lookup(RECEIPT, today=TODAY)
    assert info.state == rules.CHECK and astore.verified_date(RECEIPT) is None


def test_unipass_decision_beats_decl(db, monkeypatch, tmp_path):
    _decl(db, tmp_path, accepted="2023-04-28")
    _api(monkeypatch)
    info = service.lookup(RECEIPT, today=TODAY)
    assert info.date_source == "UNIPASS" and astore.verified_date(RECEIPT) == "2023-04-25"


def _site(monkeypatch, issued="2022-07-28", calls=None):
    def fake(no, force=False):
        if calls is not None:
            calls.append(no)
        return {"issued_on": issued, "label": "신고필증발급일자"} if issued else None

    monkeypatch.setattr(service.impfood_hist, "lookup", fake)


def test_impfood_date_sets_expiry_when_no_unipass_pdf_decl(db, monkeypatch):
    """유니패스 키 없음·성적서·수입신고서 날짜 없음 → 수입식품정보마루 신고필증발급일자 + 5년 (HS 요청 12/03)."""
    from app.a2_registry.records import service as records

    _mock_mode(monkeypatch)
    _site(monkeypatch, issued="2022-07-28")
    info = service.lookup(RECEIPT, today=TODAY)
    assert info.date_source == "IMPFOOD" and info.state == rules.OK
    assert "수입식품정보마루" in service.memo_text(info)
    rec = records.refresh(db.get_record(RECEIPT)[0], TODAY)
    assert rec.approved_on == "2022-07-28" and rec.expires_on == "2027-07-28"


def test_decl_beats_impfood(db, monkeypatch, tmp_path):
    calls: list[str] = []
    _mock_mode(monkeypatch)
    _decl(db, tmp_path, accepted="2022-01-03")
    _site(monkeypatch, issued="2022-07-28", calls=calls)
    info = service.lookup(RECEIPT, today=TODAY)
    assert info.date_source == "DECL" and calls == []  # 서류 날짜가 있으면 사이트를 부르지 않는다


def test_unipass_decision_beats_impfood(db, monkeypatch):
    calls: list[str] = []
    _api(monkeypatch)
    _site(monkeypatch, calls=calls)
    info = service.lookup(RECEIPT, today=TODAY)
    assert info.date_source == "UNIPASS" and calls == []


def test_impfood_used_when_notice_not_found(db, monkeypatch):
    monkeypatch.setattr(
        service, "_notice", lambda info, no, sid: ("", True)
    )  # 통지번호를 끝까지 못 찾음
    _site(monkeypatch, issued="2023-04-25")
    info = service.lookup(RECEIPT, today=TODAY)
    assert info.date_source == "IMPFOOD" and astore.verified_date(RECEIPT) == "2023-04-25"


def test_impfood_network_error_is_warning_and_check(db, monkeypatch):
    def boom(no, force=False):
        raise service.impfood_hist.ImpfoodError("수입식품정보마루 조회 실패(ConnectError)")

    _mock_mode(monkeypatch)
    monkeypatch.setattr(service.impfood_hist, "lookup", boom)
    info = service.lookup(RECEIPT, today=TODAY)
    assert info.state == rules.CHECK and astore.verified_date(RECEIPT) is None
    assert any("수입식품정보마루" in w for w in info.warnings)


def test_impfood_future_date_is_check(db, monkeypatch):
    _mock_mode(monkeypatch)
    _site(monkeypatch, issued="2027-01-01")
    info = service.lookup(RECEIPT, today=TODAY)
    assert info.state == rules.CHECK and astore.verified_date(RECEIPT) is None


def test_check_all_without_unipass_runs_once_a_day(db, monkeypatch, tmp_path):
    _mock_mode(monkeypatch)
    _decl(db, tmp_path)
    monkeypatch.setattr(service.records, "from_drive", lambda rec: True)
    first = service.check_all(today=TODAY)
    again = service.check_all(today=TODAY)
    assert first["counts"]["확인됨"] == 1 and again["counts"]["건너뜀"] == 1


def test_alert_stage_and_sent_key_follow_expiry(db, monkeypatch):
    from app.a2_registry.alerts import service as alerts

    monkeypatch.setattr(alerts.factory_codes, "list_factories", lambda **kw: [])
    _api(monkeypatch, decided="20211215", applied="20211201")  # 만료 2026-12-15 → D-14
    service.lookup(RECEIPT, today=TODAY)
    items = alerts.expiring("A", today=TODAY)
    assert len(items) == 1
    a = items[0]
    assert a.stage == 30 and a.approved_on == "2021-12-15" and a.date_source == "UNIPASS"
    assert a.sent_key == f"{RECEIPT}:2026-12-15"
    subject, body = alerts.mail_text(items, "A기업")
    assert "판정일자 2021.12.15" in body and "접수일자 2021.12.01" in body
    db.mark_alert_sent(a.sent_key, a.stage, "x")
    assert alerts.expiring("A", today=TODAY)[0].sent
    # 판정일자가 바뀌면(담당자 입력) 만료일이 바뀌어 다시 센다
    from app.a2_registry.records import service as records

    records.update_record(RECEIPT, {"approved_on": "2021-12-20"})
    again = alerts.expiring("A", today=TODAY)[0]
    assert again.expires_on == "2026-12-20" and not again.sent


# ── 통지번호 찾기 2번: 화물진행정보(API001) ──
def _cargo_api(monkeypatch, cargo_xml: dict[str, str], calls: list | None = None):
    """화물진행정보: params 값(cargMtNo·hblNo·mblNo) → 응답 XML. 검사검역내역: NOTICE만 결과 있음."""
    from app.core.unipass.client import CARGO_URL

    monkeypatch.setenv("UNIPASS_CARGO_API_KEY", "CARGO123")
    from app.core.config import get_settings

    get_settings.cache_clear()

    def fake_get(url, params=None, timeout=None):
        if url == CARGO_URL:
            key = params.get("cargMtNo") or params.get("hblNo") or params.get("mblNo")
            if calls is not None:
                calls.append(("cargo", key))
            return Resp(cargo_xml.get(key, "<root><tCnt>0</tCnt></root>"))
        if calls is not None:
            calls.append(("insp", params["ntfcNo"]))
        hit = params["ntfcNo"] == NOTICE and params["dgcnt"] == "01"
        return Resp(XML_HEAD.format(n=1 if hit else 0, decided="20230425", applied="20230410"))

    monkeypatch.setattr(api.httpx, "get", fake_get)


def _cargo_xml(*texts: str, cargo_nos: tuple[str, ...] = ()) -> str:
    dtl = "".join(
        f"<cargCsclPrgsInfoDtlQryVo><rlbrCn>{t}</rlbrCn></cargCsclPrgsInfoDtlQryVo>" for t in texts
    )
    nos = "".join(f"<cargMtNo>{c}</cargMtNo>" for c in cargo_nos)
    return f"<root><tCnt>1</tCnt>{nos}{dtl}</root>"


def test_notices_in_keeps_only_matching_receipt():
    from xml.etree import ElementTree as ET

    from app.a2_registry.approval import cargo_notice

    root = ET.fromstring(
        _cargo_xml(
            "식약처 검사 통지 2CE-2023-7-12345678", "다른 해 2CE2022712345678", "2XY2023099999999"
        )
    )
    assert cargo_notice.notices_in(root, RECEIPT) == [NOTICE]


def test_cargo_keys_from_table():
    from app.core.schema.history import C_BL, C_CARGO

    table = [
        ["검역 이력"],
        [C_BL, C_CARGO, C_RECORD],
        ["BL1", "23ABCD1234I-0001-001", f"{RECEIPT} (2023.04.25)"],
        ["BL1", "", f"{RECEIPT} (2023.04.25)"],
        ["BL9", "X", "202399999999"],
    ]
    got = service.cargo_keys_from_table(table)
    assert got[RECEIPT] == {"cargo": ["23ABCD1234I-0001-001"], "bl": ["BL1"]}


def test_cargo_finds_notice_before_guessing(db, monkeypatch):
    from app.a2_registry.records import service as records
    from app.core.schema.history import C_CARGO

    rows = [Row({C_RECORD: f"{RECEIPT} (2023.04.25)", C_CARGO: "23ABCD1234I-0001-001"})]
    monkeypatch.setattr(service.rows_service, "list_history", lambda sid: rows)
    monkeypatch.setattr(service, "_sheet_table", lambda sid: ([], ""))
    calls: list = []
    _cargo_api(monkeypatch, {"23ABCD1234I0001001": _cargo_xml(f"검사 통지 {NOTICE}")}, calls)
    info = service.lookup(RECEIPT, today=TODAY)
    assert info.notice_no == NOTICE and info.notice_from == "화물진행정보"
    assert {c for c in calls if c[0] == "insp"} == {("insp", NOTICE)}  # 맞혀 보기 호출 없음
    assert records.get_record(RECEIPT).expires_on == "2028-04-25"


def test_cargo_by_bl_follows_cargo_numbers(db, monkeypatch):
    from app.core.schema.history import C_BL

    rows = [Row({C_RECORD: f"{RECEIPT} (2023.04.25)", C_BL: "TESTBL001"})]
    monkeypatch.setattr(service.rows_service, "list_history", lambda sid: rows)
    monkeypatch.setattr(service, "_sheet_table", lambda sid: ([], ""))
    _cargo_api(
        monkeypatch,
        {
            "TESTBL001": _cargo_xml(cargo_nos=("23CARGO0001", "23CARGO0002")),
            "23CARGO0002": _cargo_xml(f"통지 {NOTICE}"),
        },
    )
    info = service.lookup(RECEIPT, today=TODAY)
    assert info.notice_from == "화물진행정보"


def test_cargo_without_notice_falls_back_to_guess(db, monkeypatch):
    from app.core.schema.history import C_CARGO

    rows = [Row({C_RECORD: f"{RECEIPT} (2023.04.25)", C_CARGO: "23ABCD1234I-0001-001"})]
    monkeypatch.setattr(service.rows_service, "list_history", lambda sid: rows)
    monkeypatch.setattr(service, "_sheet_table", lambda sid: ([], ""))
    _cargo_api(monkeypatch, {"23ABCD1234I0001001": _cargo_xml("반입 신고")})
    info = service.lookup(RECEIPT, today=TODAY)
    assert info.notice_no == NOTICE and info.notice_from == "맞혀 보기"


def test_no_cargo_key_is_warning_only(db, monkeypatch):
    """키가 없으면 화물진행정보를 건너뛰고 맞혀 보기로 간다. 못 찾으면 경고가 남는다."""
    monkeypatch.setattr(service, "MAX_GUESS_PER_RUN", 100000)
    _api(monkeypatch, answer="none")
    info = service.lookup(RECEIPT, today=TODAY)
    assert info.state == rules.CHECK
    assert any("화물진행정보 키 없음" in w for w in info.warnings)
