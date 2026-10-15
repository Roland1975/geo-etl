# docs/guides/03_valhalla_and_gtfs_baseline.md
# VERSION ID: 01

# Multimodal Valhalla Routing Graph & GTFS Transit Baseline

Source: [https://data.gtfs.be](https://data.gtfs.be)

Valhalla compiles a routable multimodal graph combining the OpenStreetMap road network (`belgium.osm.pbf`) and public transit schedules (GTFS: STIB, TEC, De Lijn, SNCB).

---

## 1. Architectural Decoupling (Transit Baseline)
GTFS preparation is decoupled from the dynamic ETL. Raw GTFS feeds are pruned once to generate a static **Transit Baseline** (`data/in/transit_baseline/`), consumed by both Valhalla and `ingest_overture_transit`.

### Pruning & "Universal Time Travel Patch" (`[REG-GEN-DAT-01]`)
To prevent Valhalla C++ crashes (`std::bad_array_new_length`) and OOM errors caused by atypical SNCB calendars, `make prep-transit` (`tools/build_transit_baseline.py` & `tools/gtfs_pruner.py`):
1. Unzips operator archives (`stib`, `tec`, `delijn`, `sncb`) and applies `0755` permissions.
2. Prunes schedules to a single reference date (`global.transit_reference_date`).
3. Filters stops spatially within the Belgium polygon using `TRY_CAST` resilience.
4. Cascades deletion of orphan trips with `< 2` valid stops.
5. Overwrites `calendar.txt` (without CSV quotes) so all surviving trips remain active 24/7 from `20250101` to `20301231`, and empties `calendar_dates.txt`.
6. Extracts `transit_stop_baseline.parquet` and `transit_route_baseline.parquet` enforcing strict `<operator>_` ID prefixing (`[REG-GTFS-01]`).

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

## 3. Overture Maps Data Lake Fetch CLI (`[TOOL-DEVEX-03]`)

`tools/fetch_overture.py` decouples the raw **Data Lake** (`ingest_overture_transit.overture_source_dataset`) from the processed **Data Mart** (`global.active_toi`):

```bash
# 1. Targeted Data Mart (active schemas from INI on default dataset)
make fetch-overture

# 2. Override dataset on the fly
make fetch-overture dataset=hainaut

# 3. Full Data Lake mode (all 17 Overture schemas for Belgium)
make fetch-overture dataset=belgium all=1
```

---

## 4. Valhalla & GTFS Troubleshooting

| Symptom / Error | Probable Cause | Solution |
| :--- | :--- | :--- |
| `std::bad_array_new_length` during Transit build | Corrupted or empty GTFS calendar. | Run `make prep-transit` to apply the universal `calendar.txt` patch before building. |
| `timezones.sqlite: No such file or directory` | OverlayFS permission conflict or missing folder. | Run `make clean-valhalla` to recreate `timezone_data` with UID 59999. |
| Container `OOM Killed` during `build-transit` | RAM exhausted by unpruned `stop_times`. | Ensure `transit_reference_date` is set in `00_global.ini` and run `make prep-transit`. |
| Valhalla network error during `build_isochrones` | Valhalla HTTP server is still loading tiles into RAM. | Wait a few seconds after `make start-valhalla` or check `docker compose logs -f valhalla`. |