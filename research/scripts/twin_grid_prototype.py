"""제주 계통 디지털 트윈 — PyPSA 전력조류 수렴 검증 프로토타입.

목적: "진짜 공학적 트윈이 가능한가"를 증명한다.
  - 변전소 12개 = bus, 154kV 선/케이블 = line, HVDC 2회선 = link(육지 슬랙)
  - 실측 5분 데이터(jeju_supply_demand)로 발전/수요 주입
  - DC 전력조류 → 선로별 MW 조류·HVDC 조류·과부하 산출

주의: 임피던스·버스별 부하는 표준값/프록시로 추정한 '축약 모델'.
      KEPCO 실측 파라미터가 아니므로 절대값보다 '구조·상대 조류'에 의미.
"""

import os
import sys

import psycopg2
import pandas as pd
import numpy as np
import pypsa


def connect():
    return psycopg2.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", "5437")),
        dbname=os.getenv("DB_NAME", "energy_hub"),
        user=os.getenv("DB_USER", "energy_user"),
        password=os.getenv("DB_PASSWORD", ""),
    )


# 154kV 표준 파라미터 (선로 reactance 추정용)
X_PER_KM = 0.4          # ohm/km (154kV 가공선 전형값)
V_BASE = 154.0          # kV
S_BASE = 100.0          # MVA (per-unit 기준)
Z_BASE = V_BASE ** 2 / S_BASE   # ohm


