# -*- coding: utf-8 -*-
"""
2027년 1월 겨울 여행 플래너 대시보드 생성기 (docs/index.html)
- 입력:
  1) primary_data/config.json
  2) primary_data/price_history.csv (utf-8-sig)
  3) secondary_data/matching_channels.json
- 출력:
  - docs/index.html (GitHub Pages & 로컬 브라우저 100% 호환 단일 파일)
- 보안 게이트:
  - 개인정보 패턴(이메일/계좌/전화번호/주민번호/.pii_blocklist) 검출 시 빌드 중단
"""

from __future__ import annotations

import datetime as dt
import html
import importlib
import json
import re
import sys
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "primary_data" / "config.json"
HISTORY_PATH = ROOT / "primary_data" / "price_history.csv"
MATCHING_PATH = ROOT / "secondary_data" / "matching_channels.json"
PII_BLOCKLIST_PATH = ROOT / ".pii_blocklist"
OUT_HTML = ROOT / "docs" / "index.html"

sys.path.insert(0, str(Path(__file__).resolve().parent))
tm = importlib.import_module("01_travel_monitor")

# 범용 개인정보 유출 방지 금지 패턴 (평문 PII 미포함: 이메일/한국·국제·일본 전화번호/주민번호)
FORBIDDEN_PATTERNS = [
    r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
    r"(?<!\d)(?:\+?82[\s.-]?0?1[016789]|01[016789])[\s.-]?\d{3,4}[\s.-]?\d{4}(?!\d)",
    r"(?<!\d)(?:\+?81[\s.-]?0?[789]0|0[789]0)[\s.-]?\d{4}[\s.-]?\d{4}(?!\d)",
    r"(?<!\d)\d{6}[\s-]?[1-4]\d{6}(?!\d)",
]
# 10~14자리 계좌번호 탐지용 (href 및 URL 숫자 ID 오탐 제외 후 검사)
ACCOUNT_DIGITS_RE = re.compile(r"(?<!\d)\d{10,14}(?!\d)")
# 하이픈·공백으로 구분된 10~14자리 계좌번호 탐지용 (YYYY-MM-DD 날짜 오탐 제외)
GROUPED_ACCOUNT_RE = re.compile(
    r"(?<!\d)(?!20\d{2}-)\d{2,6}[-\s]\d{2,6}[-\s]\d{2,6}(?:[-\s]\d{1,4})?(?!\d)"
)
URL_STRIP_RE = re.compile(r'href="[^"]*"|https?://[^\s"\'<>]+', flags=re.IGNORECASE)

CAT_LABELS = {
    "FLIGHT": "비행기",
    "FLIGHT_INTL": "국제선",
    "FLIGHT_DOM": "일본 국내선",
    "LODGING": "숙소",
    "KTX": "KTX 기차",
}

SAFE_TRIP_NAMES = {
    "gangneung_2027_01": "강릉 1박 2일 (1/11~12 · 3명)",
    "fukuoka_w1_2027_01": "후쿠오카 1주차 (1/21~24 · 2명)",
    "solo_w2_plan_a_fukuoka": "2주차 · 후쿠오카 남기 (1명)",
    "solo_w2_plan_b_tokyo": "2주차 · 도쿄 이동 (1명)",
    "solo_w2_plan_c_kansai": "2주차 · 오사카·교토 이동 (1명)",
}


def esc(val: object) -> str:
    return html.escape("" if val is None else str(val), quote=True)


def safe_url(val: object) -> str:
    url = ("" if val is None else str(val)).strip()
    if url.lower().startswith(("http://", "https://")):
        return url
    return ""


def load_pii_blocklist() -> List[str]:
    """로컬 .pii_blocklist 파일(Git 미추적)이 있으면 추가 차단 패턴으로 로드한다."""
    if not PII_BLOCKLIST_PATH.exists():
        return []
    patterns: List[str] = []
    for raw in PII_BLOCKLIST_PATH.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        patterns.append(re.escape(line))
    return patterns


def load_matching_data() -> dict:
    if not MATCHING_PATH.exists():
        return {
            "updated_at": "",
            "recommendation": {},
            "regions": {},
            "w2_comparison": [],
            "dm_templates": [],
            "checklist_dec28": [],
        }
    return json.loads(MATCHING_PATH.read_text(encoding="utf-8"))


def format_korean_clock(now_dt: dt.datetime) -> tuple[str, str]:
    ampm = "오전" if now_dt.hour < 12 else "오후"
    hour12 = now_dt.hour % 12 or 12
    last_checked = f"{now_dt.month}월 {now_dt.day}일 {ampm} {hour12}시 {now_dt.minute:02d}분"
    hm = (now_dt.hour, now_dt.minute)
    if hm < (8, 30):
        next_check = "오늘 아침 8:30"
    elif hm < (20, 30):
        next_check = "오늘 저녁 8:30"
    else:
        next_check = "내일 아침 8:30"
    return last_checked, next_check


def build_trend_series(rows: List[dict], config: dict) -> Dict[str, List[dict]]:
    """(trip_id|category)별 날짜(YYYY-MM-DD) 최저가 시계열 생성."""
    trip_map = {t["id"]: t for t in config.get("trips", [])}
    buckets: Dict[str, Dict[str, int]] = {}
    for r in rows:
        tid = (r.get("trip_id") or "").strip()
        cat = (r.get("category") or "").strip()
        price = tm.parse_price_krw(r.get("price_krw"))
        if not tid or not cat or price is None:
            continue
        if not tm.is_price_in_bounds(cat, price, trip_map.get(tid)):
            continue
        day = (r.get("timestamp_kst") or "")[:10]
        if not day:
            continue
        key = f"{tid}::{cat}"
        prev = buckets.setdefault(key, {}).get(day)
        if prev is None or price < prev:
            buckets[key][day] = price

    series: Dict[str, List[dict]] = {}
    for key, day_map in buckets.items():
        series[key] = [{"day": d, "price": p} for d, p in sorted(day_map.items())]
    return series


