-- ============================================================
-- 제주 계통 디지털 트윈 — 전력조류 상태 테이블 DDL
-- 계산 모듈: etl/compute_jeju_grid.py (Prefect 5분 주기 호출)
-- API: /api/v1/twin/jeju/gridstate  (테이블만 읽음, PyPSA 비의존)
-- ============================================================

-- ── 조류 요약 (스냅샷 1행) ──
CREATE TABLE IF NOT EXISTS jeju_grid_summary (
    ts              timestamp PRIMARY KEY,    -- 계산 대상 스냅샷 (jeju_supply_demand.ts)
    demand_mw       double precision,         -- 실측 수요
    island_gen_mw   double precision,         -- 도내 발전 합(풍력+태양광+화력추정)
    hvdc_net_mw     double precision,         -- HVDC 순조류 (+수입 / -수출), 물리계산
    hvdc_direction  varchar(16),              -- import | export
    solar_mw        double precision,
    wind_mw         double precision,
    thermal_mw      double precision,         -- 도내 화력 추정
    n_congested     integer,                  -- 혼잡(>70%) 선로 수
    n_overload      integer,                  -- 과부하(>100%) 선로 수
    max_loading_pct double precision,         -- 최대 선로 부하율
    converged       boolean,                  -- 조류 수렴 여부
    computed_at     timestamp                 -- 계산 시각
);
COMMENT ON TABLE jeju_grid_summary IS '제주 계통 조류계산 요약 (PyPSA DC PF, 5분)';

-- ── 선로별 조류 상태 (스냅샷 × 선로) ──
CREATE TABLE IF NOT EXISTS jeju_grid_line_state (
    ts            timestamp,                  -- 스냅샷
    line_id       varchar(80),               -- "안덕변전소__한림변전소"
    bus0          varchar(40),               -- 시작 변전소
    bus1          varchar(40),               -- 끝 변전소
    bus0_lng      double precision,
    bus0_lat      double precision,
    bus1_lng      double precision,
    bus1_lat      double precision,
    flow_mw       double precision,          -- 유효전력 조류 (부호=방향)
    loading_pct   double precision,          -- |flow|/s_nom × 100
    s_nom_mw      double precision,          -- 선로 용량
    congested     boolean,                   -- >70%
    overload      boolean,                   -- >100%
    estimated     boolean,                   -- 추정 연결선(고립버스 보강) 여부
    PRIMARY KEY (ts, line_id)
);
COMMENT ON TABLE jeju_grid_line_state IS '제주 154kV 선로별 조류 (PyPSA DC PF). 프론트 선로 색칠용';

CREATE INDEX IF NOT EXISTS idx_jeju_gls_ts ON jeju_grid_line_state (ts);
