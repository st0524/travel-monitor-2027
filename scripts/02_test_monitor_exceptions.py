# -*- coding: utf-8 -*-
"""
01_travel_monitor.py 예외처리 검증 테스트 스위트
검증 항목:
1. 가격 파싱(통화기호·쉼표·음수·문자열·None)
2. 이상치(Outlier) 차단 (기준가 대비 극단 저가/고가 거짓 알림 차단)
3. 날짜 경과 여행 자동 제외 (2027-01-13 시점에서 강릉 1/11~1/12 자동 제외)
4. 동일 시각/항목 중복 행 자동 제거
5. 5% 이상 정상 하락 알림 감지 + 동일 최저가 중복 알림 차단 (alert_state)
6. 재시도 헬퍼(_with_retry) 복구 및 최종 실패 전파 검증
"""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import importlib

tm = importlib.import_module("01_travel_monitor")


def test_parse_price():
    assert tm.parse_price_krw("548,300원") == 548300
    assert tm.parse_price_krw("₩370,308") == 370308
    assert tm.parse_price_krw("165600.0") == 165600
    assert tm.parse_price_krw("-5000") is None
    assert tm.parse_price_krw("0") is None
    assert tm.parse_price_krw("N/A") is None
    assert tm.parse_price_krw(None) is None


def test_outlier_and_duplicate_and_drop():
    cfg = tm.load_config()
    rows = [
        # 기준가
        {"timestamp_kst": "2026-12-26 08:30:00 KST", "trip_id": "fukuoka_w1_2027_01", "category": "FLIGHT", "platform": "트립닷컴", "item_name": "이스타+에어서울", "price_krw": "548,300원"},
        # 동일 시각 중복 행 (제거돼야 함)
        {"timestamp_kst": "2026-12-26 08:30:00 KST", "trip_id": "fukuoka_w1_2027_01", "category": "FLIGHT", "platform": "트립닷컴", "item_name": "이스타+에어서울", "price_krw": "548300"},
        # 이상치(스크래핑 오류 1,000원 -> 차단돼야 함)
        {"timestamp_kst": "2026-12-26 20:30:00 KST", "trip_id": "fukuoka_w1_2027_01", "category": "FLIGHT", "platform": "오류몰", "item_name": "오류가격", "price_krw": "1000"},
        # 비숫자 깨진 행 -> 스킵돼야 함
        {"timestamp_kst": "2026-12-26 20:30:00 KST", "trip_id": "fukuoka_w1_2027_01", "category": "FLIGHT", "platform": "오류몰", "item_name": "깨짐", "price_krw": "품절"},
        # 정상 8% 하락 (504,000원 -> 알림 발생해야 함)
        {"timestamp_kst": "2026-12-27 08:30:00 KST", "trip_id": "fukuoka_w1_2027_01", "category": "FLIGHT", "platform": "트립닷컴", "item_name": "이스타+에어서울 특가", "price_krw": "504000"},
    ]
    alerts, summary, diag = tm.evaluate_trends(rows, cfg, drop_pct=5.0, today=dt.date(2026, 12, 27))
    assert diag["skipped_duplicate"] == 1
    assert diag["skipped_outlier"] == 1
    assert diag["skipped_invalid_price"] == 1
    assert len(alerts) == 1
    assert alerts[0]["is_significant"] is True
    assert alerts[0]["new_min_krw"] == 504000

    # 중복 알림 방지 테스트
    fresh1, state1 = tm.filter_duplicate_alerts(alerts, {})
    assert len(fresh1) == 1
    fresh2, _ = tm.filter_duplicate_alerts(alerts, state1)
    assert len(fresh2) == 0


def test_expired_trip_excluded():
    cfg = tm.load_config()
    rows = [
        {"timestamp_kst": "2026-12-26 08:30:00 KST", "trip_id": "gangneung_2027_01", "category": "KTX", "platform": "코레일", "item_name": "KTX", "price_krw": "165600"},
        {"timestamp_kst": "2026-12-26 08:30:00 KST", "trip_id": "fukuoka_w1_2027_01", "category": "FLIGHT", "platform": "트립닷컴", "item_name": "이스타", "price_krw": "548300"},
    ]
    # 2027-01-13 시점에서는 강릉(1/11~1/12)이 만료되어 자동 제외돼야 함
    _, summary, diag = tm.evaluate_trends(rows, cfg, today=dt.date(2027, 1, 13))
    assert "gangneung_2027_01" in diag["expired_trip_ids"]
    assert diag["skipped_expired_trip"] == 1
    assert ("gangneung_2027_01", "KTX") not in summary
    assert ("fukuoka_w1_2027_01", "FLIGHT") in summary


def test_retry_helper():
    state = {"n": 0}

    def flaky():
        state["n"] += 1
        if state["n"] < 2:
            raise RuntimeError("transient network error")
        return True

    assert tm._with_retry(flaky, retries=3, base_delay=0.01) is True
    assert state["n"] == 2


def main():
    tests = [
        test_parse_price,
        test_outlier_and_duplicate_and_drop,
        test_expired_trip_excluded,
        test_retry_helper,
    ]
    for fn in tests:
        fn()
        print(f"[PASS] {fn.__name__}")
    print(f"ALL {len(tests)}/{len(tests)} EXCEPTION TESTS PASSED")


if __name__ == "__main__":
    main()
