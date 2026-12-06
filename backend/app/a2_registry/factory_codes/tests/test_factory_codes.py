"""해외제조업소 등록 만료 (A2-5). 네트워크를 쓰지 않는다: 가짜 조회 함수와 가상 코드(ZZ…)만."""

from datetime import date

import pytest

from app.a2_registry.factory_codes import impfood_lookup, mfds_lookup
from app.a2_registry.factory_codes.service import (
    add_years,
    canceled_reason,
    extract_code,
    resolve_dates,
    status_for,
)

STAGES = [90, 30]
TODAY = date(2026, 12, 1)
CODE = "ZZ000000001"


@pytest.fixture(autouse=True)
def no_site(monkeypatch):
    """수입식품정보마루에 실제로 접속하지 않는다(기본: 조회 결과 없음)."""
    monkeypatch.setattr(impfood_lookup, "fetch_html", lambda code: "")
    monkeypatch.setattr(impfood_lookup, "REQUEST_GAP_SEC", 0)


@pytest.fixture()
def fields(monkeypatch):
    """날짜 칸 이름(설정 한 곳)을 테스트용 이름으로."""
    monkeypatch.setattr(mfds_lookup, "REGISTERED_FIELDS", ("TEST_REG_DT",))
    monkeypatch.setattr(mfds_lookup, "EXPIRES_FIELDS", ("TEST_EXP_DT",))


# ── ② 업소코드 꺼내기 ──
def test_extract_code():
    assert extract_code("zz000000001") == CODE
    assert extract_code("", "TEST FACTORY (zz000000001)") == CODE
    assert extract_code("ZZ00000001") == ""  # 숫자 8자리
    assert extract_code("ZZ0000000012") == ""  # 숫자 10자리


# ── ④ 등록일·만료일 ──
def test_api_expiry_field(fields):
    item = {"TEST_REG_DT": "20240110", "TEST_EXP_DT": "20280110"}
    assert resolve_dates(item, None, date(2030, 1, 1), 2) == (
        date(2024, 1, 10),
        date(2028, 1, 10),
        "식약처",
        False,
    )


def test_api_registered_only_is_estimated(fields):
    assert resolve_dates({"TEST_REG_DT": "2025-01-10"}, None, None, 2) == (
        date(2025, 1, 10),
        date(2027, 1, 10),
        "추정",
        True,
    )


def test_no_dates_is_check_needed(fields):
    reg, exp, src, est = resolve_dates({"OTHER": "x"}, None, None, 2)
    assert (reg, exp, src, est) == (None, None, "", False)
    assert status_for(exp, "", TODAY, STAGES) == ("확인 필요", None)


def test_manual_used_when_api_has_no_dates(fields):
    assert resolve_dates({}, None, date(2027, 3, 1), 2)[1:3] == (date(2027, 3, 1), "담당자 입력")
    assert resolve_dates(None, date(2025, 3, 1), None, 2)[1:] == (
        date(2027, 3, 1),
        "담당자 입력",
        True,
    )


def test_cancel_and_withdraw():
    assert canceled_reason({"FCLT_RTRCN_DT": "20250101"}).startswith("시설 취소")
    assert canceled_reason({"DSCTN_YN": "Y"}) == "등록 취하"
    assert canceled_reason({"DSCTN_YN": "N", "FCLT_RTRCN_DT": ""}) == ""
    assert status_for(date(2030, 1, 1), "등록 취하", TODAY, STAGES)[0] == "취소"


def test_status_boundaries():
    assert status_for(TODAY, "", TODAY, STAGES) == ("만료 임박", 0)  # 만료일 당일 유효
    assert status_for(date(2026, 11, 30), "", TODAY, STAGES)[0] == "만료"
    assert status_for(date(9999, 12, 31), "", TODAY, STAGES)[0] == "유효"
    assert status_for(date(2027, 3, 2), "", TODAY, STAGES) == ("유효", 91)
    assert status_for(date(2027, 3, 1), "", TODAY, STAGES) == ("만료 임박", 90)


def test_feb_29_registration():
    assert add_years(date(2024, 2, 29), 2) == date(2026, 2, 28)


# ── ③ 업소코드 이진 탐색 ──
def _fake_api(codes: list[str], rows: int):
    calls: list[int] = []

    def fetch(page: int):
        calls.append(page)
        start = (page - 1) * rows
        return [{"OCTR_MNFT_BSSH_CD": c} for c in codes[start : start + rows]], len(codes)

    return fetch, calls


CODES = [f"ZZ{n:09d}" for n in range(0, 1000, 3)]  # 334건, 업소코드 순


