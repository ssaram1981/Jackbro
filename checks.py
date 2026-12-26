"""재건축·재개발 매수 전 체크: 사업 절차(현재 위치·남은 일정), 용적률·사업성, 체크리스트 판정.

판정 신호: green 괜찮음 / yellow 주의 / red 위험 / gray 확인 필요(자료 없음). 화면에서는 색 점으로 표시합니다.
규정은 2026년 12월 기준입니다 (RULES_AS_OF). 규정이 바뀌면 이 파일의 문구와 판정을 고치세요.
"""
import pandas as pd

RULES_AS_OF = "2026-12"
ICON = {"green": "🟢", "yellow": "🟡", "red": "🔴", "gray": "⚪"}  # 글자만 쓰는 곳용 (앱 화면은 app.dot() 사용)
LABEL = {"green": "괜찮음", "yellow": "주의", "red": "위험", "gray": "확인 필요"}
PYEONG = 3.3058

# (단계 이름, 앞 단계에서 이 단계까지 보통 걸리는 햇수, zones.csv 날짜 열)
STEPS = {
    "재건축": [
        ("정비구역 지정", 0, "정비구역지정일"),
        ("추진위원회 승인", 0.75, "추진위승인일"),
        ("조합설립인가", 1.25, "조합설립인가일"),
        ("재건축진단 통과", 0.5, None),
        ("사업시행인가", 1.5, "사업시행인가일"),
        ("조합원 분양신청", 0.5, None),
        ("관리처분인가", 1.0, "관리처분인가일"),
        ("이주·철거", 1.0, None),
        ("착공·일반분양", 1.0, None),
        ("준공·입주·청산", 3.0, None),
    ],
    "재개발": [
        ("후보지 선정", 0, None),
        ("정비구역 지정", 1.5, "정비구역지정일"),
        ("추진위원회 승인", 0.75, "추진위승인일"),
        ("조합설립인가", 1.25, "조합설립인가일"),
        ("사업시행인가", 1.75, "사업시행인가일"),
        ("조합원 분양신청", 0.5, None),
        ("관리처분인가", 1.0, "관리처분인가일"),
        ("이주·철거", 1.25, None),
        ("착공·일반분양", 1.0, None),
        ("준공·입주·청산", 3.0, None),
    ],
    "모아타운": [
        ("후보지 선정", 0, None),
        ("관리계획 승인", 1.0, "정비구역지정일"),
        ("조합설립인가", 1.0, "조합설립인가일"),
        ("사업시행인가", 1.5, "사업시행인가일"),
        ("이주·철거", 1.0, None),
        ("착공·일반분양", 0.75, None),
        ("준공·입주·청산", 2.5, None),
    ],
}
# 서울 전역이 투기과열지구라서, 이 단계 이후에 사면 조합원이 될 수 없어요 (현금청산 대상)
LOCK_STEP = {"재건축": "조합설립인가", "재개발": "관리처분인가", "모아타운": "조합설립인가"}

# 단계 글에서 위치 찾기 (뒤 단계부터 검사). 값은 단계 이름
KEYWORDS = [
    (("준공", "입주"), "준공·입주·청산"),
    (("착공", "일반분양"), "착공·일반분양"),
    (("이주", "철거"), "이주·철거"),
    (("관리처분",), "관리처분인가"),
    (("분양신청",), "조합원 분양신청"),
    (("사업시행인가", "사업시행계획인가"), "사업시행인가"),
    (("시공사", "조합설립", "사업시행자 지정"), "조합설립인가"),
    (("추진위",), "추진위원회 승인"),
    (("관리계획 승인",), "관리계획 승인"),
    (("정비구역 지정", "구역 지정", "구역지정"), "정비구역 지정"),
    (("후보지", "신속통합기획", "연번"), "후보지 선정"),
]
NOT_YET = ("직전", "대기", "공람", "추진", "예정")  # "구역지정 공람"처럼 아직 그 단계 전인 말

# 서울 정비사업 용도지역별 법적상한 용적률 (%)
FAR_CAP = {"1종": 200, "2종": 250, "3종": 300, "준주거": 500}

