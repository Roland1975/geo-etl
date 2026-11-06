-- core/sql/compute_tt_matrix_res12/04_block_batches.sql
-- VERSION ID: 01
-- [REG-VAL-05] & [GLOBAL-ARC-49] Vectorized h3_res8 local Ring-K and K=8 macro target batching.

CREATE OR REPLACE TEMP TABLE tmp_tt_sampled_parents AS
WITH top_r9 AS (
    SELECT m.h3_res9 AS parent_res9, FIRST(h3_to_parent_macro(m.h3_res9, 8))::BIGINT AS block_res8,
        FIRST(m.anchor_res9_h3_res12) AS anchor_res12, COUNT(DISTINCT m.h3_res12) AS n_mag
    FROM tmp_tt_road_magnets m GROUP BY 1 ORDER BY n_mag DESC, m.h3_res9 ASC {lim_clause}
)
SELECT t.parent_res9, t.block_res8, t.anchor_res12,
    FIRST(COALESCE(a.lon, m.lon)) AS lon, FIRST(COALESCE(a.lat, m.lat)) AS lat,
    FIRST(COALESCE(a.x_3812, m.x_3812)) AS ax_3812, FIRST(COALESCE(a.y_3812, m.y_3812)) AS ay_3812
FROM top_r9 t JOIN tmp_tt_road_magnets m ON t.parent_res9 = m.h3_res9
LEFT JOIN tmp_tt_road_magnets a ON t.anchor_res12 = a.h3_res12 GROUP BY 1, 2, 3;

CREATE OR REPLACE TEMP TABLE tmp_tt_local_batches AS
WITH r9_srcs AS (
    SELECT p.block_res8, m.h3_res12, FIRST(m.lon) AS lon, FIRST(m.lat) AS lat,
        row_number() OVER (PARTITION BY p.parent_res9 ORDER BY m.h3_res12 ASC) AS r9_rk
    FROM tmp_tt_sampled_parents p JOIN tmp_tt_road_magnets m ON p.parent_res9 = m.h3_res9
    WHERE m.h3_res12 IN (SELECT DISTINCT anchor_res11_h3_res12 FROM tmp_tt_road_magnets)
    GROUP BY 1, 2, p.parent_res9 QUALIFY r9_rk <= {max_src}
),
blk_srcs AS (
    SELECT block_res8, list(struct_pack(id := h3_res12, lon := lon, lat := lat) ORDER BY h3_res12) AS srcs FROM r9_srcs GROUP BY 1
),
blk_rings AS (
    SELECT DISTINCT p.block_res8, AVG(p.ax_3812) OVER (PARTITION BY p.block_res8) AS bx,
        AVG(p.ay_3812) OVER (PARTITION BY p.block_res8) AS by,
        unnest(h3_grid_disk_udf(p.parent_res9, {ring_k}))::BIGINT AS r9_ring
    FROM tmp_tt_sampled_parents p
),
cand_tgts AS (
    SELECT br.block_res8, t.target_res12, t.lon, t.lat, t.is_priority_slug,
        (t.x_3812 - br.bx)*(t.x_3812 - br.bx) + (t.y_3812 - br.by)*(t.y_3812 - br.by) AS d2,
        row_number() OVER (PARTITION BY br.block_res8, t.primary_slug ORDER BY (t.x_3812 - br.bx)*(t.x_3812 - br.bx) + (t.y_3812 - br.by)*(t.y_3812 - br.by) ASC) AS slug_rk
    FROM blk_rings br JOIN tmp_tt_unique_local_targets t ON br.r9_ring = t.target_res9
),
ranked_tgts AS (
    SELECT * FROM cand_tgts QUALIFY row_number() OVER (
        PARTITION BY block_res8 ORDER BY CASE WHEN is_priority_slug AND slug_rk <= 15 THEN 0 ELSE 1 END ASC, d2 ASC, target_res12 ASC
    ) <= {max_loc_tgt}
),
blk_tgts AS (
    SELECT block_res8, list(struct_pack(id := target_res12, lon := lon, lat := lat) ORDER BY target_res12) AS tgts FROM ranked_tgts GROUP BY 1
)
SELECT s.block_res8, s.srcs, t.tgts FROM blk_srcs s JOIN blk_tgts t ON s.block_res8 = t.block_res8 ORDER BY s.block_res8;

CREATE OR REPLACE TEMP TABLE tmp_tt_macro_batches AS
WITH blk_p AS (
    SELECT block_res8, AVG(ax_3812) AS bx, AVG(ay_3812) AS by,
        list(struct_pack(id := parent_res9, lon := lon, lat := lat) ORDER BY parent_res9) AS m_srcs
    FROM tmp_tt_sampled_parents GROUP BY 1
),
k_mac AS (
    SELECT b.block_res8, t.target_res12, t.lon, t.lat,
        (t.x_3812 - b.bx)*(t.x_3812 - b.bx) + (t.y_3812 - b.by)*(t.y_3812 - b.by) AS d2
    FROM blk_p b CROSS JOIN tmp_tt_unique_macro_targets t
    QUALIFY row_number() OVER (PARTITION BY b.block_res8, t.macro_cat ORDER BY d2 ASC, t.target_res12 ASC) <= 8
),
capped_mac AS (
    SELECT * FROM k_mac QUALIFY row_number() OVER (PARTITION BY block_res8 ORDER BY d2 ASC, target_res12 ASC) <= {max_mac_tgt}
),
blk_mt AS (
    SELECT block_res8, list(struct_pack(id := target_res12, lon := lon, lat := lat) ORDER BY target_res12) AS m_tgts FROM capped_mac GROUP BY 1
)
SELECT p.block_res8, p.m_srcs, mt.m_tgts FROM blk_p p JOIN blk_mt mt ON p.block_res8 = mt.block_res8 ORDER BY p.block_res8;
