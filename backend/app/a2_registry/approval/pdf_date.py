"""원본 성적서 PDF에서 '판정일자'·'접수일자' 읽기(코드만, AI 없음). 담당: YHS [개선] A2-2

판정일자 출처 2순위(PDF). '접수일자'와 섞지 않는다: 라벨 바로 뒤 날짜만 그 라벨 값으로 본다.
"""

import re
from datetime import date
from pathlib import Path

DATE = r"(\d{4})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})"
LABEL_GAP = r"\s*(?:\([^)]*\))?\s*[:：]?\s*"  # 라벨 뒤 '(Date)'·콜론 허용


def _label_re(label: str) -> re.Pattern[str]:
    spaced = r"\s*".join(label)  # '판 정 일 자'처럼 띄어 쓴 표도
    return re.compile(spaced + LABEL_GAP + DATE)


DECIDED_RE = _label_re("판정일자")
APPLIED_RE = _label_re("접수일자")


def _iso(m: re.Match[str] | None) -> str:
    if not m:
        return ""
    try:
        return date(int(m[1]), int(m[2]), int(m[3])).isoformat()
    except ValueError:
        return ""


def dates_from_text(text: str) -> dict[str, str]:
    """{'approved_on': 판정일자, 'applied_on': 접수일자} — 없으면 빈칸. 순수 함수."""
    return {
        "approved_on": _iso(DECIDED_RE.search(text or "")),
        "applied_on": _iso(APPLIED_RE.search(text or "")),
    }


def read_pdf(path: Path) -> dict[str, str]:
    import pdfplumber  # 기존 사용 라이브러리(a2_registry/upload, a0_reader)

    try:
        with pdfplumber.open(path) as pdf:
            text = "\n".join(page.extract_text() or "" for page in pdf.pages)
    except Exception:  # noqa: BLE001 - 읽지 못한 PDF는 출처로 쓰지 않는다
        return {"approved_on": "", "applied_on": ""}
    return dates_from_text(text)