DOCS = [
    "등기사항전부증명서(등기부등본): 소유자·근저당·가압류",
    "건축물대장: 사용승인일, 면적, 위반건축물 여부",
    "토지이용계획확인원: 용도지역, 토지거래허가구역",
    "조합 정관: 분양 자격, 1+1 기준",
    "조합에 조합원 자격·권리가액 확인 (매도인 조합원 지위 승계 가능 여부)",
    "관리처분계획(있으면): 비례율, 예상 분담금, 이주 일정",
    "이주비·중도금 대출 승계 조건",
    "구청 정비사업 담당: 권리산정기준일, 최근 고시",
]

RULES = f"""
**{RULES_AS_OF} 기준 꼭 알아둘 규정**

- 10·15 대책(2025-10) 이후 **서울 전역이 투기과열지구·조정대상지역·토지거래허가구역**이에요.
- **조합원 지위양도 금지**: 재건축은 조합설립인가 이후, 재개발은 관리처분인가 이후에 사면 조합원이 될 수 없어요(현금청산).
  예외: 매도인이 1주택자로 10년 보유·5년 거주 등. 서울시가 완화를 요청했지만 국토부는 2026-11 현재 "신중 검토" 입장이에요.
- **토지거래허가**: 아파트(아파트가 있는 단지의 연립·다세대 포함)는 허가를 받고 2년 실거주해야 해서 갭투자가 안 돼요.
  세입자가 있는 집은 실거주 유예 신청이 2027-12-31까지 가능해요(무주택 조건).
- **권리산정기준일**: 재개발에서 이 날짜 이후 지은 신축이나 쪼갠 지분은 입주권이 안 나올 수 있어요(물딱지).
- **재당첨 제한**: 조합원 분양을 받으면 5년간 다른 투기과열지구 정비사업 분양신청이 안 돼요.
- **재건축 1주택 공급**: 10·15 이후 처음 사업시행인가를 신청하는 재건축은 조합원에게 원칙적으로 1주택만 줘요.
- **재건축초과이익환수**: 조합원 1인당 초과이익 8천만원을 넘으면 최대 50%. 2026년 말부터 실제 부과가 시작됐어요.
- **대출**: 이주비 대출 6억 한도. 규제지역 주택담보대출 LTV 40%, 집값 15억 이하 최대 6억.
- **용적률**: 서울 정비사업 법적상한은 2종 250%, 3종 300%. 2024년부터 사업성보정계수(최대 2배)와 과밀단지 현황용적률 인정으로 완화됐어요.
"""


def kind_of(유형, 종류="아파트"):
    t = str(유형 or "")
    if "모아" in t or "가로" in t or "소규모" in t:
        return "모아타운"
    if "재건축" in t:
        return "재건축"
    if t:
        return "재개발"
    return "재건축" if 종류 == "아파트" else "재개발"


def _blank(v):
    return v is None or (isinstance(v, float) and pd.isna(v)) or str(v).strip() in ("", "nan", "None")


def _num(v):
    try:
        x = float(str(v).replace(",", "").replace("%", ""))
        return None if pd.isna(x) else x
    except (TypeError, ValueError):
        return None


def stage_index(kind, zone):
    """zones.csv 한 줄 → 현재 단계 번호 (-1 = 아직 정비구역 전)."""
    if zone is None:
        return -1
    names = [s[0] for s in STEPS[kind]]
    idx = -1
    for i, (_, _, col) in enumerate(STEPS[kind]):  # 날짜가 적힌 가장 뒤 단계
        if col and not _blank(zone.get(col)):
            idx = i
    text = str(zone.get("단계", ""))
    for keys, name in KEYWORDS:
        if any(k in text for k in keys):
            if name == "관리계획 승인" and kind != "모아타운":
                continue
            if name == "정비구역 지정" and kind == "모아타운":
                name = "관리계획 승인"
            if name not in names:
                continue
            j = names.index(name)
            if name in ("정비구역 지정", "관리계획 승인") and any(w in text for w in NOT_YET):
                j -= 1
            idx = max(idx, j)
            break
    return idx


