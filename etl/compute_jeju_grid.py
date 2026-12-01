"""제주 계통 디지털 트윈 — 전력조류 계산 → 상태테이블 적재.

Prefect가 5분 적재 직후 호출:
    from etl.compute_jeju_grid import run_and_store
    run_and_store()                      # 최신 스냅샷
    run_and_store(ts="2026-06-13 01:55") # 특정 시각

CLI:
    uv run python etl/compute_jeju_grid.py            # 최신 1회
    uv run python etl/compute_jeju_grid.py --backfill 288  # 최근 N스냅샷 일괄

설계 (PRD v0.5/0.6, 운영 모니터링):
  - 변전소 = bus, 154kV 선/케이블 = line, HVDC = 변환소 슬랙
  - jeju_supply_demand 실측 → 발전/수요 주입 (용량비례 배분)
  - DC 전력조류 (lpf, 결정론적 수렴)
  - 결과: jeju_grid_summary + jeju_grid_line_state

주의: 임피던스·버스부하·발전배분은 추정. 절대 MW보다 구조·상대조류·HVDC수지에 의미.
"""

import argparse
import logging
import os
from pathlib import Path

import psycopg2
import pypsa

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

# 154kV 표준 파라미터
X_PER_KM = 0.4
V_BASE = 154.0
S_BASE = 100.0
Z_BASE = V_BASE ** 2 / S_BASE
LINE_S_NOM = 300.0        # 154kV 회선 용량 MVA
CONGEST_PCT = 70.0
OVERLOAD_PCT = 100.0
BBOX = (126.0, 33.0, 127.0, 33.7)


def _connect():
    return psycopg2.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", "5437")),
        dbname=os.getenv("DB_NAME", "energy_hub"),
        user=os.getenv("DB_USER", "energy_user"),
        password=os.getenv("DB_PASSWORD", ""),
    )


def _apply_ddl(conn):
    ddl = (Path(__file__).parent / "schema" / "jeju_grid_ddl.sql").read_text(encoding="utf-8")
    with conn.cursor() as cur:
        cur.execute(ddl)
    conn.commit()


def _load_topology(cur):
    """변전소(bus) + 154kV 엣지 + 고립버스 보강 → (bus_coord, edges)."""
    xmin, ymin, xmax, ymax = BBOX
    env = f"ST_MakeEnvelope({xmin},{ymin},{xmax},{ymax},4326)"

    cur.execute(f"""
        SELECT name, ST_X(geom), ST_Y(geom)
        FROM substation
        WHERE geom && {env} AND name IS NOT NULL AND name <> ''
    """)
    bus_coord = {}
    for name, x, y in cur.fetchall():
        bus_coord.setdefault(name, (x, y))

    cur.execute(f"""
        WITH seg AS (
          SELECT (ST_Dump(geom)).geom AS g
          FROM power_line
          WHERE voltage='154000' AND power_type IN ('line','cable') AND geom && {env}
        ),
        ends AS (SELECT ST_StartPoint(g) sp, ST_EndPoint(g) ep, ST_Length(g::geography) len_m FROM seg)
        SELECT
          (SELECT name FROM substation s ORDER BY s.geom <-> e.sp LIMIT 1),
          (SELECT name FROM substation s ORDER BY s.geom <-> e.ep LIMIT 1),
          len_m
        FROM ends e
    """)
    edges = {}   # (a,b) -> (len_m, estimated)
    for a, b, length in cur.fetchall():
        if a == b or a is None or b is None:
            continue
        key = tuple(sorted([a, b]))
        if key not in edges or length < edges[key][0]:
            edges[key] = (length, False)

    # 고립버스 보강 (추정 연결선)
    connected = {x for e in edges for x in e}
    for iso in [b for b in bus_coord if b not in connected]:
        ix, iy = bus_coord[iso]
        best, bestd = None, 1e9
        for cb in connected:
            cx, cy = bus_coord[cb]
            d = (ix - cx) ** 2 + (iy - cy) ** 2
            if d < bestd:
                bestd, best = d, cb
        if best:
            km = max((bestd ** 0.5) * 111.0, 1.0)
            edges[tuple(sorted([iso, best]))] = (km * 1000.0, True)
            connected.add(iso)

    return bus_coord, edges


def _nearest_bus(bus_coord, x, y):
    best, bestd = None, 1e9
    for bn, (bx, by) in bus_coord.items():
        d = (x - bx) ** 2 + (y - by) ** 2
        if d < bestd:
            bestd, best = d, bn
    return best


