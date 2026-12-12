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

## 투자 점수 (2단계)

- `scoring.py`: 정비사업 단계, 연식, 저평가, 가격 흐름으로 0~100점 계산. 가중치는 앱에서 조절
- `data/zones.csv`: 마포구 정비구역 목록. GitHub에서 직접 고쳐도 됩니다 (단계점수: 0~100)
- Streamlit Cloud는 앱이 재시작되면 받은 실거래가가 지워집니다. 그럴 땐 '데이터 업데이트'를 다시 눌러 주세요.

## 지도 (3단계)

- 단지 주소를 카카오 로컬 API로 좌표로 바꿔 지도에 가격 말풍선으로 표시합니다 (`geo.py`).
- Streamlit Secrets에 한 줄 추가: `KAKAO_REST_KEY = "카카오 REST API 키"`
- 카카오디벨로퍼스에서 앱을 만들고 [카카오맵] > [사용 설정]을 ON으로 해야 동작합니다.
