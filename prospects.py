"""아직 정비구역이 아니어도 재건축·재개발 가능성이 높아 보이는 '잠재 후보지' 찾기.

공식 지정 전 단계라서 확실한 답은 없고, 공공데이터로 볼 수 있는 신호를 점수로 묶습니다 (0~100).

재건축 잠재 단지 (아파트)
- 노후: 준공 30년부터 재건축 논의가 시작돼요. 25년 0점 ~ 45년 이상 100점
- 저평가: 같은 구 아파트 중 평당가가 낮을수록 (오를 여지)
- 거래 활발: 같은 구 안에서 거래가 많을수록 (사고팔기 쉬움)
- 가격 흐름: 같은 동 최근 6개월 상승률
  * 용적률·대지지분은 아직 없어요. 건축물대장 API가 승인되면 '용적률 낮을수록 +' 를 더할 수 있어요.

재개발 잠재 동네 (동 단위)
- 노후: 그 동의 30년 넘은 건물 비율 (지금은 아파트만, 빌라·단독 API 승인되면 자동 포함)
- 저평가: 구 평균 대비 평당가가 낮을수록
- 주변 호재: 같은 동이나 이웃 동에 정비구역·모아타운이 있으면 (개발이 번지는 효과)
- 가격 흐름: 최근 6개월 상승률
"""
import pandas as pd

OLD_YEARS = 30
PYEONG_84 = 84 / 3.3058  # 전용 84㎡ = 약 25.4평


def _pct(s):
    return s.rank(pct=True).fillna(0.5) * 100


def apt_prospects(summary):
    """summary(scoring.summarize 결과) → 정비구역 밖 30년 넘은 아파트 단지와 가능성 점수."""
    a = summary[(summary["종류"] == "아파트") & (summary["연식"] >= OLD_YEARS - 2) & (summary["정비구역"] == "")].copy()
    if a.empty:
        return a
    a["노후점수"] = ((a["연식"] - 25) / 20).clip(0, 1) * 100
    a["거래점수"] = a.groupby("구")["거래수"].rank(pct=True) * 100
    a["가능성점수"] = (a["노후점수"] * 0.45 + a["저평가점수"] * 0.25
                    + a["거래점수"] * 0.15 + a["가격흐름점수"] * 0.15)
    a["84환산_만원"] = a["평당가_만원"] * PYEONG_84
    a["이유"] = [_apt_reason(r) for r in a.to_dict("records")]
    return a.sort_values("가능성점수", ascending=False).reset_index(drop=True)


def _apt_reason(r):
    out = [f"{r['연식']:.0f}년차"]
    if r["저평가점수"] >= 60:
        out.append(f"구 안에서 평당가 하위 {100 - r['저평가점수']:.0f}%")
    if r["거래점수"] >= 70:
        out.append("거래 활발")
    if pd.notna(r["동_상승률"]) and r["동_상승률"] > 0.03:
        out.append(f"동 시세 6개월 {r['동_상승률'] * 100:+.0f}%")
    return " · ".join(out)


