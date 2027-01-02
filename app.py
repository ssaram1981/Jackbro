"""서울 재개발·재건축 투자 후보 지도

실행: streamlit run app.py
데이터(data/*.parquet, *.csv)는 GitHub Actions가 매일 자동으로 갱신합니다.
"""
import base64
import hashlib
import hmac
import importlib
import os
import re
from urllib.parse import quote

import folium
import pandas as pd
import plotly.express as px
import streamlit as st
from streamlit_folium import st_folium
import streamlit.components.v1 as components

import bldg
import checks
import geo
import prospects
import scoring

# GitHub에 새 코드가 올라오면 app.py 만 새로 읽히고 geo/scoring 은 예전 것이 남을 수 있어서 매번 새로 읽습니다
geo = importlib.reload(geo)
scoring = importlib.reload(scoring)
prospects = importlib.reload(prospects)
checks = importlib.reload(checks)
bldg = importlib.reload(bldg)

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
TRADES = os.path.join(DATA_DIR, "trades.parquet")
# 디자인 색 (서울 정비지도): 기본 청록 · 정비구역 자주(빗금) · 상승 빨강 · 하락 파랑 · 나머지는 회색 단계
BRAND, BRAND_BG, ZONE, ZONE_BG = "#0F4C5C", "#E7F0F1", "#9C2F5E", "#F7EAF0"
INK, SUB, MUTE, LINE, PAPER = "#17212B", "#5B6670", "#8A949C", "#E3E7E5", "#F4F6F5"
UP, DOWN, OK, WARN, RISK = "#D1343F", "#2563C9", "#1E7F5C", "#B7791F", "#C0392B"
GRAY = MUTE
ZK = scoring.ZONE_KIND

st.set_page_config(page_title="서울 정비지도", layout="wide",
                   page_icon=os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "icon.png"))

# ---------------- 화면 모드: 노트북(넓은 화면) / 모바일 ----------------
# 주소 뒤에 ?view=mobile 또는 ?view=desktop 을 붙이면 강제로 바꿀 수 있고,
# 없으면 접속한 기기(User-Agent)를 보고 자동으로 고릅니다. 휴대폰 → 모바일, 노트북·태블릿 → 노트북.
VIEW_LABELS = {"auto": "자동", "mobile": "모바일", "desktop": "노트북"}


def detect_mobile():
    try:
        ua = (st.context.headers.get("User-Agent") or "").lower()
    except Exception:
        ua = ""
    return any(k in ua for k in ("mobi", "iphone", "ipod")) or ("android" in ua and "mobile" in ua)


view_pref = st.query_params.get("view", "auto")
if view_pref not in VIEW_LABELS:
    view_pref = "auto"
PHONE = detect_mobile()   # 실제 기기가 휴대폰인지 (링크 주소 고를 때 사용)
IS_DESKTOP = (view_pref == "desktop") or (view_pref == "auto" and not detect_mobile())
MAP_H = 760 if IS_DESKTOP else 430
PANEL_H = 430  # 노트북 왼쪽 패널에서 정보·목록이 따로 스크롤되는 높이

PAD = "3.6rem 1.6rem 1rem 1.6rem" if IS_DESKTOP else "0.6rem 0.8rem 2rem 0.8rem"
MAXW = "1800px" if IS_DESKTOP else "1100px"
HEADER = "" if IS_DESKTOP else (
    'header[data-testid="stHeader"]{height:0; background:transparent}'
    # 휴대폰: 지도 좌우에 손가락으로 페이지를 스크롤할 수 있는 여백을 둡니다
    'div[data-testid="stElementContainer"]:has(iframe[title^="streamlit_folium"]){padding:0 26px}')
# 후보 목록 메뉴(후보 순위 · 잠재 후보지 · 정비구역)는 휴대폰도 노트북처럼 목록 바로 위에 둡니다
NAV_CSS = ""
st.markdown("""<style>
.block-container{padding:%s; max-width:%s}
%s
:root{--ink:#17212B;--sub:#5B6670;--mute:#8A949C;--line:#E3E7E5;--paper:#F4F6F5;--brand:#0F4C5C;--zone:#9C2F5E}
.stApp{font-feature-settings:"tnum"}
/* 위쪽 바: 로고 · 검색 · 구/동 · 필터 칩 */
.st-key-topbar{border-bottom:1px solid var(--line);padding:2px 0 8px;margin-bottom:4px}
.st-key-topbar [data-testid="stTextInput"] input{background:var(--paper);border-color:transparent}
.brand{display:flex;align-items:center;gap:8px;font-weight:700;font-size:1.08rem;letter-spacing:-.3px;color:var(--ink);margin:2px 0 6px}
.brand img{width:28px;height:28px;border-radius:7px;flex:none}
.brand small{margin-left:auto;font-size:.78rem;font-weight:500;color:var(--sub)}
.st-key-topbar [data-testid="stHorizontalBlock"]{flex-wrap:nowrap;gap:.5rem}
.st-key-topbar [data-testid="stHorizontalBlock"] > div{min-width:0}
.st-key-topbar [data-testid="stElementContainer"]:has([data-testid="stButtonGroup"]){width:100%%!important;max-width:100%%}
.st-key-topbar [data-testid="stButtonGroup"]{width:100%%}
.st-key-topbar [data-testid="stButtonGroup"] > div:last-child{flex-wrap:nowrap;overflow-x:auto;scrollbar-width:none;max-width:100%%}
.st-key-topbar [data-testid="stElementContainer"]{margin-bottom:-6px}
/* 칩: 둥근 알약 대신 각진 칩, 고른 칩은 진한 색으로 채움 */
[data-testid="stButtonGroup"] button{flex:0 0 auto;border-radius:8px;padding:2px 11px;min-height:30px;font-weight:500;color:var(--sub)}
[data-testid="stButtonGroup"] button[data-selected="true"]{background:var(--ink)!important;border-color:var(--ink)!important;color:#fff!important}
[data-testid="stButtonGroup"] button[data-selected="true"] p{color:#fff!important}
.st-key-navrow [data-testid="stHorizontalBlock"]{flex-wrap:nowrap;gap:.5rem}
.st-key-navrow [data-testid="stHorizontalBlock"] > div{min-width:0}
.st-key-navrow button{min-height:34px;padding:2px 10px}
.st-key-search_results button{justify-content:flex-start;text-align:left;border:0;border-bottom:1px solid var(--line);border-radius:0}
/* 목록: 상자 대신 가는 선으로 구분한 한 줄 */
.lst [data-testid="stVerticalBlockBorderWrapper"],[class*="st-key-row_"]{border-bottom:1px solid var(--line);padding:10px 0 12px;gap:0}
[class*="st-key-row_"] [data-testid="stMarkdownContainer"]{margin-bottom:0}
[class*="st-key-row_"] [data-testid="stHorizontalBlock"]{flex-wrap:nowrap;gap:.6rem;align-items:center}
[class*="st-key-row_"] [data-testid="stHorizontalBlock"] > div{min-width:0}
[class*="st-key-row_"] [data-testid="stButton"] button{min-height:30px;padding:2px 8px;border-color:var(--line);color:var(--sub)}
[class*="st-key-row_"] [data-testid="stButton"] button p{font-size:.8rem}
.r{display:flex;gap:10px;align-items:center}
.r .n{width:18px;flex:none;color:var(--mute);font-weight:600;font-size:.85rem}
.r .b{flex:1;min-width:0}
.r .t{font-weight:600;font-size:.98rem;display:flex;gap:6px;align-items:center;flex-wrap:wrap}
.r .m{font-size:.8rem;color:var(--sub);margin-top:2px;line-height:1.4}
.r .why{font-size:.78rem;color:var(--mute);margin-top:2px}
.r .p{text-align:right;white-space:nowrap}
.r .p b{display:block;font-size:.98rem}
.r .p span{font-size:.78rem}
.r .s{width:42px;text-align:right;flex:none}
.r .s b{font-size:1.08rem;color:var(--brand)}
.ticks{display:flex;gap:2px;justify-content:flex-end;margin-top:3px}
.ticks u{width:4px;height:8px;background:#D5DCDA;display:block}
.ticks u.f{background:var(--brand)}
.tag{display:inline-block;font-size:.7rem;font-weight:600;padding:0 6px;border-radius:4px;border:1px solid var(--line);color:var(--sub);line-height:1.6;white-space:nowrap}
.tag.z{color:var(--zone);border-color:#E2BFD0;background:repeating-linear-gradient(135deg,#F7EAF0 0 3px,#fff 3px 6px)}
.tag.red{color:#C0392B;border-color:#F0C9C4}.tag.yellow{color:#8A5A00;border-color:#EBD9B0}
.dot{display:inline-block;width:8px;height:8px;border-radius:50%%;margin-right:6px;vertical-align:1px;flex:none}
/* 상세 화면 */
.hd h2{font-size:1.4rem;font-weight:700;letter-spacing:-.4px;margin:0;padding:0}
.hd .m{font-size:.85rem;color:var(--sub);margin-top:2px}
.verdict{margin:10px 0 4px;padding:10px 12px;border-left:3px solid;font-size:.88rem;line-height:1.5}
.verdict b{display:block;font-size:.92rem}
.grid{display:grid;grid-template-columns:repeat(3,1fr);margin:6px 0 4px}
.grid > div{padding:8px 0;border-bottom:1px solid var(--line);min-width:0}
.grid > div:not(:nth-child(3n+1)){padding-left:10px;border-left:1px solid var(--line)}
.grid p{font-size:.74rem;color:var(--mute);margin:0}
.grid b{font-size:1.02rem;font-weight:700;display:block;margin-top:1px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.grid em{font-style:normal;font-size:.74rem;color:var(--sub)}
.h4{font-size:.86rem;font-weight:700;margin:14px 0 6px;color:var(--ink)}
.ck{display:flex;gap:4px;font-size:.86rem;line-height:1.45;padding:6px 0;border-bottom:1px solid var(--line)}
.ck .dot{margin-top:6px}
.grp{font-size:.76rem;font-weight:600;color:var(--mute);margin:10px 0 0}
/* 지도 아래 안내 · 범례 */
.legend{font-size:.76rem;color:var(--sub);display:flex;gap:12px;flex-wrap:wrap;align-items:center;margin-top:-4px}
.sw{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:4px;vertical-align:-1px}
/* 탭: 가는 밑줄 */
[data-testid="stTabs"] button[role="tab"] p{font-size:.9rem;font-weight:500}
[data-testid="stTabs"] button[aria-selected="true"] p{font-weight:700;color:var(--ink)}
/* 휴대폰 아래 정보 패널 */
.st-key-sheet{border-top:8px solid var(--paper);padding-top:8px;margin:0 -0.8rem;padding-left:.8rem;padding-right:.8rem}
.st-key-sheet [data-testid="stHorizontalBlock"]{flex-wrap:nowrap;gap:.5rem}
.st-key-sheet [data-testid="stHorizontalBlock"] > div{min-width:0}
/* 후보 목록 메뉴 */
.st-key-listnav [data-testid="stButtonGroup"] > div:last-child{flex-wrap:nowrap;width:100%%}
.st-key-listnav [data-testid="stButtonGroup"] button{flex:1 1 0}
%s
</style>""" % (PAD, MAXW, HEADER, NAV_CSS), unsafe_allow_html=True)