def timeline(kind, zone):
    """진행 바에 그릴 단계 목록과 남은 기간."""
    idx = stage_index(kind, zone)
    lock = [s[0] for s in STEPS[kind]].index(LOCK_STEP[kind])
    steps = []
    for i, (name, years, col) in enumerate(STEPS[kind]):
        date = "" if zone is None or not col or _blank(zone.get(col)) else str(zone.get(col))
        steps.append({"name": name, "years": years, "date": date, "lock": i == lock,
                      "status": "done" if i < idx else "now" if i == idx else "todo"})
    left = sum(s[1] for s in STEPS[kind][idx + 1:])
    if idx < 0:  # 정비구역 전: 지정까지 최소 2~3년 더
        left += 2.5
    return {"kind": kind, "idx": idx, "lock_idx": lock, "steps": steps,
            "now": steps[idx]["name"] if idx >= 0 else "정비구역 지정 전",
            "left": (round(left * 0.8), round(left * 1.3))}


def far_cap(용도지역):
    t = str(용도지역 or "")
    for k, v in FAR_CAP.items():
        if k in t:
            return v
    return None


def business(zone, bldg):
    """용적률·사업성 카드 숫자. bldg = 건축물대장 요약 dict (없으면 None)."""
    b = bldg or {}
    z = zone or {}
    cur = _num(b.get("용적률")) or _num(z.get("현재용적률"))
    plan = _num(z.get("계획용적률"))
    use = b.get("용도지역") if not _blank(b.get("용도지역")) else z.get("용도지역")
    use = "" if _blank(use) else str(use)
    old_n = _num(z.get("기존세대")) or _num(b.get("세대수"))
    new_n = _num(z.get("계획세대"))
    land = _num(b.get("대지면적"))
    share = land / old_n / PYEONG if land and old_n else None
    return {
        "용도지역": use, "현재용적률": cur, "계획용적률": plan, "상한용적률": far_cap(use),
        "기존세대": old_n, "계획세대": new_n,
        "증가율": (new_n - old_n) / old_n if old_n and new_n else None,
        "대지지분_평": share, "비례율": _num(z.get("비례율")),
        "출처": "건축물대장" if _num(b.get("용적률")) else ("정비구역 자료" if cur else ""),
    }


def _c(group, name, level, text):
    return {"group": group, "name": name, "level": level, "text": text}


