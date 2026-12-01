"""칸 이름 확인 도구: 식약처 해외제조업소 API를 1건만 불러 응답 칸 이름만 출력한다. 담당: YHS

값은 출력하지 않는다(회사명·주소·인증키가 화면·로그에 남지 않게). 날짜처럼 보이는 칸(이름에 DT·YMD·DATE)은
따로 표시한다. 결과를 보고 mfds_lookup.py의 REGISTERED_FIELDS·EXPIRES_FIELDS를 정한다.

실행: cd backend && python -m app.a2_registry.factory_codes.inspect_fields
"""

from app.a2_registry.factory_codes import mfds_lookup
from app.core.mfds import MfdsError


def main() -> None:
    try:
        items, total = mfds_lookup.fetch_page(1, rows=1)
    except MfdsError as e:
        print(f"조회 실패: {e}")
        return
    if not items:
        print("응답에 항목이 없습니다.")
        return
    names, dates = mfds_lookup.field_names(items[0])
    print(f"전체 건수: {total}")
    print("응답 칸 이름:")
    for n in names:
        print(f"  {n}{'   ← 날짜처럼 보임' if n in dates else ''}")
    print(f"날짜처럼 보이는 칸: {', '.join(dates) or '없음'}")


if __name__ == "__main__":
    main()
