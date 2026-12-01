"""판정일자 규칙(순수 함수): 통지번호 형식·맞혀 보기 순서·검증·날짜·모델·PDF 라벨."""

from datetime import date
from itertools import islice

from app.a2_registry.approval import pdf_date, rules
from app.a2_registry.approval.unipass_api import mask

RECEIPT = "202312345678"


def test_notice_format_year_and_tail():
    assert rules.notice_matches("2BB2023112345678", RECEIPT)
    assert not rules.notice_matches("2BB2022112345678", RECEIPT)  # 연도 다름
    assert not rules.notice_matches("2BB2023112345679", RECEIPT)  # 뒤 8자리 다름
    assert not rules.notice_matches("3BB2023112345678", RECEIPT)  # 첫 글자 2 아님
    assert not rules.notice_matches("2BB202311234567", RECEIPT)  # 15자
    assert not rules.valid_receipt("20231234567")


def test_find_notice_in_cargo_text():
    text = "식품검사 통지 2CE2023712345678 / 다른 건 2CE2023799999999"
    assert rules.find_notices_in_text(text, RECEIPT) == ["2CE2023712345678"]


def test_known_guesses_use_prefix_order_then_digits():
    got = rules.known_guesses(RECEIPT, ["2BD", "2BB"])
    assert got[0] == "2BD2023112345678"
    assert len(got) == 20 and {g[7] for g in got} == set("0123456789")
    assert got[10].startswith("2BB")


def test_full_guess_order():
    first = list(islice(rules.full_guesses(RECEIPT), 12))
    assert first[:4] == [f"2BB2023{d}12345678" for d in "1370"]
    assert first[4] == "2BB2023212345678"  # 1,3,7,0 다음 나머지 숫자
    assert first[10] == "2BC2023112345678"  # 셋째 B → C
    seq = list(rules.full_guesses(RECEIPT))
    assert len(seq) == 26 * 26 * 10 and len(set(seq)) == len(seq)
    assert seq.index("2CB2023112345678") > seq.index("2BZ2023912345678")  # 둘째 B를 다 본 뒤 C


def test_to_iso_and_models():
    assert rules.to_iso("20230425") == "2023-04-25"
    assert rules.to_iso("2023.04.25 10:00") == "2023-04-25"
    assert rules.to_iso("2023-02-30") == ""
    assert rules.models_from_spec("전기밥솥(CRP-A1, crp-b2 / CRP-C3)") == [
        "CRP-A1",
        "CRP-B2",
        "CRP-C3",
    ]


def test_add_years_feb29():
    assert rules.add_years(date(2024, 2, 29), 5) == date(2029, 2, 28)


def test_verify_ok_pending_and_checks():
    today = date(2026, 12, 1)
    ok = rules.verify(RECEIPT, "2BB2023112345678", "2023-04-10", "2023-04-25", "Y", today=today)
    assert ok[0] == rules.OK and not ok[1]
    pend = rules.verify(RECEIPT, "2BB2023112345678", "2023-04-10", "", "", today=today)
    assert pend[0] == rules.PENDING
    bad = rules.verify(RECEIPT, "2BB2023112345678", "2023-05-01", "2023-04-25", "N", today=today)
    assert bad[0] == rules.CHECK and len(bad[1]) == 2  # 판정 < 접수, 불합격
    future = rules.verify(RECEIPT, "2BB2023112345678", "", "2027-01-01", "Y", today=today)
    assert future[0] == rules.CHECK
    wrong_notice = rules.verify(RECEIPT, "2BB2022112345678", "", "2023-04-25", "Y", today=today)
    assert wrong_notice[0] == rules.CHECK
    warn = rules.verify(
        RECEIPT, "2BB2023112345678", "2023-04-10", "2023-04-25", "Y", "2023-04-11", today
    )
    assert warn[0] == rules.OK and warn[2]  # 성적서 접수일 다름 = 경고만


def test_verify_manual_skips_unipass_only_checks():
    st, reasons, _ = rules.verify(RECEIPT, "", "", "2023-04-25", "", source="MANUAL")
    assert st == rules.OK and not reasons


def test_pdf_label_keeps_dates_apart():
    text = "접수일자 : 2023.04.10\n판정일자 (Date) : 2023년 4월 25일\n"
    assert pdf_date.dates_from_text(text) == {
        "approved_on": "2023-04-25",
        "applied_on": "2023-04-10",
    }
    assert pdf_date.dates_from_text("접수일자 2023-04-10")["approved_on"] == ""
    assert pdf_date.dates_from_text("판 정 일 자 2023/4/5")["approved_on"] == "2023-04-05"


def test_mask_key():
    assert mask("https://x?crkyCn=SECRET123&ntfcNo=1") == "https://x?crkyCn=***&ntfcNo=1"
    assert "SECRET" not in mask("error SECRET", "SECRET")
