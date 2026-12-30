# -*- coding: utf-8 -*-
"""
2027년 1월 여행 계획표 전용 초슬림 대시보드 생성기 (docs/index.html)
- 계획표만 딱 정렬한 4개 탭 구조 (전체 한눈에 / 강릉 / 후쿠오카 1주차 / 2주차 도쿄 & 후쿠오카 비상)
- 상세 정보·서클 목록·DM 템플릿은 Google Docs 마스터 문서로 연결
- 보안 게이트: 개인정보 패턴(이메일/계좌/전화번호/주민번호/.pii_blocklist) 검출 시 빌드 중단
"""

from __future__ import annotations

import html
import importlib
import re
import sys
from pathlib import Path
from typing import List, Tuple

ROOT = Path(__file__).resolve().parents[1]
PII_BLOCKLIST_PATH = ROOT / ".pii_blocklist"
OUT_HTML = ROOT / "docs" / "index.html"

# 새 마스터 v3 Google Docs URL (2027년 1월 강릉·후쿠오카·도쿄(A)·후쿠오카(B1·B2) 최종 실전 계획표 v3)
MASTER_DOCS_URL = "https://docs.google.com/document/d/1TYRVEkU1b1r7WVY846gWtY1aIdXF73xPUsAXghL8COQ/edit"

sys.path.insert(0, str(Path(__file__).resolve().parent))
tm = importlib.import_module("01_travel_monitor")

# 범용 개인정보 유출 방지 금지 패턴 (평문 PII 미포함: 이메일/한국·국제·일본 전화번호/주민번호)
FORBIDDEN_PATTERNS = [
    r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
    r"(?<!\d)(?:\+?82[\s.-]?0?1[016789]|01[016789])[\s.-]?\d{3,4}[\s.-]?\d{4}(?!\d)",
    r"(?<!\d)(?:\+?81[\s.-]?0?[789]0|0[789]0)[\s.-]?\d{4}[\s.-]?\d{4}(?!\d)",
    r"(?<!\d)\d{6}[\s-]?[1-4]\d{6}(?!\d)",
]
ACCOUNT_DIGITS_RE = re.compile(r"(?<!\d)\d{10,14}(?!\d)")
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
    if not PII_BLOCKLIST_PATH.exists():
        return []
    patterns: List[str] = []
    for raw in PII_BLOCKLIST_PATH.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        patterns.append(re.escape(line))
    return patterns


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


def pill(text: str, color: str = "gray") -> str:
    return f'<span class="pill {color}">{esc(text)}</span>'


def link_chip(label: str, url: str) -> str:
    u = safe_url(url)
    if not u:
        return ""
    return f'<a class="link-chip" href="{esc(u)}" target="_blank" rel="noopener noreferrer">{esc(label)} ↗</a>'


def render_schedule_rows(rows: List[Tuple[str, str, str, str, List[Tuple[str, str]]]]) -> str:
    """각 행: (일시/시간, 구분 배지 HTML, 핵심 일정, 메모/체크, [(링크명, URL), ...])"""
    out = []
    for when, badge_html, title, note, links in rows:
        links_html = " ".join(link_chip(lbl, u) for lbl, u in links if safe_url(u))
        note_html = f'<div class="row-note">{esc(note)}</div>' if note else ""
        links_wrap = f'<div class="link-row">{links_html}</div>' if links_html else ""
        out.append(
            f"""
            <tr>
              <td class="col-time">{esc(when)}</td>
              <td class="col-badge">{badge_html}</td>
              <td class="col-main">
                <div class="row-title">{esc(title)}</div>
                {note_html}
                {links_wrap}
              </td>
            </tr>
            """
        )
    return "\n".join(out)


