"""만료 알림 단계(3개월·1개월 전, 미팅 11/24)와 실적 알림 발송(경계·재발송 없음·만료일 당일)."""

from datetime import date, timedelta

import pytest

from app.a2_registry.alerts.service import stage_for
from app.core.fx import convert_to_usd

RECEIPT = "202312345678"
TODAY = date(2026, 12, 1)


def test_stage():
    assert stage_for(25, [90, 30]) == 30
    assert stage_for(60, [90, 30]) == 90
    assert stage_for(120, [90, 30]) is None
    assert stage_for(-1, [90, 30]) is None


def test_stage_boundaries():
    assert stage_for(91, [90, 30]) is None
    assert stage_for(90, [90, 30]) == 90
    assert stage_for(31, [90, 30]) == 90
    assert stage_for(30, [90, 30]) == 30
    assert stage_for(0, [90, 30]) == 30  # 만료일 당일 = 아직 유효, 1개월 단계


def test_usd_conversion_via_krw():
    rates = {"USD": {"rate": 1400.0, "unit": 1}, "CNY": {"rate": 200.0, "unit": 1}}
    assert convert_to_usd(700, "CNY", rates) == (100.0, "")
    assert convert_to_usd(5, "USD", {}) == (5, "")
    assert convert_to_usd(5, "EUR", rates)[0] is None


# ── DB를 쓰는 흐름: 실적 1건(드라이브 성적서), 판정일자는 담당자 입력(날짜만, 계산은 프로그램) ──
@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCAL_DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ALERT_DAYS_BEFORE", "90,30")
    monkeypatch.setenv("RECORD_VALID_YEARS", "5")
    from app.core.config import get_settings

    get_settings.cache_clear()
    from app.core.schema.fields import Evidence
    from app.core.schema.record import Record
    from app.core.storage import local_db
    from app.core.storage import work_db_more as store

    local_db.migrate()
    store.save_record(
        Record(
            record_no=RECEIPT,
            factory_code="CN1",
            materials=["폴리프로필렌"],
            evidence=[
                Evidence(source="TEST_REPORT", ref="d1", note="구글 드라이브 시험성적서 r.json")
            ],
        ),
        "A",
    )
    from app.a2_registry.alerts import service as alerts

    monkeypatch.setattr(alerts.factory_codes, "list_factories", lambda **kw: [])
    yield
    get_settings.cache_clear()


@pytest.fixture()
def mail(monkeypatch):
    from app.core.storage import gmail

    sent: list[str] = []
    monkeypatch.setattr(gmail, "configured", lambda: (True, ""))
    monkeypatch.setattr(gmail, "send", lambda subject, body: (sent.append(body) or True, ""))
    monkeypatch.setattr(gmail, "recipients", lambda: ["test@example.com"])
    return sent


def _decided_for(days_left: int) -> str:
    """만료일이 TODAY + days_left가 되는 판정일자(만료일 - 5년)."""
    exp = TODAY + timedelta(days=days_left)
    return exp.replace(year=exp.year - 5).isoformat()


def _send(days_left: int) -> int:
    from app.a2_registry.alerts import service as alerts
    from app.a2_registry.records import service as records

    records.update_record(RECEIPT, {"approved_on": _decided_for(days_left)})
    return alerts.send("A", "A기업", today=TODAY)["sent"]


def test_record_alert_boundaries_and_no_resend(db, mail):
    assert _send(91) == 0  # 91일: 아직
    assert _send(90) == 1  # 90일: 3개월 단계
    assert RECEIPT in mail[-1]
    from app.a2_registry.alerts import service as alerts

    assert (
        alerts.send("A", "A기업", today=TODAY)["sent"] == 0
    )  # 같은 대상·단계·만료일: 다시 안 보냄
    assert _send(30) == 1  # 만료일이 바뀌면 다시 센다(30일 단계)
    assert alerts.send("A", "A기업", today=TODAY)["sent"] == 0


def test_record_same_expiry_next_stage_sent_once(db, mail):
    """같은 만료일에서 90일 단계를 보낸 뒤 30일 단계가 오면 1번 더(단계별 1회)."""
    from app.a2_registry.alerts import service as alerts
    from app.a2_registry.records import service as records

    records.update_record(RECEIPT, {"approved_on": _decided_for(60)})
    assert alerts.send("A", "A기업", today=TODAY)["sent"] == 1  # 60일 → 90일 단계
    later = TODAY + timedelta(days=35)  # 남은 25일 → 30일 단계
    assert alerts.send("A", "A기업", today=later)["sent"] == 1
    assert alerts.send("A", "A기업", today=later)["sent"] == 0


def test_record_valid_on_expiry_day(db, mail):
    from app.a2_registry.alerts import service as alerts
    from app.a2_registry.records import service as records

    records.update_record(RECEIPT, {"approved_on": _decided_for(0)})
    assert records.get_record(RECEIPT).expires_on == TODAY.isoformat()
    items = alerts.expiring("A", today=TODAY)
    assert len(items) == 1 and items[0].days_left == 0 and items[0].stage == 30
    # 다음 날은 만료: 알림 대상 아님
    assert alerts.expiring("A", today=TODAY + timedelta(days=1)) == []