def dong_prospects(trades, zones, regions=None):
    """동 단위 재개발·재건축 가능성 점수.

    trades: 실거래 원본, zones: scoring.load_zones(), regions: 동 중심 좌표(이웃 동 계산용, 없어도 됨)
    """
    t = trades.copy()
    t["평당가_만원"] = t["거래금액_만원"] / (t["전용면적"] / 3.3058)
    t["건축년도"] = t["건축년도"].where(t["건축년도"] >= 1930)  # 1900·1911 등은 '모름' 자리 채움값
    t["연식"] = pd.Timestamp.today().year - t["건축년도"]
    last = t["계약일"].max()
    t12 = t[t["계약일"] > last - pd.DateOffset(months=12)]
    # 건물(단지·주택) 하나를 한 번만 세서 노후 비율 계산
    bld = t.drop_duplicates(["종류", "구", "동", "지번", "이름"])
    by = ["구", "동"]
    d = bld.groupby(by).agg(건물수=("연식", "size"), 노후비율=("연식", lambda s: (s >= OLD_YEARS).mean()),
                            평균연식=("연식", "mean"))
    d = d.join(t12.groupby(by).agg(거래수_12개월=("거래금액_만원", "size"), 평당가_만원=("평당가_만원", "median")))
    recent = t[t["계약일"] > last - pd.DateOffset(months=6)].groupby(by)["평당가_만원"].median()
    prior = t[(t["계약일"] <= last - pd.DateOffset(months=6))
              & (t["계약일"] > last - pd.DateOffset(months=12))].groupby(by)["평당가_만원"].median()
    d["상승률"] = recent / prior - 1
    d = d.reset_index()
    d = d[d["건물수"] >= 3]
    d["구평당가"] = d.groupby("구")["평당가_만원"].transform("median")
    d["구대비"] = d["평당가_만원"] / d["구평당가"] - 1

    # 주변 호재: 같은 동 정비구역·모아타운 (+이웃 동은 절반)
    z_in = zones.groupby(["구", "동"]).agg(구역수=("구역명", "size"), 구역=("구역명", lambda s: ", ".join(s)),
                                         최고단계=("단계점수", "max")).reset_index()
    d = d.merge(z_in, on=by, how="left").fillna({"구역수": 0, "구역": "", "최고단계": 0})
    d["이웃호재"] = 0.0
    if regions is not None and len(z_in):
        pos = regions[regions["동"] != ""].set_index(by)[["위도", "경도"]]
        zpos = z_in.join(pos, on=by).dropna(subset=["위도"])
        for i, r in d.iterrows():
            if (r["구"], r["동"]) not in pos.index:
                continue
            lat, lng = pos.loc[(r["구"], r["동"])]
            near = zpos[((zpos["위도"] - lat) ** 2 + ((zpos["경도"] - lng) * 0.8) ** 2) ** 0.5 < 0.012]
            near = near[(near["동"] != r["동"]) | (near["구"] != r["구"])]
            if len(near):
                d.at[i, "이웃호재"] = near["최고단계"].max() * 0.5
    d["호재점수"] = d[["최고단계", "이웃호재"]].max(axis=1).clip(0, 100) + d["구역수"].clip(0, 3) * 5
    d["호재점수"] = d["호재점수"].clip(0, 100)
    d["노후점수"] = (d["노후비율"] * 100).clip(0, 100)
    d["저평가점수"] = (-d["구대비"]).groupby(d["구"]).rank(pct=True).fillna(0.5) * 100
    d["흐름점수"] = _pct(d["상승률"])
    d["가능성점수"] = (d["노후점수"] * 0.4 + d["저평가점수"] * 0.25 + d["호재점수"] * 0.2 + d["흐름점수"] * 0.15)
    d["84환산_만원"] = d["평당가_만원"] * PYEONG_84
    d["이유"] = [_dong_reason(r) for r in d.to_dict("records")]
    return d.sort_values("가능성점수", ascending=False).reset_index(drop=True)


def _dong_reason(r):
    out = [f"30년↑ 건물 {r['노후비율'] * 100:.0f}%"]
    if pd.notna(r["구대비"]):
        out.append(f"구 평균보다 평당가 {abs(r['구대비']) * 100:.0f}% {'낮음' if r['구대비'] < 0 else '높음'}")
    if r["구역"]:
        out.append(f"정비구역 {r['구역']}")
    elif r["이웃호재"] > 0:
        out.append("이웃 동에 정비구역")
    return " · ".join(out)


def monthly_price(trades, gu, dong, name=None, jibun=None):
    """동(또는 단지)의 분기별 평당가 중앙값과 거래 수 → 시세 그래프용 (월별은 거래가 적어 들쭉날쭉해서 분기로)."""
    t = trades[(trades["구"] == gu) & (trades["동"] == dong)]
    if name is not None:
        t = t[(t["이름"].fillna("") == name) & (t["지번"].fillna("") == jibun)]
    t = t.assign(평당가_만원=t["거래금액_만원"] / (t["전용면적"] / 3.3058), 분기=t["계약일"].dt.to_period("Q").dt.to_timestamp())
    return t.groupby("분기").agg(평당가_만원=("평당가_만원", "median"), 거래수=("평당가_만원", "size")).reset_index()
