# 2027년 1월 강릉·후쿠오카·도쿄 여행 자동 모니터링

매일 아침 08:30과 저녁 20:30(한국 시간)에 항공권, 숙소, KTX 가격과 시간대 추세를 종합 비교하고 기준가·직전 최저가 대비 5% 이상 하락 또는 신저가 갱신 시 알림을 보냅니다.

## 1. 폴더 구조
1. `primary_data/config.json`: 여행 4종(강릉 1박 2일, 후쿠오카 1주차, 2주차 플랜 A 후쿠오카 잔류, 2주차 플랜 B 도쿄 이동) 조건 및 기준가
2. `primary_data/price_history.csv`: 누적 가격 관측 이력 (`utf-8-sig` 인코딩)
3. `intermediate_results/latest_report.md`: 최신 자동 분석 리포트
4. `interim_reports/`: 중간 분석 및 실측 비교 보고서
5. `scripts/01_travel_monitor.py`: 추세 분석·하락 감지·알림 발송 엔진
6. `.github/workflows/travel_monitor.yml`: PC가 꺼진 오프라인 상태에서도 하루 2회 실행되는 GitHub Actions 백업 워크플로

## 2. 로컬 실행 방법
```powershell
python C:\Users\user\CosmosWorkspace\travel_monitor\scripts\01_travel_monitor.py
```
강제로 알림 테스트를 하고 싶다면 `--notify-always` 옵션을 추가하세요.

## 3. 오프라인 스마트폰 푸시 알림 연결 (GitHub Actions)
1. 이 `travel_monitor` 폴더를 본인의 비공개 GitHub 저장소로 올립니다.
2. 저장소 `Settings → Secrets and variables → Actions`에 아래 중 원하는 채널의 값을 등록합니다.
   * 텔레그램 푸시: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`
   * 이메일(Gmail) 푸시: `SMTP_EMAIL`, `SMTP_APP_PASSWORD`, `NOTIFY_EMAIL`
   * 디스코드 웹훅: `DISCORD_WEBHOOK_URL`
3. 등록 후 PC가 꺼져 있어도 매일 한국 시간 아침 08:30 / 저녁 20:30에 클라우드에서 자동 실행되어 폰으로 알림이 옵니다.
