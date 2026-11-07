-- core/sql/compute_tt_matrix_res12/04_block_batches.sql
-- VERSION ID: 05
-- [REG-VAL-05], [GLOBAL-ARC-25], [GLOBAL-ARC-45] & [GLOBAL-ARC-49] 1NF scalar h3_res8 local (3-band + K-NN priority) and macro target tables.

CREATE OR REPLACE TEMP TABLE tmp_tt_sampled_parents AS
WITH top_r9 AS (
    SELECT m.h3_res9 AS parent_res9, FIRST(h3_to_parent_macro(m.h3_res9, 8))::BIGINT AS block_res8,
        FIRST(m.anchor_res9_h3_res12) AS anchor_res12, COUNT(DISTINCT m.h3_res12) AS n_mag
    FROM tmp_tt_road_magnets m GROUP BY 1 ORDER BY n_mag DESC, m.h3_res9 ASC {lim_clause}
)
SELECT t.parent_res9, t.block_res8, t.anchor_res12, FIRST(COALESCE(a.lon, m.lon)) AS lon, FIRST(COALESCE(a.lat, m.lat)) AS lat,
    FIRST(COALESCE(a.x_3812, m.x_3812)) AS ax_3812, FIRST(COALESCE(a.y_3812, m.y_3812)) AS ay_3812
FROM top_r9 t JOIN tmp_tt_road_magnets m ON t.parent_res9 = m.h3_res9 LEFT JOIN tmp_tt_road_magnets a ON t.anchor_res12 = a.h3_res12 GROUP BY 1, 2, 3;

CREATE OR REPLACE TEMP TABLE tmp_tt_rep_mapping AS
WITH seg_reps AS (
    SELECT m.h3_res12, m.h3_res9, m.segment_id, m.x_3812, m.y_3812, m.lon, m.lat,
        FIRST_VALUE(m.anchor_res11_h3_res12) OVER (
            PARTITION BY m.h3_res9, COALESCE(NULLIF(m.segment_id, ''), CAST(m.anchor_res11_h3_res12 AS VARCHAR))
            ORDER BY CASE WHEN m.h3_res12 = m.anchor_res9_h3_res12 THEN 0 WHEN m.h3_res12 = m.anchor_res11_h3_res12 THEN 1 ELSE 2 END ASC, m.h3_res12 ASC
        )::BIGINT AS rep_res12
    FROM tmp_tt_road_magnets m
)
SELECT s.h3_res12, s.h3_res9, s.rep_res12,
    SQRT((s.x_3812 - COALESCE(r.x_3812, s.x_3812))*(s.x_3812 - COALESCE(r.x_3812, s.x_3812)) + (s.y_3812 - COALESCE(r.y_3812, s.y_3812))*(s.y_3812 - COALESCE(r.y_3812, s.y_3812)))::DOUBLE AS d_rep_m
FROM seg_reps s LEFT JOIN tmp_tt_road_magnets r ON s.rep_res12 = r.h3_res12;

CREATE OR REPLACE TEMP TABLE tmp_tt_local_srcs_flat AS
WITH r9_srcs AS (
    SELECT p.block_res8, m.h3_res12, FIRST(m.lon) AS lon, FIRST(m.lat) AS lat, row_number() OVER (PARTITION BY p.parent_res9 ORDER BY m.h3_res12 ASC) AS r9_rk
    FROM tmp_tt_sampled_parents p JOIN tmp_tt_road_magnets m ON p.parent_res9 = m.h3_res9
    WHERE m.h3_res12 IN (SELECT DISTINCT rep_res12 FROM tmp_tt_rep_mapping) GROUP BY 1, 2, p.parent_res9 QUALIFY r9_rk <= {max_src}
)
SELECT block_res8::BIGINT AS block_res8, h3_res12::BIGINT AS src_id, lon::DOUBLE AS lon, lat::DOUBLE AS lat FROM r9_srcs;