def get_key(name):
    try:
        if name in st.secrets:
            return st.secrets[name]
    except Exception:
        pass
    return os.getenv(name)


def mtime(path):
    return os.path.getmtime(path) if os.path.exists(path) else 0


# ---------------- 비밀번호 화면 (Jack·가족만 쓰기) ----------------
# Streamlit 앱은 공개로 두고, Secrets 의 APP_PASSWORD 를 아는 사람만 들어올 수 있게 합니다.
# 한 번 맞게 입력하면 이 기기(브라우저·안드로이드 앱)에 1년 동안 기억합니다 (쿠키에는 비밀번호가 아닌 확인값만 저장).
AUTH_COOKIE = "jb_auth"


def auth_token(pw):
    return hashlib.sha256(("jackbro-app:" + pw).encode()).hexdigest()[:40]


def password_gate():
    app_pw = get_key("APP_PASSWORD")
    if not app_pw:
        return  # 비밀번호를 정하지 않았으면 그냥 열림
    token = auth_token(str(app_pw))
    try:
        cookie = st.context.cookies.get(AUTH_COOKIE, "")
    except Exception:
        cookie = ""
    if st.session_state.get("authed") or hmac.compare_digest(cookie, token):
        st.session_state.authed = True
        if st.session_state.pop("save_cookie", False):
            # 앱 화면(부모 페이지)에 쿠키 저장 → 다음에 열 때 비밀번호를 묻지 않음
            components.html(
                "<script>var c='%s=%s; max-age=31536000; path=/; SameSite=Lax; Secure';"
                "try{window.parent.document.cookie=c}catch(e){}document.cookie=c;</script>" % (AUTH_COOKIE, token),
                height=0)
        return
    st.markdown('<meta name="robots" content="noindex, nofollow">', unsafe_allow_html=True)
    st.markdown("### 서울 정비지도")
    st.caption("초대받은 분만 쓸 수 있어요. 비밀번호를 입력해 주세요.")
    with st.form("login"):
        pw = st.text_input("비밀번호", type="password")
        ok = st.form_submit_button("들어가기", width="stretch")
    if ok:
        if hmac.compare_digest(pw.strip(), str(app_pw)):
            st.session_state.authed = True
            st.session_state.save_cookie = True
            st.rerun()
        st.error("비밀번호가 맞지 않아요.")
    st.stop()


password_gate()


@st.cache_data(show_spinner="데이터 불러오는 중...")
def load_all(t):
    trades = pd.read_parquet(TRADES)
    summary = scoring.summarize(trades)
    # 정비구역도 후보 한 줄로 추가 (재개발 구역은 빌라·단독 데이터가 없어 가격은 참고값)
    return trades, pd.concat([summary, scoring.zone_rows(summary)], ignore_index=True)


@st.cache_data(show_spinner="잠재 후보지 분석 중...")
def load_prospects(t):
    t, s = load_all(t)
    regs = geo.load_regions().fillna({"동": ""})
    return prospects.apt_prospects(s[s["종류"] != scoring.ZONE_KIND]), prospects.dong_prospects(t, scoring.load_zones(), regs)


NAVER_TYPES = {"apt": ("complexes", "APT:ABYG:JGC"),            # 아파트·아파트분양권·재건축
               "villa": ("houses", "VL:DDDGG:JWJT:SGJT:HOJT")}   # 빌라·단독·다가구·전원·상가주택


def naver_land(lat=None, lng=None, kind="apt", q="", zoom=17):
    """네이버 부동산 지도를 그 위치에서 바로 열기 (매매 매물·호가). 위치를 모르면 네이버 부동산 검색으로."""
    path, types = NAVER_TYPES[kind]
    has_pos = lat is not None and lng is not None and pd.notna(lat) and pd.notna(lng)
    if PHONE and has_pos:
        # 휴대폰에서는 new.land 주소가 모바일 첫 화면으로 바뀌어 위치가 사라지므로 모바일 지도 주소로 바로 연다.
        return f"https://m.land.naver.com/map/{lat:.6f}:{lng:.6f}:{zoom}/{types}/A1"
    if has_pos:
        return f"https://new.land.naver.com/{path}?ms={lat:.6f},{lng:.6f},{zoom}&a={types}&e=RETAIL"
    return f"https://new.land.naver.com/{path}?sk=" + quote(q) + f"&a={types}&e=RETAIL"


def dong_pos(gu, dong):
    r = regions[(regions["구"] == gu) & (regions["동"] == dong)]
    return (r.iloc[0]["위도"], r.iloc[0]["경도"]) if len(r) else (None, None)


def apt_pos(gu, dong, jibun):
    r = geo_df[geo_df["주소"] == geo.addr_key(gu, dong, jibun)].dropna()
    return (r.iloc[0]["위도"], r.iloc[0]["경도"]) if len(r) else (None, None)


def naver_buttons(lat, lng, q, where=st, zoom=16):
    """동네용: 아파트 매물 / 빌라·주택 매물 버튼 두 개."""
    c1, c2 = where.columns(2)
    c1.link_button("아파트 매물·호가", naver_land(lat, lng, "apt", q, zoom), width="stretch", type="primary")
    c2.link_button("빌라·주택 매물·호가", naver_land(lat, lng, "villa", q, zoom), width="stretch")


if not os.path.exists(TRADES):
    st.info("아직 데이터가 없어요. GitHub 저장소의 Actions 탭에서 '실거래가 자동 업데이트'를 실행해 주세요.")
    st.stop()

DATA_T = mtime(TRADES) + mtime(scoring.ZONES_PATH)
trades, summary = load_all(DATA_T)
DATA_DAY = f"{trades['계약일'].max():%-m월 %-d일}" if len(trades) else "-"
apt_pros, dong_pros = load_prospects(DATA_T)
geo_df = pd.concat([geo.load_geo(), st.session_state.get("extra_geo", pd.DataFrame(columns=["주소", "위도", "경도"]))])
regions = geo.load_regions().fillna({"동": ""})
for k in ("gu", "dong", "pick", "last_tip"):
    st.session_state.setdefault(k, None)


