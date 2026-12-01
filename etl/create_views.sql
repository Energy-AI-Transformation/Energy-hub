
-- Energy Hub Materialized Views
-- 실행: docker exec energy-hub-db psql -U energy_user -d energy_hub -f /sql/create_views.sql

-- ══════════════════════════════════════════════════════════════
-- 시군구별 PV + RPS 집계 뷰
-- ══════════════════════════════════════════════════════════════
DROP MATERIALIZED VIEW IF EXISTS mv_sigungu_summary;

CREATE MATERIALIZED VIEW mv_sigungu_summary AS
SELECT
    ab.sig_cd,
    ab.sig_kor_nm,
    COUNT(pf.id)                                          AS pv_count,
    COUNT(pf.id) FILTER (WHERE pf.status = '정상가동')     AS pv_active,
    COALESCE(SUM(pf.capacity_kw), 0)                      AS total_capacity_kw,
    rps.cnt                                               AS rps_facility_cnt,
    rps.inst_capa                                         AS rps_inst_capa,
    rps.gelec_qty                                         AS rps_gelec_qty
FROM admin_boundary ab
LEFT JOIN pv_facility pf
    ON pf.has_coord = true AND ST_Within(pf.geom, ab.geom)
LEFT JOIN rps_utilization rps
    ON ab.sig_cd = rps.gugun_code
GROUP BY ab.sig_cd, ab.sig_kor_nm, rps.cnt, rps.inst_capa, rps.gelec_qty;

CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_sigungu ON mv_sigungu_summary(sig_cd);

-- 리프레시 (초기 1회)
REFRESH MATERIALIZED VIEW mv_sigungu_summary;

-- ══════════════════════════════════════════════════════════════
-- recloud 전기사업허가 현황 코드 매핑 MV
-- ══════════════════════════════════════════════════════════════
DROP MATERIALIZED VIEW IF EXISTS mv_recloud_license_latest;
DROP MATERIALIZED VIEW IF EXISTS mv_recloud_license_region_map;

CREATE MATERIALIZED VIEW mv_recloud_license_region_map AS
WITH latest AS (
    SELECT *
    FROM recloud_license_status
    WHERE collected_at = (SELECT MAX(collected_at) FROM recloud_license_status)
),
sido_map AS (
    SELECT * FROM (VALUES
        ('11','11'), ('26','21'), ('27','22'), ('28','23'), ('29','24'), ('30','25'), ('31','26'),
        ('36','29'), ('41','31'), ('43','33'), ('44','34'), ('46','36'), ('47','37'), ('48','38'),
        ('50','39'), ('51','32'), ('52','35')
    ) AS t(new_sido, old_sido)
),
candidate AS (
    SELECT
        l.source_code,
        l.sido_code,
        l.area2_term,
        l.query_code,
        l.query_name,
        l.query_type,
        ab.sig_cd AS matched_sig_cd,
        ab.sig_kor_nm AS matched_sig_kor_nm
    FROM latest l
    LEFT JOIN sido_map sm
        ON sm.new_sido = l.sido_code
    LEFT JOIN admin_boundary ab
        ON LEFT(ab.sig_cd, 2) = sm.old_sido
       AND ab.sig_kor_nm = CASE
            WHEN l.area2_term = '미추홀구' THEN '남구'
            ELSE l.area2_term
       END
)
SELECT
    source_code,
    sido_code,
    area2_term,
    query_code,
    query_name,
    query_type,
    CASE
        WHEN source_code = '47720' THEN '37310'
        WHEN source_code = '27720' THEN NULL
        WHEN area2_term IN ('고양시','성남시','수원시','안산시','안양시','용인시','전주시','창원시','천안시','청주시','포항시') THEN NULL
        ELSE matched_sig_cd
    END AS admin_sig_cd,
    CASE
        WHEN source_code = '47720' THEN '군위군'
        WHEN source_code = '27720' THEN NULL
        WHEN area2_term IN ('고양시','성남시','수원시','안산시','안양시','용인시','전주시','창원시','천안시','청주시','포항시') THEN NULL
        ELSE matched_sig_kor_nm
    END AS admin_sig_kor_nm,
    CASE
        WHEN source_code = '47720' THEN 'matched_special'
        WHEN source_code = '27720' THEN 'legacy_duplicate'
        WHEN area2_term IN ('고양시','성남시','수원시','안산시','안양시','용인시','전주시','창원시','천안시','청주시','포항시') THEN 'aggregate_city'
        WHEN area2_term = '미추홀구' AND matched_sig_cd IS NOT NULL THEN 'matched_special'
        WHEN matched_sig_cd IS NOT NULL THEN 'matched_name'
        ELSE 'unmatched'
    END AS map_status