def render_sparkline_svg(points: List[dict]) -> str:
    if not points:
        return '<span class="muted">기록 준비 중</span>'
    w, h, pad = 128, 36, 6
    prices = [p["price"] for p in points]
    lo, hi = min(prices), max(prices)
    span = max(hi - lo, 1)

    coords = []
    n = len(points)
    for i, pt in enumerate(points):
        x = pad + (w - 2 * pad) * (i / max(n - 1, 1)) if n > 1 else w / 2
        y = h - pad - ((pt["price"] - lo) / span) * (h - 2 * pad) if hi != lo else h / 2
        coords.append((round(x, 1), round(y, 1), pt["day"], pt["price"]))

    stroke = "#16a34a" if n > 1 and prices[-1] < prices[0] else "#2563eb"
    poly = " ".join(f"{x},{y}" for x, y, _, _ in coords)
    circles = "".join(
        f'<circle cx="{x}" cy="{y}" r="3.2" fill="{stroke}"><title>{esc(d)}: {p:,}원</title></circle>'
        for x, y, d, p in coords
    )
    line = f'<polyline fill="none" stroke="{stroke}" stroke-width="2.2" stroke-linecap="round" points="{poly}" />' if n > 1 else ""
    return f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" class="spark" aria-label="가격 흐름">{line}{circles}</svg>'


def privacy_check(html_text: str) -> None:
    hits = []
    all_patterns = FORBIDDEN_PATTERNS + load_pii_blocklist()
    for pat in all_patterns:
        if re.search(pat, html_text, flags=re.IGNORECASE):
            hits.append(pat)
    text_without_urls = URL_STRIP_RE.sub(" ", html_text)
    if ACCOUNT_DIGITS_RE.search(text_without_urls):
        hits.append("ACCOUNT_10_14_DIGITS")
    for m in GROUPED_ACCOUNT_RE.finditer(text_without_urls):
        digit_count = len(re.sub(r"\D", "", m.group(0)))
        if 10 <= digit_count <= 14:
            hits.append("GROUPED_ACCOUNT_10_14_DIGITS")
            break
    if hits:
        raise ValueError(f"Privacy check failed! Forbidden patterns detected in HTML: {hits}")


def render_channel_cards(channels: List[dict], region_key: str = "", enable_filter: bool = False) -> str:
    if not channels:
        return '<p class="muted">아직 등록된 장소가 없어요.</p>'
    cards = []
    for ch in channels:
        tags = ch.get("tags", [])
        age_ok_19 = ch.get("friend_19_ok", False)
        no_jp_phone = ch.get("no_jp_phone_ok", True)
        effective_region = region_key or ch.get("region", "")
        name_text = str(ch.get("name", ""))
        is_caution = ("주의" in name_text) or ("제외" in name_text) or ("불가" in name_text)

        badge_html = []
        if is_caution:
            badge_html.append('<span class="pill red">참고 · 제외</span>')
        elif age_ok_19:
            badge_html.append('<span class="pill green">친구(19세) 같이 가능</span>')
        elif effective_region != "gangneung":
            badge_html.append('<span class="pill purple">나 혼자만 가능</span>')

        if no_jp_phone and not is_caution:
            badge_html.append('<span class="pill blue">한국에서 미리 예약</span>')
        elif not no_jp_phone:
            badge_html.append('<span class="pill red">일본 번호 · 앱 필요</span>')

        for t in tags[:3]:
            t_str = str(t)
            cls = "red" if any(k in t_str for k in ("제외", "불가", "긴급", "배제", "마감")) else "gray"
            badge_html.append(f'<span class="pill {cls}">{esc(t_str)}</span>')

        url = safe_url(ch.get("url", ""))
        link_btn = (
            f'<a class="btn-outline" href="{esc(url)}" target="_blank" rel="noopener noreferrer">사이트 열기 ↗</a>'
            if url
            else ""
        )
        handle = ch.get("handle", "")
        handle_html = f'<div class="handle">{esc(handle)}</div>' if handle else ""
        data_attrs = (
            f'data-friend19="{"1" if age_ok_19 else "0"}" data-nojp="{"1" if no_jp_phone else "0"}"'
            if enable_filter
            else ""
        )
        card_cls = "card channel-card caution-card" if is_caution else "card channel-card"
        cards.append(
            f"""
            <article class="{card_cls}" {data_attrs}>
              <div class="card-top">
                <div>
                  <h4>{esc(name_text)}</h4>
                  {handle_html}
                </div>
              </div>
              <div class="pill-row">{"".join(badge_html)}</div>
              <div class="info-list">
                <div><span class="info-k">언제</span><span>{esc(ch.get("schedule", ""))}</span></div>
                <div><span class="info-k">어디</span><span>{esc(ch.get("location", ""))}</span></div>
                <div><span class="info-k">비용·조건</span><span>{esc(ch.get("cost_and_rule", ""))}</span></div>
              </div>
              <p class="desc">{esc(ch.get("summary", ""))}</p>
              <div class="card-foot">
                <span class="source">{esc(ch.get("source", ""))}</span>
                {link_btn}
              </div>
            </article>
            """
        )
    return "\n".join(cards)


