# docs/guides/03_valhalla_and_gtfs_baseline.md
# VERSION ID: 02

# Multimodal Valhalla Routing Graph & GTFS Transit Baseline

Source: [https://data.gtfs.be](https://data.gtfs.be)[cite: 1]

Valhalla compiles a routable multimodal graph combining the OpenStreetMap road network (`belgium.osm.pbf`) and public transit schedules (GTFS: STIB, TEC, De Lijn, SNCB)[cite: 1].

---

## 1. Architectural Decoupling (Transit Baseline)
GTFS preparation is decoupled from the dynamic ETL[cite: 1]. Raw GTFS feeds are pruned once to generate a static **Transit Baseline** (`data/in/transit_baseline/`), consumed by both Valhalla and `ingest_overture_transit`[cite: 1].

### Pruning & "Universal Time Travel Patch" (`[REG-GEN-DAT-01]`)
To prevent Valhalla C++ crashes (`std::bad_array_new_length`) and OOM errors caused by atypical SNCB calendars, `make prep-transit` (`tools/build_transit_baseline.py` & `tools/gtfs_pruner.py`)[cite: 1]:
1. Unzips operator archives (`stib`, `tec`, `delijn`, `sncb`) and applies `0755` permissions[cite: 1].
2. Prunes schedules to a single reference date (`global.transit_reference_date`)[cite: 1].
3. Filters stops spatially within the Belgium polygon using `TRY_CAST` resilience[cite: 1].
4. Cascades deletion of orphan trips with `< 2` valid stops[cite: 1].
5. Overwrites `calendar.txt` (without CSV quotes) so all surviving trips remain active 24/7 from `20250101` to `20301231`, and empties `calendar_dates.txt`[cite: 1].
6. Extracts `transit_stop_baseline.parquet` and `transit_route_baseline.parquet` enforcing strict `<operator>_` ID prefixing (`[REG-GTFS-01]`) and explicit multimodal labels (`stop_tram`, `stop_metro`, `stop_rail`, `stop_bus`, `route_tram`, `route_metro`, `route_rail`, `route_bus`)[cite: 1].

```bash
make prep-transit
```

---

## 2. Valhalla Graph Build Sequence

```bash
make check-valhalla   # 1. Verify raw OSM PBF and GTFS folders via settings.ini
make clean-valhalla   # 2. Wipe cache and recreate directories with UID 59999
make build-valhalla   # 3. Compile Admin, Timezones, Road Tiles, Transit, and tar extract
make start-valhalla   # 4. Start routing API server in background (Port 8002)
```

---

## 3. Overture Maps Data Lake Fetch, Audit & Run Validation CLI (`[TOOL-DEVEX-01]` / `[TOOL-DEVEX-03]`)

`tools/fetch_overture.py` and `tools/audit_overture.py` decouple the raw **Data Lake** (`ingest_overture_transit.overture_source_dataset`) from the processed **Data Mart** (`global.active_toi`)[cite: 1]:

```bash
# 1. Full Data Lake mode (default: downloads all 17 Overture schemas for active dataset)
make fetch-overture
make fetch-overture dataset=belgium

# 2. Lean mode (restricts download to active schemas in INI)
make fetch-overture dataset=brussels lean=1

# 3. Streamed ASCII Schema & Vertical Samples Audit on the raw Overture Data Lake
make audit-overture dataset=brussels samples=3

# 4. Package run validation artifacts into tmp/validation_<run_id>.txt
make export_validate
make export_validate run="ISO_20261028T224627_2026-10-21.0_brussels_brussels" incl="18,20,40,99"
```

---

## 4. Valhalla & GTFS Troubleshooting

| Symptom / Error | Probable Cause | Solution |
| :--- | :--- | :--- |
| `std::bad_array_new_length` during Transit build | Corrupted or empty GTFS calendar[cite: 1]. | Run `make prep-transit` to apply the universal `calendar.txt` patch before building[cite: 1]. |
| `timezones.sqlite: No such file or directory` | OverlayFS permission conflict or missing folder[cite: 1]. | Run `make clean-valhalla` to recreate `timezone_data` with UID 59999[cite: 1]. |
| Container `OOM Killed` during `build-transit` | RAM exhausted by unpruned `stop_times`[cite: 1]. | Ensure `transit_reference_date` is set in `00_global.ini` and run `make prep-transit`[cite: 1]. |
| Valhalla network error during `build_isochrones` | Valhalla HTTP server is still loading tiles into RAM[cite: 1]. | Wait a few seconds after `make start-valhalla` or check `docker compose logs -f valhalla`[cite: 1]. |