@st.cache_data
def load_registers(t):
    """건축물대장 요약 (주소 → 용적률·대지면적·세대수·용도지역). 아직 없으면 빈 사전."""
    b = bldg.load_bldg()
    return {r["주소"]: r for r in b.to_dict("records") if r.get("상태") in ("총괄표제부", "표제부")}


BLDG_T = mtime(bldg.BLDG_PATH)
registers = load_registers(BLDG_T)
zones_df = scoring.load_zones()


def zone_of(r):
    """단지·구역 한 줄 → zones.csv 의 구역 정보(dict). '(같은 동)'은 구역 안인지 몰라서 None."""
    name = r["이름"] if r["종류"] == ZK else str(r.get("정비구역") or "")
    if not name or name.endswith("(같은 동)"):
        return None
    z = zones_df[zones_df["구역명"] == name]
    return z.iloc[0].to_dict() if len(z) else None


def register_of(r):
    if r["종류"] != ZK:
        return registers.get(geo.addr_key(r["구"], r["동"], r["지번"]))
    mem = summary[(summary["종류"] == "아파트") & (summary["정비구역"] == r["이름"])]
    for m in mem.to_dict("records"):
        if geo.addr_key(m["구"], m["동"], m["지번"]) in registers:
            return registers[geo.addr_key(m["구"], m["동"], m["지번"])]
    return None


def far_txt(r):
    """목록 한 줄에 붙일 ' · 용적률 228%' (건축물대장에 값이 있을 때만)"""
    if r.get("종류") == ZK:
        return ""
    b = registers.get(geo.addr_key(r["구"], r["동"], r["지번"])) or {}
    v = pd.to_numeric(b.get("용적률"), errors="coerce")
    if not (pd.notna(v) and v > 0):  # 대장에 없으면 정비구역 자료(zones.csv)의 현재 용적률
        v = pd.to_numeric((zone_of(r) or {}).get("현재용적률"), errors="coerce") if r.get("정비구역") is not None else None
    return f" · 용적률 {v:.0f}%" if v is not None and pd.notna(v) and v > 0 else ""


def evaluate_row(r):
    item = {"종류": r["종류"], "연식": r.get("연식"),
            "건축년도": None if r["종류"] in (ZK, "아파트") or pd.isna(r.get("연식")) else pd.Timestamp.today().year - r["연식"]}
    return checks.evaluate(item, zone_of(r), register_of(r))


@st.cache_data(show_spinner=False)
def check_counts(t):
    """정비구역·건축물대장 자료가 있는 곳만 미리 판정 (🔴 숨기기·배지용). id → (🔴 개수, 🟡 개수)"""
    out = {}
    for r in summary.to_dict("records"):
        zoned = r["종류"] == ZK or (r["정비구역"] and not str(r["정비구역"]).endswith("(같은 동)"))
        if zoned or (r["종류"] != ZK and geo.addr_key(r["구"], r["동"], r["지번"]) in registers):
            e = evaluate_row(r)
            out["|".join([r["종류"], r["구"], r["동"], r["이름"], r["지번"]])] = (e["red"], e["yellow"])
    return out


COUNTS = check_counts((DATA_T, BLDG_T))


def badge(item_id):
    """목록에 붙이는 위험·주의 표시 (정비구역·건축물대장 자료가 있는 곳만)."""
    if item_id not in COUNTS:
        return ""
    red, yellow = COUNTS[item_id]
    out = f"<span class='tag red'>위험 {red}</span>" if red else ""
    return out + (f"<span class='tag yellow'>주의 {yellow}</span>" if yellow else "")


STEP_STYLE = {  # 상태: (점 테두리색, 점 채움색, 글자 굵기, 단계 이름 색)
    "done": (BRAND, BRAND, 400, INK),
    "now": (BRAND, "#fff", 700, INK),
    "todo": ("#C3CBC8", "#fff", 400, MUTE),
}


def stepper_html(tl):
    """사업 절차 진행 바 (세로). 채운 점 = 완료, 테두리 점 = 진행 중, 회색 = 진행 전, 빨간 점선 = 지위양도 금지 시작."""
    steps = tl["steps"]
    n = len(steps)
    done = sum(s["status"] == "done" for s in steps)
    a, b = tl["left"]
    now = f"{tl['now']} ({tl['idx'] + 1}/{n}단계)" if tl["idx"] >= 0 else f"정비구역 지정 전 (0/{n}단계)"
    out = [f"<div style='display:flex;justify-content:space-between;gap:8px;font-size:.86rem;font-weight:600'>"
           f"<span>지금 {now}</span><span style='white-space:nowrap;color:{SUB}'>입주까지 약 {a}~{b}년</span></div>",
           f"<div style='height:4px;background:{LINE};margin:8px 0 10px;display:flex'>"
           f"<div style='width:{(done + (tl['idx'] >= 0) * .5) / n * 100:.0f}%;background:{BRAND}'></div></div>"]
    for i, s in enumerate(steps):
        if s["lock"]:
            out.append(f"<div style='border-top:1px dashed {RISK};color:{RISK};font-size:.74rem;font-weight:600;"
                       f"margin:2px 0 4px 20px;padding-top:2px'>여기부터 사면 조합원 불가 (현금청산)</div>")
        ring, fill, weight, tcolor = STEP_STYLE[s["status"]]
        halo = "box-shadow:0 0 0 3px #CFE3E6;" if s["status"] == "now" else ""
        if s["status"] == "now":
            right = "진행 중" + (f" · {s['date']}" if s["date"] else "")
        else:
            right = s["date"] or (f"+약 {years_txt(s['years'])}" if s["status"] == "todo" and s["years"] else "")
        out.append(f"<div style='display:flex;align-items:center;gap:10px;min-height:26px;font-size:.86rem'>"
                   f"<i style='width:10px;height:10px;border-radius:50%;border:2px solid {ring};background:{fill};"
                   f"flex:none;{halo}'></i><span style='font-weight:{weight};color:{tcolor}'>{s['name']}</span>"
                   f"<span style='margin-left:auto;font-size:.76rem;color:{MUTE if s['status'] != 'now' else BRAND};"
                   f"white-space:nowrap'>{right}</span></div>")
    out.append(f"<div style='margin-top:6px;font-size:.74rem;color:{MUTE}'>남은 기간은 보통 걸리는 기간으로 계산했어요 "
               "(전국 평균 재건축·재개발 약 10년)</div>")
    return "<div>" + "".join(out) + "</div>"


def biz_cells(b):
    pct = lambda v: f"{v:.0f}%" if v else "-"
    hh = (f"{b['기존세대']:,.0f}→{b['계획세대']:,.0f}" if b["기존세대"] and b["계획세대"]
          else (f"{b['기존세대']:,.0f}" if b["기존세대"] else "-"))
    return [("현재 용적률", pct(b["현재용적률"]), b["출처"] or ""),
            ("계획 용적률", pct(b["계획용적률"]), f"상한 {pct(b['상한용적률'])}" if b["상한용적률"] else ""),
            ("세대수", hh, f"{b['증가율'] * 100:+.0f}%" if b["증가율"] is not None else ""),
            ("용도지역", (b["용도지역"] or "-").replace("일반주거지역", "일주").replace("제", "")[:12], ""),
            ("대지지분", f"{b['대지지분_평']:.1f}평" if b["대지지분_평"] else "-", "세대 평균"),
            ("비례율", pct(b["비례율"]), "")]


