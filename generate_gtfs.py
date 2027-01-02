import csv
import io
import json
import os
import shutil
import urllib.request
import zipfile
from collections import defaultdict
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

GTFS_URL = "https://data.pid.cz/PID_GTFS.zip"


def time_to_sec(t):
    try:
        parts = t.split(":")
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
    except Exception:
        return 0


def map_route_mode(route_type):
    rt = (route_type or "").strip()
    if rt == "0":
        return "tram"
    if rt == "1":
        return "metro"
    if rt == "2":
        return "vlak"
    if rt in ("3", "11"):  # autobusy + trolejbusy
        return "bus"
    return "ostatni"


def get_active_services(zf):
    tz = ZoneInfo("Europe/Prague")
    now = datetime.now(tz)
    target_dates = [now - timedelta(days=1), now, now + timedelta(days=1)]
    target_strs = {d.strftime("%Y%m%d"): d for d in target_dates}
    weekday_cols = [
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday",
    ]

    active_by_date = {ds: set() for ds in target_strs}

    if "calendar.txt" in zf.namelist():
        with zf.open("calendar.txt") as f:
            reader = csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig"))
            for row in reader:
                sid = row["service_id"]
                start = row["start_date"]
                end = row["end_date"]
                for ds, dt in target_strs.items():
                    if start <= ds <= end:
                        col = weekday_cols[dt.weekday()]
                        if row.get(col) == "1":
                            active_by_date[ds].add(sid)

    if "calendar_dates.txt" in zf.namelist():
        with zf.open("calendar_dates.txt") as f:
            reader = csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig"))
            for row in reader:
                ds = row["date"]
                if ds in active_by_date:
                    sid = row["service_id"]
                    if row["exception_type"] == "1":
                        active_by_date[ds].add(sid)
                    elif row["exception_type"] == "2":
                        active_by_date[ds].discard(sid)

    active = set()
    for sids in active_by_date.values():
        active.update(sids)
    return active


