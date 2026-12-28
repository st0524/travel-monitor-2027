# -*- coding: utf-8 -*-
"""
Playwright 기반 실시간 항공권·숙소 가격 수집기 (scripts/00_live_fetcher.py)
- Google Flights & Airbnb에서 최신 KRW 최저가를 추출해 primary_data/price_history.csv (utf-8-sig)에 append한다.
- 만료 여행 자동 스킵, 타깃별 독립 try/except, 타임아웃 25초, 이상치 차단(is_price_in_bounds) 적용.
- playwright 미설치 환경에서도 크래시 없이 경고만 출력하고 종료 코드 0을 반환한다.
"""

from __future__ import annotations

import csv
import importlib
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "primary_data" / "config.json"
HISTORY_PATH = ROOT / "primary_data" / "price_history.csv"

sys.path.insert(0, str(Path(__file__).resolve().parent))
tm = importlib.import_module("01_travel_monitor")

CSV_FIELDS = [
    "timestamp_kst",
    "trip_id",
    "category",
    "platform",
    "item_name",
    "depart_info",
    "return_info",
    "baggage_or_room",
    "price_krw",
    "unit_type",
    "url",
    "notes",
]

PRICE_KRW_RE = re.compile(r"(?:₩\s*([\d,]{4,9})|([\d,]{4,9})\s*원)")
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
PAGE_TIMEOUT_MS = 25000


def build_targets() -> List[dict]:
    return [
        {
            "trip_id": "fukuoka_w1_2027_01",
            "category": "FLIGHT",
            "source_type": "google_flights",
            "platform": "Google Flights",
            "item_name": "인천↔후쿠오카 라이브 최저가 (1/21~1/24, 1인 환산)",
            "depart_info": "2027-01-21 ICN->FUK",
            "return_info": "2027-01-24 FUK->ICN",
            "baggage_or_room": "라이브 최저가 기준",
            "unit_type": "1인 왕복",
            "guests": 2,
            "url": tm.build_google_flights_url("ICN", "FUK", "2027-01-21", "2027-01-24", adults=2),
        },
        {
            "trip_id": "fukuoka_w1_2027_01",
            "category": "LODGING",
            "source_type": "airbnb",
            "platform": "에어비앤비",
            "item_name": "후쿠오카 텐진 2인 3박 라이브 최저가",
            "depart_info": "2027-01-21",
            "return_info": "2027-01-24",
            "baggage_or_room": "2인 3박 총액 기준",
            "unit_type": "2인 3박",
            "guests": 2,
            "nights": 3,
            "url": tm.build_airbnb_url("Fukuoka-Tenjin--Japan", "2027-01-21", "2027-01-24", adults=2) + "&currency=KRW",
        },
        {
            "trip_id": "gangneung_2027_01",
            "category": "LODGING",
            "source_type": "airbnb",
            "platform": "에어비앤비",
            "item_name": "강릉 3인 1박 라이브 최저가",
            "depart_info": "2027-01-11",
            "return_info": "2027-01-12",
            "baggage_or_room": "3인 1박 총액 기준",
            "unit_type": "3인 1박",
            "guests": 3,
            "nights": 1,
            "url": tm.build_airbnb_url("Gangneung--South-Korea", "2027-01-11", "2027-01-12", adults=3) + "&currency=KRW",
        },
        {
            "trip_id": "solo_w2_plan_a_fukuoka",
            "category": "FLIGHT",
            "source_type": "google_flights",
            "platform": "Google Flights",
            "item_name": "후쿠오카 왕복 라이브 최저가 (1/21~2/1)",
            "depart_info": "2027-01-21 ICN->FUK",
            "return_info": "2027-02-01 FUK->ICN",
            "baggage_or_room": "라이브 최저가 기준",
            "unit_type": "1인 왕복",
            "guests": 1,
            "url": tm.build_google_flights_url("ICN", "FUK", "2027-01-21", "2027-02-01", adults=1),
        },
        {
            "trip_id": "solo_w2_plan_b_tokyo",
            "category": "FLIGHT_DOM",
            "source_type": "google_flights",
            "platform": "Google Flights",
            "item_name": "국내선 편도 FUK->TYO 라이브 최저가 (1/25)",
            "depart_info": "2027-01-25 FUK->TYO",
            "return_info": "",
            "baggage_or_room": "라이브 최저가 기준",
            "unit_type": "1인 편도",
            "guests": 1,
            "url": tm.build_google_flights_url("FUK", "TYO", "2027-01-25", None, adults=1),
        },
        {
            "trip_id": "solo_w2_plan_c_kansai",
            "category": "FLIGHT_DOM",
            "source_type": "google_flights",
            "platform": "Google Flights",
            "item_name": "국내선 편도 FUK->KIX 라이브 최저가 (1/25)",
            "depart_info": "2027-01-25 FUK->KIX",
            "return_info": "",
            "baggage_or_room": "라이브 최저가 기준",
            "unit_type": "1인 편도",
            "guests": 1,
            "url": tm.build_google_flights_url("FUK", "KIX", "2027-01-25", None, adults=1),
        },
    ]


