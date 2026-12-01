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


def test_pending_rechecked_next_day(db, monkeypatch):
    _api(monkeypatch, decided="")
    info = service.lookup(RECEIPT, today=TODAY)
    assert info.state == rules.PENDING and info.date_source == ""
    assert astore.verified_date(RECEIPT) is None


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