def evaluate(item, zone=None, bldg=None, today=None):
    """item: 단지·구역 한 줄(종류, 연식, 건축년도 등), zone: zones.csv 한 줄(dict) 또는 None.
    → {'kind', 'timeline', 'biz', 'checks': [..], 'summary': (level, text), 'red', 'yellow'}"""
    today = pd.Timestamp(today or pd.Timestamp.today())
    zone = None if zone is None else {k: ("" if _blank(v) else v) for k, v in dict(zone).items()}
    kind = kind_of(zone.get("유형") if zone else "", item.get("종류", "아파트"))
    tl = timeline(kind, zone)
    biz = business(zone, bldg)
    idx, lock = tl["idx"], tl["lock_idx"]
    lock_name = LOCK_STEP[kind]
    is_apt = item.get("종류") == "아파트" or kind == "재건축"
    out = []

    # ① 조합원 자격
    g = "① 조합원 자격"
    if idx < 0:
        out.append(_c(g, "조합원 지위양도", "green", "아직 정비구역 전이라 지위 걱정은 없어요. 대신 사업이 될지는 불확실해요."))
    elif idx >= lock:
        out.append(_c(g, "조합원 지위양도", "red",
                      f"{lock_name} 이후라 지금 사면 조합원이 될 수 없어요(현금청산). "
                      "매도인이 1주택 10년 보유·5년 거주 등 예외에 해당할 때만 가능해요."))
    elif idx >= lock - 2:
        out.append(_c(g, "조합원 지위양도", "yellow",
                      f"지금은 살 수 있지만 {lock_name} 뒤에는 조합원 지위를 못 넘겨받아요. 인가 시점을 확인하세요."))
    else:
        out.append(_c(g, "조합원 지위양도", "green", f"{lock_name} 전이라 지금 사도 조합원이 될 수 있어요."))

    if kind == "재건축":
        out.append(_c(g, "권리산정기준일", "green", "아파트 재건축은 해당 없어요. 상가는 정관에서 분양 자격을 확인하세요."))
    else:
        d = zone.get("권리산정기준일") if zone else ""
        built = _num(item.get("건축년도"))
        if d and built and built > pd.Timestamp(d).year:
            out.append(_c(g, "권리산정기준일", "red", f"기준일 {d} 이후 지어진 건물이라 입주권이 안 나올 수 있어요."))
        elif d:
            out.append(_c(g, "권리산정기준일", "yellow",
                          f"기준일 {d}. 이 날짜 이후 지었거나 쪼갠 물건은 입주권이 안 나올 수 있어요. 사용승인일이 이보다 앞서야 해요."))
        else:
            out.append(_c(g, "권리산정기준일", "gray", "기준일 자료가 없어요. 구청·정비사업 정보몽땅에서 확인하세요. 신축 빌라는 특히 조심."))
    if kind == "재건축":
        out.append(_c(g, "현금청산·분양 자격", "gray", "상가 조합원, 소형 평형 1+1 등은 조합 정관에서 분양 자격을 확인하세요."))
    else:
        out.append(_c(g, "현금청산·분양 자격", "gray",
                      "한 사람이 여러 채 가진 물건(다물권자), 상가·무허가 건물, 도로 지분, 작은 토지는 "
                      "입주권 대신 현금청산될 수 있어요. 조합에 자격을 꼭 확인하세요."))

    # ② 규제
    g = "② 규제"
    if is_apt:
        out.append(_c(g, "토지거래허가·실거주", "yellow", "서울 아파트는 구청 허가 + 2년 실거주가 필요해서 갭투자가 안 돼요."))
    else:
        out.append(_c(g, "토지거래허가·실거주", "green",
                      "빌라·단독은 대상이 아니에요(단, 아파트가 있는 단지 안 연립·다세대는 대상)."))
    out.append(_c(g, "재당첨 제한", "yellow", "조합원 분양을 받으면 5년간 다른 투기과열지구 정비사업 분양신청이 안 돼요."))
    if kind == "재건축":
        si = [s["name"] for s in tl["steps"]].index("사업시행인가")
        if idx < si:
            out.append(_c(g, "1+1 분양", "yellow", "10·15 이후 처음 사업시행인가를 신청하면 조합원에게 원칙적으로 1주택만 줘요."))
        else:
            out.append(_c(g, "1+1 분양", "gray", "관리처분계획에서 1+1 가능 여부를 확인하세요."))
        out.append(_c(g, "재건축초과이익환수", "yellow",
                      "1인당 초과이익 8천만원을 넘으면 최대 50% 부담금. 강북 단지도 수천만~억대가 나올 수 있어요."))
    elif kind == "모아타운":
        out.append(_c(g, "재건축초과이익환수", "gray", "소규모재건축 방식이면 대상, 가로주택·소규모재개발이면 대상이 아니에요."))
    else:
        out.append(_c(g, "재건축초과이익환수", "green", "재개발은 대상이 아니에요."))
    out.append(_c(g, "대출", "yellow", "이주비 대출 6억 한도. 규제지역 주택담보대출 LTV 40%, 15억 이하 최대 6억. 매수 자금 계획을 먼저 세우세요."))

    # ③ 사업성
    g = "③ 사업성"
    cur, plan, cap = biz["현재용적률"], biz["계획용적률"], biz["상한용적률"]
    if cur is None:
        out.append(_c(g, "현재 용적률", "gray", "자료가 없어요. 건축물대장 자료가 들어오면 자동으로 채워져요."))
    else:
        lv = "green" if cur <= 180 else "yellow" if cur <= 230 else "red"
        msg = {"green": "낮아서 새로 지을 여유가 커요.", "yellow": "보통이에요. 늘어나는 세대가 많지 않을 수 있어요.",
               "red": "이미 높아서 1:1에 가까운 재건축이 될 수 있고 분담금이 커요."}[lv]
        ref = plan or cap
        extra = f" (계획 {ref:.0f}%까지 {ref - cur:+.0f}%p)" if ref else ""
        out.append(_c(g, "현재 용적률", lv, f"{cur:.0f}%{extra}. {msg}"))
    inc = biz["증가율"]
    if inc is None:
        out.append(_c(g, "세대수 증가", "gray", "기존·계획 세대수 자료가 없어요."))
    else:
        lv = "green" if inc >= 0.3 else "yellow" if inc >= 0.1 else "red"
        out.append(_c(g, "세대수 증가", lv,
                      f"{biz['기존세대']:,.0f} → {biz['계획세대']:,.0f}세대 ({inc * 100:+.0f}%). "
                      "늘어나는 세대(일반분양)가 많을수록 분담금이 줄어요."))
    sh = biz["대지지분_평"]
    if sh is None:
        out.append(_c(g, "대지지분", "gray", "건축물대장 자료가 들어오면 세대당 평균 대지지분을 계산해요."))
    else:
        lv = "green" if sh >= 15 else "yellow" if sh >= 10 else "red"
        out.append(_c(g, "대지지분", lv, f"세대당 평균 약 {sh:.1f}평. 많을수록 권리가액이 커요(실제 내 집 지분은 등기부로 확인)."))
    pr = biz["비례율"]
    if pr is None:
        out.append(_c(g, "비례율·분담금", "gray", "관리처분 전이라 확정 전이거나 자료가 없어요. 조합 추정 분담금을 물어보세요."))
    else:
        lv = "green" if pr >= 100 else "yellow" if pr >= 90 else "red"
        out.append(_c(g, "비례율·분담금", lv, f"비례율 {pr:.0f}%. 100% 이상이면 내 자산을 제값 이상으로 인정받아요."))

    # ④ 진행
    g = "④ 진행"
    a, b = tl["left"]
    out.append(_c(g, "남은 기간", "green" if b <= 5 else "yellow", f"현재 {tl['now']}. 입주까지 보통 약 {a}~{b}년 남았어요."))
    base = zone.get("기준일") if zone else ""
    if zone is None:
        pass
    elif base and pd.Timestamp(base + "-01" if len(base) == 7 else base) < today - pd.DateOffset(months=12):
        out.append(_c(g, "정보 최신성", "yellow", f"{base} 기준 정보예요. 그 뒤로 단계가 바뀌었을 수 있으니 확인하세요."))
    else:
        out.append(_c(g, "정보 최신성", "green", f"{base or '-'} 기준 정보예요."))
    if zone is not None:
        if zone.get("갈등메모"):
            out.append(_c(g, "조합 갈등·지연", "yellow", zone["갈등메모"]))
        else:
            out.append(_c(g, "조합 갈등·지연", "gray", "뉴스에 알려진 큰 갈등은 없어요. 조합 소송·시공사 해지 이력은 직접 확인하세요."))

    red = [c for c in out if c["level"] == "red"]
    yellow = [c for c in out if c["level"] == "yellow"]
    if red:
        summary = ("red", red[0]["text"].split(". ")[0])
    elif out[0]["level"] == "yellow":
        summary = ("yellow", out[0]["text"].split(". ")[0] + ". 인가 시점을 꼭 확인하세요")
    elif idx < 0:
        summary = ("yellow", "아직 정비구역이 아니에요. 사업이 될지 불확실하니 오래 기다릴 각오가 필요해요")
    else:
        summary = ("green", f"지금 사도 조합원이 될 수 있어요. 주의 항목 {len(yellow)}개는 아래에서 확인하세요")
    return {"kind": kind, "timeline": tl, "biz": biz, "checks": out, "summary": summary,
            "red": len(red), "yellow": len(yellow)}
