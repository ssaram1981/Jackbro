"""마포구 재개발·재건축 후보 찾기 (1단계 화면)

실행: streamlit run app.py
"""
import os
import sqlite3
from datetime import date

import pandas as pd
import plotly.express as px
import streamlit as st

DB_PATH = os.path.join(os.path.dirname(__file__), "data", "trades.db")
st.set_page_config(page_title="마포 투자 후보", layout="centered")
st.title("마포구 투자 후보 찾기")

import collect


def get_key():
    """인증키는 Streamlit Cloud의 Secrets 또는 내 PC의 .env 에서만 읽습니다."""
    try:
        if "DATA_GO_KR_KEY" in st.secrets:
            return st.secrets["DATA_GO_KR_KEY"]
    except Exception:
        pass
    from dotenv import load_dotenv
    load_dotenv()
    return os.getenv("DATA_GO_KR_KEY")


with st.expander("데이터 업데이트", expanded=not os.path.exists(DB_PATH)):
    months = st.select_slider("받을 기간 (개월)", [3, 6, 12, 24], value=24)
    if st.button("공공데이터에서 최신 실거래가 받기"):
        key = get_key()
        if not key or "여기에" in key:
            st.error("인증키가 설정되지 않았어요. README의 'Secrets 설정'을 확인하세요.")
            st.stop()
        log = st.empty()
        with st.spinner("받는 중... (24개월은 몇 분 걸려요)"):
            try:
                collect.save(collect.collect_all(key, months, log=lambda m: log.write(m)))
            except Exception as e:
                st.error(f"실패: {e}")
                st.stop()
        log.empty()
        st.success("완료!")

if not os.path.exists(DB_PATH):
    st.info("위의 '데이터 업데이트'에서 먼저 데이터를 받아주세요.")
    st.stop()

with sqlite3.connect(DB_PATH) as con:
    df = pd.read_sql("select * from trades", con, parse_dates=["계약일"])

df["평당가_만원"] = df["거래금액_만원"] / (df["전용면적"] / 3.3058)
df["연식"] = date.today().year - df["건축년도"]

# --- 조건 (휴대폰에서도 쓰기 쉽게 위쪽에 배치) ---
kinds = st.multiselect("매물 종류", sorted(df["종류"].unique()), default=sorted(df["종류"].unique()))
budget = st.slider("예산 상한 (억 원)", 3, 30, 15)
min_age = st.slider("최소 연식 (년, 재건축은 30년 이상)", 0, 50, 30)

f = df[df["종류"].isin(kinds) & (df["거래금액_만원"] <= budget * 10000) & (df["연식"] >= min_age)]
st.metric("조건에 맞는 거래", f"{len(f):,}건")

# --- 동별 평당가 흐름 ---
monthly = (f.assign(월=f["계약일"].dt.to_period("M").dt.to_timestamp())
             .groupby(["월", "동"], as_index=False)["평당가_만원"].median())
if not monthly.empty:
    st.subheader("동별 평당가 추이 (중앙값)")
    st.plotly_chart(px.line(monthly, x="월", y="평당가_만원", color="동"), width="stretch")

# --- 단지/건물별 요약: 아직 점수 전 단계, 연식과 거래 수로 정렬 ---
st.subheader("후보 목록 (임시 정렬: 오래된 순, 거래 많은 순)")
summary = (f.groupby(["종류", "동", "이름", "지번"], dropna=False)
             .agg(거래수=("거래금액_만원", "size"),
                  최근가_억=("거래금액_만원", lambda s: round(s.iloc[-1] / 10000, 2)),
                  평당가_만원=("평당가_만원", "median"),
                  연식=("연식", "max"))
             .reset_index()
             .sort_values(["연식", "거래수"], ascending=False))
st.dataframe(summary.round(0), width="stretch", hide_index=True)
st.caption("참고용 정보입니다. 정비사업 단계와 규제(토지거래허가 등)는 반드시 따로 확인하세요.")