def _build_and_solve(cur, bus_coord, edges, snap):
    """주어진 스냅샷(snap dict)으로 PyPSA 망 구성 + DC 조류."""
    xmin, ymin, xmax, ymax = BBOX
    env = f"ST_MakeEnvelope({xmin},{ymin},{xmax},{ymax},4326)"

    n = pypsa.Network()
    n.set_snapshots([0])
    for name, (x, y) in bus_coord.items():
        n.add("Bus", name, v_nom=V_BASE, x=x, y=y)

    edge_est = {}
    for (a, b), (length_m, est) in edges.items():
        km = max(length_m / 1000.0, 0.5)
        x_pu = (X_PER_KM * km) / Z_BASE
        lid = f"{a}__{b}" + ("__EST" if est else "")
        n.add("Line", lid, bus0=a, bus1=b, x=x_pu, r=x_pu * 0.1, s_nom=LINE_S_NOM)
        edge_est[lid] = (a, b, est)

    conv = "서제주변환소" if "서제주변환소" in bus_coord else list(bus_coord)[0]

    solar, wind, demand = snap["solar"], snap["wind"], snap["demand"]
    thermal = max(0.0, demand - snap["renew"])

    # 풍력
    cur.execute(f"""
        SELECT ST_X(geom), ST_Y(geom),
               COALESCE(NULLIF(regexp_replace(plant_output,'[^0-9.]','','g'),'')::float,2.0)
        FROM power_plant WHERE plant_source='wind' AND geom && {env}
    """)
    wcap = {}
    for x, y, cap in cur.fetchall():
        b = _nearest_bus(bus_coord, x, y); wcap[b] = wcap.get(b, 0) + min(cap, 30)
    wtot = sum(wcap.values()) or 1
    for b, cap in wcap.items():
        n.add("Generator", f"wind_{b}", bus=b, p_nom=max(cap * 3, 1), p_set=wind * cap / wtot, control="PQ")

    # 태양광
    if solar > 0.01:
        cur.execute(f"""
            SELECT ST_X(geom), ST_Y(geom), capacity_kw
            FROM pv_facility WHERE has_coord AND capacity_kw>0 AND status='정상가동' AND geom && {env}
            ORDER BY capacity_kw DESC LIMIT 300
        """)
        pcap = {}
        for x, y, cap in cur.fetchall():
            b = _nearest_bus(bus_coord, x, y); pcap[b] = pcap.get(b, 0) + float(cap) / 1000.0
        ptot = sum(pcap.values()) or 1
        for b, cap in pcap.items():
            n.add("Generator", f"solar_{b}", bus=b, p_nom=max(cap, 1), p_set=solar * cap / ptot, control="PQ")

    # 화력 (도내분 = thermal의 절반 가정, 나머지는 HVDC)
    cur.execute(f"""
        SELECT ST_X(geom), ST_Y(geom),
               COALESCE(NULLIF(regexp_replace(plant_output,'[^0-9.]','','g'),'')::float,100.0)
        FROM power_plant WHERE plant_source IN ('gas','oil') AND name IS NOT NULL AND name<>'' AND geom && {env}
    """)
    tcap = {}
    for x, y, cap in cur.fetchall():
        b = _nearest_bus(bus_coord, x, y); tcap[b] = tcap.get(b, 0) + cap
    ttot = sum(tcap.values()) or 1
    for b, cap in tcap.items():
        n.add("Generator", f"thermal_{b}", bus=b, p_nom=max(cap, 1), p_set=thermal * 0.5 * cap / ttot, control="PQ")

    # HVDC 슬랙 (변환소)
    n.add("Generator", "HVDC_import", bus=conv, p_nom=800, control="Slack")

    # 부하 (EV충전기 프록시)
    cur.execute(f"SELECT ST_X(geom), ST_Y(geom) FROM ev_charger_latest WHERE geom && {env}")
    lw = {b: 0 for b in bus_coord}
    for x, y in cur.fetchall():
        lw[_nearest_bus(bus_coord, x, y)] += 1
    lwt = sum(lw.values()) or 1
    for b, w in lw.items():
        if w > 0:
            n.add("Load", f"load_{b}", bus=b, p_set=demand * w / lwt)

    n.lpf()
    return n, edge_est, conv, thermal


