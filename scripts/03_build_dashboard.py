# -*- coding: utf-8 -*-
"""
2027년 1월 여행 통합 대시보드 생성기 (docs/index.html)
- 입력:
  1) primary_data/config.json
  2) primary_data/price_history.csv (utf-8-sig)
  3) secondary_data/matching_channels.json
- 출력:
  - docs/index.html (GitHub Pages & 로컬 브라우저 100% 호환 단일 파일)
- 보안 게이트:
  - 실명, 계좌번호, 개인 전화번호 패턴 검출 시 빌드 중단 (공개 웹 배포 안전성 보장)
"""

from __future__ import annotations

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
        return '<span class="muted">데이터 없음</span>'
    w, h, pad = 160, 42, 6
    prices = [p["price"] for p in points]
    lo, hi = min(prices), max(prices)
    span = max(hi - lo, 1)

    coords = []
    n = len(points)
    for i, pt in enumerate(points):
        x = pad + (w - 2 * pad) * (i / max(n - 1, 1)) if n > 1 else w / 2
        y = h - pad - ((pt["price"] - lo) / span) * (h - 2 * pad) if hi != lo else h / 2
        coords.append((round(x, 1), round(y, 1), pt["day"], pt["price"]))

    poly = " ".join(f"{x},{y}" for x, y, _, _ in coords)
    circles = "".join(
        f'<circle cx="{x}" cy="{y}" r="3.2" fill="#38bdf8"><title>{esc(d)}: {p:,}원</title></circle>'
        for x, y, d, p in coords
    )
    line = f'<polyline fill="none" stroke="#38bdf8" stroke-width="2" points="{poly}" />' if n > 1 else ""
    return f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" class="spark">{line}{circles}</svg>'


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
        return '<p class="muted">수집된 채널이 없습니다.</p>'
    cards = []
    for ch in channels:
        tags = ch.get("tags", [])
        age_ok_19 = ch.get("friend_19_ok", False)
        no_jp_phone = ch.get("no_jp_phone_ok", True)
        effective_region = region_key or ch.get("region", "")
        badge_html = []
        if age_ok_19:
            badge_html.append('<span class="badge ok">동행(만19세) 가능</span>')
        elif effective_region != "gangneung":
            badge_html.append('<span class="badge solo">본인(만20세) 단독</span>')
        if no_jp_phone:
            badge_html.append('<span class="badge web">한국 사전예약/DM 가능</span>')
        else:
            badge_html.append('<span class="badge warn">현지번호/앱 확인 필요</span>')
        if ch.get("login_needed"):
            badge_html.append('<span class="badge info">로그인 확인 권장</span>')
        for t in tags:
            badge_html.append(f'<span class="badge">{esc(t)}</span>')

        url = safe_url(ch.get("url", ""))
        link_btn = (
            f'<a class="btn-link" href="{esc(url)}" target="_blank" rel="noopener noreferrer">바로 열기 ↗</a>'
            if url
            else ""
        )
        handle = ch.get("handle", "")
        handle_html = f'<span class="handle">{esc(handle)}</span>' if handle else ""
        data_attrs = (
            f'data-friend19="{"1" if age_ok_19 else "0"}" data-nojp="{"1" if no_jp_phone else "0"}"'
            if enable_filter
            else ""
        )
        cards.append(
            f"""
            <article class="card channel-card" {data_attrs}>
              <div class="card-head">
                <h4>{esc(ch.get("name", ""))} {handle_html}</h4>
                <div class="badges">{"".join(badge_html)}</div>
              </div>
              <p class="meta"><strong>일정/운영:</strong> {esc(ch.get("schedule", ""))} &nbsp;|&nbsp; <strong>위치:</strong> {esc(ch.get("location", ""))}</p>
              <p class="meta"><strong>비용/조건:</strong> {esc(ch.get("cost_and_rule", ""))}</p>
              <p class="desc">{esc(ch.get("summary", ""))}</p>
              <div class="card-foot">
                <span class="source">출처: {esc(ch.get("source", ""))}</span>
                {link_btn}
              </div>
            </article>
            """
        )
    return "\n".join(cards)