def build_dynamic_update_logs(
    rows: List[dict],
    summary: Dict[tuple, dict],
    alerts: List[dict],
) -> List[tuple[str, str, str]]:
    """price_history.csv의 최신 날짜별 수집 건수 및 주요 최저가 변동을 최대 4줄 쉬운 한국어로 요약한다."""
    logs: List[tuple[str, str, str]] = []

    # 1) 날짜별 수집 건수 집계
    day_counts: Dict[str, int] = {}
    for r in rows:
        day = (r.get("timestamp_kst") or "").strip()[:10]
        if len(day) == 10:
            day_counts[day] = day_counts.get(day, 0) + 1

    sorted_days = sorted(day_counts.keys(), reverse=True)
    latest_day = sorted_days[0] if sorted_days else ""
    latest_mmdd = f"{int(latest_day[5:7])}/{int(latest_day[8:10])}" if len(latest_day) == 10 else "최근"

    # 2) 최신 하락·신저가 항목 우선 반영 (최대 2줄)
    for a in alerts[:2]:
        tid = a.get("trip_id", "")
        tname = SAFE_TRIP_NAMES.get(tid, tid).split(" (")[0]
        cat_ko = CAT_LABELS.get(a.get("category", ""), a.get("category", ""))
        new_min = int(a.get("new_min_krw", 0))
        prev_min = int(a.get("prev_min_krw", 0))
        diff = prev_min - new_min
        if diff > 0:
            msg = f"{tname} {cat_ko} {new_min:,}원으로 직전보다 {diff:,}원 내려감"
        else:
            msg = f"{tname} {cat_ko} {new_min:,}원 최저가 갱신"
        logs.append((latest_mmdd, "green", msg))

    # 3) 직전 대비 상승 또는 변동 대표 항목 1줄
    if len(logs) < 3:
        movers = []
        for (tid, cat), info in summary.items():
            pct = info.get("pct_change_vs_prior_min")
            if isinstance(pct, (int, float)) and pct > 0:
                movers.append((pct, tid, cat, info["latest_min_krw"]))
        movers.sort(reverse=True)
        if movers:
            pct, tid, cat, latest_min = movers[0]
            tname = SAFE_TRIP_NAMES.get(tid, tid).split(" (")[0]
            cat_ko = CAT_LABELS.get(cat, cat)
            logs.append((latest_mmdd, "red", f"{tname} {cat_ko} {latest_min:,}원으로 직전보다 {pct:.1f}% 올라감"))

    # 4) 최신 날짜별 수집 완료 내역 (남은 슬롯 채워 최대 4줄)
    for day in sorted_days:
        if len(logs) >= 4:
            break
        mmdd = f"{int(day[5:7])}/{int(day[8:10])}"
        cnt = day_counts[day]
        logs.append((mmdd, "blue", f"강릉 · 후쿠오카 · 2주차 가격 {cnt}건 확인 완료"))

    if not logs:
        logs.append(("안내", "gray", "아직 모아둔 가격 기록이 없어요. 곧 첫 확인을 시작해요."))

    return logs[:4]