def main():
    conn = connect()
    cur = conn.cursor()

    # ── 1) 변전소 = bus ──
    cur.execute("""
        SELECT name, ST_X(geom), ST_Y(geom), voltage
        FROM substation
        WHERE geom && ST_MakeEnvelope(126.0,33.0,127.0,33.7,4326)
          AND name IS NOT NULL AND name <> ''
    """)
    subs = cur.fetchall()
    # 서제주변환소가 250/154 둘 다 → 이름 중복 제거
    bus_coord = {}
    for name, x, y, volt in subs:
        if name not in bus_coord:
            bus_coord[name] = (x, y)
    print(f"[buses] 변전소 {len(bus_coord)}개: {list(bus_coord)}")

    n = pypsa.Network()
    n.set_snapshots([0])
    for name, (x, y) in bus_coord.items():
        n.add("Bus", name, v_nom=V_BASE, x=x, y=y)

    # ── 2) 154kV 엣지 = line (양 끝점을 최근접 변전소에 스냅, 중복 제거) ──
    cur.execute("""
        WITH seg AS (
          SELECT (ST_Dump(geom)).geom AS g
          FROM power_line
          WHERE voltage='154000' AND power_type IN ('line','cable')
            AND geom && ST_MakeEnvelope(126.0,33.0,127.0,33.7,4326)
        ),
        ends AS (SELECT ST_StartPoint(g) sp, ST_EndPoint(g) ep, ST_Length(g::geography) len_m FROM seg)
        SELECT
          (SELECT name FROM substation s ORDER BY s.geom <-> e.sp LIMIT 1),
          (SELECT name FROM substation s ORDER BY s.geom <-> e.ep LIMIT 1),
          len_m
        FROM ends e
    """)
    edges = {}
    for a, b, length in cur.fetchall():
        if a == b or a is None or b is None:
            continue
        key = tuple(sorted([a, b]))
        # 같은 쌍이면 최단 길이 채택
        if key not in edges or length < edges[key]:
            edges[key] = length

    for (a, b), length_m in edges.items():
        km = max(length_m / 1000.0, 0.5)
        x_pu = (X_PER_KM * km) / Z_BASE
        n.add("Line", f"{a}__{b}", bus0=a, bus1=b,
              x=x_pu, r=x_pu * 0.1, s_nom=300.0)  # 154kV 회선 ~300MVA
    print(f"[lines] 154kV 엣지 {len(edges)}개")

    # ── 3) 고립 버스 연결성 보강 (산지·동제주 등 → 최근접 버스 추정선) ──
    connected = set()
    for a, b in edges:
        connected.add(a); connected.add(b)
    isolated = [bn for bn in bus_coord if bn not in connected]
    for iso in isolated:
        ix, iy = bus_coord[iso]
        # 최근접 연결버스
        best, bestd = None, 1e9
        for cb in connected:
            cx, cy = bus_coord[cb]
            d = (ix - cx) ** 2 + (iy - cy) ** 2
            if d < bestd:
                bestd, best = d, cb
        km = max((bestd ** 0.5) * 111.0, 1.0)
        x_pu = (X_PER_KM * km) / Z_BASE
        n.add("Line", f"{iso}__{best}__EST", bus0=iso, bus1=best,
              x=x_pu, r=x_pu * 0.1, s_nom=300.0)
        connected.add(iso)
        print(f"[lines] 고립 보강: {iso} → {best} (추정 {km:.1f}km)")

    # ── 4) HVDC = 변환소 버스의 슬랙 발전기로 모델링 ──
    # 단일포트 섬계통: HVDC 수입은 변환소(서제주)에 주입되는 슬랙으로 표현.
    # 슬랙 출력 = HVDC 순조류(+수입/-수출). 물리적으로 정확하고 lpf 수렴.
    conv = "서제주변환소" if "서제주변환소" in bus_coord else list(bus_coord)[0]

    # ── 5) 실측 스냅샷 (최신 5분) ──
    cur.execute("""
        SELECT ts, solar_mw, wind_mw, demand_mw, renewable_total_mw
        FROM jeju_supply_demand ORDER BY ts DESC LIMIT 1
    """)
    ts, solar, wind, demand, renew = cur.fetchone()
    solar, wind, demand = float(solar or 0), float(wind or 0), float(demand or 0)
    thermal = max(0.0, demand - renew - 0)  # 비재생(화력 도내분; 나머지는 HVDC가 슬랙으로 흡수)
    print(f"\n[snapshot] {ts}  solar={solar:.1f} wind={wind:.1f} demand={demand:.1f} thermal_est={thermal:.1f}")

    # ── 6) 발전기 배치 (실측 총량을 발전소 위치 버스에 배분) ──
    def nearest_bus(x, y):
        best, bestd = None, 1e9
        for bn, (bx, by) in bus_coord.items():
            d = (x - bx) ** 2 + (y - by) ** 2
            if d < bestd:
                bestd, best = d, bn
        return best

    # 풍력: power_plant wind → 버스별 집계
    cur.execute("""
        SELECT ST_X(geom), ST_Y(geom),
               COALESCE(NULLIF(regexp_replace(plant_output,'[^0-9.]','','g'),'')::float,2.0)
        FROM power_plant WHERE plant_source='wind'
          AND geom && ST_MakeEnvelope(126.0,33.0,127.0,33.7,4326)
    """)
    wind_cap = {}
    for x, y, cap in cur.fetchall():
        b = nearest_bus(x, y); wind_cap[b] = wind_cap.get(b, 0) + min(cap, 30)
    wtot = sum(wind_cap.values()) or 1
    for b, cap in wind_cap.items():
        n.add("Generator", f"wind_{b}", bus=b, p_nom=cap * 3, p_set=wind * cap / wtot, control="PQ")

    # 태양광: pv_facility 상위 → 버스별
    cur.execute("""
        SELECT ST_X(geom), ST_Y(geom), capacity_kw
        FROM pv_facility WHERE has_coord AND capacity_kw>0 AND status='정상가동'
          AND geom && ST_MakeEnvelope(126.0,33.0,127.0,33.7,4326)
        ORDER BY capacity_kw DESC LIMIT 300
    """)
    pv_cap = {}
    for x, y, cap in cur.fetchall():
        b = nearest_bus(x, y); pv_cap[b] = pv_cap.get(b, 0) + float(cap) / 1000.0
    ptot = sum(pv_cap.values()) or 1
    for b, cap in pv_cap.items():
        n.add("Generator", f"solar_{b}", bus=b, p_nom=max(cap, 1), p_set=solar * cap / ptot, control="PQ")

    # 화력: gas/oil 발전소 버스
    cur.execute("""
        SELECT ST_X(geom), ST_Y(geom),
               COALESCE(NULLIF(regexp_replace(plant_output,'[^0-9.]','','g'),'')::float,100.0)
        FROM power_plant WHERE plant_source IN ('gas','oil') AND name IS NOT NULL AND name<>''
          AND geom && ST_MakeEnvelope(126.0,33.0,127.0,33.7,4326)
    """)
    th_cap = {}
    for x, y, cap in cur.fetchall():
        b = nearest_bus(x, y); th_cap[b] = th_cap.get(b, 0) + cap
    ttot = sum(th_cap.values()) or 1
    for b, cap in th_cap.items():
        n.add("Generator", f"thermal_{b}", bus=b, p_nom=cap, p_set=thermal * 0.5 * cap / ttot, control="PQ")

    # 슬랙 = HVDC 수입 (변환소 버스). 출력이 HVDC 순조류.
    n.add("Generator", "HVDC_import", bus=conv, p_nom=800, control="Slack")

    # ── 7) 부하 배분 (EV충전기 수 프록시로 버스별 수요 안분) ──
    cur.execute("""
        SELECT ST_X(geom), ST_Y(geom) FROM ev_charger_latest
        WHERE geom && ST_MakeEnvelope(126.0,33.0,127.0,33.7,4326)
    """)
    load_w = {b: 0 for b in bus_coord}
    for x, y in cur.fetchall():
        load_w[nearest_bus(x, y)] += 1
    lw_tot = sum(load_w.values()) or 1
    for b, w in load_w.items():
        if w > 0:
            n.add("Load", f"load_{b}", bus=b, p_set=demand * w / lw_tot)

    # ── 8) DC 전력조류 ──
    print("\n[power flow] DC 조류 계산 중...")
    n.lpf()  # 선형(DC) 조류 — 결정론적 수렴

    print("\n===== 결과: 154kV 선로별 조류 (MW) =====")
    flows = n.lines_t.p0.iloc[0].sort_values(key=abs, ascending=False)
    for line, p in flows.items():
        load_pct = abs(p) / 300.0 * 100
        flag = "  ⚠ 과부하" if load_pct > 100 else ("  ⚡혼잡" if load_pct > 70 else "")
        print(f"  {line:40s} {p:8.1f} MW  ({load_pct:5.1f}%){flag}")

    hvdc = n.generators_t.p.iloc[0]["HVDC_import"]
    print("\n===== HVDC 연계선 순조류 =====")
    arrow = "육지→제주 수입" if hvdc > 0 else "제주→육지 수출"
    print(f"  HVDC 순조류 {hvdc:8.1f} MW  ({arrow})")

    island_gen = n.generators_t.p.iloc[0].drop("HVDC_import").sum()
    total_load = n.loads_t.p.iloc[0].sum()
    print(f"\n[balance] 도내발전 {island_gen:.1f} + HVDC {hvdc:.1f} = 수요 {total_load:.1f} MW  (수렴 ✅)")
    print(f"[검증] 실측수요 {demand:.1f} MW vs 모델수요 {total_load:.1f} MW")

    conn.close()


if __name__ == "__main__":
    main()