def main():
    print("Stahuji PID_GTFS.zip...")
    req = urllib.request.Request(GTFS_URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        zip_bytes = resp.read()

    print(f"Staženo {len(zip_bytes) / 1024 / 1024:.1f} MB, rozbaluji...")
    shutil.rmtree("shapes", ignore_errors=True)
    shutil.rmtree("trips", ignore_errors=True)
    shutil.rmtree("blocks", ignore_errors=True)
    os.makedirs("shapes", exist_ok=True)
    os.makedirs("trips", exist_ok=True)
    os.makedirs("blocks", exist_ok=True)

    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        active_services = get_active_services(zf)
        print(f"Aktivních provozních dnů/kódů: {len(active_services)}")

        # 1. Názvy a typy linek (tram, metro, vlak, bus, ostatni)
        route_names = {}
        route_modes = {}
        if "routes.txt" in zf.namelist():
            with zf.open("routes.txt") as f:
                for row in csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig")):
                    rid = row["route_id"]
                    route_names[rid] = row.get("route_short_name") or rid
                    route_modes[rid] = map_route_mode(row.get("route_type"))

        # 2. Zastávky (jen opravdová nástupiště, bez vstupů do metra a podchodů)
        all_stops = {}
        with zf.open("stops.txt") as f:
            for row in csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig")):
                if not row.get("stop_lat") or not row.get("stop_lon"):
                    continue
                loc_type = row.get("location_type", "").strip()
                if loc_type not in ("", "0"):
                    continue
                all_stops[row["stop_id"]] = {
                    "n": row["stop_name"],
                    "lat": round(float(row["stop_lat"]), 6),
                    "lon": round(float(row["stop_lon"]), 6),
                }

        # 3. Spoje -> trasy, typ dopravy a informace pro celodenní pořadí
        trip_to_shape = {}
        trip_meta = {}
        needed_trips = set()
        with zf.open("trips.txt") as f:
            for row in csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig")):
                if active_services and row["service_id"] not in active_services:
                    continue
                tid = row["trip_id"]
                if not tid:
                    continue
                needed_trips.add(tid)
                sid = row.get("shape_id", "")
                if sid:
                    trip_to_shape[tid] = sid
                rid = row.get("route_id", "")
                trip_meta[tid] = (
                    route_names.get(rid, ""),
                    row.get("trip_headsign", ""),
                    row.get("service_id", ""),
                    row.get("block_id", ""),
                    route_modes.get(rid, "ostatni"),
                )

        with open("trip_to_shape.json", "w", encoding="utf-8") as out:
            json.dump(trip_to_shape, out, ensure_ascii=False, separators=(",", ":"))
        needed_shapes = set(trip_to_shape.values())
        print(f"Aktivních spojů: {len(needed_trips)}, unikátních tras: {len(needed_shapes)}")

        # 4. Geometrie tras
        shapes_pts = defaultdict(list)
        if "shapes.txt" in zf.namelist():
            with zf.open("shapes.txt") as f:
                for row in csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig")):
                    sid = row["shape_id"]
                    if sid in needed_shapes:
                        shapes_pts[sid].append(
                            (
                                int(row["shape_pt_sequence"]),
                                round(float(row["shape_pt_lon"]), 6),
                                round(float(row["shape_pt_lat"]), 6),
                            )
                        )

        for sid, pts in shapes_pts.items():
            pts.sort(key=lambda x: x[0])
            coords = [[lon, lat] for _, lon, lat in pts]
            safe_sid = sid.replace("/", "_")
            with open(f"shapes/{safe_sid}.json", "w", encoding="utf-8") as out:
                json.dump(coords, out, separators=(",", ":"))
        print(f"Uloženo souborů tras: {len(shapes_pts)}")

        # 5. Jízdní řády spojů + sběr aktivních zastávek a jejich typů dopravy
        used_stop_ids = set()
        stop_modes = defaultdict(set)
        trip_stops = defaultdict(list)

        with zf.open("stop_times.txt") as f:
            for row in csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig")):
                tid = row["trip_id"]
                if tid in needed_trips:
                    stop_id = row["stop_id"]
                    used_stop_ids.add(stop_id)
                    stop_modes[stop_id].add(trip_meta[tid][4])
                    time_str = row.get("arrival_time") or row.get("departure_time") or ""
                    trip_stops[tid].append(
                        (int(row["stop_sequence"]), stop_id, time_str)
                    )

        trip_to_block = {}
        blocks_data = defaultdict(list)

        for tid, st_list in trip_stops.items():
            st_list.sort(key=lambda x: x[0])
            cleaned = [[stop_id, t] for _, stop_id, t in st_list]
            safe_tid = tid.replace("/", "_")
            with open(f"trips/{safe_tid}.json", "w", encoding="utf-8") as out:
                json.dump(cleaned, out, ensure_ascii=False, separators=(",", ":"))

            rname, headsign, svc_id, blk_id, _ = trip_meta[tid]
            if blk_id and cleaned:
                safe_blk = f"{svc_id}__{blk_id}".replace("/", "_").replace(":", "_").replace(" ", "_")
                trip_to_block[tid] = safe_blk
                blocks_data[safe_blk].append(
                    (
                        time_to_sec(cleaned[0][1]),
                        tid,
                        rname,
                        headsign,
                        cleaned[0][1],
                        cleaned[-1][1],
                        cleaned[0][0],
                        cleaned[-1][0],
                    )
                )

        # 6. Uložení celodenních pořadí vozů
        for safe_blk, entries in blocks_data.items():
            entries.sort(key=lambda x: x[0])
            formatted = [
                [tid, rname, headsign, st, et, fs, ls]
                for _, tid, rname, headsign, st, et, fs, ls in entries
            ]
            with open(f"blocks/{safe_blk}.json", "w", encoding="utf-8") as out:
                json.dump(formatted, out, ensure_ascii=False, separators=(",", ":"))

        with open("trip_to_block.json", "w", encoding="utf-8") as out:
            json.dump(trip_to_block, out, ensure_ascii=False, separators=(",", ":"))
        print(f"Uloženo celodenních pořadí: {len(blocks_data)}")

        # 7. Uložení jen skutečně aktivních zastávek včetně seznamu typů dopravy ("m")
        active_stops = {
            sid: {
                "n": data["n"],
                "lat": data["lat"],
                "lon": data["lon"],
                "m": sorted(stop_modes.get(sid, {"ostatni"})),
            }
            for sid, data in all_stops.items()
            if sid in used_stop_ids
        }
        with open("stops.json", "w", encoding="utf-8") as out:
            json.dump(active_stops, out, ensure_ascii=False, separators=(",", ":"))
        print(f"Uloženo aktivních zastávek: {len(active_stops)}")


if __name__ == "__main__":
    main()