def extract_prices_from_text(text: str) -> List[int]:
    values: List[int] = []
    for m in PRICE_KRW_RE.finditer(text or ""):
        raw = m.group(1) or m.group(2)
        if not raw:
            continue
        try:
            val = int(raw.replace(",", ""))
        except ValueError:
            continue
        if val > 0:
            values.append(val)
    return values


def dismiss_consent(page) -> None:
    """Google/Airbnb 쿠키 동의 또는 팝업이 있으면 조용히 닫는다."""
    for label in ("모두 수락", "Accept all", "동의", "확인"):
        try:
            btn = page.get_by_role("button", name=label).first
            if btn.is_visible(timeout=1200):
                btn.click(timeout=1500)
                page.wait_for_timeout(800)
                return
        except Exception:
            continue


def fetch_google_flights_min(page, target: dict, trip_cfg: Optional[dict]) -> Optional[int]:
    page.goto(target["url"], wait_until="domcontentloaded", timeout=PAGE_TIMEOUT_MS)
    dismiss_consent(page)
    # Google Flights 실제 가격 요소 렌더링 대기 (네비게이션 li 오매칭 방지)
    try:
        page.wait_for_selector(
            "[aria-label*='대한민국 원'], [aria-label*='KRW'], span:has-text('₩')",
            timeout=15000,
        )
    except Exception:
        pass
    page.wait_for_timeout(2500)

    candidates: List[int] = []
    # 1) aria-label 기반 가격 추출 (Google Flights는 '523,200 대한민국 원' 형태 제공)
    try:
        labels = page.eval_on_selector_all(
            "[aria-label*='원'], [aria-label*='KRW']",
            "els => els.map(e => e.getAttribute('aria-label') || '')",
        )
        for lbl in labels:
            candidates.extend(extract_prices_from_text(lbl))
    except Exception:
        pass

    # 2) 가시 텍스트 기반 보조 추출
    try:
        body_text = page.inner_text("body")
        candidates.extend(extract_prices_from_text(body_text))
    except Exception:
        pass

    guests = int(target.get("guests", 1))
    cat = target["category"]
    baseline = None
    if trip_cfg:
        tr = trip_cfg.get("transport", {})
        baseline = (
            tr.get("baseline_per_person_krw")
            or tr.get("baseline_total_per_person_krw")
            or tr.get("baseline_total_krw")
        )

    valid: List[int] = []
    for p in candidates:
        adjusted = p
        # 2인 조회 시 페이지가 2인 합계를 반환한 경우 1인 환산 처리
        if guests > 1 and isinstance(baseline, (int, float)) and baseline > 0 and p >= baseline * 1.6:
            adjusted = round(p / guests)
        if tm.is_price_in_bounds(cat, adjusted, trip_cfg):
            valid.append(adjusted)
    return min(valid) if valid else None


def fetch_airbnb_min(page, target: dict, trip_cfg: Optional[dict]) -> Optional[int]:
    page.goto(target["url"], wait_until="domcontentloaded", timeout=PAGE_TIMEOUT_MS)
    dismiss_consent(page)
    try:
        page.wait_for_selector("[data-testid='card-container'], [itemprop='itemListElement']", timeout=12000)
    except Exception:
        pass
    page.wait_for_timeout(3500)

    candidates: List[int] = []
    nights = int(target.get("nights", 1))
    cat = target["category"]

    # 카드 단위로 총액 우선 추출
    try:
        card_texts = page.eval_on_selector_all(
            "[data-testid='card-container']",
            "els => els.slice(0, 20).map(e => e.innerText || '')",
        )
        for txt in card_texts:
            # '총액 ₩382,622' 또는 '₩382,622 총액' 또는 '3박 ₩382,622' 우선
            total_matches = re.findall(r"(?:총액|합계|총)\s*₩?\s*([\d,]{4,9})|₩\s*([\d,]{4,9})\s*(?:총액|합계|총)", txt)
            found_total = False
            for g1, g2 in total_matches:
                raw = g1 or g2
                if raw:
                    val = int(raw.replace(",", ""))
                    if tm.is_price_in_bounds(cat, val, trip_cfg):
                        candidates.append(val)
                        found_total = True
            if not found_total:
                nums = extract_prices_from_text(txt)
                for n in nums:
                    # 3박인데 1박 단가로만 표기된 경우(기준가 45% 미만) nights 곱해 총액 환산 시도
                    if nights > 1 and ("/박" in txt or "1박" in txt) and n < 200000:
                        est = n * nights
                        if tm.is_price_in_bounds(cat, est, trip_cfg):
                            candidates.append(est)
                    elif tm.is_price_in_bounds(cat, n, trip_cfg):
                        candidates.append(n)
    except Exception:
        pass

    # 폴백: 전체 본문 스캔
    if not candidates:
        try:
            body_text = page.inner_text("body")
            for n in extract_prices_from_text(body_text):
                if tm.is_price_in_bounds(cat, n, trip_cfg):
                    candidates.append(n)
        except Exception:
            pass

    return min(candidates) if candidates else None