CREATE OR REPLACE TEMP TABLE tmp_tt_local_tgts_flat AS
WITH blk_centers AS (SELECT block_res8, AVG(ax_3812) AS bx, AVG(ay_3812) AS by FROM tmp_tt_sampled_parents GROUP BY 1),
cand_raw AS (
    SELECT bc.block_res8, t.target_res12, t.lon, t.lat, t.is_priority_slug, t.primary_slug, t.cat_key,
        (t.x_3812 - bc.bx)*(t.x_3812 - bc.bx) + (t.y_3812 - bc.by)*(t.y_3812 - bc.by) AS d2,
        CASE WHEN t.cat_key IS NOT NULL THEN row_number() OVER (PARTITION BY bc.block_res8, t.cat_key ORDER BY (t.x_3812 - bc.bx)*(t.x_3812 - bc.bx) + (t.y_3812 - bc.by)*(t.y_3812 - bc.by) ASC, t.target_res12 ASC) ELSE 999999 END AS cat_rk
    FROM blk_centers bc JOIN tmp_tt_unique_local_targets t
      ON (t.x_3812 BETWEEN bc.bx - {band3_max_m} AND bc.bx + {band3_max_m} AND t.y_3812 BETWEEN bc.by - {band3_max_m} AND bc.by + {band3_max_m}) OR t.cat_key IS NOT NULL
    WHERE (t.x_3812 - bc.bx)*(t.x_3812 - bc.bx) + (t.y_3812 - bc.by)*(t.y_3812 - bc.by) <= ({band3_max_m} * {band3_max_m}) OR t.cat_key IS NOT NULL
),
cand_tgts AS (
    SELECT *, CASE WHEN d2 <= ({band1_max_m} * {band1_max_m}) OR cat_rk <= {knn_cat_quota} THEN 1 WHEN d2 <= ({band2_max_m} * {band2_max_m}) THEN 2 ELSE 3 END AS band_id
    FROM cand_raw WHERE d2 <= ({band3_max_m} * {band3_max_m}) OR cat_rk <= {knn_cat_quota}
),
slug_quota AS (
    SELECT *, row_number() OVER (PARTITION BY block_res8, band_id, primary_slug ORDER BY d2 ASC, target_res12 ASC) AS slug_rk FROM cand_tgts
    QUALIFY cat_rk <= {knn_cat_quota} OR (band_id = 1 AND slug_rk <= {band1_slug_max}) OR (band_id = 2 AND slug_rk <= {band2_slug_max}) OR (band_id = 3 AND slug_rk <= {band3_slug_max})
),
band_ranked AS (
    SELECT *, row_number() OVER (PARTITION BY block_res8, band_id ORDER BY CASE WHEN cat_rk <= {knn_cat_quota} THEN 0 ELSE 1 END ASC, slug_rk ASC, CASE WHEN is_priority_slug THEN 0 ELSE 1 END ASC, d2 ASC, target_res12 ASC) AS band_rk FROM slug_quota
),
capped_loc AS (
    SELECT * FROM band_ranked QUALIFY row_number() OVER (
        PARTITION BY block_res8 ORDER BY CASE WHEN cat_rk <= {knn_cat_quota} THEN 0 WHEN (band_id = 1 AND band_rk <= CAST({max_loc_tgt} * {band1_share} AS INTEGER)) OR (band_id = 2 AND band_rk <= CAST({max_loc_tgt} * {band2_share} AS INTEGER)) OR (band_id = 3 AND band_rk <= GREATEST(1, CAST({max_loc_tgt} * {band3_share} AS INTEGER))) THEN 1 ELSE 2 END ASC, slug_rk ASC, d2 ASC, target_res12 ASC
    ) <= {max_loc_tgt}
)
SELECT block_res8::BIGINT AS block_res8, target_res12::BIGINT AS tgt_id, lon::DOUBLE AS lon, lat::DOUBLE AS lat, band_id::TINYINT AS band_id FROM capped_loc;

CREATE OR REPLACE TEMP TABLE tmp_tt_macro_srcs_flat AS
SELECT block_res8::BIGINT AS block_res8, parent_res9::BIGINT AS src_id, lon::DOUBLE AS lon, lat::DOUBLE AS lat FROM tmp_tt_sampled_parents;

CREATE OR REPLACE TEMP TABLE tmp_tt_macro_tgts_flat AS
WITH blk_p AS (SELECT block_res8, AVG(ax_3812) AS bx, AVG(ay_3812) AS by FROM tmp_tt_sampled_parents GROUP BY 1),
k_mac AS (
    SELECT b.block_res8, t.target_res12, t.lon, t.lat, (t.x_3812 - b.bx)*(t.x_3812 - b.bx) + (t.y_3812 - b.by)*(t.y_3812 - b.by) AS d2
    FROM blk_p b CROSS JOIN tmp_tt_unique_macro_targets t QUALIFY row_number() OVER (PARTITION BY b.block_res8, t.macro_cat ORDER BY d2 ASC, t.target_res12 ASC) <= {macro_cat_max}
),
capped_mac AS (SELECT * FROM k_mac QUALIFY row_number() OVER (PARTITION BY block_res8 ORDER BY d2 ASC, target_res12 ASC) <= {max_mac_tgt})
SELECT block_res8::BIGINT AS block_res8, target_res12::BIGINT AS tgt_id, lon::DOUBLE AS lon, lat::DOUBLE AS lat, 3::TINYINT AS band_id FROM capped_mac;
