# -*- coding: utf-8 -*-
"""
Playwright 기반 실시간 항공권·숙소 가격 수집기 (scripts/00_live_fetcher.py)
- Airbnb(집 전체·침대 수 정밀 필터 4개 타깃) + Google Flights(tfs 직접 검색 URL 4개 노선)에서
  최신 KRW 최저가를 추출해 primary_data/price_history.csv (utf-8-sig)에 append한다.
- 만료 여행 자동 스킵, 타깃별 독립 try/except, 타임아웃 25초, 이상치 차단(is_price_in_bounds),
  안티봇/CAPTCHA 페이지 감지 시 우회 없이 즉시 안전 스킵 적용.
- playwright 미설치 환경에서도 크래시 없이 경고만 출력하고 종료 코드 0을 반환한다.
"""

from __future__ import annotations

import base64
import csv
import importlib
import io
import re
import sys
import urllib.parse
from pathlib import Path
from typing import Dict, List, Optional, Tuple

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

PRICE_KRW_RE = re.compile(r"(?:₩\s*([\d,]{4,9})|([\d,]{4,9})\s*(?:원|대한민국 원))")
ANTIBOT_MARKERS = (
    "비정상적인 트래픽",
    "로봇이 아니라",
    "unusual traffic",
    "/sorry/",
    "/sgsync",
    "captcha",
)
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
PAGE_TIMEOUT_MS = 25000


def _pb_varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def _pb_field_varint(num: int, val: int) -> bytes:
    return _pb_varint((num << 3) | 0) + _pb_varint(val)


def _pb_field_bytes(num: int, data: bytes) -> bytes:
    return _pb_varint((num << 3) | 2) + _pb_varint(len(data)) + data


def build_google_flights_tfs_url(
    legs: List[Tuple[str, str, str]],
    adults: int = 1,
    one_way: bool = False,
) -> str:
    """Google Flights 직접 검색(tfs protobuf) URL 생성."""
    msg = _pb_field_varint(1, 28) + _pb_field_varint(2, 2)
    for dep, arr, date_str in legs:
        f_dep = _pb_field_varint(1, 1) + _pb_field_bytes(2, dep.encode("ascii"))
        f_arr = _pb_field_varint(1, 1) + _pb_field_bytes(2, arr.encode("ascii"))
        leg = _pb_field_bytes(2, date_str.encode("ascii")) + _pb_field_bytes(13, f_dep) + _pb_field_bytes(14, f_arr)
        msg += _pb_field_bytes(3, leg)
    for _ in range(max(adults, 1)):
        msg += _pb_field_varint(8, 1)
    trip_type = 2 if one_way else 1
    msg += _pb_field_varint(9, 1) + _pb_field_varint(14, 1) + _pb_field_varint(19, trip_type)
    tfs = base64.urlsafe_b64encode(msg).decode("ascii").rstrip("=")
    return f"https://www.google.com/travel/flights/search?tfs={tfs}&hl=ko&curr=KRW"


def build_airbnb_filtered_url(
    place_slug: str,
    checkin: str,
    checkout: str,
    adults: int,
    min_beds: Optional[int] = None,
    price_min: Optional[int] = None,
) -> str:
    base = tm.build_airbnb_url(place_slug, checkin, checkout, adults=adults)
    params = [
        ("room_types[]", "Entire home/apt"),
        ("currency", "KRW"),
    ]
    if min_beds:
        params.append(("min_beds", str(min_beds)))
    if price_min:
        params.append(("price_min", str(price_min)))
    return base + "&" + urllib.parse.urlencode(params)