def run_and_store(ts: str | None = None) -> dict:
    """조류계산 1회 → DB 적재. 반환: 요약 dict."""
    conn = _connect()
    cur = conn.cursor()
    _apply_ddl(conn)

    # 스냅샷 선택
    if ts:
        cur.execute("""SELECT ts, solar_mw, wind_mw, demand_mw, renewable_total_mw
                       FROM jeju_supply_demand WHERE ts = %s""", (ts,))
    else:
        cur.execute("""SELECT ts, solar_mw, wind_mw, demand_mw, renewable_total_mw
                       FROM jeju_supply_demand ORDER BY ts DESC LIMIT 1""")
    row = cur.fetchone()
    if not row:
        logger.warning("스냅샷 없음 (ts=%s)", ts)
        conn.close()
        return {}
    snap = {"ts": row[0], "solar": float(row[1] or 0), "wind": float(row[2] or 0),
            "demand": float(row[3] or 0), "renew": float(row[4] or 0)}

    bus_coord, edges = _load_topology(cur)
    n, edge_est, conv, thermal = _build_and_solve(cur, bus_coord, edges, snap)

    # 결과 추출
    flows = n.lines_t.p0.iloc[0]
    line_rows = []
    n_cong = n_over = 0
    max_load = 0.0
    for lid, p in flows.items():
        a, b, est = edge_est[lid]
        loading = abs(p) / LINE_S_NOM * 100
        cong = loading > CONGEST_PCT
        over = loading > OVERLOAD_PCT
        n_cong += cong; n_over += over
        max_load = max(max_load, loading)
        ax, ay = bus_coord[a]; bx, by = bus_coord[b]
        line_rows.append((snap["ts"], lid, a, b, ax, ay, bx, by,
                          round(float(p), 2), round(loading, 1), LINE_S_NOM, cong, over, est))

    hvdc = float(n.generators_t.p.iloc[0]["HVDC_import"])
    island_gen = float(n.generators_t.p.iloc[0].drop("HVDC_import").sum())

    # 적재 (UPSERT)
    with conn.cursor() as c:
        c.execute("""
            INSERT INTO jeju_grid_summary
              (ts, demand_mw, island_gen_mw, hvdc_net_mw, hvdc_direction,
               solar_mw, wind_mw, thermal_mw, n_congested, n_overload,
               max_loading_pct, converged, computed_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s, now())
            ON CONFLICT (ts) DO UPDATE SET
              demand_mw=EXCLUDED.demand_mw, island_gen_mw=EXCLUDED.island_gen_mw,
              hvdc_net_mw=EXCLUDED.hvdc_net_mw, hvdc_direction=EXCLUDED.hvdc_direction,
              solar_mw=EXCLUDED.solar_mw, wind_mw=EXCLUDED.wind_mw, thermal_mw=EXCLUDED.thermal_mw,
              n_congested=EXCLUDED.n_congested, n_overload=EXCLUDED.n_overload,
              max_loading_pct=EXCLUDED.max_loading_pct, converged=EXCLUDED.converged,
              computed_at=now()
        """, (snap["ts"], snap["demand"], round(island_gen, 1), round(hvdc, 1),
              "import" if hvdc >= 0 else "export", snap["solar"], snap["wind"],
              round(thermal * 0.5, 1), n_cong, n_over, round(max_load, 1), True))

        c.execute("DELETE FROM jeju_grid_line_state WHERE ts = %s", (snap["ts"],))
        c.executemany("""
            INSERT INTO jeju_grid_line_state
              (ts, line_id, bus0, bus1, bus0_lng, bus0_lat, bus1_lng, bus1_lat,
               flow_mw, loading_pct, s_nom_mw, congested, overload, estimated)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """, line_rows)
    conn.commit()
    conn.close()

    summary = {"ts": str(snap["ts"]), "hvdc_net_mw": round(hvdc, 1),
               "island_gen_mw": round(island_gen, 1), "demand_mw": snap["demand"],
               "n_congested": n_cong, "n_overload": n_over, "max_loading_pct": round(max_load, 1),
               "lines": len(line_rows)}
    logger.info("✅ 조류계산 적재: %s", summary)
    return summary


def backfill(n_snaps: int):
    """최근 N개 스냅샷 일괄 계산."""
    conn = _connect(); cur = conn.cursor()
    cur.execute("SELECT ts FROM jeju_supply_demand ORDER BY ts DESC LIMIT %s", (n_snaps,))
    tss = [r[0] for r in cur.fetchall()]
    conn.close()
    logger.info("backfill %d 스냅샷", len(tss))
    for i, ts in enumerate(reversed(tss)):
        run_and_store(ts=str(ts))
        if (i + 1) % 20 == 0:
            logger.info("  %d/%d", i + 1, len(tss))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--ts", help="특정 스냅샷 (예: '2026-06-13 01:55')")
    ap.add_argument("--backfill", type=int, help="최근 N스냅샷 일괄")
    args = ap.parse_args()
    if args.backfill:
        backfill(args.backfill)
    else:
        run_and_store(ts=args.ts)