@pytest.mark.parametrize("want", [CODES[0], CODES[5], CODES[-1], CODES[170]])
def test_binary_search_finds(want):
    fetch, calls = _fake_api(CODES, 10)
    assert mfds_lookup.search_code(want, fetch, rows=10) == {"OCTR_MNFT_BSSH_CD": want}
    assert len(calls) <= 8  # 34페이지 → 이진 탐색


def test_binary_search_missing():
    fetch, _ = _fake_api(CODES, 10)
    assert mfds_lookup.search_code("ZZ000000001", fetch, rows=10) is None  # 사이 값
    assert mfds_lookup.search_code("ZZ999999999", fetch, rows=10) is None  # 마지막 뒤
    assert mfds_lookup.search_code("AA000000000", fetch, rows=10) is None  # 첫 앞


def test_field_names_only_names():
    names, dates = mfds_lookup.field_names(
        {"OCTR_MNFT_BSSH_CD": "x", "REG_YMD": "y", "A_DATE": "z"}
    )
    assert names == ["A_DATE", "OCTR_MNFT_BSSH_CD", "REG_YMD"] and dates == ["A_DATE", "REG_YMD"]


# ── DB를 쓰는 흐름: 담당자 입력 유지, 알림 단계 ──
@pytest.fixture()
def db(tmp_path, monkeypatch, fields):
    monkeypatch.setenv("LOCAL_DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ALERT_DAYS_BEFORE", "90,30")
    monkeypatch.setenv("FACTORY_CODE_VALID_YEARS", "2")
    monkeypatch.setenv("MFDS_OVERSEAS_MAKER_API_KEY", "")
    from app.core.config import get_settings

    get_settings.cache_clear()
    from app.core.storage import local_db

    local_db.migrate()
    from app.a2_registry.products.service import save_product

    save_product(
        "A",
        {
            "model": "TM-100",
            "maker_code": CODE.lower(),
            "maker_name": "TEST FACTORY",
            "receipt_no": "202300000001",
            "accepted_date": "2023-04-25",  # 수리일자: 만료일 계산에 쓰지 않는다
            "origin": "drive",
        },
    )
    yield
    get_settings.cache_clear()


@pytest.fixture()
def api(monkeypatch):
    """가짜 식약처: CODE 항목을 바꿔 가며 쓴다."""
    state: dict = {"item": {"OCTR_MNFT_BSSH_CD": CODE}}
    monkeypatch.setattr(mfds_lookup, "search_code", lambda code, fetch: dict(state["item"]))
    return state


@pytest.fixture()
def mail(monkeypatch):
    from app.core.storage import gmail

    sent: list[str] = []
    monkeypatch.setattr(gmail, "configured", lambda: (True, ""))
    monkeypatch.setattr(gmail, "send", lambda subject, body: (sent.append(body) or True, ""))
    monkeypatch.setattr(gmail, "recipients", lambda: ["test@example.com"])
    return sent


def _expiring_in(days: int) -> str:
    return date.fromordinal(TODAY.toordinal() + days).isoformat().replace("-", "")


def test_code_collected_with_model_and_no_accept_date(db, api):
    from app.a2_registry.factory_codes import service

    rows = service.list_factories(today=TODAY)
    assert [(f.code, f.models, f.lookup) for f in rows] == [(CODE, ["TM-100"], "조회 전")]
    assert rows[0].expires_on is None and rows[0].status == "확인 필요"


def test_manual_kept_after_relookup(db, api):
    from app.a2_registry.factory_codes import service

    service.update_manual(CODE, {"expires_on": "2027-06-30"}, today=TODAY)
    service.refresh_lookups(force=True)  # API에 날짜 없음
    f = service.list_factories(today=TODAY)[0]
    assert (f.expires_on, f.expires_source, f.manual_expires_on) == (
        "2027-06-30",
        "담당자 입력",
        "2027-06-30",
    )
    assert f.lookup == "식약처 확인"


def test_alert_stages(db, api, mail):
    from app.a2_registry.alerts import service as alerts
    from app.a2_registry.factory_codes import service

    def check(days: int) -> int:
        api["item"] = {"OCTR_MNFT_BSSH_CD": CODE, "TEST_EXP_DT": _expiring_in(days)}
        service.refresh_lookups(force=True)
        return alerts.notify_factories(TODAY)["sent"]

    assert check(91) == 0  # 91일: 아직
    assert check(90) == 1  # 90일: 3개월 단계
    assert "TM-100" in mail[-1] and "식약처" in mail[-1]
    assert check(90) == 0  # 같은 단계 다시 안 보냄
    assert check(30) == 1  # 30일: 1개월 단계
    assert check(30) == 0
    f = service.list_factories(today=TODAY)[0]
    assert set(f.alerts_sent) == {"30"}  # 만료일이 매번 달라 지금 만료일 기준 기록만 보인다