def build_html() -> str:
    now_dt = tm.now_kst()
    ampm = "오전" if now_dt.hour < 12 else "오후"
    hour12 = now_dt.hour % 12 or 12
    updated_str = f"{now_dt.month}월 {now_dt.day}일 {ampm} {hour12}시 {now_dt.minute:02d}분"

    # 탭 1: 전체 일정 한눈에 (1/11 ~ 2/1)
    overview_rows = [
        ("1/11(월)", pill("강릉 · 3명", "green"), "서울역 KTX(12:11→14:14) → 경포 에메랄드 호텔(15:00) → 씨에스타 불멍(20:00) → 야화혼술바", "전원 성인(07년생 2026년 1월 1일부터 성인 · 신분증 필수)", []),
        ("1/12(화)", pill("강릉 · 3명", "green"), "호텔 체크아웃(12:00) → 안목해변 · 중앙시장 자유 관광 → 강릉역 KTX 귀국(16:45)", "여유로운 낮 동선 후 서울 복귀", []),
        ("1/21(목)", pill("후쿠오카 · 2명", "blue"), "인천→후쿠오카 트리니티(06:55→08:20) → 10:00 애니메이트 라 시크 텐진 단독 → 12:30 아크로스 · 100% 여대/한국 카페 → 19:00 네시건(=헨나) 06+07 합동 확정!", "네시건 공식 DM 허락 완료(연령 제한 없음 · 논알콜 칵테일 가능 · 예약 불필요)", [("네시건", "https://www.instagram.com/ne_shigan/"), ("아크로스", "https://www.acros.or.jp/")]),
        ("1/22(금)", pill("후쿠오카 · 2명", "blue"), "히타 진격의 거인 일일 투어(08:30~18:30) → 야오지노유 온천(19:00) → 20:30 아크로스 야간 일루미네이션 · 야간 한국 카페 · 보드게임 워크인(@bgcfriends)", "야오지노유 1,250엔 · @kimamani_korea · @fukuoka.korea.friends 금요 회차 확인", [("야오지노유", "https://www.yaoji.co.jp/onsen/"), ("@bgcfriends", "https://bgc-f.com/")]),
        ("1/23(토)", pill("후쿠오카 · 2명", "blue"), "10:00 URI 후쿠오카(대기 · 1/20 안내) · 오후 상우상 5:5(신청) · @fukuoka.korea.friends · @kimamani_korea · 100% 여대 2:2 카페", "밤 체크포인트: 1주차 애프터 성사 시 B1(잔류), 미성사 시 A(도쿄 이동)", [("URI", "https://www.instagram.com/uri.fukuoka.official/"), ("@kimamani_korea", "https://lin.ee/3QmNj5h")]),
        ("1/24(일)", pill("전환일", "purple"), "오전 돈키호테 마무리 쇼핑(면세 리펀드 여권 필수) → 07년생 동행 귀국 / 06년생 본인 2주차 단독 전환", "분기 A(도쿄 단독) 또는 분기 B1 · B2(후쿠오카 단독) 최종 확정", []),
        ("1/25(월)", pill("도쿄 A · 1명", "purple"), "후쿠오카→도쿄 젯스타 국내선 이동 → 신주쿠 나카이역 도보 4분 숙소 체크인 확정", "416,616원 확정(1/23 전 무료취소)", []),
        ("1/26(화)", pill("도쿄 A · 1명", "purple"), "낮 도쿄 100% 여대 서클 카페 → 저녁 Social Parlor omnivore(8석 카운터) 또는 시부야 1인 전용 금연 바 おおしか(23시 전)", "1/26~2/2 일본 대학 기말시험 배려한 짧은 낮 카페", [("omnivore", "https://x.com/omnivore_tokyo"), ("오오시카", "https://shibuya-ohshika.com/")]),
        ("1/27(수)", pill("도쿄 A · 1명", "purple"), "이야기하자회 수요일 아침활(@easyeasykorean) · 여대 카페 · 저녁 韓国語で話せBAR 시부야점(19:00~24:00)", "수요일 omnivore 휴무 주의 · 시부야점 소프트드링크 OK", [("이야기하자회", "https://iyagihaza.localinfo.jp/"), ("말해BAR 시부야", "https://www.instagram.com/korean.japan_bar/")]),
        ("1/28(목)", pill("도쿄 A · 1명", "purple"), "게이오대 사토 다카오 교수님 인사 · 학술 교류(1/6~7 시무일 메일) · 모이조/shibataku · 저녁 韓国語で話せBAR 시부야점 / omnivore", "사토 교수님 메일은 게이오 시무일(1/6~7 오전) 발송 권장", [("shibataku", "https://lin.ee/6rnOOg9"), ("모이조", "https://www.instagram.com/mo2zyo/")]),
        ("1/29(금)", pill("도쿄 A 황금일", "green"), "16:00 주일한국문화원 매듭 체험(무료 · 1/18 마감) → 19:00 언어고래(@onokore · 문의완료 · 1/22 오픈 알람) / 아이리스 백업", "언어고래 1/22경 Linktree 구글폼 오픈 알람 필수!", [("문화원 매듭", "https://www.koreanculture.jp/info_news_view.php?number=8627"), ("언어고래", "https://www.instagram.com/onokore/")]),
        ("1/30(토)", pill("도쿄 A 황금일", "green"), "11:00 문화원 또는 Edgeplace 교류회 → 15:20 ThreeTimes 1부(LINE 문의완료) / 15:00 Edgeplace 공부회(선착 2명 무료) → 18:30 @kankokugo1 100엔 / Mine", "도쿄 2주차 핵심 황금 동선", [("Edgeplace", "https://edge-place.com/area/tokyo/"), ("ThreeTimes", "https://lin.ee/8VSzkhwM"), ("@kankokugo1", "https://www.instagram.com/kankokugo1/")]),
        ("1/31(일)", pill("도쿄 A 확정!", "green"), "14:00~18:00 다카다노바바 미키하우스 한국어 테이블(예약 불필요 워크인 확정!) 또는 이야기하자회 2030Kai → 저녁 말해BAR 시부야 / omnivore", "학생 1,500엔 커피·홍차 무제한 비음주 · 조건부 11:00 SARANG 도쿄", [("미키하우스", "https://mickeyhouse.jp/"), ("이야기하자회", "https://iyagihaza.localinfo.jp/")]),
        ("2/1(월)", pill("귀국 확정", "green"), "나리타→인천 파라타 항공(15:05 출발) 발권 완료 · 귀국", "254,600원 발권 완료 · 공항 면세 리펀드 여유 확보", []),
    ]

    # 탭 2: 강릉 (1/11 월 ~ 1/12 화)
    gangneung_rows = [
        ("1/11(월) 12:11~14:14", pill("확정", "green"), "서울역 → 강릉역 KTX 이동", "06년생 본인 + 07년생 동행 2명(총 3명 · 신분증 필수)", []),
        ("1/11(월) 15:00", pill("확정", "green"), "경포 에메랄드 호텔 체크인 (15:00 ~ 익일 12:00)", "경포해변 도보 1분 · 씨에스타 불멍 초근접", []),
        ("1/11(월) 15:30~19:30", pill("자유", "gray"), "경포 · 강문 바닷가 산책 · 초당 카페 · 저녁 식사 및 불멍 간식 준비", "과자 반입 가능 · 외부 주류 반입 불가", []),
        ("1/11(월) 20:00~22:30", pill("확정", "green"), "씨에스타 불멍파티 (해안로 세인트린느 카라반 마당)", "1인 15,000원(맥주 1병+장작) · 강풍·건조특보 시 환불 후 야화 직행", [("씨에스타", "https://siesta-campfire.netlify.app/")]),
        ("1/11(월) 22:30~01:30", pill("2차", "blue"), "야화혼술바 강문해변점 (혼잡 시 교동점 · 난장혼술바 대안)", "20대 초반 후기 우수 · 참고: 대동집 교동점 월요일 휴무", [("야화 강문점", "https://m.place.naver.com/restaurant/2045618335/home"), ("야화 교동점", "https://m.place.naver.com/restaurant/2046566507/home")]),
        ("1/12(화) 12:00", pill("확정", "green"), "경포 에메랄드 호텔 체크아웃", "숙소 짐 보관 또는 강릉역 코인락커 활용", []),
        ("1/12(화) 12:00~16:00", pill("자유", "gray"), "안목해변 커피거리 · 강릉 중앙시장 · 월화거리 자유 관광 및 점심", "월·화 정상 영업 구간 중심", []),
        ("1/12(화) 16:45", pill("확정", "green"), "강릉역 → 서울역 KTX 귀국", "16:20까지 강릉역 도착 · 짐 회수 후 탑승", []),
    ]

    # 탭 3: 후쿠오카 1주차 (1/21 목 ~ 1/24 일)
    fukuoka_w1_rows = [
        ("1/21(목) 06:55~08:20", pill("06+07 합동", "blue") + pill("발권 완료", "green"), "인천 → 후쿠오카 트리니티 항공 출발 · 도착", "256,500원 발권 완료 → 공항선 이동 후 jkhouse10(승인대기 · 1/7 무료취소) 짐 보관", []),
        ("1/21(목) 10:00~12:30", pill("06+07 합동", "blue") + pill("단독 1곳", "green"), "애니메이트 라 시크 후쿠오카 텐진(미쓰코시 8F · 10:00~11:30) 단독 방문 → 텐진 점심(11:30~12:30)", "진격의 거인 · 게임 신품 굿즈 규슈 최대 매장에서 원스톱 완료 (오후 3시간 30분 확보)", []),
        ("1/21(목) 12:30~16:00", pill("06+07 합동", "blue") + pill("교체 3.5시간", "green"), "아크로스 후쿠오카(도보 3분 · 아카리에 전시) → 여초 2:2/한국 카페(enhance · OFFOFF · COMMA · cafe+82 · KOGUMA) → 오호리공원 일본정원 · Artist Cafe Fukuoka", "대안: 구시다 신사 · 가와바타 상점가 → 돈키호테 텐진 본점(5F 면세) → NEDEN CAFE → 16:00 숙소 체크인", [("아크로스", "https://www.acros.or.jp/"), ("KOGUMA", "https://www.instagram.com/kgmcafe/"), ("cafe+82", "https://www.instagram.com/cafe_plus82/"), ("Artist Cafe", "https://artistcafe.jp/")]),
        ("1/21(목) 19:00~22:00", pill("06+07 확정!", "green"), "네시건(@ne_shigan) = 헨나 한국어 바(@henna_kankokugo_bar) 목요일 밤 친교회", "와타나베도리 5초메 15의 35 CIELO 1층 · 공식 DM 허락 완료(연령 제한 없음 · 논알콜 칵테일 가능 · 예약 불필요)", [("네시건", "https://www.instagram.com/ne_shigan/")]),
        ("1/22(금) 08:30~18:30", pill("06+07 합동", "blue"), "오이타 히타시 진격의 거인 성지 일일 투어 → 18:30 하카타역 복귀", "리바이 동상 · 오야마 댐 AR · 뮤지엄 · 마메다마치", []),
        ("1/22(금) 19:00~20:30", pill("06+07 합동", "blue"), "야오지노유 천연온천 (하카타역 도보 5분 · 12:00~24:00)", "평일 1,250엔(입탕세 포함 · 수건 지참 시 대여 300엔 절약 · 07 가능)", [("야오지노유", "https://www.yaoji.co.jp/onsen/")]),
        ("1/22(금) 20:30~22:30", pill("06+07 합동", "blue") + pill("교체 2시간", "green"), "아크로스 야간 일루미네이션 「코비토의 숲」 · SEESAW 1F · 야간 한국 카페(sym · OFFOFF · NEDEN) · 돈키 나카스(24h) · 가라오케 · 24시 북카페 · 보드게임 워크인(@bgcfriends · @aomel_boardgame)", "Assemble(@772nfflf) · @kimamani_korea · @fukuoka.korea.friends 금요 회차 성사 시 최우선 투입", [("아크로스", "https://www.acros.or.jp/"), ("@kimamani_korea", "https://lin.ee/3QmNj5h"), ("@bgcfriends", "https://bgc-f.com/"), ("LAMP LIGHT", "https://www.instagram.com/lamplightbookshotel_fukuoka/")]),
        ("1/23(토) 10:00~11:30", pill("06+07 합동", "blue"), "Beyond cultures URI 후쿠오카 한일교류회 (대기 등록 · 1/20 최종 안내)", "500엔+음료 · 비음주 낮 카페 · 한국어 100% · LINE @633gaqse", [("URI", "https://www.instagram.com/uri.fukuoka.official/")]),
        ("1/23(토) 오후~저녁", pill("06+07 합동", "blue"), "상우상 5:5(신청) · @fukuoka.korea.friends(1월 추가 연락 약속) · @kimamani_korea(500엔 비음주) · 우리 한국어학교 토요 요리 · 100% 여대 2:2 카페", "저녁 선택: 코리안바(토키토키 · PLAY · ONAIR · STYLE · @stylefukuoka 1줄 재회신)", [("@fukuoka.korea.friends", "https://www.instagram.com/fukuoka.korea.friends/"), ("@kimamani_korea", "https://lin.ee/3QmNj5h"), ("모이zyo", "https://www.instagram.com/mo2zyo_fukuoka/"), ("우리 학교", "https://fukuokauri.com/")]),
        ("1/23(토) 밤~1/24(일)", pill("06 단독", "purple"), "1/24 오전 돈키호테 귀국 전 보충 쇼핑 → 07 동행 귀국 / 06 단독 2주차 최종 분기", "1주차 애프터 1명 이상 시 후쿠오카 잔류(2A), 0명 시 예정대로 1/25 도쿄 이동", [("bar TOMINAGA", "https://www.instagram.com/tominaga.bar/")]),
    ]

    # 탭 4: 2주차 도쿄 A (1/25 월 ~ 2/1 월)
    tokyo_w2_rows = [
        ("1/25(월)", pill("이동 · 확정", "green"), "후쿠오카 → 도쿄 젯스타 국내선 이동 → 신주쿠 나카이역 도보 4분 숙소 체크인", "416,616원 확정(1/23 전 무료취소) · 신주쿠·다카다노바바 초근접", []),
        ("1/26(화)", pill("도쿄 A · 1명", "purple"), "낮 도쿄 100% 여대 서클 카페 → 저녁 Social Parlor omnivore(8석 카운터) 또는 시부야 1인 전용 금연 바 おおしか(23시 전!)", "오오시카는 2인 입장 불가 · 23시 이후 요금 급등 주의", [("omnivore", "https://x.com/omnivore_tokyo"), ("오오시카", "https://shibuya-ohshika.com/"), ("JAKO 카톡방", "https://open.kakao.com/o/gjNSiVoi")]),
        ("1/27(수)", pill("도쿄 A · 1명", "purple"), "시모키타자와 이야기하자회 수요일 아침활(@easyeasykorean · 800엔) · 여대 카페 → 저녁 韓国語で話せBAR 시부야점(19:00~24:00)", "수요일 omnivore 휴무 · 시부야점 차지 600엔 + 소프트드링크 OK", [("이야기하자회", "https://iyagihaza.localinfo.jp/"), ("말해BAR 시부야", "https://www.instagram.com/korean.japan_bar/"), ("Moibe Luma", "https://luma.com/u2hj2l2a")]),
        ("1/28(목)", pill("도쿄 A · 1명", "purple"), "게이오대 미타 캠퍼스 사토 다카오 교수님 인사 · 학술 교류 / 저녁 韓国語で話せBAR 시부야점 · shibataku · 모이조", "사토 교수님 메일은 게이오 시무일(1/6~7 09:30~10:30) 발송 권장", [("말해BAR 시부야", "https://www.instagram.com/korean.japan_bar/"), ("shibataku LINE", "https://lin.ee/6rnOOg9"), ("모이조 도쿄", "https://www.instagram.com/mo2zyo/")]),
        ("1/29(금) 16:00", pill("확정 · 마감 1/18", "green"), "주일한국문화원 GLOBAL K ZONE 한국 전통 매듭 체험 (요쓰야 5F · 무료)", "무형유산학과 전공 직결 최강 · 1/18(월) 온라인 응모 마감 필수!", [("문화원 공지", "https://www.koreanculture.jp/info_news_view.php?number=8627")]),
        ("1/29(금) 19:00", pill("1순위 · 문의완료", "green"), "언어고래 ONOCORE(@onokore · 고엔지 라이트사이드 카페 · 1,500엔) / 백업: 아이리스(@japankorea_iris77 · 문의완료)", "언어고래 1/22경 Linktree 구글폼 오픈 알람 필수! (백업: 시부야 말해BAR · Mine · 오오시카)", [("언어고래", "https://www.instagram.com/onokore/"), ("아이리스", "https://www.instagram.com/japankorea_iris77/")]),
        ("1/30(토) 11:00", pill("확정 픽 1", "green"), "주일한국문화원 매듭 2회차 또는 Edgeplace 신오쿠보 교류회(Cafe du Riche · 1,000엔)", "Edgeplace 본문 공식 명시: 관광 한국인 대환영 · 카톡 edgeplace / LINE 신청", [("Edgeplace", "https://edge-place.com/area/tokyo/"), ("Edgeplace LINE", "https://lin.ee/MUz4ZzI")]),
        ("1/30(토) 15:00~17:10", pill("문의완료 · 픽 2", "green"), "ThreeTimes 1부 수다회(15:20 · 신오쿠보 · 남 1,500엔) 또는 Edgeplace 공부회(15:00 · 한국인 선착 2명 무료)", "ThreeTimes LINE 문의완료 · 1부 착석 위주 권장 · 조건부 15:00 SARANG 도쿄", [("ThreeTimes LINE", "https://lin.ee/8VSzkhwM"), ("SARANG 폼", "https://forms.gle/oGo8kuf8e885Avu8A")]),
        ("1/30(토) 18:30", pill("확정 · 100엔", "green"), "신오쿠보 한일교류회 (@kankokugo1 · 오쿠보 지역센터 3층 · 100엔) 또는 Mine 도쿄(@minestagram_official · 1인 80%+)", "매주 토 정기 100엔 교류회 · Mine 1월 일정 DM 확인", [("@kankokugo1", "https://www.instagram.com/kankokugo1/"), ("Mine 도쿄", "https://www.instagram.com/minestagram_official/")]),
        ("1/31(일) 14:00~18:00", pill("워크인 확정!", "green"), "다카다노바바 미키하우스 한국어 회화 테이블(예약 불필요 · 학생 1,500엔 음료 무제한) 또는 이야기하자회 2030Kai → 저녁 말해BAR 시부야 / omnivore", "조건부 11:00 SARANG 도쿄 · 필요 시 일본어 선택 카드(EMBLE · KOIKOI)", [("미키하우스", "https://mickeyhouse.jp/"), ("이야기하자회", "https://iyagihaza.localinfo.jp/"), ("omnivore", "https://x.com/omnivore_tokyo")]),
        ("2/1(월) 15:05", pill("발권 완료", "green"), "나리타 → 인천 파라타 항공 귀국 (254,600원)", "출국 수속 · 면세 리펀드 여유 확보 후 귀국", []),
    ]

    # 탭 4 하단 접기: 후쿠오카 2주차 분기 B1 · B2 (Meetup · Sarah 0건)
    fukuoka_w2_backup_rows = [
        ("분기 B1 (애프터 성사)", pill("최우선", "green"), "텐진 · 이마이즈미 · 야쿠인 1:1 종일 데이트 + 사가현 당일 원정(JR 특급 40분) + 오호리공원 산책", "1주차 애프터 1명 이상 확정 시 잔류", []),
        ("분기 B2 · 월(1/25)", pill("비상 B2", "amber"), "한국바 토키토키(@koreanbar.tokkitokki) 또는 K POP CAFE & BAR ONAIR(다이묘 · 20:00~) + 100% 여대 1:1 카페", "06 단독 워크인 가능 · 한국어 소통", [("토키토키", "https://www.instagram.com/koreanbar.tokkitokki/"), ("ONAIR", "https://www.instagram.com/kpopbar_onair/")]),
        ("분기 B2 · 화(1/26)", pill("비상 B2", "amber"), "ii fukuoka 정기 한일교류 러닝+카페 (오호리공원 · 이마이즈미 · 0~1,500엔) + 토도로키 주점 야쿠인", "매주 화요일 정기 개최 · 토도로키 주점은 1/26~30 방문", [("ii fukuoka", "https://linktr.ee/iifukuoka")]),
        ("분기 B2 · 수(1/27)", pill("비상 B2", "amber"), "@kimamani_korea · 수다쟁이 카페 · 모이조 + 전석 금연 타치노미 / 일본어 선택: 19:00 福岡ふらっとカフェ · 19:30 いろどりカフェ会", "평일 소규모 한국어 카페 교류", [("@kimamani_korea", "https://lin.ee/3QmNj5h"), ("ふらっと", "https://fukuoka-flatcafe.jp/"), ("いろどり", "https://www.instagram.com/irodori_cafe_fukuoka/")]),
        ("분기 B2 · 목(1/28)", pill("비상 B2", "amber"), "19:00 네시건(=헨나 동일 공간) 재방문 또는 bar TOMINAGA (야나기바시)", "로컬 한일 바 소규모 교류", [("네시건", "https://www.instagram.com/ne_shigan/"), ("TOMINAGA", "https://www.instagram.com/tominaga.bar/")]),
        ("분기 B2 · 금(1/29)", pill("비상 B2", "amber"), "@fukuoka.korea.friends · 부카츠(@one_for_aii) · Assemble(@772nfflf) + 이와세 쿠시텐(전석 금연)", "소규모 비음주 교류 후 단정한 심야 타치노미", [("@fukuoka.korea.friends", "https://www.instagram.com/fukuoka.korea.friends/"), ("부카츠", "https://www.instagram.com/one_for_aii/")]),
        ("분기 B2 · 토(1/30)", pill("비상 B2", "amber"), "10:00 URI 후쿠오카 제9회 → 우리 한국어학교 토요 요리교실 / MAPPA EXPO 진격거 원화전 개막", "조건부 참고: 코이코이 후쿠오카(17:00 심사제 DM 확인)", [("URI", "https://www.instagram.com/uri.fukuoka.official/"), ("우리 학교", "https://fukuokauri.com/")]),
        ("분기 B2 · 일(1/31)", pill("비상 B2", "amber"), "100% 여대 1:1 카페 · KOREAN BAR STYLE / STAND MARIO 마무리 → 2/1 귀국", "토도로키 주점 1/25 · 1/31 휴무 주의", [("STYLE", "https://godbyoungsoo.com/")]),
    ]

    html_doc = f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>2027년 1월 여행 계획표 · 강릉 · 후쿠오카 · 도쿄</title>
  <style>
    :root {{
      --bg: #f8fafc;
      --card: #ffffff;
      --soft: #f1f5f9;
      --text: #0f172a;
      --muted: #64748b;
      --border: #e2e8f0;
      --shadow: 0 2px 12px rgba(15, 23, 42, 0.06);
      --blue: #2563eb;
      --blue-bg: #dbeafe;
      --blue-tx: #1d4ed8;
      --green-bg: #dcfce7;
      --green-tx: #15803d;
      --purple-bg: #ede9fe;
      --purple-tx: #6d28d9;
      --amber-bg: #fef3c7;
      --amber-tx: #b45309;
      --gray-bg: #f1f5f9;
      --gray-tx: #475569;
    }}
    [data-theme="dark"] {{
      --bg: #0b1220;
      --card: #162033;
      --soft: #0f172a;
      --text: #f1f5f9;
      --muted: #94a3b8;
      --border: #293548;
      --shadow: 0 4px 18px rgba(0, 0, 0, 0.35);
      --blue: #38bdf8;
      --blue-bg: rgba(56, 189, 248, 0.16);
      --blue-tx: #7dd3fc;
      --green-bg: rgba(34, 197, 94, 0.18);
      --green-tx: #86efac;
      --purple-bg: rgba(167, 139, 250, 0.18);
      --purple-tx: #ddd6fe;
      --amber-bg: rgba(245, 158, 11, 0.18);
      --amber-tx: #fcd34d;
      --gray-bg: #1e293b;
      --gray-tx: #cbd5e1;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: "Pretendard", "Apple SD Gothic Neo", "Malgun Gothic", -apple-system, BlinkMacSystemFont, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.55;
      -webkit-font-smoothing: antialiased;
    }}
    .wrap {{ max-width: 980px; margin: 0 auto; padding: 0 16px; }}
    header {{
      background: var(--card);
      border-bottom: 1px solid var(--border);
      padding: 18px 0 14px;
    }}
    .head-top {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      flex-wrap: wrap;
    }}
    h1 {{ margin: 0; font-size: 1.42rem; font-weight: 800; letter-spacing: -0.02em; }}
    .head-actions {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
    .btn-docs {{
      background: var(--blue);
      color: #ffffff;
      text-decoration: none;
      border-radius: 999px;
      padding: 8px 15px;
      font-size: 0.85rem;
      font-weight: 700;
      white-space: nowrap;
    }}
    .btn-docs:hover {{ opacity: 0.92; }}
    .theme-btn {{
      background: var(--soft);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 999px;
      padding: 8px 13px;
      font-size: 0.83rem;
      font-weight: 600;
      cursor: pointer;
    }}
    .summary-strip {{
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      margin-top: 12px;
    }}
    .tabs-wrap {{
      position: sticky;
      top: 0;
      z-index: 20;
      background: var(--bg);
      padding: 12px 0 10px;
    }}
    .tabs {{
      display: flex;
      gap: 8px;
      overflow-x: auto;
      scrollbar-width: none;
    }}
    .tabs::-webkit-scrollbar {{ display: none; }}
    .tab-btn {{
      flex: 0 0 auto;
      background: var(--card);
      color: var(--muted);
      border: 1px solid var(--border);
      border-radius: 999px;
      padding: 9px 15px;
      font-size: 0.88rem;
      font-weight: 700;
      cursor: pointer;
      white-space: nowrap;
    }}
    .tab-btn.active {{
      background: var(--blue);
      color: #ffffff;
      border-color: var(--blue);
    }}
    .tab-pane {{ display: none; }}
    .tab-pane.active {{ display: block; }}

    .plan-card {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 16px;
      box-shadow: var(--shadow);
      padding: 18px;
      margin-bottom: 16px;
    }}
    .plan-card h2 {{ margin: 0 0 4px; font-size: 1.12rem; font-weight: 800; }}
    .plan-sub {{ margin: 0 0 14px; font-size: 0.86rem; color: var(--muted); }}

    .table-wrap {{ overflow-x: auto; }}
    table.plan-table {{ width: 100%; border-collapse: collapse; font-size: 0.9rem; }}
    table.plan-table th, table.plan-table td {{
      padding: 12px 10px;
      border-bottom: 1px solid var(--border);
      text-align: left;
      vertical-align: top;
    }}
    table.plan-table th {{ color: var(--muted); font-size: 0.8rem; font-weight: 700; white-space: nowrap; }}
    table.plan-table tr:last-child td {{ border-bottom: none; }}
    .col-time {{ width: 155px; font-weight: 800; white-space: nowrap; color: var(--text); }}
    .col-badge {{ width: 135px; }}
    .col-badge .pill {{ margin-bottom: 4px; }}
    .row-title {{ font-weight: 700; color: var(--text); }}
    .row-note {{ font-size: 0.84rem; color: var(--muted); margin-top: 3px; }}
    .link-row {{ display: flex; flex-wrap: wrap; gap: 6px; margin-top: 7px; }}

    .pill {{
      display: inline-block;
      padding: 3px 9px;
      border-radius: 999px;
      font-size: 0.75rem;
      font-weight: 700;
      margin-right: 4px;
      white-space: nowrap;
    }}
    .pill.green {{ background: var(--green-bg); color: var(--green-tx); }}
    .pill.blue {{ background: var(--blue-bg); color: var(--blue-tx); }}
    .pill.purple {{ background: var(--purple-bg); color: var(--purple-tx); }}
    .pill.amber {{ background: var(--amber-bg); color: var(--amber-tx); }}
    .pill.gray {{ background: var(--gray-bg); color: var(--gray-tx); }}

    .link-chip {{
      display: inline-block;
      padding: 4px 10px;
      border-radius: 8px;
      background: var(--soft);
      border: 1px solid var(--border);
      color: var(--blue-tx);
      font-size: 0.78rem;
      font-weight: 700;
      text-decoration: none;
    }}
    .link-chip:hover {{ border-color: var(--blue); }}

    details.backup-box {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 16px;
      box-shadow: var(--shadow);
      padding: 14px 18px;
      margin-bottom: 18px;
    }}
    details.backup-box summary {{
      cursor: pointer;
      font-weight: 800;
      font-size: 0.96rem;
      color: var(--blue-tx);
      list-style: none;
    }}
    details.backup-box summary::-webkit-details-marker {{ display: none; }}
    details.backup-box[open] summary {{ margin-bottom: 12px; }}

    footer {{ text-align: center; color: var(--muted); font-size: 0.8rem; padding: 14px 0 36px; }}
    @media (max-width: 640px) {{
      .col-time {{ width: auto; white-space: normal; }}
      .col-badge {{ width: auto; }}
      table.plan-table th, table.plan-table td {{ padding: 10px 6px; }}
    }}
  </style>