def build_html() -> str:
    config = tm.load_config(CONFIG_PATH)
    rows = tm.load_history(HISTORY_PATH)
    alerts, summary, diag = tm.evaluate_trends(rows, config, drop_pct=float(config.get("alert_threshold_drop_pct", 5.0)))
    series = build_trend_series(rows, config)
    matching = load_matching_data()
    now_str = tm.now_kst_str()

    # 익명화된 여행명 매핑
    safe_trip_names = {
        "gangneung_2027_01": "강릉 1박 2일 (1/11~12, 3명)",
        "fukuoka_w1_2027_01": "후쿠오카 1주차 (1/21~24, 2명)",
        "solo_w2_plan_a_fukuoka": "2주차 플랜 A: 후쿠오카+사가 (1명)",
        "solo_w2_plan_b_tokyo": "2주차 플랜 B: 도쿄 다구간 (1명)",
        "solo_w2_plan_c_kansai": "2주차 플랜 C: 간사이+나라 (1명)",
    }

    # 가격 추세 테이블 행 생성
    price_rows_html = []
    for (tid, cat), info in sorted(summary.items()):
        key = f"{tid}::{cat}"
        pts = series.get(key, [])
        spark = render_sparkline_svg(pts)
        pct = info["pct_change_vs_prior_min"]
        if pct is None:
            pct_str = '<span class="badge">기준가</span>'
        elif pct <= -5.0:
            pct_str = f'<span class="badge ok">{pct:+.1f}% ↓</span>'
        elif pct > 0:
            pct_str = f'<span class="badge warn">{pct:+.1f}% ↑</span>'
        else:
            pct_str = f'<span class="badge">{pct:+.1f}%</span>'

        best_item = info["latest_min_item"]
        best_url = safe_url(best_item.get("url", ""))
        best_label = esc(f"{best_item.get('platform', '')} · {best_item.get('item_name', '')}")
        item_cell = (
            f'<a href="{esc(best_url)}" target="_blank" rel="noopener noreferrer">{best_label}</a>'
            if best_url
            else best_label
        )
        price_rows_html.append(
            f"""
            <tr>
              <td><strong>{esc(safe_trip_names.get(tid, tid))}</strong></td>
              <td><code>{esc(cat)}</code></td>
              <td class="num"><strong>{info['latest_min_krw']:,}원</strong></td>
              <td class="num">{info['all_time_min_krw']:,}원</td>
              <td>{pct_str}</td>
              <td>{spark}</td>
              <td class="small">{item_cell}</td>
            </tr>
            """
        )

    if not price_rows_html:
        price_rows_html.append(
            '<tr><td colspan="7" class="muted" style="text-align:center;">수집된 가격 추세 데이터가 없습니다.</td></tr>'
        )

    # 하락/신저가 알림 배너 HTML
    alert_banner_html = ""
    if alerts:
        alert_items_html = []
        for a in alerts:
            tid = a.get("trip_id", "")
            a_name = safe_trip_names.get(tid, tid)
            new_min = int(a.get("new_min_krw", 0))
            prev_min = int(a.get("prev_min_krw", 0))
            pct = a.get("pct_change")
            pct_txt = f"{pct:+.1f}%" if isinstance(pct, (int, float)) else ""
            reason_tag = "급락 5% 이상" if a.get("is_significant") else "신저가 갱신"
            item_obj = a.get("item") or {}
            item_desc = " · ".join(
                p for p in [item_obj.get("platform", ""), item_obj.get("item_name", "")] if p
            )
            detail_parts = [p for p in [f"기존 {prev_min:,}원 대비 {pct_txt}".strip() if prev_min else "", reason_tag, item_desc] if p]
            alert_items_html.append(
                f"<li><strong>{esc(a_name)} [{esc(a.get('category', ''))}]</strong>: "
                f"{new_min:,}원 ({esc(' · '.join(detail_parts))})</li>"
            )
        alert_banner_html = f"""
    <section class="alert-banner">
      <h3>가격 하락 · 신저가 알림 ({len(alerts)}건)</h3>
      <ul>{"".join(alert_items_html)}</ul>
    </section>
"""

    # 체크리스트 HTML
    checklist_items = matching.get("checklist_dec28", [])
    checklist_html = []
    for idx, item in enumerate(checklist_items):
        cid = f"chk_{idx}"
        checklist_html.append(
            f"""
            <label class="chk-row" for="{cid}">
              <input type="checkbox" id="{cid}" data-key="{cid}" />
              <span><strong>[{esc(item.get("tag", ""))}]</strong> {esc(item.get("text", ""))}</span>
            </label>
            """
        )

    # 2주차 3개 권역 비교표
    w2_comp = matching.get("w2_comparison", [])
    w2_comp_rows = []
    for c in w2_comp:
        w2_comp_rows.append(
            f"""
            <tr>
              <td><strong>{esc(c.get("region", ""))}</strong></td>
              <td>{esc(c.get("weekday_events", ""))}</td>
              <td>{esc(c.get("weekend_events", ""))}</td>
              <td>{esc(c.get("no_app_difficulty", ""))}</td>
              <td>{esc(c.get("est_cost_krw", ""))}</td>
              <td>{esc(c.get("verdict", ""))}</td>
            </tr>
            """
        )
    if not w2_comp_rows:
        w2_comp_rows.append(
            '<tr><td colspan="6" class="muted" style="text-align:center;">2주차 권역 비교 데이터가 아직 등록되지 않았습니다.</td></tr>'
        )

    # DM 템플릿 카드
    dm_cards = []
    for idx, tpl in enumerate(matching.get("dm_templates", [])):
        tid = f"dm_text_{idx}"
        dm_cards.append(
            f"""
            <article class="card">
              <div class="card-head">
                <h4>{esc(tpl.get("title", ""))}</h4>
                <button class="btn-copy" onclick="copyText('{tid}', this)">복사하기</button>
              </div>
              <p class="meta">대상: {esc(tpl.get("target", ""))}</p>
              <pre id="{tid}" class="dm-box">{esc(tpl.get("body", ""))}</pre>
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
  <title>2027년 1월 여행 통합 대시보드 (가격 추세 · 오프라인 매칭)</title>
  <style>
    :root {{
      --bg: #0f172a;
      --panel: #1e293b;
      --panel2: #0b1220;
      --text: #e2e8f0;
      --muted: #94a3b8;
      --accent: #38bdf8;
      --ok: #22c55e;
      --warn: #f59e0b;
      --solo: #a78bfa;
      --border: #334155;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: "Pretendard", "Malgun Gothic", -apple-system, BlinkMacSystemFont, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.55;
    }}
    header {{
      background: linear-gradient(135deg, #0f172a 0%, #1e293b 100%);
      border-bottom: 1px solid var(--border);
      padding: 20px 16px;
    }}
    .wrap {{ max-width: 1120px; margin: 0 auto; padding: 0 14px; }}
    h1 {{ margin: 0 0 6px; font-size: 1.45rem; }}
    .sub {{ color: var(--muted); font-size: 0.9rem; margin: 0; }}
    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
      gap: 12px;
      margin: 18px 0;
    }}
    .kpi {{
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 14px;
    }}
    .kpi .label {{ font-size: 0.82rem; color: var(--muted); }}
    .kpi .val {{ font-size: 1.2rem; font-weight: 700; margin: 4px 0; color: var(--accent); }}
    .kpi .note {{ font-size: 0.82rem; color: var(--muted); }}
    .tabs {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin: 16px 0;
      border-bottom: 1px solid var(--border);
      padding-bottom: 10px;
    }}
    .tab-btn {{
      background: var(--panel);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 999px;
      padding: 8px 14px;
      cursor: pointer;
      font-size: 0.9rem;
      font-weight: 600;
    }}
    .tab-btn.active {{
      background: var(--accent);
      color: #0f172a;
      border-color: var(--accent);
    }}
    .tab-pane {{ display: none; }}
    .tab-pane.active {{ display: block; }}
    .section-box {{
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 16px;
      margin-bottom: 16px;
    }}
    .table-wrap {{ overflow-x: auto; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.88rem; }}
    th, td {{ padding: 10px 8px; border-bottom: 1px solid var(--border); text-align: left; vertical-align: middle; }}
    th {{ color: var(--muted); font-weight: 600; white-space: nowrap; }}
    td.num {{ text-align: right; white-space: nowrap; }}
    td.small {{ font-size: 0.82rem; }}
    a {{ color: var(--accent); text-decoration: none; }}
    a:hover {{ text-decoration: underline; }}
    .badge {{
      display: inline-block;
      padding: 2px 8px;
      border-radius: 999px;
      font-size: 0.75rem;
      background: #334155;
      color: #e2e8f0;
      margin-right: 4px;
      margin-bottom: 4px;
    }}
    .badge.ok {{ background: rgba(34, 197, 94, 0.2); color: #86efac; border: 1px solid rgba(34, 197, 94, 0.4); }}
    .badge.warn {{ background: rgba(245, 158, 11, 0.2); color: #fcd34d; border: 1px solid rgba(245, 158, 11, 0.4); }}
    .badge.solo {{ background: rgba(167, 139, 250, 0.2); color: #ddd6fe; border: 1px solid rgba(167, 139, 250, 0.4); }}
    .badge.web {{ background: rgba(56, 189, 248, 0.2); color: #bae6fd; border: 1px solid rgba(56, 189, 248, 0.4); }}
    .badge.info {{ background: rgba(148, 163, 184, 0.2); color: #cbd5e1; }}
    .card-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(310px, 1fr)); gap: 12px; }}
    .card {{
      background: var(--panel2);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 14px;
    }}
    .card-head {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; margin-bottom: 6px; }}
    .card h4 {{ margin: 0; font-size: 1rem; }}
    .handle {{ font-size: 0.82rem; color: var(--accent); font-weight: 500; }}
    .meta {{ margin: 4px 0; font-size: 0.84rem; color: var(--muted); }}
    .desc {{ margin: 8px 0; font-size: 0.88rem; }}
    .card-foot {{ display: flex; justify-content: space-between; align-items: center; margin-top: 10px; font-size: 0.8rem; color: var(--muted); }}
    .btn-link, .btn-copy {{
      background: #0284c7;
      color: #fff;
      border: none;
      border-radius: 6px;
      padding: 5px 10px;
      font-size: 0.8rem;
      cursor: pointer;
      text-decoration: none;
    }}
    .btn-copy:hover, .btn-link:hover {{ background: #0369a1; text-decoration: none; }}
    .filter-bar {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 12px; }}
    .filter-btn {{
      background: var(--panel2);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 6px 10px;
      font-size: 0.82rem;
      cursor: pointer;
    }}
    .filter-btn.active {{ border-color: var(--accent); color: var(--accent); }}
    .chk-row {{
      display: flex;
      align-items: flex-start;
      gap: 10px;
      padding: 8px 10px;
      border-radius: 8px;
      background: var(--panel2);
      margin-bottom: 8px;
      cursor: pointer;
      font-size: 0.9rem;
    }}
    .chk-row input {{ margin-top: 4px; transform: scale(1.15); }}
    .dm-box {{
      white-space: pre-wrap;
      background: #0f172a;
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 10px;
      font-size: 0.85rem;
      font-family: inherit;
      margin: 8px 0 0;
    }}
    .rec-banner {{
      background: linear-gradient(135deg, rgba(56,189,248,0.16), rgba(34,197,94,0.12));
      border: 1px solid rgba(56,189,248,0.45);
      border-radius: 12px;
      padding: 16px;
      margin-bottom: 16px;
    }}
    .alert-banner {{
      background: linear-gradient(135deg, rgba(34,197,94,0.18), rgba(245,158,11,0.14));
      border: 1px solid rgba(34,197,94,0.55);
      border-radius: 12px;
      padding: 14px 16px;
      margin: 16px 0 0;
    }}
    .alert-banner h3 {{ margin: 0 0 8px; font-size: 1rem; color: #86efac; }}
    .alert-banner ul {{ margin: 0; padding-left: 18px; font-size: 0.9rem; }}
    .muted {{ color: var(--muted); }}
    footer {{ text-align: center; color: var(--muted); font-size: 0.8rem; padding: 24px 0 40px; }}
  </style>
</head>
<body>
  <header>
    <div class="wrap">
      <h1>2027년 1월 여행 통합 대시보드 (가격 추세 · 오프라인 매칭)</h1>
      <p class="sub">최종 자동 갱신: {esc(now_str)} · 누적 관측 {diag['total_rows']}건 · 매일 08:30 / 20:30 KST 자동 업데이트</p>
    </div>
  </header>

  <main class="wrap">
{alert_banner_html}
    <section class="kpi-grid">
      <div class="kpi">
        <div class="label">강릉 1박 2일 (1/11~12, 3명)</div>
        <div class="val">{esc(rec.get("kpi_gangneung", "KTX 11.6~16.6만 + 숙소 8.3~12.1만"))}</div>
        <div class="note">청소년 드림 10~30% 할인 가능 · 07년생 성인 출입 가능</div>
      </div>
      <div class="kpi">
        <div class="label">후쿠오카 1주차 (1/21~24, 2명)</div>
        <div class="val">{esc(rec.get("kpi_fukuoka_w1", "항공 54.8~56.4만 + 숙소 37~40.8만"))}</div>
        <div class="note">1/21 19:00 교류회 참석 필수 → 오전 출발 우선</div>
      </div>
      <div class="kpi">
        <div class="label">2주차 최종 1순위 추천 (1/24~2/1, 1명)</div>
        <div class="val">{esc(rec.get("top_w2_pick", "도쿄 다구간 + 2/1 귀국 (비상 안전망 최강)"))}</div>
        <div class="note">{esc(rec.get("top_w2_reason", "앱 없이 오프라인 교류회·착석콘 모수 압도적"))}</div>
      </div>
    </section>

    <nav class="tabs">
      <button class="tab-btn active" onclick="openTab('tab-price', this)">1. 12/28 신청 & 가격 추세</button>
      <button class="tab-btn" onclick="openTab('tab-gangneung', this)">2. 강릉 (3:3·1:1·파티)</button>
      <button class="tab-btn" onclick="openTab('tab-fukuoka', this)">3. 후쿠오카 1주차</button>
      <button class="tab-btn" onclick="openTab('tab-w2', this)">4. 2주차 비교 (도쿄·간사이+나라·후쿠오카)</button>
      <button class="tab-btn" onclick="openTab('tab-dm', this)">5. 원클릭 DM 템플릿</button>
    </nav>

    <section id="tab-price" class="tab-pane active">
      <div class="section-box">
        <h3>12월 28일 신청 전 최종 체크리스트 (브라우저 자동 저장)</h3>
        {"".join(checklist_html)}
      </div>

      <div class="section-box">
        <h3>여행별 최신 최저가 및 추세 ({diag['total_rows']}건 누적)</h3>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>여행 구분</th>
                <th>항목</th>
                <th>최신 최저가</th>
                <th>역대 최저가</th>
                <th>변동</th>
                <th>추세</th>
                <th>최저가 기준 상품</th>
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
      <div class="section-box">
        <h3>강릉 1박 2일 (2027-01-11 월 ~ 01-12 화, 3명: 06년생 + 07년생 2명)</h3>
        <p class="muted">한국 연 나이 기준 2027년 1월 1일부터 07년생 전원 성인입니다(실물/모바일 신분증 필수). 월요일 밤 실제 가동되는 채널만 선별했습니다.</p>
        <div class="card-grid">
          {render_channel_cards(regions.get("gangneung", []), region_key="gangneung")}
        </div>
      </div>
    </section>

    <section id="tab-fukuoka" class="tab-pane">
      <div class="section-box">
        <h3>후쿠오카 1주차 (2027-01-21 목 ~ 01-24 일, 합동/단독 분리 운영)</h3>
        <div class="filter-bar">
          <button class="filter-btn active" onclick="filterFukuoka('all', this)">전체 보기</button>
          <button class="filter-btn" onclick="filterFukuoka('friend19', this)">동행(만 19세) 가능만</button>
          <button class="filter-btn" onclick="filterFukuoka('solo', this)">본인(만 20세) 단독만</button>
          <button class="filter-btn" onclick="filterFukuoka('nojp', this)">한국 사전예약/DM 가능만</button>
        </div>
        <div class="card-grid" id="fukuoka-grid">
          {render_channel_cards(regions.get("fukuoka_w1", []), region_key="fukuoka_w1", enable_filter=True)}
        </div>
      </div>
    </section>

    <section id="tab-w2" class="tab-pane">
      <div class="rec-banner">
        <h3 style="margin-top:0">2주차 최종 결론: {esc(rec.get("top_w2_pick", ""))}</h3>
        <p style="margin-bottom:0">{esc(rec.get("detailed_verdict", ""))}</p>
      </div>

      <div class="section-box">
        <h3>2주차 3개 권역 객관적 비교 (앱 없이 오프라인 채널 기준)</h3>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>권역</th>
                <th>평일(1/25~29) 오프라인</th>
                <th>주말(1/30~31) 오프라인</th>
                <th>한국 사전신청 난이도</th>
                <th>예상 항공+7박 숙소</th>
                <th>냉정 판정</th>
              </tr>
            </thead>
            <tbody>
              {"".join(w2_comp_rows)}
            </tbody>
          </table>
        </div>
      </div>

      <div class="section-box">
        <h3>권역 B: 도쿄 (신주쿠·다카다노바바·이케부쿠로·시부야)</h3>
        <div class="card-grid">{render_channel_cards(regions.get("tokyo_w2", []), region_key="tokyo_w2")}</div>
      </div>

      <div class="section-box">
        <h3>권역 C: 간사이 (나라 + 교토·오사카)</h3>
        <div class="card-grid">{render_channel_cards(regions.get("kansai_w2", []), region_key="kansai_w2")}</div>
      </div>

      <div class="section-box">
        <h3>권역 A: 후쿠오카 잔류 + 사가 당일 원정</h3>
        <div class="card-grid">{render_channel_cards(regions.get("fukuoka_w2", []), region_key="fukuoka_w2")}</div>
      </div>
    </section>

    <section id="tab-dm" class="tab-pane">
      <div class="section-box">
        <h3>한국에서 미리 보내는 원클릭 DM·문의 템플릿</h3>
        <p class="muted">버튼을 누르면 바로 클립보드에 복사됩니다. 인스타그램 DM·LINE·네이버 톡톡에 그대로 붙여넣으세요.</p>
        <div class="card-grid">{"".join(dm_cards)}</div>
      </div>
    </section>
  </main>

  <footer>
    2027년 1월 여행 통합 대시보드 · 개인정보 비노출 보안 검증 통과
  </footer>

  <script>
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
      btn.innerText = '복사 완료!';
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
    // 체크리스트 상태 저장 (로컬 file:// 및 제한 환경 안전 처리)
    document.querySelectorAll('.chk-row input[type="checkbox"]').forEach(cb => {{
      const k = 'travel_dash_' + cb.dataset.key;
      try {{ cb.checked = localStorage.getItem(k) === '1'; }} catch (e) {{}}
      cb.addEventListener('change', () => {{
        try {{ localStorage.setItem(k, cb.checked ? '1' : '0'); }} catch (e) {{}}
      }});
    }});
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