def test_two_stages_at_once_sends_nearest_only(db, api, mail):
    from app.a2_registry.alerts import service as alerts
    from app.a2_registry.factory_codes import service

    api["item"] = {"OCTR_MNFT_BSSH_CD": CODE, "TEST_EXP_DT": _expiring_in(20)}
    service.refresh_lookups(force=True)
    assert alerts.notify_factories(TODAY)["sent"] == 1
    assert alerts.notify_factories(TODAY)["sent"] == 0
    assert set(service.list_factories(today=TODAY)[0].alerts_sent) == {"30"}


def test_extension_resets_stages(db, api, mail):
    from app.a2_registry.alerts import service as alerts
    from app.a2_registry.factory_codes import service

    api["item"] = {"OCTR_MNFT_BSSH_CD": CODE, "TEST_EXP_DT": _expiring_in(60)}
    service.refresh_lookups(force=True)
    assert alerts.notify_factories(TODAY)["sent"] == 1  # 90 단계
    api["item"] = {"OCTR_MNFT_BSSH_CD": CODE, "TEST_EXP_DT": _expiring_in(80)}  # 연장
    service.refresh_lookups(force=True)
    assert alerts.notify_factories(TODAY)["sent"] == 1  # 새 만료일 기준 다시


def test_canceled_and_unknown_not_alerted(db, api, mail):
    from app.a2_registry.alerts import service as alerts
    from app.a2_registry.factory_codes import service

    api["item"] = {"OCTR_MNFT_BSSH_CD": CODE, "TEST_EXP_DT": _expiring_in(10), "DSCTN_YN": "Y"}
    service.refresh_lookups(force=True)
    assert service.list_factories(today=TODAY)[0].status == "취소"
    assert alerts.notify_factories(TODAY)["sent"] == 0
    api["item"] = {"OCTR_MNFT_BSSH_CD": CODE}
    service.refresh_lookups(force=True)
    assert alerts.notify_factories(TODAY)["sent"] == 0


def test_no_mail_account_keeps_pending(db, api, monkeypatch):
    from app.a2_registry.alerts import service as alerts
    from app.a2_registry.factory_codes import service
    from app.core.storage import gmail

    monkeypatch.setattr(gmail, "configured", lambda: (False, "GMAIL_SENDER 없음"))
    api["item"] = {"OCTR_MNFT_BSSH_CD": CODE, "TEST_EXP_DT": _expiring_in(50)}
    service.refresh_lookups(force=True)
    out = alerts.notify_factories(TODAY)
    assert out["sent"] == 0 and out["pending"] == 1  # 보낸 것으로 기록하지 않는다


def test_only_drive_data_listed(db, api):
    from app.a2_registry.factory_codes import service
    from app.a2_registry.products.service import save_product

    # 화면으로만 올린 수입신고서(드라이브 아님)·더미 공장은 목록에 나오지 않는다
    save_product(
        "A", {"model": "TM-200", "maker_code": "ZZ000000002", "receipt_no": "202300000002"}
    )
    save_product(
        "A",
        {
            "model": "TM-300",
            "maker_code": "ZZ000000003",
            "maker_name": "VIRTUAL FACTORY",
            "receipt_no": "202300000003",
            "origin": "drive",
        },
    )
    assert [f.code for f in service.list_factories(today=TODAY)] == [CODE]


# ── 식약처 응답 칸(YHS 실습 코드 12/02 이식) ──
def test_items_shapes_and_upper_keys():
    from app.a2_registry.factory_codes.mfds_lookup import _items

    assert _items({"items": {"item": {"a": 1}}}) == [{"A": 1}]
    assert _items({"items": {"item": [{"a": 1}, {"a": 2}]}}) == [{"A": 1}, {"A": 2}]
    assert _items({"items": [{"item": {"octr_mnft_bssh_cd": CODE}}, {"B": 2}]}) == [
        {"OCTR_MNFT_BSSH_CD": CODE},
        {"B": 2},
    ]
    assert _items({"items": ""}) == []
    assert _items({}) == []


def test_api_cert_and_start_dates_not_used():
    """API의 시작일·인증일 칸은 공장 등록일이 아니라 쓰지 않는다 → 확인 필요."""
    item = {
        "MARN_BGNG_DT": "20240229",
        "CERT_INST_CERT_DT": "20200101",
        "CERT_INST_EXPRN_DT": "20271231",
    }
    assert resolve_dates(item, None, None, 2) == (None, None, "", False)