</head>
<body>
  <header>
    <div class="wrap">
      <div class="head-top">
        <h1>2027년 1월 여행 계획표</h1>
        <div class="head-actions">
          <a class="btn-docs" href="{esc(safe_url(MASTER_DOCS_URL))}" target="_blank" rel="noopener noreferrer">실전 계획표 v3 (Google Docs) ↗</a>
          <button id="theme-toggle" class="theme-btn" onclick="toggleTheme()">다크 모드</button>
        </div>
      </div>
      <div class="summary-strip">
        {pill("강릉 KTX · 에메랄드 · 불멍 확정", "green")}
        {pill("항공 오픈조 발권 완료", "green")}
        {pill("도쿄 나카이역 확정", "green")}
        {pill("후쿠오카 jkhouse10 승인대기", "blue")}
        {pill("네시건(1/21) 06+07 확정", "green")}
        {pill("도쿄 3곳 문의완료", "blue")}
      </div>
    </div>
  </header>

  <main class="wrap">
    <div class="tabs-wrap">
      <nav class="tabs" role="tablist">
        <button class="tab-btn active" onclick="openTab('tab-all', this)">전체 일정 한눈에 (1/11 ~ 2/1)</button>
        <button class="tab-btn" onclick="openTab('tab-gangneung', this)">강릉 (1/11 월 ~ 1/12 화)</button>
        <button class="tab-btn" onclick="openTab('tab-fukuoka', this)">후쿠오카 1주차 (1/21 목 ~ 1/24 일)</button>
        <button class="tab-btn" onclick="openTab('tab-w2', this)">2주차 도쿄 A (1/25 ~ 2/1) &amp; 후쿠오카 B1 · B2</button>
      </nav>
    </div>

    <section id="tab-all" class="tab-pane active">
      <div class="plan-card">
        <h2>전체 일정 한눈에 보기 (1/11 ~ 2/1)</h2>
        <p class="plan-sub">강릉(3명) → 후쿠오카 1주차(2명) → 도쿄 2주차 기본(1명) 핵심 시간표입니다. 상세 서클 목록과 DM 초안은 상단 마스터 문서에 정리되어 있습니다.</p>
        <div class="table-wrap">
          <table class="plan-table">
            <thead>
              <tr><th>날짜</th><th>구분</th><th>핵심 일정</th></tr>
            </thead>
            <tbody>
              {render_schedule_rows(overview_rows)}
            </tbody>
          </table>
        </div>
      </div>
    </section>

    <section id="tab-gangneung" class="tab-pane">
      <div class="plan-card">
        <h2>강릉 1박 2일 확정 계획표 (1/11 월 ~ 1/12 화 · 3명)</h2>
        <p class="plan-sub">06년생 본인 + 07년생 동행 2명(2026년 1월 1일부터 전원 성인 · 실물 또는 모바일 신분증 필수).</p>
        <div class="table-wrap">
          <table class="plan-table">
            <thead>
              <tr><th>시간</th><th>상태</th><th>확정 동선</th></tr>
            </thead>
            <tbody>
              {render_schedule_rows(gangneung_rows)}
            </tbody>
          </table>
        </div>
      </div>
    </section>

    <section id="tab-fukuoka" class="tab-pane">
      <div class="plan-card">
        <h2>후쿠오카 1주차 압축 계획표 (1/21 목 ~ 1/24 일 · 2명)</h2>
        <p class="plan-sub">06년생(만 20세) + 07년생(만 19세) 합동 · DM 확인 · 단독 동선을 명확히 구분했습니다.</p>
        <div class="table-wrap">
          <table class="plan-table">
            <thead>
              <tr><th>일시</th><th>참가 구분</th><th>동선 및 핵심 링크</th></tr>
            </thead>
            <tbody>
              {render_schedule_rows(fukuoka_w1_rows)}
            </tbody>
          </table>
        </div>
      </div>
    </section>

    <section id="tab-w2" class="tab-pane">
      <div class="plan-card">
        <h2>2주차 도쿄 기본 계획표 (1/25 월 ~ 2/1 월 · 06 단독)</h2>
        <p class="plan-sub">1/29(금) 문화원 매듭 → 언어고래, 1/30(토) Edgeplace · ThreeTimes 1부 · @kankokugo1 100엔 교류회 황금 동선입니다.</p>
        <div class="table-wrap">
          <table class="plan-table">
            <thead>
              <tr><th>일시</th><th>구분</th><th>일정 및 핵심 링크</th></tr>
            </thead>
            <tbody>
              {render_schedule_rows(tokyo_w2_rows)}
            </tbody>
          </table>
        </div>
      </div>

      <details class="backup-box">
        <summary>▸ 후쿠오카 2주차 분기 B1 (애프터 1:1) · B2 (공백 1인 소규모) 펼치기</summary>
        <div class="table-wrap">
          <table class="plan-table">
            <thead>
              <tr><th>분기 · 요일</th><th>구분</th><th>비상 동선</th></tr>
            </thead>
            <tbody>
              {render_schedule_rows(fukuoka_w2_backup_rows)}
            </tbody>
          </table>
        </div>
      </details>
    </section>
  </main>

  <footer>
    2027년 1월 여행 계획표 · 최종 갱신 {esc(updated_str)}
  </footer>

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
      try {{ localStorage.setItem('travel_plan_theme', next); }} catch (e) {{}}
    }}
    (function initTheme() {{
      let saved = 'light';
      try {{ saved = localStorage.getItem('travel_plan_theme') || 'light'; }} catch (e) {{}}
      applyTheme(saved);
    }})();
    function openTab(id, btn) {{
      document.querySelectorAll('.tab-pane').forEach(p => p.classList.remove('active'));
      document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
      document.getElementById(id).classList.add('active');
      btn.classList.add('active');
    }}
  </script>
</body>
</html>
"""
    privacy_check(html_text=html_doc)
    return html_doc


def main() -> int:
    html_doc = build_html()
    tm.atomic_write_text(OUT_HTML, html_doc, encoding="utf-8")
    print(f"[OK] Slim timetable built safely: {OUT_HTML} ({len(html_doc):,} chars, privacy check PASS)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
