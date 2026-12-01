"""정밀검사 실적 판정일자 규칙(순수 함수). 담당: YHS [개선] A2-2·A2-3

날짜 구분(절대 섞지 않는다, HS 요청 12/01):
- 접수일자 applied_on = 유니패스 rqstDt. 표시만 하고 만료 계산에 쓰지 않는다.
- 판정일자 approved_on = 유니패스 inscQuanDtrmDt. 만료 계산의 유일한 기준이다.
  접수일자 + 5년으로 대신 계산하는 코드는 만들지 않는다.

통지번호 형식(기존 도구 inspection.find_notice 규칙):
  "2" + 글자1 + 글자1 + 접수연도4(접수번호 앞 4자리) + 숫자1 + 접수번호 뒤 8자리 = 16자
"""

import re
import string
from collections.abc import Iterator
from datetime import date

RECEIPT_RE = re.compile(r"\d{12}")
NOTICE_RE = re.compile(r"2[A-Z]{2}\d{4}\d\d{8}")
NOTICE_FIND_RE = re.compile(r"2[A-Z]{2}\d{13}")  # 글 안에서 통지번호 모양 찾기

# 맞혀 보기(C) 둘째 순서: 자주 나온 글자부터(HS 요청 12/01)
SECOND_FIRST = "BCADEFG"
THIRD_FIRST = "BCDEH"
DIGIT_FIRST = "1370"
KNOWN_DIGITS = "1370245689"  # 저장해 둔 앞 3글자 + 숫자 0~9

PASS_VALUES = ("Y", "합격", "적합")
PENDING = "판정 전"
CHECK = "확인 필요"
OK = "확인됨"


def valid_receipt(receipt_no: str) -> bool:
    return bool(RECEIPT_RE.fullmatch(receipt_no or ""))


def notice_matches(notice: str, receipt_no: str) -> bool:
    """형식이 맞고, 통지번호 연도 = 접수번호 앞 4자리, 뒤 8자리가 같으면 True."""
    if not (NOTICE_RE.fullmatch(notice or "") and valid_receipt(receipt_no)):
        return False
    return notice[3:7] == receipt_no[:4] and notice[-8:] == receipt_no[-8:]


def find_notices_in_text(text: str, receipt_no: str) -> list[str]:
    """글(화물진행 이벤트 등) 안에서 이 접수번호와 맞는 통지번호만."""
    out: list[str] = []
    for m in NOTICE_FIND_RE.findall((text or "").upper()):
        if notice_matches(m, receipt_no) and m not in out:
            out.append(m)
    return out


def _ordered(first: str, alphabet: str) -> str:
    return first + "".join(c for c in alphabet if c not in first)


def known_guesses(receipt_no: str, prefixes: list[str]) -> list[str]:
    """C-1: 저장해 둔 앞 3글자(많이 나온 순) × 숫자 0~9."""
    if not valid_receipt(receipt_no):
        return []
    year, tail = receipt_no[:4], receipt_no[-8:]
    out: list[str] = []
    for pre in prefixes:
        if not re.fullmatch(r"2[A-Z]{2}", pre or ""):
            continue
        for d in KNOWN_DIGITS:
            no = f"{pre}{year}{d}{tail}"
            if no not in out:
                out.append(no)
    return out


def full_guesses(receipt_no: str, skip: set[str] | None = None) -> Iterator[str]:
    """C-2: 둘째 B,C,A,D,E,F,G → 나머지 A~Z × 셋째 B,C,D,E,H → 나머지 × 숫자 1,3,7,0 → 나머지."""
    if not valid_receipt(receipt_no):
        return
    year, tail = receipt_no[:4], receipt_no[-8:]
    skip = skip or set()
    letters = string.ascii_uppercase
    for a in _ordered(SECOND_FIRST, letters):
        for b in _ordered(THIRD_FIRST, letters):
            for d in _ordered(DIGIT_FIRST, string.digits):
                no = f"2{a}{b}{year}{d}{tail}"
                if no not in skip:
                    yield no


def to_iso(raw: str | None) -> str:
    """숫자만 뽑아 YYYY-MM-DD. 날짜가 아니면 빈칸."""
    d = re.sub(r"\D", "", raw or "")
    if len(d) < 8:
        return ""
    try:
        return date(int(d[:4]), int(d[4:6]), int(d[6:8])).isoformat()
    except ValueError:
        return ""


def models_from_spec(spec: str) -> list[str]:
    """품명규격 괄호 안의 모델 코드 목록. '전기밥솥(CRP-A1, CRP-B2)' → ['CRP-A1', 'CRP-B2']"""
    out: list[str] = []
    for inner in re.findall(r"\(([^()]*)\)", spec or ""):
        for part in re.split(r"[,/;·]", inner):
            p = part.strip().upper()
            if p and re.search(r"[A-Z0-9]", p) and p not in out:
                out.append(p)
    return out


def is_pass(result: str) -> bool:
    r = (result or "").strip().upper()
    return any(r == v or r.startswith(v) for v in PASS_VALUES)


def add_years(d: date, years: int) -> date:
    """판정일자 + N년. 2월 29일이면 2월 28일."""
    try:
        return d.replace(year=d.year + years)
    except ValueError:
        return d.replace(year=d.year + years, day=28)


def verify(
    receipt_no: str,
    notice_no: str,
    applied_on: str,
    approved_on: str,
    result: str,
    report_applied_on: str = "",
    today: date | None = None,
    source: str = "UNIPASS",
) -> tuple[str, list[str], list[str]]:
    """(상태, 막는 이유[], 경고[]). 상태: 확인됨 · 판정 전 · 확인 필요.

    UNIPASS는 모든 검사, PDF·MANUAL은 그 출처에 있는 값만 검사한다(합격·통지번호는 유니패스 값이 있을 때만).
    """
    today = today or date.today()
    reasons: list[str] = []
    warnings: list[str] = []
    if not valid_receipt(receipt_no):
        reasons.append("접수번호 형식이 숫자 12자리가 아님")
    if not approved_on:
        if source == "UNIPASS":
            return PENDING, ["판정일자 없음(판정 전) - 다음 날 다시 조회"], warnings
        return CHECK, ["판정일자 없음"], warnings
    if applied_on and approved_on < applied_on:
        reasons.append(f"판정일자({approved_on})가 접수일자({applied_on})보다 빠름")
    if approved_on > today.isoformat():
        reasons.append(f"판정일자({approved_on})가 오늘보다 뒤")
    if source == "UNIPASS" or result:
        if not is_pass(result):
            reasons.append(f"합격이 아님(합격 여부: {result or '없음'})")
    if source == "UNIPASS" or notice_no:
        if not notice_matches(notice_no, receipt_no):
            reasons.append("통지번호 연도·뒤 8자리가 접수번호와 다름")
    if report_applied_on and applied_on and report_applied_on != applied_on:
        warnings.append(
            f"성적서 접수일({report_applied_on})과 유니패스 접수일자({applied_on})가 다름"
        )
    return (CHECK if reasons else OK), reasons, warnings