def build_html() -> str:
    config = tm.load_config(CONFIG_PATH)
    rows = tm.load_history(HISTORY_PATH)
    alerts, summary, _diag = tm.evaluate_trends(
        rows, config, drop_pct=float(config.get("alert_threshold_drop_pct", 5.0))
    )
    series = build_trend_series(rows, config)
    matching = load_matching_data()
    last_checked_str, next_check_str = format_korean_clock(tm.now_kst())

    # 가격 비교표 행 생성
    price_rows_html = []
    for (tid, cat), info in sorted(summary.items()):
        key = f"{tid}::{cat}"
        pts = series.get(key, [])
        spark = render_sparkline_svg(pts)
        pct = info["pct_change_vs_prior_min"]
        if pct is None:
            pct_str = '<span class="pill gray">첫 기록</span>'
        elif pct < 0:
            pct_str = f'<span class="pill green">{abs(pct):.1f}% 내려감 ↓</span>'
        elif pct > 0:
            pct_str = f'<span class="pill red">{pct:.1f}% 올라감 ↑</span>'
        else:
            pct_str = '<span class="pill gray">변동 없음</span>'

        best_item = info["latest_min_item"]
        best_url = safe_url(best_item.get("url", ""))
        best_label = esc(f"{best_item.get('platform', '')} · {best_item.get('item_name', '')}")
        item_cell = (
            f'<a class="item-link" href="{esc(best_url)}" target="_blank" rel="noopener noreferrer">{best_label} ↗</a>'
            if best_url
            else best_label
        )
        cat_ko = CAT_LABELS.get(cat, cat)
        price_rows_html.append(
            f"""
            <tr>
              <td><strong>{esc(SAFE_TRIP_NAMES.get(tid, tid))}</strong></td>
              <td><span class="cat-chip">{esc(cat_ko)}</span></td>
              <td class="num price-big">{info['latest_min_krw']:,}원</td>
              <td class="num muted">{info['all_time_min_krw']:,}원</td>
              <td>{pct_str}</td>
              <td>{spark}</td>
              <td class="small">{item_cell}</td>
            </tr>
            """
        )

    if not price_rows_html:
        price_rows_html.append(
            '<tr><td colspan="7" class="muted empty-cell">아직 모아둔 가격 기록이 없어요.</td></tr>'
        )

    # 가격 내려감 강조 카드 (alerts 반영)
    alert_banner_html = ""
    if alerts:
        alert_items_html = []
        for a in alerts:
            tid = a.get("trip_id", "")
            a_name = SAFE_TRIP_NAMES.get(tid, tid)
            cat_ko = CAT_LABELS.get(a.get("category", ""), a.get("category", ""))
            new_min = int(a.get("new_min_krw", 0))
            prev_min = int(a.get("prev_min_krw", 0))
            diff = prev_min - new_min
            pct = a.get("pct_change")
            pct_txt = f"{abs(pct):.1f}% 내려감" if isinstance(pct, (int, float)) and pct < 0 else ""
            reason_tag = "크게 내려감" if a.get("is_significant") else "가장 저렴해짐"
            item_obj = a.get("item") or {}
            item_desc = " · ".join(
                p for p in [item_obj.get("platform", ""), item_obj.get("item_name", "")] if p
            )
            diff_txt = f"어제({prev_min:,}원)보다 {diff:,}원 저렴" if prev_min and diff > 0 else ""
            detail_parts = [p for p in [diff_txt, pct_txt, reason_tag, item_desc] if p]
            alert_items_html.append(
                f'<li><span class="pill green">더 싸졌어요</span> '
                f'<strong>{esc(a_name)} {esc(cat_ko)}</strong> · '
                f'<span class="alert-price">{new_min:,}원</span> '
                f'<span class="muted">({esc(" · ".join(detail_parts))})</span></li>'
            )
        alert_banner_html = f"""
    <section class="drop-banner">
      <div class="drop-title">방금 가격이 내려간 항목 ({len(alerts)}건)</div>
      <ul class="drop-list">{"".join(alert_items_html)}</ul>
    </section>
"""

    # 최근 바뀐 소식 (price_history.csv 기반 최대 4줄 동적 생성)
    update_logs = build_dynamic_update_logs(rows, summary, alerts)
    update_log_html = "".join(
        f'<li><span class="pill {cls}">{esc(day)}</span><span>{esc(msg)}</span></li>'
        for day, cls, msg in update_logs
    )

    # 체크리스트 HTML (진행률 바 연동)
    checklist_items = matching.get("checklist_dec28", [])
    checklist_total = len(checklist_items)
    checklist_html = []
    for idx, item in enumerate(checklist_items):
        cid = f"chk_{idx}"
        tag_str = str(item.get("tag", ""))
        is_urgent = ("긴급" in tag_str) or ("마감" in tag_str)
        tag_cls = "red" if is_urgent else "blue"
        row_cls = "chk-row urgent-row" if is_urgent else "chk-row"
        checklist_html.append(
            f"""
            <label class="{row_cls}" for="{cid}">
              <input type="checkbox" id="{cid}" data-key="{cid}" />
              <span class="chk-body"><span class="pill {tag_cls}">{esc(tag_str)}</span> <span class="chk-text">{esc(item.get("text", ""))}</span></span>
            </label>
            """
        )

    # 2주차 3개 지역 한눈에 비교 카드
    w2_comp = matching.get("w2_comparison", [])
    w2_cards_html = []
    for idx, c in enumerate(w2_comp):
        highlight = "w2-card top-pick" if idx == 0 else "w2-card"
        rank_badge = (
            '<span class="pill green">모임 제일 많음</span>'
            if idx == 0
            else ('<span class="pill blue">약속 생기면 1순위</span>' if idx == 2 else '<span class="pill gray">대안 후보</span>')
        )
        w2_cards_html.append(
            f"""
            <article class="{highlight}">
              <div class="w2-head">
                <h4>{esc(c.get("region", ""))}</h4>
                {rank_badge}
              </div>
              <div class="info-list">
                <div><span class="info-k">평일 모임</span><span>{esc(c.get("weekday_events", ""))}</span></div>
                <div><span class="info-k">주말 모임</span><span>{esc(c.get("weekend_events", ""))}</span></div>
                <div><span class="info-k">예약 편함</span><span>{esc(c.get("no_app_difficulty", ""))}</span></div>
                <div><span class="info-k">예상 비용</span><strong>{esc(c.get("est_cost_krw", ""))}</strong></div>
              </div>
              <div class="verdict-box">{esc(c.get("verdict", ""))}</div>
            </article>
            """
        )
    if not w2_cards_html:
        w2_cards_html.append('<p class="muted">2주차 비교 정보가 아직 등록되지 않았어요.</p>')

    # 복붙 메시지 (카톡/DM 말풍선 카드)
    dm_cards = []
    for idx, tpl in enumerate(matching.get("dm_templates", [])):
        tid = f"dm_text_{idx}"
        dm_cards.append(
            f"""
            <article class="card dm-card">
              <div class="dm-head">
                <div>
                  <h4>{esc(tpl.get("title", ""))}</h4>
                  <div class="handle">보낼 곳: {esc(tpl.get("target", ""))}</div>
                </div>
                <button class="btn-primary" onclick="copyText('{tid}', this)">복사하기</button>
              </div>
              <div class="bubble-wrap">
                <pre id="{tid}" class="dm-bubble">{esc(tpl.get("body", ""))}</pre>
              </div>
            </article>
            """
        )

    rec = matching.get("recommendation", {})
    regions = matching.get("regions", {})

    html_doc = f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>2027년 1월 겨울 여행 플래너 · 강릉 · 후쿠오카 · 도쿄</title>
  <style>
    :root {{
      --bg: #f8fafc;
      --card: #ffffff;
      --card-soft: #f1f5f9;
      --text: #0f172a;
      --muted: #64748b;
      --border: #e2e8f0;
      --shadow: 0 2px 12px rgba(15, 23, 42, 0.06);
      --blue: #2563eb;
      --blue-bg: #dbeafe;
      --blue-tx: #1d4ed8;
      --green: #16a34a;
      --green-bg: #dcfce7;
      --green-tx: #15803d;
      --red: #dc2626;
      --red-bg: #fee2e2;
      --red-tx: #b91c1c;
      --purple-bg: #ede9fe;
      --purple-tx: #6d28d9;
      --gray-bg: #f1f5f9;
      --gray-tx: #475569;
      --bubble-bg: #fef08a;
      --bubble-tx: #1e293b;
    }}
    [data-theme="dark"] {{
      --bg: #0b1220;
      --card: #162033;
      --card-soft: #0f172a;
      --text: #f1f5f9;
      --muted: #94a3b8;
      --border: #293548;
      --shadow: 0 4px 18px rgba(0, 0, 0, 0.35);
      --blue: #38bdf8;
      --blue-bg: rgba(56, 189, 248, 0.16);
      --blue-tx: #7dd3fc;
      --green: #22c55e;
      --green-bg: rgba(34, 197, 94, 0.16);
      --green-tx: #86efac;
      --red: #f87171;
      --red-bg: rgba(248, 113, 113, 0.16);
      --red-tx: #fca5a5;
      --purple-bg: rgba(167, 139, 250, 0.18);
      --purple-tx: #ddd6fe;
      --gray-bg: #1e293b;
      --gray-tx: #cbd5e1;
      --bubble-bg: #1e293b;
      --bubble-tx: #f1f5f9;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: "Pretendard", "Apple SD Gothic Neo", "Malgun Gothic", -apple-system, BlinkMacSystemFont, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.6;
      -webkit-font-smoothing: antialiased;
    }}
    .wrap {{ max-width: 1080px; margin: 0 auto; padding: 0 16px; }}
    header {{
      background: var(--card);
      border-bottom: 1px solid var(--border);
      padding: 20px 0 16px;
    }}
    .head-row {{
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 12px;
      flex-wrap: wrap;
    }}
    h1 {{
      margin: 0 0 4px;
      font-size: 1.5rem;
      font-weight: 800;
      letter-spacing: -0.02em;
    }}
    .subtitle {{ margin: 0; color: var(--muted); font-size: 0.92rem; }}
    .theme-btn {{
      background: var(--card-soft);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 999px;
      padding: 8px 14px;
      font-size: 0.84rem;
      font-weight: 600;
      cursor: pointer;
    }}
    .theme-btn:hover {{ border-color: var(--blue); }}

    .live-bar {{
      margin: 16px 0 14px;
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 16px;
      box-shadow: var(--shadow);
      padding: 14px 18px;
    }}
    .live-status {{
      display: flex;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
      font-size: 0.88rem;
      font-weight: 600;
      margin-bottom: 10px;
    }}
    .live-dot {{
      width: 9px;
      height: 9px;
      border-radius: 50%;
      background: var(--green);
      box-shadow: 0 0 0 4px var(--green-bg);
      flex-shrink: 0;
    }}
    .update-list {{
      list-style: none;
      margin: 0;
      padding: 10px 0 0;
      border-top: 1px solid var(--border);
      display: flex;
      flex-direction: column;
      gap: 7px;
      font-size: 0.88rem;
    }}
    .update-list li {{ display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; }}

    .status-banner {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 16px;
      box-shadow: var(--shadow);
      padding: 14px 18px;
      margin-bottom: 14px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      flex-wrap: wrap;
    }}
    .status-group {{
      display: flex;
      align-items: center;
      gap: 6px;
      flex-wrap: wrap;
      font-size: 0.86rem;
    }}
    .status-title {{ font-weight: 800; margin-right: 4px; }}
    .drop-banner {{
      background: var(--green-bg);
      border: 1px solid var(--green);
      border-radius: 16px;
      padding: 14px 18px;
      margin-bottom: 14px;
    }}
    .drop-title {{ font-weight: 800; color: var(--green-tx); margin-bottom: 6px; font-size: 0.95rem; }}
    .drop-list {{ list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; font-size: 0.9rem; }}
    .alert-price {{ font-weight: 800; font-size: 1rem; color: var(--green-tx); }}

    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
      gap: 12px;
      margin-bottom: 18px;
    }}
    .kpi {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 16px;
      box-shadow: var(--shadow);
      padding: 16px 18px;
    }}
    .kpi .k-label {{ font-size: 0.83rem; color: var(--muted); font-weight: 600; }}
    .kpi .k-val {{
      font-size: 1.28rem;
      font-weight: 800;
      letter-spacing: -0.02em;
      margin: 6px 0 4px;
      color: var(--text);
    }}
    .kpi .k-note {{ font-size: 0.82rem; color: var(--muted); }}

    .tabs-wrap {{
      position: sticky;
      top: 0;
      z-index: 20;
      background: var(--bg);
      padding: 8px 0 12px;
      margin-bottom: 8px;
    }}
    .tabs {{
      display: flex;
      gap: 8px;
      overflow-x: auto;
      scrollbar-width: none;
      padding-bottom: 2px;
    }}
    .tabs::-webkit-scrollbar {{ display: none; }}
    .tab-btn {{
      flex: 0 0 auto;
      background: var(--card);
      color: var(--muted);
      border: 1px solid var(--border);
      border-radius: 999px;
      padding: 10px 16px;
      cursor: pointer;
      font-size: 0.9rem;
      font-weight: 700;
      white-space: nowrap;
      transition: all 0.15s ease;
    }}
    .tab-btn:hover {{ color: var(--text); border-color: var(--blue); }}
    .tab-btn.active {{
      background: var(--blue);
      color: #ffffff;
      border-color: var(--blue);
      box-shadow: 0 4px 12px rgba(37, 99, 235, 0.25);
    }}
    .tab-pane {{ display: none; }}
    .tab-pane.active {{ display: block; }}

    .section-card {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 16px;
      box-shadow: var(--shadow);
      padding: 20px;
      margin-bottom: 16px;
    }}
    .section-head {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 10px;
      flex-wrap: wrap;
      margin-bottom: 12px;
    }}
    .section-card h3 {{ margin: 0; font-size: 1.12rem; font-weight: 800; letter-spacing: -0.01em; }}
    .section-sub {{ margin: 4px 0 14px; font-size: 0.88rem; color: var(--muted); }}

    .progress-box {{ display: flex; align-items: center; gap: 10px; min-width: 190px; }}
    .progress-track {{
      flex: 1;
      height: 8px;
      background: var(--card-soft);
      border-radius: 999px;
      overflow: hidden;
      min-width: 110px;
    }}
    .progress-fill {{
      height: 100%;
      width: 0%;
      background: var(--green);
      border-radius: 999px;
      transition: width 0.2s ease;
    }}
    .progress-txt {{ font-size: 0.84rem; font-weight: 700; color: var(--green-tx); white-space: nowrap; }}

    .chk-row {{
      display: flex;
      align-items: flex-start;
      gap: 12px;
      padding: 12px 14px;
      border-radius: 12px;
      background: var(--card-soft);
      border: 1px solid transparent;
      margin-bottom: 8px;
      cursor: pointer;
      font-size: 0.92rem;
    }}
    .chk-row.urgent-row {{
      background: var(--red-bg);
      border-color: var(--red);
    }}
    .chk-row input {{ margin-top: 4px; width: 17px; height: 17px; accent-color: var(--blue); flex-shrink: 0; }}
    .chk-row.done .chk-text {{ text-decoration: line-through; color: var(--muted); }}

    .table-wrap {{ overflow-x: auto; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.9rem; }}
    th, td {{ padding: 12px 10px; border-bottom: 1px solid var(--border); text-align: left; vertical-align: middle; }}
    th {{ color: var(--muted); font-size: 0.82rem; font-weight: 700; white-space: nowrap; }}
    td.num {{ text-align: right; white-space: nowrap; }}
    td.price-big {{ font-size: 1.08rem; font-weight: 800; color: var(--text); }}
    td.small {{ font-size: 0.84rem; min-width: 210px; }}
    .empty-cell {{ text-align: center; padding: 24px; }}
    .cat-chip {{
      display: inline-block;
      padding: 3px 9px;
      border-radius: 8px;
      background: var(--card-soft);
      color: var(--text);
      font-size: 0.8rem;
      font-weight: 700;
      white-space: nowrap;
    }}
    a.item-link {{ color: var(--blue); text-decoration: none; font-weight: 600; }}
    a.item-link:hover {{ text-decoration: underline; }}

    .pill {{
      display: inline-block;
      padding: 3px 9px;
      border-radius: 999px;
      font-size: 0.76rem;
      font-weight: 700;
      line-height: 1.35;
      white-space: nowrap;
    }}
    .pill.green {{ background: var(--green-bg); color: var(--green-tx); }}
    .pill.red {{ background: var(--red-bg); color: var(--red-tx); }}
    .pill.blue {{ background: var(--blue-bg); color: var(--blue-tx); }}
    .pill.purple {{ background: var(--purple-bg); color: var(--purple-tx); }}
    .pill.gray {{ background: var(--gray-bg); color: var(--gray-tx); }}

    .timeline {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
      gap: 10px;
      margin-bottom: 16px;
    }}
    .tl-step {{
      background: var(--card-soft);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 14px;
    }}
    .tl-time {{ font-size: 0.78rem; font-weight: 800; color: var(--blue-tx); margin-bottom: 4px; }}
    .tl-title {{ font-size: 0.95rem; font-weight: 800; margin-bottom: 4px; }}
    .tl-desc {{ font-size: 0.84rem; color: var(--muted); }}

    .filter-bar {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 14px; }}
    .filter-btn {{
      background: var(--card-soft);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 999px;
      padding: 7px 14px;
      font-size: 0.84rem;
      font-weight: 700;
      cursor: pointer;
    }}
    .filter-btn.active {{ background: var(--text); color: var(--card); border-color: var(--text); }}

    .card-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 14px; }}
    .card {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 16px;
      box-shadow: var(--shadow);
      padding: 16px;
      display: flex;
      flex-direction: column;
      gap: 10px;
    }}
    .caution-card {{ border-style: dashed; opacity: 0.92; }}
    .card h4 {{ margin: 0; font-size: 1rem; font-weight: 800; line-height: 1.4; }}
    .handle {{ font-size: 0.82rem; color: var(--blue); font-weight: 600; margin-top: 2px; }}
    .pill-row {{ display: flex; flex-wrap: wrap; gap: 5px; }}
    .info-list {{
      display: flex;
      flex-direction: column;
      gap: 5px;
      font-size: 0.85rem;
      background: var(--card-soft);
      border-radius: 12px;
      padding: 10px 12px;
    }}
    .info-list > div {{ display: flex; gap: 8px; }}
    .info-k {{ color: var(--muted); font-weight: 700; min-width: 62px; flex-shrink: 0; }}
    .desc {{ margin: 0; font-size: 0.88rem; color: var(--text); }}
    .card-foot {{
      margin-top: auto;
      padding-top: 8px;
      border-top: 1px solid var(--border);
      display: flex;
      justify-content: space-between;
      align-items: center;
      font-size: 0.8rem;
      color: var(--muted);
    }}
    .btn-outline {{
      background: var(--card-soft);
      color: var(--blue-tx);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 6px 12px;
      font-size: 0.82rem;
      font-weight: 700;
      text-decoration: none;
    }}
    .btn-outline:hover {{ border-color: var(--blue); text-decoration: none; }}
    .btn-primary {{
      background: var(--blue);
      color: #ffffff;
      border: none;
      border-radius: 10px;
      padding: 7px 13px;
      font-size: 0.82rem;
      font-weight: 700;
      cursor: pointer;
      white-space: nowrap;
    }}
    .btn-primary:hover {{ opacity: 0.92; }}

    .w2-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(290px, 1fr)); gap: 14px; }}
    .w2-card {{
      background: var(--card-soft);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 16px;
      display: flex;
      flex-direction: column;
      gap: 10px;
    }}
    .w2-card.top-pick {{ background: var(--card); border: 2px solid var(--green); box-shadow: var(--shadow); }}
    .w2-head {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }}
    .w2-head h4 {{ margin: 0; font-size: 1rem; font-weight: 800; }}
    .verdict-box {{
      margin-top: auto;
      padding: 10px 12px;
      border-radius: 10px;
      background: var(--blue-bg);
      color: var(--blue-tx);
      font-size: 0.85rem;
      font-weight: 700;
    }}

    .rec-banner {{
      background: var(--blue-bg);
      border: 1px solid var(--blue);
      border-radius: 16px;
      padding: 16px 18px;
      margin-bottom: 16px;
    }}
    .rec-banner h3 {{ margin: 0 0 6px; font-size: 1.06rem; color: var(--blue-tx); }}
    .rec-banner p {{ margin: 0; font-size: 0.9rem; }}

    .dm-head {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; }}
    .bubble-wrap {{ display: flex; flex-direction: column; }}
    .dm-bubble {{
      margin: 0;
      white-space: pre-wrap;
      font-family: inherit;
      font-size: 0.88rem;
      line-height: 1.6;
      background: var(--bubble-bg);
      color: var(--bubble-tx);
      border-radius: 16px 16px 16px 4px;
      padding: 14px 16px;
      border: 1px solid var(--border);
    }}

    .toast {{
      position: fixed;
      left: 50%;
      bottom: 24px;
      transform: translateX(-50%) translateY(20px);
      background: #0f172a;
      color: #ffffff;
      padding: 11px 18px;
      border-radius: 999px;
      font-size: 0.88rem;
      font-weight: 700;
      opacity: 0;
      pointer-events: none;
      transition: all 0.2s ease;
      z-index: 100;
      box-shadow: 0 8px 24px rgba(0, 0, 0, 0.25);
    }}
    .toast.show {{ opacity: 1; transform: translateX(-50%) translateY(0); }}
    .muted {{ color: var(--muted); }}
    footer {{ text-align: center; color: var(--muted); font-size: 0.82rem; padding: 24px 0 44px; }}
  </style>