# ── 수입식품정보마루 조회 화면(YHS 실습 코드 lookup_bssh.py 12/02 이식) ──
def _site_html(*rows: tuple[str, str, str, str]) -> str:
    """가상 조회 화면. 같은 표가 두 번 나오는 경우(반응형)도 흉내 낸다."""
    tds = "".join(
        f'<td><strong class="td-title">번호</strong>{i + 1}</td>'
        f'<td><strong class="td-title">업소코드</strong> {c} </td>'
        f'<td><strong class="td-title">업소명</strong>{n}</td>'
        f'<td><strong class="td-title">등록(승인)일</strong>{r}</td>'
        f'<td><strong class="td-title">만료일</strong>{e}</td>'
        for i, (c, n, r, e) in enumerate(rows)
    )
    table = f'<table><tbody class="tb_left"><tr>{tds}</tr></tbody></table>'
    return f"<html><body>{table}{table}</body></html>"


def test_site_parse_and_pick():
    html = _site_html(
        (CODE, "TEST FACTORY", "2024-02-29", "2026-02-28"),
        ("ZZ000000002", "OTHER", "2023-01-01", "2025-01-01"),
    )
    recs = impfood_lookup.parse_html(html)
    assert len(recs) == 2  # 같은 표 두 번 → 중복 제거
    got = impfood_lookup.pick(recs, CODE.lower())
    assert got and got["등록(승인)일"] == "2024-02-29" and got["만료일"] == "2026-02-28"
    assert impfood_lookup.pick(recs, "ZZ000000009") is None
    assert impfood_lookup.parse_html("<html>점검 중</html>") == []


def test_site_dates_are_official():
    from app.a2_registry.factory_codes.service import merge_item

    site = {
        "업소코드": CODE,
        "업소명": "TEST FACTORY",
        "등록(승인)일": "2024-02-29",
        "만료일": "2026-02-28",
    }
    item = merge_item({"DSCTN_YN": "N"}, site)
    assert resolve_dates(item, None, None, 2) == (
        date(2024, 2, 29),
        date(2026, 2, 28),
        "식약처",
        False,
    )
    assert item[mfds_lookup.FIELD_NAME] == "TEST FACTORY"
    assert merge_item(None, None) is None
    # 화면에 등록일만 있으면 등록일 + 2년(추정)
    only_reg = merge_item(None, {"업소코드": CODE, "등록(승인)일": "2025.01.10"})
    assert resolve_dates(only_reg, None, None, 2)[1:] == (date(2027, 1, 10), "추정", True)


def test_refresh_uses_site_without_api_key(db, monkeypatch):
    from app.a2_registry.factory_codes import service

    monkeypatch.setattr(
        impfood_lookup,
        "fetch_html",
        lambda code: _site_html((CODE, "T", "2025-01-01", "2027-01-01")),
    )
    monkeypatch.setattr(mfds_lookup, "REGISTERED_FIELDS", (impfood_lookup.LABEL_REGISTERED,))
    monkeypatch.setattr(mfds_lookup, "EXPIRES_FIELDS", (impfood_lookup.LABEL_EXPIRES,))
    out = service.refresh_lookups(force=True)
    assert out["found"] >= 1 and "MFDS_OVERSEAS_MAKER_API_KEY" in out["error"]
    looked, item = service.cached_item(CODE)
    assert looked and resolve_dates(item, None, None, 2)[1:3] == (date(2027, 1, 1), "식약처")


def test_manual_beats_estimate(fields):
    item = {"TEST_REG_DT": "20250101"}
    assert resolve_dates(item, None, date(2029, 6, 1), 2) == (
        date(2025, 1, 1),
        date(2029, 6, 1),
        "담당자 입력",
        False,
    )
    assert resolve_dates(item, date(2026, 1, 1), None, 2)[1:3] == (date(2028, 1, 1), "담당자 입력")


def test_list_by_shipper_only_that_shippers_codes(db):
    """화주를 고르면 그 화주의 수입신고서·실적에 적힌 업소코드만(HS 피드백 12/02)."""
    from app.a2_registry.factory_codes import service
    from app.a2_registry.products.service import save_product

    other = "ZZ000000002"
    save_product(
        "B",
        {
            "model": "TM-200",
            "maker_code": other,
            "maker_name": "OTHER FACTORY",
            "receipt_no": "202300000002",
            "origin": "drive",
        },
    )
    assert [f.code for f in service.list_factories(shipper_id="A")] == [CODE]
    assert [f.code for f in service.list_factories(shipper_id="B")] == [other]
    assert {f.code for f in service.list_factories()} == {CODE, other}
