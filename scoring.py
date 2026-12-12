"""단지별 투자 점수 계산.

점수(0~100)는 네 가지 지표의 가중 평균입니다.
- 정비: 정비사업 단계 (data/zones.csv). 재건축은 단지 이름으로, 재개발은 같은 동이면 일부만 반영
- 연식: 오래될수록 높음 (20년 이하 0점, 45년 이상 100점)
- 저평가: 같은 종류 매물 중 평당가가 낮을수록 높음
- 가격흐름: 같은 동·종류의 최근 6개월 평당가가 그 전 6개월보다 많이 오를수록 높음
"""
import os
from datetime import date

import pandas as pd

ZONES_PATH = os.path.join(os.path.dirname(__file__), "data", "zones.csv")
REDEV_SAME_DONG = 0.6  # 재개발 구역과 같은 동이지만 구역 안인지 모르는 경우 반영 비율


def load_zones():
    z = pd.read_csv(ZONES_PATH, dtype=str).fillna("")
    z["단계점수"] = pd.to_numeric(z["단계점수"], errors="coerce").fillna(0)
    return z


def prepare(df):
    df = df.copy()
    df["평당가_만원"] = df["거래금액_만원"] / (df["전용면적"] / 3.3058)
    df["연식"] = date.today().year - df["건축년도"]
    df["이름"] = df["이름"].fillna("").astype(str)
    df["지번"] = df["지번"].fillna("").astype(str)
    return df


def _zone_match(row, zones):
    """한 단지에 해당하는 정비구역과 반영 점수를 찾습니다."""
    best = (0.0, "", "")
    for _, z in zones.iterrows():
        if z["동"] != row["동"]:
            continue
        keys = [k for k in z["단지키워드"].split("|") if k]
        if keys:  # 재건축: 단지 이름이 맞아야 함
            if row["종류"] == "아파트" and any(k in row["이름"] for k in keys):
                cand = (z["단계점수"], z["구역명"], z["단계"])
            else:
                continue
        else:  # 재개발: 빌라·단독이 같은 동에 있으면 일부 반영
            if row["종류"] == "아파트":
                continue
            cand = (z["단계점수"] * REDEV_SAME_DONG, z["구역명"] + "(같은 동)", z["단계"])
        if cand[0] > best[0]:
            best = cand
    return best


def score(df, zones, weights):
    """단지별 요약표와 점수를 돌려줍니다. weights: {'정비':, '연식':, '저평가':, '가격흐름':}"""
    df = prepare(df)
    last = df["계약일"].max()
    recent = df[df["계약일"] > last - pd.DateOffset(months=6)]
    prior = df[(df["계약일"] <= last - pd.DateOffset(months=6)) & (df["계약일"] > last - pd.DateOffset(months=12))]

    # 동·종류별 가격 흐름 (최근 6개월 vs 그 전 6개월 중앙값)
    trend = (recent.groupby(["종류", "동"])["평당가_만원"].median()
             / prior.groupby(["종류", "동"])["평당가_만원"].median() - 1).rename("동_상승률")

    g = (df.sort_values("계약일")
           .groupby(["종류", "동", "이름", "지번"], dropna=False)
           .agg(거래수=("거래금액_만원", "size"),
                최근가_만원=("거래금액_만원", "last"),
                최근거래일=("계약일", "last"),
                평당가_만원=("평당가_만원", "median"),
                연식=("연식", "max"))
           .reset_index())
    g = g.join(trend, on=["종류", "동"])

    m = g.apply(lambda r: _zone_match(r, zones), axis=1, result_type="expand")
    g["정비점수"], g["정비구역"], g["정비단계"] = m[0], m[1], m[2]
    g["연식점수"] = ((g["연식"] - 20) / 25).clip(0, 1) * 100
    g["저평가점수"] = (1 - g.groupby("종류")["평당가_만원"].rank(pct=True)) * 100
    g["가격흐름점수"] = g["동_상승률"].rank(pct=True).fillna(0.5) * 100

    w = {k: max(v, 0) for k, v in weights.items()}
    total_w = sum(w.values()) or 1
    g["투자점수"] = (g["정비점수"] * w["정비"] + g["연식점수"] * w["연식"]
                   + g["저평가점수"] * w["저평가"] + g["가격흐름점수"] * w["가격흐름"]) / total_w
    return g.sort_values("투자점수", ascending=False).reset_index(drop=True)
