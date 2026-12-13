# 마포구 재개발·재건축 투자 후보 앱 (1단계)

## 처음 한 번만 하는 준비

1. **Python 설치**: https://www.python.org/downloads/ 에서 최신 버전 설치
   (Windows는 설치 첫 화면에서 "Add python.exe to PATH" 체크)
2. 이 폴더(`realestate-app`)를 내 PC의 원하는 곳에 둡니다.
3. 터미널(Windows: PowerShell, Mac: 터미널)을 열고 이 폴더로 이동한 뒤:
   ```
   pip install -r requirements.txt
   ```

## 인증키 넣기 (안전하게)

1. `.env.example` 파일을 복사해서 이름을 **`.env`** 로 바꿉니다.
2. 공공데이터포털 > 마이페이지 > 활용신청 현황에서 **일반 인증키(Decoding)** 를 복사해
   `.env` 의 `DATA_GO_KR_KEY=` 뒤에 붙여넣고 저장합니다.
3. 인증키는 비밀번호와 같습니다. 채팅, 카톡, GitHub 어디에도 붙여넣지 마세요.
   `.gitignore` 에 `.env` 가 들어 있어서 GitHub에 올릴 때 자동으로 빠집니다.

필요한 API 활용신청 (모두 국토교통부):
- 아파트 매매 실거래가 상세 자료
- 연립다세대 매매 실거래가 자료
- 단독/다가구 매매 실거래가 자료

## 실행

```
python collect.py --months 3   # 먼저 3개월만 받아서 잘 되는지 확인
python collect.py              # 잘 되면 최근 24개월 전체
streamlit run app.py           # 화면 열기 (브라우저가 자동으로 열립니다)
```

같은 와이파이의 휴대폰·패드에서는 터미널에 표시되는 `Network URL` 주소로 접속할 수 있습니다.

## 휴대폰만으로 쓰기 (Streamlit Community Cloud)

1. 이 코드를 내 GitHub 비공개 저장소에 올립니다.
2. 휴대폰 브라우저로 https://share.streamlit.io 접속 → GitHub 계정으로 로그인
3. "Create app" → 저장소 선택, Main file path: `app.py` → **Advanced settings > Secrets** 에 아래 한 줄 입력
   ```
   DATA_GO_KR_KEY = "일반 인증키(Decoding) 값"
   ```
4. Deploy → 생긴 주소를 휴대폰·패드 홈 화면에 추가
5. 앱 설정에서 공개 범위를 "나만 보기(특정 사용자)"로 설정
6. 앱 화면의 '데이터 업데이트' 버튼으로 실거래가를 받습니다.

인증키는 Secrets에만 넣고, 저장소 파일이나 채팅에는 넣지 않습니다.

## 서울 전체 + 자동 업데이트 (4단계)

- 데이터는 **GitHub Actions**가 매일 오전 6시에 자동으로 받아 `data/` 폴더에 저장합니다.
  - `collect.py`: 서울 25개 구 아파트·연립다세대·단독다가구 매매 실거래가 → `data/trades.parquet` (처음 24개월, 이후 최근 3개월만 새로)
  - `geo.py`: 카카오 로컬 API로 구·동 중심(`data/regions.csv`)과 아파트 위치(`data/geo.csv`) 찾기
- 필요한 GitHub Secrets (저장소 Settings > Secrets and variables > Actions): `DATA_GO_KR_KEY`, `KAKAO_REST_KEY`
- 바로 실행: 저장소 Actions 탭 > "실거래가 자동 업데이트" > Run workflow
- 앱(`app.py`): 지도에서 서울 → 구 → 동 → 단지로 눌러 들어가며 보기. 빌라·단독 위치는 동을 고른 뒤 버튼으로 찾음
- 점수(`scoring.py`): 정비사업 단계(`data/zones.csv`), 연식, 같은 구 안 저평가, 동별 가격 흐름
- 매수 체크(`checks.py`): 단지·구역을 누르면 🏗 정비사업 탭에 사업 절차 진행 바(현재 위치·남은 기간), 용적률·사업성, 매수 체크리스트(🟢🟡🔴⚪)를 보여줌. 규정은 2026-12 기준
- 건축물대장(`bldg.py`): 25년 넘은 아파트의 용적률·대지면적·세대수·용도지역을 매일 전부 다시 확인해 `data/bldg.csv`에 저장
