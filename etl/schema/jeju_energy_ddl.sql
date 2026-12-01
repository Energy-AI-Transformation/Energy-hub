-- ============================================================
-- 제주 에너지 디지털 트윈 — 수급/발전믹스 테이블 DDL
-- 데이터 출처: /mnt/iscsi-renewable/jeju_data/ (전력거래소 제주 계통)
-- 적재 스크립트: etl/load_jeju_energy.py
-- ============================================================

-- ── 1) 제주 수급 (5분 단위) ── sukub/jeju_sukub_YYYYMM.csv
-- 제주 계통 전체 공급/수요 + 재생에너지(태양광/풍력) 실측
-- 디지털 트윈 에너지 흐름의 핵심 실측 소스 (2021-01 ~ 현재, 5분)
CREATE TABLE IF NOT EXISTS jeju_supply_demand (
    ts                  timestamp PRIMARY KEY,       -- 측정 시각 (5분 간격)
    supply_mw           double precision,            -- 공급(가용)능력 MW (해석주의: 실측출력 아님)
    demand_mw           double precision,            -- 제주 수요 MW (실측)
    renewable_total_mw  double precision,            -- 재생에너지 합계 MW
    solar_mw            double precision,            -- 태양광 출력 MW (실측)
    wind_mw             double precision             -- 풍력 출력 MW (실측)
);
COMMENT ON TABLE jeju_supply_demand IS '제주 계통 5분 수급 실측 (전력거래소). 디지털 트윈 흐름 구동 소스';

CREATE INDEX IF NOT EXISTS idx_jeju_sd_ts_brin ON jeju_supply_demand USING brin (ts);

-- ── 2) 제주 발전믹스 (시간 단위, long format) ── gen/jeju_gen_YYYY.csv
-- 연료원별 발전량 (lng/oil/solar/wind/renewable_other/other)
CREATE TABLE IF NOT EXISTS jeju_generation_mix (
    ts          timestamp,                            -- 측정 시각 (1시간 간격)
    fuel_type   varchar(32),                          -- 연료원
    gen_mwh     double precision,                     -- 발전량 MWh
    PRIMARY KEY (ts, fuel_type)
);
COMMENT ON TABLE jeju_generation_mix IS '제주 연료원별 시간 발전량 (전력거래소). 발전믹스 비율 산정용';

CREATE INDEX IF NOT EXISTS idx_jeju_gen_fuel ON jeju_generation_mix (fuel_type);
CREATE INDEX IF NOT EXISTS idx_jeju_gen_ts_brin ON jeju_generation_mix USING brin (ts);

-- ── 3) 제주 수요 (시간 단위, data.go.kr 공식) ── demand/jeju_demand_YYYY.csv
-- sukub의 5분 demand와 별개인 공공데이터포털 출처 시간 수요 (교차검증/장기 추세)
CREATE TABLE IF NOT EXISTS jeju_demand_hourly (
    ts          timestamp PRIMARY KEY,                -- 측정 시각 (1시간 간격)
    demand_mw   double precision,                     -- 수요 MW
    source      varchar(32)                           -- 출처 (datagokr 등)
);
COMMENT ON TABLE jeju_demand_hourly IS '제주 시간 수요 (공공데이터포털). 장기 추세/교차검증용';

CREATE INDEX IF NOT EXISTS idx_jeju_demand_ts_brin ON jeju_demand_hourly USING brin (ts);