</head>
<body>
  <header>
    <div class="wrap">
      <div class="head-row">
        <div>
          <h1>2027년 1월 겨울 여행 플래너</h1>
          <p class="subtitle">강릉 먼저 갔다 후쿠오카, 그다음 2주차 선택까지 한 번에 정리</p>
        </div>
        <button id="theme-toggle" class="theme-btn" onclick="toggleTheme()">다크 모드</button>
      </div>
    </div>
  </header>

  <main class="wrap">
    <section class="live-bar">
      <div class="live-status">
        <span class="live-dot" aria-hidden="true"></span>
        <span>마지막 확인: {esc(last_checked_str)} · 다음 확인: {esc(next_check_str)}</span>
        <span class="pill gray">매일 아침 8:30 · 저녁 8:30 자동 확인</span>
      </div>
      <ul class="update-list">
        {update_log_html}
      </ul>
    </section>

    <section class="status-banner">
      <div class="status-group">
        <span class="status-title">확정 · 예약 현황</span>
        <span class="pill green">강릉 KTX · 에메랄드 · 20:00 불멍 확정</span>
        <span class="pill green">트리니티 · 파라타 항공 발권 완료</span>
        <span class="pill green">도쿄 나카이역 확정</span>
        <span class="pill blue">후쿠오카 jkhouse10 승인대기</span>
        <span class="pill green">네시건(1/21) 확정</span>
        <span class="pill blue">URI(1/23) 대기 · 상우상(1/23) 신청</span>
      </div>
      <a class="btn-primary" style="text-decoration:none" href="https://docs.google.com/document/d/1so4viQV6tJ-OByTYFjlKVY9OakBjU2Ur-U_SH7FwUQs/edit" target="_blank" rel="noopener noreferrer">패키지 시간표 (Google Docs) ↗</a>
    </section>

