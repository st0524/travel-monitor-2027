# -*- coding: utf-8 -*-
"""
여행 가격·추세 자동 모니터링 및 알림 스크립트 (예외처리 강화판 v2.0)
- primary_data/config.json: 여행 조건 및 기준가
- primary_data/price_history.csv: utf-8-sig 누적 가격 이력
- intermediate_results/alert_state.json: 동일 최저가 중복 알림 방지 상태
- intermediate_results/monitor.log: 실행 및 예외 추적 로그

포함된 예외처리:
1. 만료된 여행 날짜 자동 제외 (depart_date / return_date 경과 시 스킵)
2. CSV/JSON 손상, 누락, 쉼표·통화기호('₩', '원'), 음수·0원·비숫자 안전 파싱
3. 비정상 이상치(Outlier: 기준가 대비 20% 미만 또는 400% 초과) 거짓 알림 차단
4. 동일 최저가 중복 알림 방지 (alert_state.json)
5. 네트워크·알림 채널(Telegram/Discord/Email) 3회 지수 백오프 재시도 및 채널 격리
6. 임시 파일 후 원자적(atomic) 교체로 리포트·상태 파일 손상 방지
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import logging
import os
import re
import smtplib
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from email.message import EmailMessage
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "primary_data" / "config.json"
HISTORY_PATH = ROOT / "primary_data" / "price_history.csv"
REPORT_PATH = ROOT / "intermediate_results" / "latest_report.md"
STATE_PATH = ROOT / "intermediate_results" / "alert_state.json"
LOG_PATH = ROOT / "intermediate_results" / "monitor.log"

KST = dt.timezone(dt.timedelta(hours=9))

# 항목별 기본 정상 가격 범위(KRW) — 스크래핑/입력 오기입(예: 100원, 99999999원) 방어
DEFAULT_BOUNDS_KRW: Dict[str, Tuple[int, int]] = {
    "KTX": (15000, 600000),
    "FLIGHT": (100000, 3000000),
    "FLIGHT_INTL": (100000, 3000000),
    "FLIGHT_DOM": (20000, 500000),
    "LODGING": (25000, 3000000),
}


def setup_logger(log_path: Path = LOG_PATH) -> logging.Logger:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("travel_monitor")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        fh = logging.FileHandler(log_path, encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
        logger.addHandler(fh)
    return logger


def now_kst(override_now: Optional[dt.datetime] = None) -> dt.datetime:
    return override_now if override_now is not None else dt.datetime.now(KST)


def now_kst_str(override_now: Optional[dt.datetime] = None) -> str:
    return now_kst(override_now).strftime("%Y-%m-%d %H:%M:%S KST")


def atomic_write_text(path: Path, text: str, encoding: str = "utf-8") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding=encoding)
    tmp.replace(path)


def parse_price_krw(raw: object) -> Optional[int]:
    """'548,300원', '₩370,308', '548300.0' 등 다양한 표기에서 정수 KRW 추출."""
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    # 음수 명시 시 즉시 거절
    if s.startswith("-"):
        return None
    cleaned = re.sub(r"[₩원,\s]", "", s)
    try:
        val = int(float(cleaned))
    except ValueError:
        return None
    return val if val > 0 else None


def parse_iso_date(date_str: str) -> Optional[dt.date]:
    if not date_str:
        return None
    try:
        return dt.date.fromisoformat(str(date_str).strip()[:10])
    except ValueError:
        return None


def is_trip_expired(trip: dict, today: dt.date) -> bool:
    """여행 출발일(또는 마지막 귀국 후보일)이 오늘보다 이전이면 만료로 판단."""
    candidates: List[dt.date] = []
    for field in ("return_date", "depart_date"):
        d = parse_iso_date(trip.get(field, ""))
        if d:
            candidates.append(d)
    for d_str in trip.get("return_date_candidates", []) or []:
        d = parse_iso_date(d_str)
        if d:
            candidates.append(d)
    if not candidates:
        return False
    return max(candidates) < today


def load_config(config_path: Path = CONFIG_PATH, logger: Optional[logging.Logger] = None) -> dict:
    if not config_path.exists():
        msg = f"Config file not found: {config_path}"
        if logger:
            logger.error(msg)
        raise FileNotFoundError(msg)
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as exc:
        if logger:
            logger.error("Invalid JSON in config: %s", exc)
        raise
    if not isinstance(data, dict) or "trips" not in data:
        raise ValueError("config.json must be an object containing 'trips'")
    return data


def load_history(history_path: Path = HISTORY_PATH, logger: Optional[logging.Logger] = None) -> List[dict]:
    if not history_path.exists():
        if logger:
            logger.warning("History CSV not found; starting with empty rows: %s", history_path)
        return []
    try:
        with open(history_path, "r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            if not reader.fieldnames:
                return []
            return [row for row in reader if row and any(v for v in row.values())]
    except Exception as exc:
        if logger:
            logger.error("Failed to read CSV %s: %s", history_path, exc)
        return []


def load_alert_state(state_path: Path = STATE_PATH) -> dict:
    if not state_path.exists():
        return {}
    try:
        return json.loads(state_path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_alert_state(state: dict, state_path: Path = STATE_PATH) -> None:
    atomic_write_text(state_path, json.dumps(state, ensure_ascii=False, indent=2))


def is_price_in_bounds(category: str, price: int, trip_cfg: Optional[dict] = None) -> bool:
    lo, hi = DEFAULT_BOUNDS_KRW.get(category, (10000, 10000000))
    if price < lo or price > hi:
        return False
    # 기준가가 설정돼 있다면 기준가의 25% 미만 또는 350% 초과는 이상치로 간주
    if trip_cfg:
        baseline = None
        if category in ("KTX", "FLIGHT", "FLIGHT_INTL"):
            tr = trip_cfg.get("transport", {})
            baseline = (
                tr.get("baseline_per_person_krw")
                or tr.get("baseline_total_per_person_krw")
                or tr.get("baseline_total_krw")
            )
        elif category == "LODGING":
            baseline = trip_cfg.get("lodging", {}).get("baseline_total_krw")
        if isinstance(baseline, (int, float)) and baseline > 0:
            if price < baseline * 0.25 or price > baseline * 3.5:
                return False
    return True


def evaluate_trends(
    rows: List[dict],
    config: dict,
    drop_pct: float = 5.0,
    today: Optional[dt.date] = None,
    logger: Optional[logging.Logger] = None,
) -> Tuple[List[dict], Dict[Tuple[str, str], dict], dict]:
    """
    (trip_id, category)별 최저가·평균가·추세 및 하락 알림 이벤트를 계산한다.
    반환: (alerts, summary, diagnostics)
    """
    today_date = today or now_kst().date()
    trip_map = {t["id"]: t for t in config.get("trips", []) if isinstance(t, dict) and "id" in t}
    expired_ids = {tid for tid, t in trip_map.items() if is_trip_expired(t, today_date)}

    diagnostics = {
        "total_rows": len(rows),
        "skipped_invalid_price": 0,
        "skipped_outlier": 0,
        "skipped_expired_trip": 0,
        "skipped_duplicate": 0,
        "expired_trip_ids": sorted(expired_ids),
    }

    grouped: Dict[Tuple[str, str], List[dict]] = {}
    seen_dedup = set()

    for r in rows:
        trip_id = (r.get("trip_id") or "").strip()
        category = (r.get("category") or "").strip()
        if not trip_id or not category:
            diagnostics["skipped_invalid_price"] += 1
            continue
        if trip_id in expired_ids:
            diagnostics["skipped_expired_trip"] += 1
            continue

        price = parse_price_krw(r.get("price_krw"))
        if price is None:
            diagnostics["skipped_invalid_price"] += 1
            if logger:
                logger.warning("Skipped invalid price row: trip=%s cat=%s raw=%r", trip_id, category, r.get("price_krw"))
            continue

        if not is_price_in_bounds(category, price, trip_map.get(trip_id)):
            diagnostics["skipped_outlier"] += 1
            if logger:
                logger.warning("Skipped outlier price: trip=%s cat=%s price=%d", trip_id, category, price)
            continue

        dedup_key = (
            (r.get("timestamp_kst") or "").strip()[:16],
            trip_id,
            category,
            (r.get("platform") or "").strip(),
            (r.get("item_name") or "").strip(),
            price,
        )
        if dedup_key in seen_dedup:
            diagnostics["skipped_duplicate"] += 1
            continue
        seen_dedup.add(dedup_key)

        item = dict(r)
        item["_price"] = price
        grouped.setdefault((trip_id, category), []).append(item)

    summary: Dict[Tuple[str, str], dict] = {}
    alerts: List[dict] = []

    for key, items in grouped.items():
        items_sorted = sorted(items, key=lambda x: x.get("timestamp_kst", ""))
        prices = [x["_price"] for x in items_sorted]
        min_item = min(items_sorted, key=lambda x: x["_price"])
        latest_ts = items_sorted[-1].get("timestamp_kst", "")
        latest_batch = [x for x in items_sorted if x.get("timestamp_kst", "") == latest_ts]
        latest_min = min(latest_batch, key=lambda x: x["_price"])
        prior = [x for x in items_sorted if x.get("timestamp_kst", "") != latest_ts]

        baseline_min = min(x["_price"] for x in prior) if prior else None
        pct_change = None
        if baseline_min and baseline_min > 0:
            pct_change = (latest_min["_price"] - baseline_min) / baseline_min * 100.0
            if pct_change <= -drop_pct or latest_min["_price"] < baseline_min:
                alerts.append(
                    {
                        "trip_id": key[0],
                        "category": key[1],
                        "prev_min_krw": baseline_min,
                        "new_min_krw": latest_min["_price"],
                        "pct_change": round(pct_change, 2),
                        "is_significant": pct_change <= -drop_pct,
                        "item": latest_min,
                    }
                )

        summary[key] = {
            "count": len(items_sorted),
            "all_time_min_krw": min_item["_price"],
            "all_time_min_item": min_item,
            "latest_min_krw": latest_min["_price"],
            "latest_min_item": latest_min,
            "avg_krw": int(sum(prices) / len(prices)),
            "pct_change_vs_prior_min": round(pct_change, 2) if pct_change is not None else None,
        }

    return alerts, summary, diagnostics


def filter_duplicate_alerts(alerts: List[dict], state: dict) -> Tuple[List[dict], dict]:
    """이미 같은 (trip_id, category, new_min_krw)로 알림을 보냈다면 중복 발송을 막는다."""
    new_state = dict(state)
    fresh: List[dict] = []
    for a in alerts:
        state_key = f"{a['trip_id']}::{a['category']}"
        last_notified_price = new_state.get(state_key)
        if last_notified_price == a["new_min_krw"]:
            continue
        fresh.append(a)
        if a["is_significant"]:
            new_state[state_key] = a["new_min_krw"]
    return fresh, new_state


def build_google_flights_url(origin: str, dest: str, depart: str, ret: Optional[str] = None, adults: int = 1) -> str:
    q = f"Flights from {origin} to {dest} on {depart}"
    if ret:
        q += f" through {ret}"
    if adults > 1:
        q += f" for {adults} adults"
    return "https://www.google.com/travel/flights?hl=ko&curr=KRW&q=" + urllib.parse.quote(q)


def build_airbnb_url(place_slug: str, checkin: str, checkout: str, adults: int) -> str:
    return (
        f"https://www.airbnb.co.kr/s/{urllib.parse.quote(place_slug)}/homes"
        f"?checkin={checkin}&checkout={checkout}&adults={adults}"
    )


def render_report(
    config: dict,
    summary: Dict[Tuple[str, str], dict],
    alerts: List[dict],
    diagnostics: dict,
    override_now: Optional[dt.datetime] = None,
) -> str:
    ts = now_kst_str(override_now)
    lines = [
        f"# 여행 항공·숙소·KTX 모니터링 리포트 ({ts})",
        "",
        "## 1. 알림 요약 (기준/직전 최저가 대비 5% 이상 하락 또는 신저가)",
        "",
    ]
    if not alerts:
        lines.append("현재 새로 감지된 유의미한 하락(5% 이상)이나 신저가 알림은 없습니다. (기준가 수집 및 추세 추적 중)")
    else:
        for a in alerts:
            tag = "급락 알림(5% 이상)" if a["is_significant"] else "신저가 갱신"
            it = a["item"]
            lines.append(
                f"• [{tag}] `{a['trip_id']}` / `{a['category']}`: "
                f"{a['prev_min_krw']:,}원 → **{a['new_min_krw']:,}원** ({a['pct_change']}%) | "
                f"{it.get('platform')} / {it.get('item_name')} | {it.get('url')}"
            )

    lines.extend(["", "## 2. 여행별 최저가 현황", ""])
    trip_names = {t["id"]: t["name"] for t in config.get("trips", [])}
    if not summary:
        lines.append("활성 여행의 누적 가격 데이터가 없습니다.")
    else:
        lines.append("| 여행 구분 | 항목 | 최신 최저가 | 역대 최저가 | 평균가 | 건수 | 변동률 |")
        lines.append("| :--- | :--- | ---: | ---: | ---: | ---: | ---: |")
        for (trip_id, category), info in sorted(summary.items()):
            pct = f"{info['pct_change_vs_prior_min']:+.2f}%" if info["pct_change_vs_prior_min"] is not None else "기준가"
            tname = trip_names.get(trip_id, trip_id)
            lines.append(
                f"| {tname} | {category} | {info['latest_min_krw']:,}원 | "
                f"{info['all_time_min_krw']:,}원 | {info['avg_krw']:,}원 | {info['count']} | {pct} |"
            )

    lines.extend(
        [
            "",
            "## 3. 데이터 품질 및 예외처리 진단",
            "",
            f"• 전체 행: {diagnostics['total_rows']}건 | 무효 가격 스킵: {diagnostics['skipped_invalid_price']}건 | "
            f"이상치 차단: {diagnostics['skipped_outlier']}건 | 중복 제거: {diagnostics['skipped_duplicate']}건 | "
            f"만료 여행 제외: {diagnostics['skipped_expired_trip']}건",
        ]
    )
    if diagnostics["expired_trip_ids"]:
        lines.append(f"• 날짜 경과 자동 제외된 여행: {', '.join(diagnostics['expired_trip_ids'])}")

    lines.extend(
        [
            "",
            "## 4. 빠른 재조회 링크",
            "",
            f"• 후쿠오카 1주차 항공(2인, 1/21~1/24): {build_google_flights_url('ICN', 'FUK', '2027-01-21', '2027-01-24', 2)}",
            f"• 후쿠오카 1주차 에어비앤비(2인, 1/21~1/24): {build_airbnb_url('Fukuoka-Tenjin--Japan', '2027-01-21', '2027-01-24', 2)}",
            f"• 플랜 A 후쿠오카 왕복(1인, 1/21~2/1): {build_google_flights_url('ICN', 'FUK', '2027-01-21', '2027-02-01', 1)}",
            f"• 플랜 B 후쿠오카→도쿄 국내선(1인, 1/25): {build_google_flights_url('FUK', 'TYO', '2027-01-25', None, 1)}",
            f"• 플랜 B 도쿄→인천 귀국(1인, 2/1): {build_google_flights_url('TYO', 'ICN', '2027-02-01', None, 1)}",
            f"• 강릉 에어비앤비(3인, 1/11~1/12): {build_airbnb_url('Gangneung--South-Korea', '2027-01-11', '2027-01-12', 3)}",
            "",
        ]
    )
    return "\n".join(lines)


def _with_retry(fn, retries: int = 3, base_delay: float = 1.0, logger: Optional[logging.Logger] = None):
    last_exc = None
    for attempt in range(1, retries + 1):
        try:
            return fn()
        except Exception as exc:
            last_exc = exc
            if logger:
                logger.warning("Attempt %d/%d failed: %s", attempt, retries, exc)
            if attempt < retries:
                time.sleep(base_delay * (2 ** (attempt - 1)))
    if last_exc:
        raise last_exc
    return False


def send_telegram(text: str, logger: Optional[logging.Logger] = None) -> bool:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        return False

    def _call():
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        data = urllib.parse.urlencode({"chat_id": chat_id, "text": text[:3900]}).encode("utf-8")
        req = urllib.request.Request(url, data=data, method="POST")
        with urllib.request.urlopen(req, timeout=15) as resp:
            if resp.status != 200:
                raise RuntimeError(f"Telegram HTTP {resp.status}")
            return True

    return bool(_with_retry(_call, retries=3, base_delay=1.0, logger=logger))


def send_discord(text: str, logger: Optional[logging.Logger] = None) -> bool:
    webhook = os.getenv("DISCORD_WEBHOOK_URL", "").strip()
    if not webhook:
        return False

    def _call():
        payload = json.dumps({"content": text[:1900]}).encode("utf-8")
        req = urllib.request.Request(
            webhook,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            if not (200 <= resp.status < 300):
                raise RuntimeError(f"Discord HTTP {resp.status}")
            return True

    return bool(_with_retry(_call, retries=3, base_delay=1.0, logger=logger))


def send_email(subject: str, body: str, logger: Optional[logging.Logger] = None) -> bool:
    smtp_email = os.getenv("SMTP_EMAIL", "").strip()
    smtp_pw = os.getenv("SMTP_APP_PASSWORD", "").strip()
    notify_to = os.getenv("NOTIFY_EMAIL", smtp_email).strip()
    if not smtp_email or not smtp_pw or not notify_to:
        return False

    def _call():
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = smtp_email
        msg["To"] = notify_to
        msg.set_content(body)
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20) as smtp:
            smtp.login(smtp_email, smtp_pw)
            smtp.send_message(msg)
        return True

    return bool(_with_retry(_call, retries=3, base_delay=1.0, logger=logger))


def main() -> int:
    logger = setup_logger()
    force_notify = "--notify-always" in sys.argv
    try:
        config = load_config(logger=logger)
    except Exception as exc:
        print(f"[ERROR] Failed to load config: {exc}", file=sys.stderr)
        return 1

    rows = load_history(logger=logger)
    threshold = float(config.get("alert_threshold_drop_pct", 5.0))
    alerts, summary, diagnostics = evaluate_trends(rows, config, drop_pct=threshold, logger=logger)

    state = load_alert_state()
    if not STATE_PATH.exists():
        save_alert_state(state)
    fresh_alerts, updated_state = filter_duplicate_alerts(alerts, state)
    report = render_report(config, summary, fresh_alerts, diagnostics)

    atomic_write_text(REPORT_PATH, report)
    logger.info(
        "Run completed: rows=%d alerts=%d fresh=%d skipped_outlier=%d skipped_expired=%d",
        diagnostics["total_rows"],
        len(alerts),
        len(fresh_alerts),
        diagnostics["skipped_outlier"],
        diagnostics["skipped_expired_trip"],
    )
    print(
        f"[OK] Report written: {REPORT_PATH} "
        f"(rows={diagnostics['total_rows']}, alerts={len(alerts)}, fresh={len(fresh_alerts)}, "
        f"outliers={diagnostics['skipped_outlier']}, expired={diagnostics['skipped_expired_trip']})"
    )

    significant = [a for a in fresh_alerts if a["is_significant"]]
    if significant or force_notify:
        sent_channels = []
        subject = f"[여행 최저가 알림] {len(significant)}건 감지 ({now_kst_str()})"
        for name, fn in (
            ("telegram", lambda: send_telegram(report, logger=logger)),
            ("discord", lambda: send_discord(report, logger=logger)),
            ("email", lambda: send_email(subject, report, logger=logger)),
        ):
            try:
                if fn():
                    sent_channels.append(name)
            except Exception as exc:
                logger.error("Notification channel %s failed: %s", name, exc)
                print(f"[WARN] {name} failed: {exc}", file=sys.stderr)

        if significant:
            save_alert_state(updated_state)
        print(f"[NOTIFY] channels={sent_channels or ['none_configured']}")
    else:
        print("[NOTIFY] No new >=5% drop alert; skipped external push.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
