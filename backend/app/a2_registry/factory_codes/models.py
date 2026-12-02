"""해외제조업소 코드 등록 만료 관리 모델 (A2-5). 담당: YHS"""

from typing import Literal

from pydantic import BaseModel
from pydantic import Field as PField

FactoryStatus = Literal["취소", "만료", "만료 임박", "확인 필요", "유효"]
# 만료일 출처: 식약처(API 만료일) · 추정(API 등록일 + 설정 년수) · 담당자 입력 · 없음("")
ExpiresSource = Literal["식약처", "추정", "담당자 입력", ""]


class FactoryCode(BaseModel):
    code: str  # 영문 2자 + 숫자 9자리, 대문자
    name: str = ""
    address: str = ""
    models: list[str] = PField(default_factory=list)  # 이 코드를 쓴 제품 모델
    registered_on: str | None = None  # 정한 등록일 YYYY-MM-DD
    expires_on: str | None = None  # 정한 만료일 YYYY-MM-DD. 모르면 None → "확인 필요"
    expires_source: ExpiresSource = ""
    registered_field: str = ""  # 추정일 때 등록일로 쓴 식약처 응답 칸 이름(근거)
    estimated: bool = False  # 등록일 + 설정 년수로 계산한 값(연장한 공장이면 틀릴 수 있음)
    days_left: int | None = None
    status: FactoryStatus = "확인 필요"
    canceled: str = ""  # 취소 사유(시설 취소일·등록 취하)
    lookup: str = ""  # 식약처 조회 상태: 식약처 확인 · 식약처에 없음 · 조회 전
    manual_registered_on: str | None = None  # 담당자 입력(다시 조회해도 유지)
    manual_expires_on: str | None = None
    alerts_sent: dict[str, str] = PField(
        default_factory=dict
    )  # 단계("90"·"30") → 보낸 날(지금 만료일 기준)
    source: str = ""  # 코드를 찾은 곳: 드라이브 수입신고서 · 드라이브 실적 · 담당자


class FactoryPatch(BaseModel):
    """담당자 입력. 보낸 칸만 바꾼다. 빈 글자·null이면 그 입력을 지운다."""

    registered_on: str | None = None
    expires_on: str | None = None