def append_rows_utf8_sig(rows: List[dict], csv_path: Path = HISTORY_PATH) -> None:
    if not rows:
        return
    exists = csv_path.exists()
    existing_text = csv_path.read_text(encoding="utf-8-sig") if exists else ""
    needs_header = not existing_text.strip()

    # 기존 내용이 있으면 줄바꿈 보장 후 utf-8-sig로 안전하게 기록
    lines_out: List[str] = []
    if existing_text:
        lines_out.append(existing_text.rstrip("\r\n"))

    import io

    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CSV_FIELDS, lineterminator="\n")
    if needs_header:
        writer.writeheader()
    for r in rows:
        writer.writerow({k: r.get(k, "") for k in CSV_FIELDS})

    new_chunk = buf.getvalue().rstrip("\r\n")
    if lines_out:
        final_text = "\n".join(lines_out) + "\n" + new_chunk + "\n"
    else:
        final_text = new_chunk + "\n"

    tm.atomic_write_text(csv_path, final_text, encoding="utf-8-sig")


def main() -> int:
    logger = tm.setup_logger()
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        msg = "[WARN] playwright is not installed; skipping live price fetch safely."
        print(msg)
        logger.warning(msg)
        return 0

    try:
        config = tm.load_config(CONFIG_PATH, logger=logger)
    except Exception as exc:
        print(f"[WARN] Failed to load config for live fetch: {exc}")
        logger.warning("Failed to load config for live fetch: %s", exc)
        return 0

    today = tm.now_kst().date()
    trip_map: Dict[str, dict] = {
        t["id"]: t for t in config.get("trips", []) if isinstance(t, dict) and "id" in t
    }
    ts_str = tm.now_kst_str()
    collected: List[dict] = []

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            context = browser.new_context(
                locale="ko-KR",
                timezone_id="Asia/Seoul",
                user_agent=USER_AGENT,
                viewport={"width": 1366, "height": 900},
            )
            page = context.new_page()
            page.set_default_timeout(PAGE_TIMEOUT_MS)

            for target in build_targets():
                tid = target["trip_id"]
                cat = target["category"]
                trip_cfg = trip_map.get(tid)
                if trip_cfg and tm.is_trip_expired(trip_cfg, today):
                    print(f"[SKIP] Expired trip: {tid} ({cat})")
                    continue

                try:
                    if target["source_type"] == "google_flights":
                        min_price = fetch_google_flights_min(page, target, trip_cfg)
                    else:
                        min_price = fetch_airbnb_min(page, target, trip_cfg)

                    if min_price is None:
                        print(f"[MISS] {tid} / {cat}: no valid KRW price parsed")
                        logger.info("Live fetch miss: %s / %s", tid, cat)
                        continue

                    row = {
                        "timestamp_kst": ts_str,
                        "trip_id": tid,
                        "category": cat,
                        "platform": target["platform"],
                        "item_name": target["item_name"],
                        "depart_info": target["depart_info"],
                        "return_info": target["return_info"],
                        "baggage_or_room": target["baggage_or_room"],
                        "price_krw": str(min_price),
                        "unit_type": target["unit_type"],
                        "url": target["url"],
                        "notes": "Playwright 라이브 자동 수집",
                    }
                    collected.append(row)
                    print(f"[LIVE] {tid} / {cat}: {min_price:,}원 ({target['platform']})")
                except Exception as exc:
                    print(f"[WARN] Live fetch failed for {tid}/{cat}: {exc}")
                    logger.warning("Live fetch failed for %s/%s: %s", tid, cat, exc)

            context.close()
            browser.close()
    except Exception as exc:
        print(f"[WARN] Playwright runtime error (non-fatal): {exc}")
        logger.warning("Playwright runtime error: %s", exc)
        return 0

    if collected:
        append_rows_utf8_sig(collected, HISTORY_PATH)
        print(f"[OK] Appended {len(collected)} live prices to {HISTORY_PATH}")
        logger.info("Live fetch appended %d rows", len(collected))
    else:
        print("[WARN] No live prices collected in this run (0 rows appended).")
        logger.warning("Live fetch collected 0 rows")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