def project_section(r, e=None):
    """정비사업 탭: 진행 → 용적률·사업성 → 매수 체크 → 계약 전 서류 → 규정 요약 (결론은 위 머리말에)"""
    zone = zone_of(r)
    if zone is None and r["종류"] != ZK:
        zname = str(r.get("정비구역") or "")
        if zname.endswith("(같은 동)"):
            st.info(f"같은 동에 {zname[:-6]}이 있어요. 이 집이 구역 안인지 구청·조합에 꼭 확인하세요. 아래는 구역 밖 기준이에요.")
        elif r["종류"] == "아파트" and pd.notna(r.get("연식")) and r["연식"] < 25:
            st.info(f"{r['연식']:.0f}년차라 아직 재건축 대상이 아니에요(보통 30년부터 논의). 아래는 참고용이에요.")
    e = e or evaluate_row(r)
    st.markdown("<div class='h4'>사업 진행</div>" + stepper_html(e["timeline"]), unsafe_allow_html=True)
    st.markdown("<div class='h4'>용적률 · 사업성</div>" + grid_html(biz_cells(e["biz"])), unsafe_allow_html=True)
    if not registers:
        st.caption("현재 용적률·대지지분은 건축물대장 자료가 들어오면 매일 자동으로 채워져요.")

    html, group = ["<div class='h4'>매수 체크</div>"], None
    for c in e["checks"]:
        if c["group"] != group:
            group = c["group"]
            html.append(f"<div class='grp'>{group}</div>")
        html.append(f"<div class='ck'>{dot(c['level'])}<div><b>{c['name']}</b> {c['text']}</div></div>")
    html.append(f"<div style='font-size:.74rem;color:{MUTE};margin-top:6px'>{dot('green')}괜찮음 {dot('yellow')}주의 "
                f"{dot('red')}위험 {dot('gray')}확인 필요 · {checks.RULES_AS_OF} 규정 기준</div>")
    st.markdown("".join(html), unsafe_allow_html=True)
    with st.expander("계약 전 직접 확인할 서류"):
        for i, d in enumerate(checks.DOCS):
            st.checkbox(d, key=f"doc_{r['id']}_{i}")
        st.caption("체크 표시는 앱을 다시 열면 지워져요.")
    with st.expander("꼭 알아둘 규정 요약"):
        st.markdown(checks.RULES)
        if zone and zone.get("출처"):
            st.markdown(f"구역 정보 출처: [{zone.get('기준일', '')} 기사·고시]({zone['출처']}) · 확인일 {zone.get('확인일') or '-'}")
    st.caption("참고용 판정이에요. 계약 전에 조합·구청에 조합원 자격과 권리산정기준일을 꼭 확인하세요.")


def name_of(r):
    return r["이름"] or f"{r['동']} {r['지번']}"


def age(v):
    """연식 표시 (건축년도를 모르면 '연식 모름')."""
    return "연식 모름" if pd.isna(v) else f"{v:.0f}년차"


def kind_label(k):
    """종류 이름을 읽기 쉽게: 단독다가구 → 단독·다가구"""
    return {"단독다가구": "단독·다가구", "연립다세대": "연립·다세대"}.get(k, k)


def stage_short(s):
    """좁은 칸(태그·말풍선)용 단계 이름: 괄호 설명은 빼고 단어 중간에서 자르지 않음."""
    s = re.sub(r"\s*\(.*?\)", "", str(s)).strip()
    return s.split("·")[0] if len(s) > 10 else s


def years_txt(y):
    """+약 0.75년 → +약 9개월, 1.25년 → +약 1년 3개월"""
    m = round(y * 12)
    return f"{m // 12}년" * (m >= 12) + (" " * (m >= 12 and m % 12 > 0)) + (f"{m % 12}개월" if m % 12 else "")


def won(v):
    return f"{v / 10000:.1f}억" if v >= 10000 else f"{v:,.0f}만"


def pyeong(v):
    return f"{v / 10000:.2f}억" if v >= 10000 else f"{v:,.0f}만"


def score_color(s):
    return BRAND if s >= 40 else MUTE


LV_DOT = {"green": OK, "yellow": WARN, "red": RISK, "gray": "#B8C0C4"}


def dot(level):
    """판정 신호 점 (초록 괜찮음 · 노랑 주의 · 빨강 위험 · 회색 확인 필요)."""
    return f"<i class='dot' style='background:{LV_DOT[level]}'></i>"