{alert_banner_html}

    <section class="kpi-grid">
      <div class="kpi">
        <div class="k-label">강릉 1박 2일 (1/11~12 · 3명)</div>
        <div class="k-val">{esc(rec.get("kpi_gangneung", "KTX 11.6~16.6만 + 숙소 8.3~12.1만"))}</div>
        <div class="k-note">청소년 드림 할인 가능 · 07년생 전원 성인 입장</div>
      </div>
      <div class="kpi">
        <div class="k-label">후쿠오카 1주차 (1/21~24 · 2명)</div>
        <div class="k-val">{esc(rec.get("kpi_fukuoka_w1", "비행기 48.7~56.4만 + 숙소 32.6~40.8만"))}</div>
        <div class="k-note">1/21 저녁 7시 교류회 참석 → 오전 출발 필수</div>
      </div>
      <div class="kpi">
        <div class="k-label">2주차 추천 (1/25~2/1 · 혼자)</div>
        <div class="k-val">약속 생기면 후쿠오카 · 없으면 도쿄</div>
        <div class="k-note">{esc(rec.get("top_w2_reason", "2/1 월요일 귀국 시 비행기 5~8만원 절약"))}</div>
      </div>
    </section>

    <div class="tabs-wrap">
      <nav class="tabs" role="tablist">
        <button class="tab-btn active" onclick="openTab('tab-price', this)">내일(12/28) 할 일 &amp; 가격</button>
        <button class="tab-btn" onclick="openTab('tab-gangneung', this)">강릉 (1/11~12)</button>
        <button class="tab-btn" onclick="openTab('tab-fukuoka', this)">후쿠오카 (1/21~24)</button>
        <button class="tab-btn" onclick="openTab('tab-w2', this)">2주차 어디 갈까? (1/25~2/1)</button>
        <button class="tab-btn" onclick="openTab('tab-dm', this)">복붙 메시지</button>
      </nav>
    </div>

    <section id="tab-price" class="tab-pane active">
      <div class="section-card">
        <div class="section-head">
          <h3>내일(12/28) 예약 체크리스트</h3>
          <div class="progress-box">
            <div class="progress-track"><div id="chk-bar" class="progress-fill"></div></div>
            <span id="chk-count" class="progress-txt">0 / {checklist_total} 완료</span>
          </div>
        </div>
        <p class="section-sub">체크한 항목은 이 브라우저에 자동으로 남아요. 상세 일정은 <a class="item-link" href="https://docs.google.com/document/d/1so4viQV6tJ-OByTYFjlKVY9OakBjU2Ur-U_SH7FwUQs/edit" target="_blank" rel="noopener noreferrer">패키지 시간표 (Google Docs) ↗</a>에서 바로 볼 수 있어요.</p>
        {"".join(checklist_html)}
      </div>

      <div class="section-card">
        <div class="section-head">
          <h3>일정별 가격 비교표</h3>
          <span class="pill blue">클릭하면 예약 사이트로 이동</span>
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>일정</th>
                <th>종류</th>
                <th style="text-align:right">오늘 최저가</th>
                <th style="text-align:right">가장 쌌을 때</th>
                <th>어제와 비교</th>
                <th>가격 흐름</th>
                <th>최저가 상품</th>
              </tr>
            </thead>
            <tbody>
              {"".join(price_rows_html)}
            </tbody>
          </table>
        </div>
      </div>
    </section>

    <section id="tab-gangneung" class="tab-pane">
      <div class="section-card">
        <h3>강릉 1박 2일 타임라인 (1/11 월 ~ 1/12 화 · 3명)</h3>
        <p class="section-sub">2026년 1월 1일부터 07년생도 전원 성인이에요. 실물·모바일 신분증만 꼭 챙기세요.</p>
        <div class="timeline">
          <div class="tl-step">
            <div class="tl-time">1/11(월) 12:11 → 14:14</div>
            <div class="tl-title">서울역 KTX 확정</div>
            <div class="tl-desc">12:11 출발 · 14:14 강릉역 도착</div>
          </div>
          <div class="tl-step">
            <div class="tl-time">1/11(월) 15:00 체크인</div>
            <div class="tl-title">경포 에메랄드 호텔 확정</div>
            <div class="tl-desc">15:00 체크인 ~ 익일 12:00 체크아웃 · 바닷가 자유 산책</div>
          </div>
          <div class="tl-step">
            <div class="tl-time">1/11(월) 20:00~</div>
            <div class="tl-title">씨에스타 불멍 + 야화 혼술바</div>
            <div class="tl-desc">20:00 씨에스타 불멍 확정 → 야화 강문해변점(혼잡 시 대안)</div>
          </div>
          <div class="tl-step">
            <div class="tl-time">1/12(화) 16:45 귀국</div>
            <div class="tl-title">강릉역 KTX 귀가 확정</div>
            <div class="tl-desc">12:00 체크아웃 후 자유 관광 → 16:45 KTX 탑승</div>
          </div>
        </div>
        <div class="card-grid">
          {render_channel_cards(regions.get("gangneung", []), region_key="gangneung")}
        </div>
      </div>
    </section>

    <section id="tab-fukuoka" class="tab-pane">
      <div class="section-card">
        <h3>후쿠오카 1주차 (1/21 목 ~ 1/24 일)</h3>
        <p class="section-sub">일본에서는 만 19세 친구와 같이 갈 수 있는 곳과 나 혼자 가는 곳을 나눠서 움직여요.</p>
        <div class="filter-bar">
          <button class="filter-btn active" onclick="filterFukuoka('all', this)">전체</button>
          <button class="filter-btn" onclick="filterFukuoka('friend19', this)">친구(19세) 같이</button>
          <button class="filter-btn" onclick="filterFukuoka('solo', this)">나 혼자만</button>
          <button class="filter-btn" onclick="filterFukuoka('nojp', this)">한국에서 미리 예약</button>
        </div>
        <div class="card-grid" id="fukuoka-grid">
          {render_channel_cards(regions.get("fukuoka_w1", []), region_key="fukuoka_w1", enable_filter=True)}
        </div>
      </div>
    </section>

    <section id="tab-w2" class="tab-pane">
      <div class="rec-banner">
        <h3>2주차 결정 가이드: 1/23 밤~1/24 아침에 정하기</h3>
        <p>{esc(rec.get("detailed_verdict", ""))}</p>
      </div>

      <div class="section-card">
        <h3>도쿄 vs 오사카·교토 vs 후쿠오카 한눈에 비교</h3>
        <p class="section-sub">일본 번호나 복잡한 앱 없이 한국에서 미리 예약할 수 있는 모임 기준이에요.</p>
        <div class="w2-grid">
          {"".join(w2_cards_html)}
        </div>
      </div>

      <div class="section-card">
        <h3>도쿄 (신주쿠 · 시부야 · 다카다노바바)</h3>
        <div class="card-grid">{render_channel_cards(regions.get("tokyo_w2", []), region_key="tokyo_w2")}</div>
      </div>

      <div class="section-card">
        <h3>오사카 · 교토 (+ 나라 참고)</h3>
        <div class="card-grid">{render_channel_cards(regions.get("kansai_w2", []), region_key="kansai_w2")}</div>
      </div>

      <div class="section-card">
        <h3>후쿠오카 남기 (+ 사가 당일치기)</h3>
        <div class="card-grid">{render_channel_cards(regions.get("fukuoka_w2", []), region_key="fukuoka_w2")}</div>
      </div>
    </section>

    <section id="tab-dm" class="tab-pane">
      <div class="section-card">
        <h3>바로 복사해서 보내는 메시지</h3>
        <p class="section-sub">복사하기 버튼을 누른 뒤 카톡 · 인스타 DM · LINE에 그대로 붙여넣으세요.</p>
        <div class="card-grid">{"".join(dm_cards)}</div>
      </div>
    </section>
  </main>

  <footer>
    2027년 1월 겨울 여행 플래너 · 매일 아침 8:30 · 저녁 8:30 자동 확인
  </footer>

  <div id="toast" class="toast" role="status" aria-live="polite">메시지를 복사했어요!</div>

  <script>
    function applyTheme(theme) {{
      document.documentElement.setAttribute('data-theme', theme);
      const btn = document.getElementById('theme-toggle');
      if (btn) btn.innerText = theme === 'dark' ? '라이트 모드' : '다크 모드';
    }}
    function toggleTheme() {{
      const cur = document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
      const next = cur === 'dark' ? 'light' : 'dark';
      applyTheme(next);
      try {{ localStorage.setItem('travel_theme', next); }} catch (e) {{}}
    }}
    (function initTheme() {{
      let saved = 'light';
      try {{ saved = localStorage.getItem('travel_theme') || 'light'; }} catch (e) {{}}
      applyTheme(saved);
    }})();

    function openTab(id, btn) {{
      document.querySelectorAll('.tab-pane').forEach(p => p.classList.remove('active'));
      document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
      document.getElementById(id).classList.add('active');
      btn.classList.add('active');
    }}

    function filterFukuoka(mode, btn) {{
      document.querySelectorAll('#tab-fukuoka .filter-btn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      document.querySelectorAll('#fukuoka-grid .channel-card').forEach(card => {{
        const f19 = card.dataset.friend19 === '1';
        const nojp = card.dataset.nojp === '1';
        let show = true;
        if (mode === 'friend19') show = f19;
        else if (mode === 'solo') show = !f19;
        else if (mode === 'nojp') show = nojp;
        card.style.display = show ? '' : 'none';
      }});
    }}

    let toastTimer = null;
    function showToast(msg) {{
      const t = document.getElementById('toast');
      if (!t) return;
      t.innerText = msg;
      t.classList.add('show');
      clearTimeout(toastTimer);
      toastTimer = setTimeout(() => t.classList.remove('show'), 1800);
    }}

    function fallbackCopy(txt) {{
      const ta = document.createElement('textarea');
      ta.value = txt;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      let ok = false;
      try {{ ok = document.execCommand('copy'); }} catch (e) {{ ok = false; }}
      document.body.removeChild(ta);
      return ok;
    }}

    function markCopied(btn) {{
      const orig = btn.innerText;
      btn.innerText = '복사됨 ✓';
      showToast('메시지를 복사했어요!');
      setTimeout(() => btn.innerText = orig, 1400);
    }}

    function copyText(id, btn) {{
      const txt = document.getElementById(id).innerText;
      if (navigator.clipboard && navigator.clipboard.writeText) {{
        navigator.clipboard.writeText(txt).then(() => markCopied(btn)).catch(() => {{
          if (fallbackCopy(txt)) markCopied(btn);
        }});
      }} else {{
        if (fallbackCopy(txt)) markCopied(btn);
      }}
    }}

    function updateProgress() {{
      const boxes = document.querySelectorAll('.chk-row input[type="checkbox"]');
      const total = boxes.length;
      let done = 0;
      boxes.forEach(cb => {{
        const row = cb.closest('.chk-row');
        if (cb.checked) {{
          done += 1;
          if (row) row.classList.add('done');
        }} else {{
          if (row) row.classList.remove('done');
        }}
      }});
      const cntEl = document.getElementById('chk-count');
      const barEl = document.getElementById('chk-bar');
      if (cntEl) cntEl.innerText = done + ' / ' + total + ' 완료';
      if (barEl) barEl.style.width = total ? Math.round((done / total) * 100) + '%' : '0%';
    }}

    document.querySelectorAll('.chk-row input[type="checkbox"]').forEach(cb => {{
      const k = 'travel_dash_' + cb.dataset.key;
      try {{ cb.checked = localStorage.getItem(k) === '1'; }} catch (e) {{}}
      cb.addEventListener('change', () => {{
        try {{ localStorage.setItem(k, cb.checked ? '1' : '0'); }} catch (e) {{}}
        updateProgress();
      }});
    }});
    updateProgress();
  </script>
</body>
</html>
"""
    privacy_check(html_text=html_doc)
    return html_doc


def main() -> int:
    html_doc = build_html()
    tm.atomic_write_text(OUT_HTML, html_doc, encoding="utf-8")
    print(f"[OK] Dashboard built safely: {OUT_HTML} ({len(html_doc):,} chars, privacy check PASS)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