def build_targets() -> List[dict]:
    return [
        # 1) 에어비앤비 정밀 필터 숙소 4종 (집 전체 + 침대/최소가 조건 일치)
        {
            "trip_id": "fukuoka_w1_2027_01",
            "category": "LODGING",
            "source_type": "airbnb",
            "platform": "에어비앤비",
            "item_name": "후쿠오카 텐진 집전체·침대2+ 3박 라이브 최저가",
            "depart_info": "2027-01-21",
            "return_info": "2027-01-24",
            "baggage_or_room": "집 전체·침대 2개 이상(3박 총액)",
            "unit_type": "2인 3박",
            "guests": 2,
            "nights": 3,
            "min_valid_krw": 250000,
            "url": build_airbnb_filtered_url(
                "Fukuoka-Tenjin--Japan", "2027-01-21", "2027-01-24", adults=2, min_beds=2, price_min=85000
            ),
        },
        {
            "trip_id": "gangneung_2027_01",
            "category": "LODGING",
            "source_type": "airbnb",
            "platform": "에어비앤비",
            "item_name": "강릉 집전체·침대2+ 3인 1박 라이브 최저가",
            "depart_info": "2027-01-11",
            "return_info": "2027-01-12",
            "baggage_or_room": "집 전체·침대 2개 이상(1박 총액)",
            "unit_type": "3인 1박",
            "guests": 3,
            "nights": 1,
            "min_valid_krw": 70000,
            "url": build_airbnb_filtered_url(
                "Gangneung--South-Korea", "2027-01-11", "2027-01-12", adults=3, min_beds=2, price_min=70000
            ),
        },
        {
            "trip_id": "solo_w2_plan_a_fukuoka",
            "category": "LODGING",
            "source_type": "airbnb",
            "platform": "에어비앤비",
            "item_name": "후쿠오카 1인 집전체 7박 라이브 최저가",
            "depart_info": "2027-01-24",
            "return_info": "2027-01-31",
            "baggage_or_room": "1인 집 전체(7박 총액)",
            "unit_type": "1인 7박",
            "guests": 1,
            "nights": 7,
            "min_valid_krw": 300000,
            "url": build_airbnb_filtered_url(
                "Fukuoka-Tenjin--Japan", "2027-01-24", "2027-01-31", adults=1, price_min=45000
            ),
        },
        {
            "trip_id": "solo_w2_plan_b_tokyo",
            "category": "LODGING",
            "source_type": "airbnb",
            "platform": "에어비앤비",
            "item_name": "도쿄 신주쿠 1인 집전체 7박 라이브 최저가",
            "depart_info": "2027-01-24",
            "return_info": "2027-01-31",
            "baggage_or_room": "1인 집 전체(7박 총액)",
            "unit_type": "1인 7박",
            "guests": 1,
            "nights": 7,
            "min_valid_krw": 300000,
            "url": build_airbnb_filtered_url(
                "Shinjuku--Tokyo--Japan", "2027-01-24", "2027-01-31", adults=1, price_min=45000
            ),
        },
        # 2) Google Flights 직접 검색(tfs) 4개 노선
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
            "url": build_google_flights_tfs_url(
                [("ICN", "FUK", "2027-01-21"), ("FUK", "ICN", "2027-01-24")], adults=2, one_way=False
            ),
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
            "url": build_google_flights_tfs_url(
                [("ICN", "FUK", "2027-01-21"), ("FUK", "ICN", "2027-02-01")], adults=1, one_way=False
            ),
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
            "url": build_google_flights_tfs_url([("FUK", "HND", "2027-01-25")], adults=1, one_way=True),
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
            "url": build_google_flights_tfs_url([("FUK", "KIX", "2027-01-25")], adults=1, one_way=True),
        },
    ]


def is_antibot_page(page, body_text: str) -> bool:
    url_low = (page.url or "").lower()
    txt_low = (body_text or "").lower()
    return any(m in url_low or m in txt_low for m in ANTIBOT_MARKERS)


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
    """Google/Airbnb 쿠키 동의 배너가 있으면 조용히 닫는다."""
    for label in ("모두 수락", "Accept all", "동의", "확인"):
        try:
            btn = page.get_by_role("button", name=label).first
            if btn.is_visible(timeout=1200):
                btn.click(timeout=1500)
                page.wait_for_timeout(800)
                return
        except Exception:
            continue