FROM candidate;

CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_recloud_license_region_map_source
    ON mv_recloud_license_region_map(source_code);
CREATE INDEX IF NOT EXISTS idx_mv_recloud_license_region_map_admin
    ON mv_recloud_license_region_map(admin_sig_cd);

-- ══════════════════════════════════════════════════════════════
-- recloud 전기사업허가 현황 최신본 MV
-- ══════════════════════════════════════════════════════════════
CREATE MATERIALIZED VIEW mv_recloud_license_latest AS
WITH latest AS (
    SELECT *
    FROM recloud_license_status
    WHERE collected_at = (SELECT MAX(collected_at) FROM recloud_license_status)
)
SELECT
    m.admin_sig_cd AS sig_cd,
    COALESCE(m.admin_sig_kor_nm, l.area2_term) AS sig_kor_nm,
    l.sido_code,
    l.sido_name,
    l.query_code,
    l.query_name,
    l.query_type,
    l.source_code,
    l.source_name,
    l.area2_term,
    m.map_status,
    l.engy_1_tot AS permit_total,
    l.engy_2_tot AS report_total,
    l.permit_cnt_1,
    l.report_cnt_1,
    l.permit_cnt_2,
    l.report_cnt_2,
    l.permit_cnt_3,
    l.report_cnt_3,
    l.permit_cnt_4,
    l.report_cnt_4,
    l.collected_at
FROM latest l
LEFT JOIN mv_recloud_license_region_map m
    ON l.source_code = m.source_code;

CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_recloud_license_latest_source
    ON mv_recloud_license_latest(source_code);
CREATE INDEX IF NOT EXISTS idx_mv_recloud_license_latest_sigcd
    ON mv_recloud_license_latest(sig_cd);

-- ══════════════════════════════════════════════════════════════
-- EV 충전기 최신 상태 MV (Martin 벡터타일용)
-- seri-data가 매일 ev_charger 마스터를 갱신하므로 MV로 디밀 참조
-- REFRESH: 매일 09:30 KST (마스터 수집 후) 또는 수동
-- ══════════════════════════════════════════════════════════════
DROP MATERIALIZED VIEW IF EXISTS ev_charger_latest;

CREATE MATERIALIZED VIEW ev_charger_latest AS
SELECT DISTINCT ON (statid, chgerid)
    statnm, statid, chgerid, chgertype,
    addr, addrdetail, location, usetime,
    busiid, bnm, businm, busicall,
    stat, method, powertype,
    zcode, zscode, kind, kinddetail,
    parkingfree, note, limityn, limitdetail,
    delyn, deldetail, trafficyn,
    floornum, floortype, maker,
    lat, lng, output, year,
    statupddt, lasttsdt, lasttedt, nowtsdt,
    collected_at, geom
FROM ev_charger
ORDER BY statid, chgerid, collected_at DESC;

CREATE UNIQUE INDEX IF NOT EXISTS idx_ev_charger_latest_pk ON ev_charger_latest (statid, chgerid);
CREATE INDEX IF NOT EXISTS idx_ev_charger_latest_geom ON ev_charger_latest USING GIST (geom);
CREATE INDEX IF NOT EXISTS idx_ev_charger_latest_stat ON ev_charger_latest (stat);

REFRESH MATERIALIZED VIEW ev_charger_latest;