def ticks(score):
    """점수 막대 5칸 (20점마다 한 칸)."""
    n = int(max(0, min(100, score)) // 20)
    return "<div class='ticks'>" + "".join(f"<u class='{'f' if i < n else ''}'></u>" for i in range(5)) + "</div>"


def chg(v):
    """가격 변화율: 오르면 빨강, 내리면 파랑 (증권 앱과 같은 색)."""
    if v is None or pd.isna(v):
        return ""
    return f"<span style='color:{UP if v > 0 else DOWN if v < 0 else SUB}'>{v * 100:+.1f}%</span>"


def row_html(rank, title, tags, meta, price="", price_sub="", score=None, why=""):
    """목록 한 줄: 순위 · 이름+표시 · 설명 · 가격 · 점수."""
    p = f"<div class='p'><b>{price}</b>{price_sub}</div>" if price else ""
    sc = f"<div class='s'><b style='color:{score_color(score)}'>{score:.0f}</b>{ticks(score)}</div>" if score is not None else ""
    w = f"<div class='why'>{why}</div>" if why else ""
    return (f"<div class='r'><div class='n'>{rank}</div><div class='b'><div class='t'>{title}{tags}</div>"
            f"<div class='m'>{meta}</div>{w}</div>{p}{sc}</div>")


def grid_html(cells):
    """핵심 숫자 표 (3칸씩). cells = [(이름, 값, 아래 설명), ...]"""
    return "<div class='grid'>" + "".join(
        f"<div><p>{k}</p><b>{v}</b><em>{sub or '&nbsp;'}</em></div>" for k, v, sub in cells) + "</div>"


def verdict_html(level, text, title=None):
    color = LV_DOT[level]
    bg = {"green": "#EEF6F1", "yellow": "#FBF6EC", "red": "#FBEFEE", "gray": PAPER}[level]
    head = title or {"green": "매수 검토 가능", "yellow": "조건부 검토", "red": "매수 주의", "gray": "확인 필요"}[level]
    return f"<div class='verdict' style='border-color:{color};background:{bg}'><b>{head}</b>{text}</div>"


def style_fig(fig, height=None):
    """그래프를 앱 글꼴·색에 맞추기."""
    fig.update_layout(margin=dict(l=0, r=0, t=10, b=0), font=dict(family="IBM Plex Sans KR, sans-serif", color=SUB, size=12),
                      plot_bgcolor="#fff", paper_bgcolor="#fff", **({"height": height} if height else {}))
    fig.update_xaxes(showgrid=False, linecolor=LINE)
    fig.update_yaxes(gridcolor="#EEF1F0", zeroline=False)
    return fig


# ---------------- 화면 나누기 ----------------
# 노트북: 왼쪽 패널(검색·필터·정보·목록) + 오른쪽 큰 지도 / 휴대폰: 위 검색·필터 → 지도 → 아래 정보 패널
if IS_DESKTOP:
    right, left = st.columns([2, 3], gap="medium")

# ---------------- 위쪽 바: 검색 · 구/동 · 필터 칩 ----------------
ALL_GU, ALL_DONG = "서울 전체", "동 전체"
PRICE_CHIPS = {"~10억": 10, "~15억": 15, "~20억": 20, "~30억": 30, "가격 전체": 200}
AGE_CHIPS = {"연식 전체": 0, "10년+": 10, "20년+": 20, "25년+": 25, "30년+": 30}


def _logo():
    """앱 아이콘(낡은 집 → 새 아파트) 그림을 위쪽 바 로고로 씁니다."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "icon.png")
    with open(path, "rb") as f:
        return "data:image/png;base64," + base64.b64encode(f.read()).decode()


LOGO = _logo()


def clear_search():
    st.session_state.q = ""


def pick_search(gu, dong, item_id):
    st.session_state.gu, st.session_state.dong, st.session_state.pick = gu, dong, item_id
    st.session_state.q = ""


with (right if IS_DESKTOP else st.container()):
    with st.container(key="topbar"):
        st.markdown(f'<div class="brand"><img src="{LOGO}" alt="">서울 정비지도<small>실거래 {DATA_DAY} 기준</small></div>', unsafe_allow_html=True)
        q = st.text_input("검색", placeholder="단지·동 이름 검색 (예: 성산시영, 공덕동)", key="q",
                          label_visibility="collapsed").strip()
        if q:
            dong_hits = summary[summary["동"].str.contains(q, regex=False)][["구", "동"]].drop_duplicates().head(4)
            apt_hits = summary[summary["이름"].str.contains(q, regex=False)].sort_values("거래수", ascending=False).head(6)
            with st.container(key="search_results"):
                if dong_hits.empty and apt_hits.empty:
                    st.caption("검색 결과가 없어요.")
                for d in dong_hits.itertuples():
                    st.button(f"{d.구} {d.동} · 동네", key=f"sd_{d.구}_{d.동}", width="stretch",
                              on_click=pick_search, args=(d.구, d.동, None))
                for a in apt_hits.to_dict("records"):
                    aid = "|".join([a["종류"], a["구"], a["동"], a["이름"], a["지번"]])
                    price = won(a["최근가_만원"]) if pd.notna(a["최근가_만원"]) else a.get("정비단계", "")
                    st.button(f"{a['이름']} · {a['구']} {a['동']} · {price}",
                              key=f"sa_{aid}", width="stretch", on_click=pick_search, args=(a["구"], a["동"], aid))
                st.button("검색 닫기", key="q_close", on_click=clear_search)

        gus = [ALL_GU] + sorted(summary["구"].unique())
        c_gu, c_dong = st.columns(2)
        gu_pick = c_gu.selectbox("구", gus, index=gus.index(st.session_state.gu) if st.session_state.gu in gus else 0,
                                 label_visibility="collapsed")
        if (gu_pick if gu_pick != ALL_GU else None) != st.session_state.gu:
            st.session_state.gu = gu_pick if gu_pick != ALL_GU else None
            st.session_state.dong = st.session_state.pick = None
            st.rerun()
        dongs = [ALL_DONG] + (sorted(summary.loc[summary["구"] == st.session_state.gu, "동"].unique())
                              if st.session_state.gu else [])
        dong_pick = c_dong.selectbox("동", dongs, disabled=not st.session_state.gu, label_visibility="collapsed",
                                     index=dongs.index(st.session_state.dong) if st.session_state.dong in dongs else 0)
        if st.session_state.gu and (dong_pick if dong_pick != ALL_DONG else None) != st.session_state.dong:
            st.session_state.dong = dong_pick if dong_pick != ALL_DONG else None
            st.session_state.pick = None
            st.rerun()

        # 필터 칩 (누르면 바로 바뀜)
        all_kinds = sorted(summary["종류"].unique())
        kinds = st.pills("종류", all_kinds, selection_mode="multi", default=all_kinds, key="chip_kind", format_func=kind_label,
                         label_visibility="collapsed") or all_kinds
        price_chip = st.pills("가격", list(PRICE_CHIPS), default="~15억", key="chip_price",
                              label_visibility="collapsed") or "가격 전체"
        age_chip = st.pills("연식", list(AGE_CHIPS), default="25년+", key="chip_age2",
                            label_visibility="collapsed") or "연식 전체"
        budget, min_age = PRICE_CHIPS[price_chip], AGE_CHIPS[age_chip]

        with st.expander("상세 설정 · 점수 기준"):
            zone_any = st.checkbox("정비구역 안 단지는 예산·연식과 상관없이 포함", value=True)
            f1, f2 = st.columns(2)
            show = f1.radio("말풍선 표시", ["평당가", "거래가"], horizontal=True)
            basemap = f2.radio("지도 종류", ["일반", "위성"], horizontal=True)
            st.markdown("**투자점수 비중** (중요할수록 크게)")
            weights = {"정비": st.slider("정비사업 단계", 0, 10, 5), "연식": st.slider("연식(노후도)", 0, 10, 2),
                       "저평가": st.slider("주변 대비 저평가", 0, 10, 2), "가격흐름": st.slider("최근 가격 흐름", 0, 10, 1)}
            st.markdown("**화면 모드**")
            view_keys = list(VIEW_LABELS)
            view_new = st.radio("화면 모드", view_keys, index=view_keys.index(view_pref), format_func=VIEW_LABELS.get,
                                horizontal=True, label_visibility="collapsed",
                                help="자동: 휴대폰은 모바일 화면, 노트북·태블릿은 목록과 지도를 나란히 보는 넓은 화면")
            if view_new != view_pref:
                if view_new == "auto":
                    st.query_params.pop("view", None)
                else:
                    st.query_params["view"] = view_new
                st.rerun()

in_zone = summary["정비구역"] != ""
fits = (summary["최근가_만원"] <= budget * 10000) & (summary["연식"].isna() | (summary["연식"] >= min_age))
base = summary[summary["종류"].isin(kinds) & (fits | (summary["종류"] == ZK) | (zone_any & in_zone))]
ranked = scoring.score(base, weights)
ranked["id"] = ranked["종류"] + "|" + ranked["구"] + "|" + ranked["동"] + "|" + ranked["이름"] + "|" + ranked["지번"]
ranked["주소"] = [geo.addr_key(g, d, j) for g, d, j in zip(ranked["구"], ranked["동"], ranked["지번"])]
ranked = ranked.merge(geo_df.dropna().drop_duplicates("주소"), on="주소", how="left")
# 정비구역 위치: 구역 안 단지가 있으면 그 위치, 없으면 동 중심 (같은 동 여러 구역은 살짝 띄움)
_dong_pos = regions[regions["동"] != ""].set_index(["구", "동"])[["위도", "경도"]]
_seen = {}
for ix in ranked.index[ranked["종류"] == ZK]:
    z = ranked.loc[ix]
    mem = ranked[(ranked["종류"] != ZK) & (ranked["정비구역"] == z["이름"]) & ranked["위도"].notna()]
    if len(mem):
        ranked.loc[ix, ["위도", "경도"]] = [mem["위도"].mean(), mem["경도"].mean() + 0.0015]
    elif (z["구"], z["동"]) in _dong_pos.index:
        k = _seen[(z["구"], z["동"])] = _seen.get((z["구"], z["동"]), -1) + 1
        lat, lng = _dong_pos.loc[(z["구"], z["동"])]
        ranked.loc[ix, ["위도", "경도"]] = [lat + 0.0016 * k, lng + 0.0022 * (k % 2)]

scope = ranked
if st.session_state.gu:
    scope = scope[scope["구"] == st.session_state.gu]
if st.session_state.dong:
    scope = scope[scope["동"] == st.session_state.dong]


def tone(score):
    """지도 말풍선 색: 60점 이상 청록 채움 · 40점 이상 청록 테두리 · 그 외 흰색"""
    return "hi" if score >= 60 else "mid" if score >= 40 else "low"


TONES = {  # 바탕, 글자, 테두리, 아래 글자
    "hi": (BRAND, "#fff", BRAND, "#B9DCE2"),
    "mid": ("#fff", BRAND, BRAND, SUB),
    "low": ("#fff", INK, "#C9D0CD", MUTE),
    "zone": (ZONE, "#fff", ZONE, "#F0CFDD"),
    "sel": (INK, "#fff", INK, "#AEB7BE"),
}


def bubble(top_line, sub_line, kind, selected=False, compact=False):
    bg, fg, bd, sc = TONES["sel" if selected else kind]
    pad, fs, sfs = ("2px 6px 3px", 11, 9.5) if compact else ("3px 7px 4px", 12, 10)
    sub = f'<div style="font-size:{sfs}px;font-weight:500;color:{sc};margin-top:1px">{sub_line}</div>' if sub_line else ""
    return (f'<div style="position:absolute;transform:translate(-50%,-100%);text-align:center">'
            f'<div style="background:{bg};color:{fg};border:1px solid {bd};border-radius:6px;padding:{pad};'
            f'font:600 {fs}px/1.25 \'IBM Plex Sans KR\',-apple-system,sans-serif;font-feature-settings:\'tnum\';'
            f'white-space:nowrap;box-shadow:0 1px 3px rgba(23,33,43,.18)">{top_line}{sub}</div>'
            f'<div style="width:0;height:0;margin:-1px auto 0;border-left:5px solid transparent;'
            f'border-right:5px solid transparent;border-top:6px solid {bd}"></div></div>')


MAP_FONT = ('<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+KR:wght@500;600&display=swap" '
            'rel="stylesheet">')


ESRI = "https://server.arcgisonline.com/ArcGIS/rest/services"


def new_map(lat, lng, zoom):
    m = _new_map(lat, lng, zoom)
    m.get_root().header.add_child(folium.Element(MAP_FONT))
    return m


def _new_map(lat, lng, zoom):
    if basemap == "위성":
        m = folium.Map(location=[lat, lng], zoom_start=zoom, tiles=None, zoom_control=False, zoom_snap=0.25)
        folium.TileLayer(f"{ESRI}/World_Imagery/MapServer/tile/{{z}}/{{y}}/{{x}}", attr="Esri, Maxar, Earthstar Geographics",
                         max_zoom=19).add_to(m)
        folium.TileLayer(f"{ESRI}/Reference/World_Boundaries_and_Places/MapServer/tile/{{z}}/{{y}}/{{x}}",
                         attr="Esri", overlay=True, max_zoom=19).add_to(m)
        return m
    return folium.Map(location=[lat, lng], zoom_start=zoom, tiles="OpenStreetMap", zoom_control=False, zoom_snap=0.25)


def region_map(df, by, pos, zoom):
    agg = (df.groupby(by).agg(n=("id", "size"), 평당=("평당가_만원", "median"), best=("투자점수", "max"))
             .reset_index().merge(pos, on=by, how="inner"))
    if agg.empty:
        return None
    m = new_map(agg["위도"].mean(), agg["경도"].mean(), zoom)
    for r in agg.itertuples():
        name = getattr(r, by[-1])
        # 서울 전체에서는 말풍선이 겹치지 않게 짧게: 구 이름 + 평당가만
        sub = pyeong(r.평당) if len(by) == 1 else f"{pyeong(r.평당)} · {r.n}곳"
        html = bubble(name, sub, tone(r.best), compact=True)
        folium.Marker([r.위도, r.경도], icon=folium.DivIcon(html=html, icon_size=(0, 0)), tooltip=f"R|{name}").add_to(m)
    # 지도 칸 크기에 맞춰 모든 말풍선이 보이도록 확대 (위쪽은 말풍선 높이만큼 여유)
    m.fit_bounds([[agg["위도"].min(), agg["경도"].min()], [agg["위도"].max(), agg["경도"].max()]],
                 padding_top_left=(30, 50), padding_bottom_right=(30, 10))
    return m


def head_html(title, meta, level=None, text=None, vtitle=None):
    """상세 화면 머리말: 이름 · 한 줄 설명 · 결론."""
    v = verdict_html(level, text, vtitle) if level else ""
    return f"<div class='hd'><h2>{title}</h2><div class='m'>{meta}</div>{v}</div>"


def zone_card(r):
    """정비구역을 눌렀을 때 보여주는 화면."""
    e = evaluate_row(r)
    lv, text = e["summary"]
    st.markdown(head_html(r["이름"], f"<span class='tag z'>{r['유형']}</span> {r['구']} {r['동']} · {r['정비단계']}"
                          f" (기준 {r['기준일']})", lv, text), unsafe_allow_html=True)
    ref = r["참고평당가_만원"]
    st.markdown(grid_html([
        ("평당가", pyeong(ref) if pd.notna(ref) else "-", r["가격기준"]),
        ("동 6개월 변화", chg(r["동_상승률"]) or "-", "실거래 기준"),
        ("투자점수", f"<span style='color:{score_color(r['투자점수'])}'>{r['투자점수']:.0f}</span>", "100점 만점"),
    ]), unsafe_allow_html=True)
    if r["메모"]:
        st.caption(r["메모"])
    mem = ranked[(ranked["종류"] != ZK) & (ranked["정비구역"] == r["이름"])]
    if len(mem):
        st.markdown("<div class='h4'>구역 안 단지</div>" + "".join(
            f"<div class='ck'><div><b>{name_of(m)}</b> {won(m['최근가_만원'])} · 평당 {pyeong(m['평당가_만원'])} · "
            f"{age(m['연식'])}</div></div>" for m in mem.to_dict("records")), unsafe_allow_html=True)
    else:
        st.caption("구역 안 빌라·단독 실거래 자료가 아직 없어서, 가격은 같은 동 아파트 평당가를 참고로 보여줘요. "
                   "연립·다세대, 단독·다가구 API가 승인되면 구역 안 매물과 가격이 여기에 나와요.")
    zl, zg = (r["위도"], r["경도"]) if pd.notna(r["위도"]) else dong_pos(r["구"], r["동"])
    naver_buttons(zl, zg, f"{r['구']} {r['동']}", zoom=17)
    l1, l2 = st.columns(2)
    l1.link_button("카카오맵에서 찾기", "https://map.kakao.com/?q=" + quote(f"서울 {r['구']} {r['동']} {r['이름']}"),
                   width="stretch")
    if r["출처"]:
        l2.link_button("출처 기사 보기", r["출처"], width="stretch")
    z1, z2 = st.tabs(["정비사업", "점수 근거"])
    with z1:
        project_section(r, e)
    with z2:
        score_parts(r)


def score_parts(r):
    parts = pd.DataFrame({"지표": ["정비사업 단계", "연식(노후도)", "저평가", "가격 흐름"],
                          "점수": [r["정비점수"], r["연식점수"], r["저평가점수"], r["가격흐름점수"]]})
    fig = px.bar(parts, x="점수", y="지표", orientation="h", range_x=[0, 100], text="점수")
    fig.update_traces(marker_color=BRAND, texttemplate="%{text:.0f}", textposition="outside", cliponaxis=False)
    style_fig(fig, 190).update_yaxes(title=None, gridcolor="#fff").update_xaxes(title=None)
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})


def price_chart(q, height=200):
    if q.empty:
        st.caption("거래 자료가 없어요.")
        return
    fig = px.line(q, x="분기", y="평당가_만원", markers=True, hover_data={"거래수": True})
    fig.update_traces(line_color=BRAND, marker=dict(size=5))
    style_fig(fig, height).update_layout(yaxis_title="평당가(만원, 분기)", xaxis_title=None)
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})


def dong_card(gu, dong):
    """동을 골랐을 때: 동네 시세와 재개발·재건축 가능성, 매물 보러 가기."""
    d = dong_pros[(dong_pros["구"] == gu) & (dong_pros["동"] == dong)]
    st.markdown(head_html(f"{gu} {dong}", "동네 시세와 재개발·재건축 가능성"), unsafe_allow_html=True)
    if len(d):
        d = d.iloc[0]
        st.markdown(grid_html([
            ("평당가(1년)", pyeong(d["평당가_만원"]) if pd.notna(d["평당가_만원"]) else "-", f"거래 {d['거래수_12개월']:.0f}건"),
            ("84㎡ 환산", won(d["84환산_만원"]) if pd.notna(d["84환산_만원"]) else "-", chg(d["상승률"]) + " 6개월"
             if pd.notna(d["상승률"]) else ""),
            ("가능성 점수", f"<span style='color:{score_color(d['가능성점수'])}'>{d['가능성점수']:.0f}</span>", "100점 만점"),
        ]) + f"<div style='font-size:.8rem;color:{SUB};margin:4px 0 8px'>{d['이유']}</div>", unsafe_allow_html=True)
    price_chart(prospects.monthly_price(trades, gu, dong))
    naver_buttons(*dong_pos(gu, dong), f"{gu} {dong}")
    st.caption("지도의 단지 말풍선을 누르면 그 단지 정보가 나와요.")



def add_zone_markers(fmap, df, small):
    """서울·구 지도에도 정비구역을 주황색으로 표시 (누르면 그 구역으로 이동)."""
    if fmap is None:
        return
    for r in df[(df["종류"] == ZK) & df["위도"].notna()].itertuples():
        if small:
            folium.CircleMarker([r.위도, r.경도], radius=6, color="#fff", weight=2, fill=True, fill_color=ZONE,
                                fill_opacity=1, tooltip=f"C|{r.id}").add_to(fmap)
        else:
            html = bubble(r.이름, stage_short(r.정비단계), "zone", compact=True)
            folium.Marker([r.위도, r.경도], icon=folium.DivIcon(html=html, icon_size=(0, 0)),
                          tooltip=f"C|{r.id}", z_index_offset=1000).add_to(fmap)


def go_to(item_id):
    """후보(단지·정비구역)를 골라 지도를 그 동으로 옮기기. id = 종류|구|동|이름|지번"""
    parts = item_id.split("|")
    st.session_state.gu, st.session_state.dong, st.session_state.pick = parts[1], parts[2], item_id


def prospect_tab():
    """아직 정비구역이 아니어도 재건축·재개발 가능성이 높아 보이는 곳."""
    gu = st.session_state.gu
    where = " ".join(x for x in [gu, st.session_state.dong] if x) or "서울 전체"
    mode = st.segmented_control("보기", ["재개발·재건축 동네", "재건축 단지(30년+)"], default="재개발·재건축 동네",
                                label_visibility="collapsed", key="pros_mode2") or "재개발·재건축 동네"
    with st.expander("점수는 이렇게 매겨요"):
        st.markdown(
            "- **동네**: 30년 넘은 건물 비율 40% · 구 평균보다 싼 정도 25% · 같은/이웃 동 정비구역·모아타운 20% · "
            "최근 6개월 가격 흐름 15%\n"
            "- **단지**: 연식 45% · 구 안에서 평당가 낮은 정도 25% · 거래 활발 15% · 동 가격 흐름 15%\n"
            "- 지금은 **아파트 실거래만** 있어서 빌라·단독 노후도는 빠져 있어요. 빌라·단독 API가 승인되면 자동으로 들어가요.\n"
            "- **시세**는 국토부 실거래가, **매물·호가**는 공개 API가 없어서 네이버 부동산 버튼으로 확인해요.")
    if mode.startswith("재개발"):
        d = dong_pros if not gu else dong_pros[dong_pros["구"] == gu]
        st.caption(f"{where} · 가능성 높은 동네 상위 {min(len(d), 20)}곳 · 가격은 84㎡ 환산")
        for i, r in enumerate(d.head(20).to_dict("records"), 1):
            with st.container(key=f"row_pd_{i}"):
                a, b = st.columns([5, 1], vertical_alignment="center")
                over = " <span class='tag red'>예산 초과</span>" if pd.notna(r["84환산_만원"]) and r["84환산_만원"] > budget * 10000 else ""
                meta = f"평당 {pyeong(r['평당가_만원'])}" if pd.notna(r["평당가_만원"]) else "최근 1년 거래 없음"
                price = won(r["84환산_만원"]) if pd.notna(r["84환산_만원"]) else ""
                a.markdown(row_html(i, f"{r['구']} {r['동']}", over, meta, price, chg(r["상승률"]), r["가능성점수"],
                                    r["이유"]), unsafe_allow_html=True)
                if b.button("보기", key=f"pd_{i}", width="stretch"):
                    st.session_state.gu, st.session_state.dong, st.session_state.pick = r["구"], r["동"], None
                    st.rerun()
    else:
        a_ = apt_pros if not gu else apt_pros[apt_pros["구"] == gu]
        if st.session_state.dong:
            a_ = a_[a_["동"] == st.session_state.dong]
        a_ = a_[(a_["최근가_만원"] <= budget * 10000)] if st.checkbox("예산 안의 단지만", value=True, key="pros_budget") else a_
        st.caption(f"{where} · 정비구역 밖 30년 안팎 아파트 {len(a_):,}곳 중 상위 20곳")
        for i, r in enumerate(a_.head(20).to_dict("records"), 1):
            pid = "|".join(["아파트", r["구"], r["동"], r["이름"], r["지번"]])
            with st.container(key=f"row_pa_{i}"):
                a, b = st.columns([5, 1], vertical_alignment="center")
                a.markdown(row_html(i, name_of(r), badge(pid),
                                    f"{r['구']} {r['동']}{far_txt({**r, '종류': '아파트'})} · 평당 {pyeong(r['평당가_만원'])} · 거래 {r['거래수']}건",
                                    won(r["최근가_만원"]), f"<span style='color:{MUTE}'>{r['최근거래일']:%y.%m}</span>",
                                    r["가능성점수"], r["이유"]), unsafe_allow_html=True)
                if b.button("지도", key=f"pa_{i}", width="stretch"):
                    go_to(pid)
                    st.rerun()



if not IS_DESKTOP:
    right = left = st.container()

# ---------------- 지도 ----------------
with left:
    level = "dong" if st.session_state.dong else "gu" if st.session_state.gu else "seoul"
    # 위로 돌아가기 버튼 (안드로이드 앱의 뒤로가기 버튼도 '◀' 버튼을 눌러 줍니다)
    if level != "seoul":
        navrow = st.container(key="navrow")
        n1, n2, _ = navrow.columns([1, 1, 2]) if IS_DESKTOP else navrow.columns([3, 2, 2])
        up = f"◀ {st.session_state.gu}" if level == "dong" else "◀ 서울 전체"
        if n1.button(up, key="nav_up", width="stretch"):
            st.session_state.dong, st.session_state.pick = None, None
            if level == "gu":
                st.session_state.gu = None
            st.rerun()
        if n2.button("처음으로", key="nav_home", width="stretch"):
            st.session_state.gu = st.session_state.dong = st.session_state.pick = None
            st.rerun()
    if level == "seoul":
        fmap = region_map(scope, ["구"], regions[regions["동"] == ""][["구", "위도", "경도"]], 11)
        hint = "구를 누르면 동별로 보여요"
        add_zone_markers(fmap, scope, small=True)
    elif level == "gu":
        fmap = region_map(scope, ["구", "동"], regions[regions["동"] != ""][["구", "동", "위도", "경도"]], 13)
        hint = "동을 누르면 단지별로 보여요"
        add_zone_markers(fmap, scope, small=False)
    else:
        pts = scope.dropna(subset=["위도"]).head(400)
        fmap = None
        if len(pts):
            fmap = new_map(pts["위도"].mean(), pts["경도"].mean(), 16)
            for r in pts.itertuples():
                if r.종류 == ZK:
                    html = bubble(r.이름, f"{stage_short(r.정비단계)} · {r.투자점수:.0f}점", "zone",
                                  r.id == st.session_state.pick)
                else:
                    val = pyeong(r.평당가_만원) if show == "평당가" else won(r.최근가_만원)
                    html = bubble(val, f"{(r.이름 or '')[:7]} · {r.투자점수:.0f}점", tone(r.투자점수),
                                  r.id == st.session_state.pick)
                folium.Marker([r.위도, r.경도], icon=folium.DivIcon(html=html, icon_size=(0, 0)),
                              tooltip=f"C|{r.id}").add_to(fmap)
        hint = f"말풍선: {show} · 단지명 · 점수"
        missing = scope[scope["위도"].isna() & (scope["종류"] != ZK)]
        if len(missing) and get_key("KAKAO_REST_KEY"):
            if st.button(f"지도에 없는 {len(missing)}곳(빌라·단독 등) 위치 찾기"):
                with st.spinner("위치 찾는 중..."):
                    new = geo.locate_places(get_key("KAKAO_REST_KEY"), missing[["구", "동", "지번", "이름"]],
                                            geo_df, limit=300, log=lambda _: None)
                st.session_state.extra_geo = pd.concat([st.session_state.get("extra_geo"), new])
                st.rerun()

    if fmap is None:
        st.info("이 조건에 맞는 곳이 없거나 아직 위치 정보가 없어요. 필터를 바꿔 보세요.")
    else:
        # 위치가 바뀔 때마다 지도를 새로 만들어, 예전 클릭이 남아 있지 않게 합니다 (같은 곳을 다시 눌러도 동작)
        loc = (st.session_state.gu, st.session_state.dong)
        if st.session_state.get("last_loc") != loc:
            st.session_state.last_loc = loc
            st.session_state.nav_n = st.session_state.get("nav_n", 0) + 1
        map_key = f"map_{level}_{loc[0]}_{loc[1]}_{basemap}_{st.session_state.nav_n}"
        out = st_folium(fmap, height=MAP_H, width=None, key=map_key,
                        returned_objects=["last_object_clicked_tooltip"])
        st.markdown(f"<div class='legend'><span><i class='sw' style='background:{BRAND}'></i>60점 이상</span>"
                    f"<span><i class='sw' style='border:1.5px solid {BRAND}'></i>40점 이상</span>"
                    f"<span><i class='sw' style='background:{ZONE}'></i>정비구역</span><span>{hint}</span></div>",
                    unsafe_allow_html=True)
        # 지도마다 마지막으로 처리한 클릭을 따로 기억합니다. 돌아가기로 예전 지도가 다시 열릴 때
        # 그 지도에 남아 있던 예전 클릭 때문에 다시 안으로 들어가 버리는 문제를 막습니다.
        tips = st.session_state.setdefault("map_tips", {})
        tip = (out or {}).get("last_object_clicked_tooltip")
        if tip and tip != tips.get(map_key):
            tips[map_key] = tip
            kind, val = tip.split("|", 1)
            if kind == "R" and level == "seoul":
                st.session_state.gu = val
            elif kind == "R" and level == "gu":
                st.session_state.dong = val
            elif kind == "C":
                go_to(val)
            st.rerun()

# ---------------- 선택한 단지 정보 ----------------
with right if not IS_DESKTOP else right.container(height=PANEL_H, border=False):
    sel = ranked[ranked["id"] == st.session_state.pick]
    has_card = bool(len(sel)) or bool(st.session_state.dong)
    # 휴대폰: 단지·동 정보를 지도 아래에 굵은 구분선으로 나눠 보여줍니다
    with (st.container(key="sheet") if has_card and not IS_DESKTOP else st.container()):
        if not len(sel) and st.session_state.dong:
            dong_card(st.session_state.gu, st.session_state.dong)
        if len(sel) and sel.iloc[0]["종류"] == ZK:
            zone_card(sel.iloc[0])
        elif len(sel):
            r = sel.iloc[0]
            e = evaluate_row(r)
            lv, text = e["summary"]
            meta = f"{kind_label(r['종류'])} · {r['구']} {r['동']} · {age(r['연식'])} · 거래 {r['거래수']}건"
            if str(r["정비구역"]).endswith("(같은 동)"):
                meta += (f"<br><span class='tag z'>같은 동 정비구역</span> {r['정비구역'][:-6]} · {r['정비단계']}"
                         " (이 집이 구역 안인지는 확인 필요)")
            elif r["정비구역"]:
                meta += f"<br><span class='tag z'>정비구역</span> {r['정비구역']} · {r['정비단계']}"
            st.markdown(head_html(name_of(r), meta, lv, text), unsafe_allow_html=True)
            ap = apt_pros[(apt_pros["구"] == r["구"]) & (apt_pros["동"] == r["동"]) & (apt_pros["이름"] == r["이름"])
                          & (apt_pros["지번"] == r["지번"])]
            b = e["biz"]
            pct_ = lambda v: f"{v:.0f}%" if v else "-"
            second = [("현재 용적률", pct_(b["현재용적률"]), b["출처"] or "건축물대장 대기"),
                      ("용도지역", (b["용도지역"] or "-").replace("일반주거지역", "일주").replace("제", "")[:12], ""),
                      (("재건축 가능성", f"{ap.iloc[0]['가능성점수']:.0f}", "정비구역 밖 기준") if len(ap) and not r["정비구역"]
                       else ("대지지분", f"{b['대지지분_평']:.1f}평" if b["대지지분_평"] else "-", "세대 평균"))]
            st.markdown(grid_html([
                ("최근 거래", won(r["최근가_만원"]), f"{r['최근거래일']:%Y.%m}"),
                ("평당가", pyeong(r["평당가_만원"]), (chg(r["동_상승률"]) + " 동 6개월") if pd.notna(r["동_상승률"]) else ""),
                ("투자점수", f"<span style='color:{score_color(r['투자점수'])}'>{r['투자점수']:.0f}</span>", "100점 만점"),
            ] + second), unsafe_allow_html=True)
            if len(ap) and not r["정비구역"]:
                st.caption(f"재건축 가능성 {ap.iloc[0]['가능성점수']:.0f}점 · {ap.iloc[0]['이유']}")
            st.link_button("매물·호가 보기 (네이버 부동산)",
                           naver_land(r["위도"], r["경도"], "apt" if r["종류"] == "아파트" else "villa",
                                      f"{r['동']} {name_of(r)}"), width="stretch", type="primary")
            l1, l2 = st.columns(2)
            if pd.notna(r["위도"]):
                ll = f"{r['위도']:.6f},{r['경도']:.6f}"
                l1.link_button("로드뷰", f"https://map.kakao.com/link/roadview/{ll}", width="stretch")
                l2.link_button("카카오맵", f"https://map.kakao.com/link/map/{quote(name_of(r))},{ll}", width="stretch")
            else:
                l1.link_button("카카오맵에서 찾기", "https://map.kakao.com/?q=" + quote(f"서울 {r['구']} {r['동']} {name_of(r)}"),
                               width="stretch")
            h = scoring.prepare(trades[(trades["구"] == r["구"]) & (trades["동"] == r["동"]) & (trades["종류"] == r["종류"])])
            h = h[(h["이름"] == r["이름"]) & (h["지번"] == r["지번"])].copy()
            h["거래가(억)"] = h["거래금액_만원"] / 10000
            h["면적"] = h["전용면적"].round(0).astype("Int64").astype(str) + "㎡"
            t0, t1, t2, t3 = st.tabs(["정비사업", "시세", "점수 근거", "거래 내역"])
            with t0:
                project_section(r, e)
            with t1:
                fig = px.scatter(h, x="계약일", y="거래가(억)", color="면적")
                fig.update_traces(marker=dict(size=7, opacity=.85))
                style_fig(fig, 260).update_layout(legend=dict(orientation="h", y=-0.25, title=None), xaxis_title=None)
                st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
            with t2:
                score_parts(r)
            with t3:
                st.dataframe(h[["계약일", "거래가(억)", "전용면적", "층"]].sort_values("계약일", ascending=False),
                             width="stretch", hide_index=True, height=220,
                             column_config={"계약일": st.column_config.DateColumn(format="YYYY.MM.DD"),
                                            "거래가(억)": st.column_config.NumberColumn(format="%.2f")})

    # ---------------- 아래: 후보 순위 / 잠재 후보지 / 정비구역 ----------------
    # 휴대폰에서는 이 메뉴가 화면 맨 아래에 붙어 있어요
    LISTS = ["후보 순위", "잠재 후보지", "정비구역"]
    st.markdown("<div style='height:10px'></div>", unsafe_allow_html=True)
    with st.container(key="listnav"):
        list_pick = st.segmented_control("목록", LISTS, default=LISTS[0], key="list_pick",
                                         label_visibility="collapsed", width="stretch") or LISTS[0]
    if list_pick == "후보 순위":
        where = " ".join(x for x in [st.session_state.gu, st.session_state.dong] if x) or "서울 전체"
        hide_red = st.checkbox("위험 표시가 있는 곳 숨기기 (지금 사면 조합원이 안 되는 곳 등)", key="hide_red")
        lst = scope[[COUNTS.get(i, (0, 0))[0] == 0 for i in scope["id"]]] if hide_red else scope
        st.markdown(f"<div style='display:flex;justify-content:space-between;align-items:baseline;margin-top:4px'>"
                    f"<b>투자 후보 {len(lst):,}곳</b><span style='font-size:.78rem;color:{MUTE}'>{where} · 상위 20곳</span></div>",
                    unsafe_allow_html=True)
        for i, r in enumerate(lst.head(20).to_dict("records"), 1):
            with st.container(key=f"row_rk_{i}"):
                a, b = st.columns([5, 1], vertical_alignment="center")
                if r["종류"] == ZK:
                    ref = r["참고평당가_만원"]
                    a.markdown(row_html(i, name_of(r), f"<span class='tag z'>{r['유형']}</span>{badge(r['id'])}",
                                        f"{r['정비단계']} · {r['구']} {r['동']} · 기준 {r['기준일']}",
                                        pyeong(ref) if pd.notna(ref) else "", f"<span style='color:{MUTE}'>평당</span>",
                                        r["투자점수"]),
                               unsafe_allow_html=True)
                else:
                    zt = ("" if not r["정비구역"] else "<span class='tag z'>같은 동 정비구역</span>"
                          if str(r["정비구역"]).endswith("(같은 동)") else f"<span class='tag z'>{stage_short(r['정비단계'])}</span>")
                    over = "<span class='tag red'>예산 초과</span>" if r["최근가_만원"] > budget * 10000 else ""
                    a.markdown(row_html(i, name_of(r), zt + over + badge(r["id"]),
                                        f"{age(r['연식'])}{far_txt(r)} · {r['구']} {r['동']}",
                                        won(r["최근가_만원"]), f"<span style='color:{MUTE}'>평당 {pyeong(r['평당가_만원'])}</span>",
                                        r["투자점수"]), unsafe_allow_html=True)
                if b.button("지도", key=f"go_{i}", width="stretch"):
                    go_to(r["id"])
                    st.rerun()
    elif list_pick == "잠재 후보지":
        prospect_tab()
    else:
        st.caption("뉴스·고시 기준 정비구역 목록 (현재 마포구만). 기준일이 오래된 곳은 최신 단계를 확인하세요. "
                   "GitHub의 data/zones.csv 를 고치면 반영됩니다.")
        zlist = ranked[ranked["종류"] == ZK]
        if st.session_state.gu:
            zlist = zlist[zlist["구"] == st.session_state.gu]
        if zlist.empty:
            st.info("이 지역에 등록된 정비구역이 없거나, 위쪽 종류 칩에서 정비구역이 빠져 있어요.")
        for j, z in enumerate(zlist.sort_values("정비점수", ascending=False).to_dict("records"), 1):
            ev = evaluate_row(z)
            lock = ev["checks"][0]
            bz = ev["biz"]
            far = (f" · 용적률 {bz['현재용적률']:.0f}%→{bz['계획용적률']:.0f}%" if bz["현재용적률"] and bz["계획용적률"]
                   else f" · 계획 용적률 {bz['계획용적률']:.0f}%" if bz["계획용적률"] else "")
            hh = f" · {bz['기존세대']:,.0f}→{bz['계획세대']:,.0f}세대" if bz["기존세대"] and bz["계획세대"] else ""
            why = (f"{dot(lock['level'])}지위양도 {'불가' if lock['level'] == 'red' else '가능'} · 입주까지 약 "
                   f"{ev['timeline']['left'][0]}~{ev['timeline']['left'][1]}년{far}{hh}")
            src = f" · <a href='{z['출처']}' target='_blank'>출처</a>" if z["출처"] else ""
            with st.container(key=f"row_zn_{j}"):
                a, b = st.columns([5, 1], vertical_alignment="center")
                a.markdown(row_html(j, z["이름"], f"<span class='tag z'>{z['유형']}</span>{badge(z['id'])}",
                                    f"{z['정비단계']} · {z['구']} {z['동']} · 기준 {z['기준일']}{src}",
                                    score=z["투자점수"], why=why + (f"<br>{z['메모']}" if z["메모"] else "")),
                           unsafe_allow_html=True)
                if b.button("지도", key=f"zgo_{j}", width="stretch"):
                    go_to(z["id"])
                    st.rerun()

st.caption("참고용 정보입니다. 정비사업 단계와 규제(토지거래허가 등)는 반드시 따로 확인하세요.")