def fetch_google_flights_min(page, target: dict, trip_cfg: Optional[dict]) -> Tuple[Optional[int], bool]:
    """반환: (최저가 또는 None, 안티봇 게이트 감지 여부)."""
    page.goto(target["url"], wait_until="domcontentloaded", timeout=PAGE_TIMEOUT_MS)
    dismiss_consent(page)
    try:
        page.wait_for_selector(
            "[role='listitem'] span:has-text('₩'), [aria-label*='대한민국 원'], span:has-text('₩')",
            timeout=12000,
        )
    except Exception:
        pass
    page.wait_for_timeout(2500)

    body_text = ""
    try:
        body_text = page.inner_text("body")
    except Exception:
        pass

    if is_antibot_page(page, body_text):
        return None, True

    candidates: List[int] = []
    try:
        list_texts = page.eval_on_selector_all(
            "[role='listitem']",
            "els => els.slice(0, 20).map(e => e.innerText || '')",
        )
        for lt in list_texts:
            candidates.extend(extract_prices_from_text(lt))
    except Exception:
        pass

    if not candidates:
        try:
            labels = page.eval_on_selector_all(
                "[aria-label*='원'], [aria-label*='KRW']",
                "els => els.map(e => e.getAttribute('aria-label') || '')",
            )
            for lbl in labels:
                candidates.extend(extract_prices_from_text(lbl))
        except Exception:
            pass

    if not candidates:
        candidates.extend(extract_prices_from_text(body_text))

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
        if guests > 1 and isinstance(baseline, (int, float)) and baseline > 0 and p >= baseline * 1.6:
            adjusted = round(p / guests)
        if tm.is_price_in_bounds(cat, adjusted, trip_cfg):
            valid.append(adjusted)
    return (min(valid) if valid else None), False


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
    min_valid_krw = int(target.get("min_valid_krw", 0))

    def accept_price(val: int) -> bool:
        if min_valid_krw and val < min_valid_krw:
            return False
        return tm.is_price_in_bounds(cat, val, trip_cfg)

    try:
        card_texts = page.eval_on_selector_all(
            "[data-testid='card-container']",
            "els => els.slice(0, 20).map(e => e.innerText || '')",
        )
        for txt in card_texts:
            total_matches = re.findall(
                r"(?:총액|합계|총)\s*₩?\s*([\d,]{4,9})|₩\s*([\d,]{4,9})\s*(?:총액|합계|총)",
                txt,
            )
            found_total = False
            for g1, g2 in total_matches:
                raw = g1 or g2
                if raw:
                    val = int(raw.replace(",", ""))
                    if accept_price(val):
                        candidates.append(val)
                        found_total = True
            if not found_total:
                nums = extract_prices_from_text(txt)
                for n in nums:
                    if nights > 1 and ("/박" in txt or "1박" in txt) and n < max(min_valid_krw, 200000):
                        est = n * nights
                        if accept_price(est):
                            candidates.append(est)
                    elif accept_price(n):
                        candidates.append(n)
    except Exception:
        pass

    if not candidates:
        try:
            body_text = page.inner_text("body")
            for n in extract_prices_from_text(body_text):
                if accept_price(n):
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

    lines_out: List[str] = []
    if existing_text:
        lines_out.append(existing_text.rstrip("\r\n"))

    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CSV_FIELDS, lineterminator="\n")
    if needs_header:
        writer.writeheader()
    for r in rows:
        writer.writerow({k: r.get(k, "") for k in CSV_FIELDS})

    new_chunk = buf.getvalue().rstrip("\r\n")
    final_text = ("\n".join(lines_out) + "\n" + new_chunk + "\n") if lines_out else (new_chunk + "\n")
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
    gflights_blocked = False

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

                if target["source_type"] == "google_flights" and gflights_blocked:
                    print(f"[SKIP] {tid} / {cat}: Google Flights anti-bot gate active (respecting limit)")
                    continue

                try:
                    if target["source_type"] == "google_flights":
                        min_price, blocked = fetch_google_flights_min(page, target, trip_cfg)
                        if blocked:
                            gflights_blocked = True
                            print(f"[SKIP] {tid} / {cat}: Google anti-bot/CAPTCHA gate detected; skipping remaining flight queries")
                            logger.warning("Google Flights anti-bot gate detected on %s/%s", tid, cat)
                            continue
                        page.wait_for_timeout(2000)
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
                        "notes": "Playwright 라이브 자동 수집 (정밀 필터)",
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
