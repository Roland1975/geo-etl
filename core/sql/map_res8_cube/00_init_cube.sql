-- core/sql/map_res8_cube/00_init_cube.sql
-- VERSION ID: 01
-- [TOOL-STATS-01] Initializes bitwise H3 Res 8 parent macro, tmp_res8_cube, and tmp_div_commune.

CREATE OR REPLACE MACRO h3_parent_res8(h) AS (
    CASE
        WHEN h IS NULL OR h <= 0 THEN 0::BIGINT
        ELSE ((h & (-67553994410557441::BIGINT)) | 36028797018963968::BIGINT | 2097151::BIGINT)
    END
);

CREATE OR REPLACE TEMP TABLE tmp_res8_cube (
    macro_cell_res8 BIGINT, h3_res INTEGER, h3_cell BIGINT,
    report_id VARCHAR, stage_id VARCHAR, section_id VARCHAR,
    dim_1 VARCHAR, dim_2 VARCHAR, dim_3 VARCHAR, dim_4 VARCHAR, dim_5 VARCHAR,
    n_obs BIGINT, n_active BIGINT, sum_val BIGINT, sum_sq_val BIGINT,
    min_val BIGINT, max_val BIGINT, val_list BIGINT[]
);

CREATE OR REPLACE TEMP TABLE tmp_div_commune (
    h3_cell BIGINT,
    division VARCHAR
);