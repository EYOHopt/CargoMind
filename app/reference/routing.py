"""Place resolution and route computation (ocean lanes, air, rail, road)."""
from __future__ import annotations

import heapq
import math
from dataclasses import dataclass, field, asdict

from . import geo

KM_PER_NM = 1.852


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    r = 6371.0
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * r * math.asin(math.sqrt(min(1.0, h)))


def path_km(points: list[tuple[float, float]]) -> float:
    return sum(haversine_km(points[i], points[i + 1]) for i in range(len(points) - 1))


def unwrap(points: list[tuple[float, float]]) -> list[list[float]]:
    """Make longitudes continuous so a polyline crossing the antimeridian draws correctly."""
    if not points:
        return []
    out = [[round(points[0][0], 3), round(points[0][1], 3)]]
    offset = 0.0
    for i in range(1, len(points)):
        prev = points[i - 1][1]
        cur = points[i][1]
        d = cur - prev
        if d > 180:
            offset -= 360
        elif d < -180:
            offset += 360
        out.append([round(points[i][0], 3), round(cur + offset, 3)])
    return out


# --------------------------------------------------------------------------
# Place resolution
# --------------------------------------------------------------------------
@dataclass
class Place:
    query: str
    name: str
    country: str | None
    country_name: str | None
    lat: float | None
    lon: float | None
    port: str | None          # gateway seaport code
    resolved: bool            # True if matched to reference data
    source: str = "reference"  # reference | llm | user

    def to_dict(self):
        d = asdict(self)
        if self.port:
            p = geo.PORTS[self.port]
            d["port_name"] = p["name"]
            d["port_lat"] = p["lat"]
            d["port_lon"] = p["lon"]
        return d


def resolve_place(text: str | None, hint: dict | None = None) -> Place:
    """Resolve free text to coordinates + gateway port using reference data.

    `hint` may carry LLM-provided fields: country (ISO2), lat, lon, port (LOCODE).
    """
    q = (text or "").strip()
    hint = hint or {}

    # 1) explicit port code / port name
    pcode = hint.get("port") if hint.get("port") in geo.PORTS else None
    key, city = geo.find_city(q)
    if city:
        cc, lat, lon, gw = city
        return Place(q, key.title(), cc, geo.COUNTRIES.get(cc, (cc,))[0], lat, lon, pcode or gw, True)

    pn = geo.find_port_by_name(q)
    if pn:
        p = geo.PORTS[pn]
        return Place(q, p["name"], p["country"], geo.COUNTRIES[p["country"]][0], p["lat"], p["lon"], pn, True)

    # 2) country only
    parts = [s.strip() for s in q.split(",") if s.strip()]
    cc = None
    for part in reversed(parts or [q]):
        cc = geo.country_code(part)
        if cc:
            break
    cc = cc or (hint.get("country") if hint.get("country") in geo.COUNTRIES else None)

    lat, lon = hint.get("lat"), hint.get("lon")
    if cc:
        gw = pcode or (geo.COUNTRY_GATEWAYS.get(cc) or [None])[0]
        if lat is None or lon is None:
            if gw:
                # nearest gateway is a decent stand-in for an unknown city
                c = geo.COUNTRY_CENTROIDS.get(cc) or (geo.PORTS[gw]["lat"], geo.PORTS[gw]["lon"])
                lat, lon = c
        elif gw is None or not pcode:
            gw = nearest_port((lat, lon), cc) or gw
        name = parts[0].title() if parts else geo.COUNTRIES[cc][0]
        return Place(q, name, cc, geo.COUNTRIES[cc][0], lat, lon, gw, lat is not None,
                     "llm" if hint else "reference")

    if lat is not None and lon is not None:
        gw = pcode or nearest_port((lat, lon))
        return Place(q, q.title(), hint.get("country"), None, lat, lon, gw, True, "llm")

    return Place(q, q.title() or "Unknown", None, None, None, None, None, False)


def nearest_port(pt: tuple[float, float], country: str | None = None) -> str | None:
    cands = [c for c, p in geo.PORTS.items() if not country or p["country"] == country]
    if not cands:
        cands = list(geo.PORTS)
    return min(cands, key=lambda c: haversine_km(pt, (geo.PORTS[c]["lat"], geo.PORTS[c]["lon"])))


# --------------------------------------------------------------------------
# Ocean routing over the lane graph
# --------------------------------------------------------------------------
def _build_graph():
    g: dict[str, list[tuple[str, float, list, str | None]]] = {}

    def add(a, b, pts, tag):
        d = path_km(pts)
        g.setdefault(a, []).append((b, d, pts, tag))
        g.setdefault(b, []).append((a, d, list(reversed(pts)), tag))

    for a, b, via, tag in geo.EDGES:
        pts = [geo.HUBS[a], *via, geo.HUBS[b]]
        add(a, b, pts, tag)
    for code, p in geo.PORTS.items():
        pts = [(p["lat"], p["lon"]), *p["via"], geo.HUBS[p["hub"]]]
        add("P:" + code, p["hub"], pts, None)
    return g


_GRAPH = _build_graph()


def _dijkstra(src: str, dst: str, avoid: set[str]):
    dist = {src: 0.0}
    prev: dict[str, tuple[str, list, str | None]] = {}
    pq = [(0.0, src)]
    while pq:
        d, u = heapq.heappop(pq)
        if u == dst:
            break
        if d > dist.get(u, math.inf):
            continue
        for v, w, pts, tag in _GRAPH.get(u, []):
            if tag and tag in avoid:
                continue
            # don't route *through* other ports
            if v.startswith("P:") and v != dst:
                continue
            nd = d + w
            if nd < dist.get(v, math.inf):
                dist[v] = nd
                prev[v] = (u, pts, tag)
                heapq.heappush(pq, (nd, v))
    if dst not in dist:
        return None
    pts: list[tuple[float, float]] = []
    tags: list[str] = []
    node = dst
    segs = []
    while node != src:
        u, p, tag = prev[node]
        segs.append(p)
        if tag and tag not in tags:
            tags.append(tag)
        node = u
    for p in reversed(segs):
        if pts and pts[-1] == p[0]:
            pts.extend(p[1:])
        else:
            pts.extend(p)
    tags.reverse()
    return dist[dst], pts, tags


@dataclass
class Route:
    key: str
    name: str
    mode: str                  # ocean | air | rail | road
    distance_km: float
    path: list                 # [[lat, lon], ...] unwrapped
    chokepoints: list = field(default_factory=list)
    base_transit_days: float = 0.0       # door-to-door, no disruption
    port_to_port_days: float | None = None
    feasible: bool = True
    note: str = ""

    def to_dict(self):
        d = asdict(self)
        d["distance_km"] = round(self.distance_km)
        d["distance_nm"] = round(self.distance_km / KM_PER_NM)
        d["chokepoint_names"] = [geo.CHOKEPOINTS[c]["name"] for c in self.chokepoints if c in geo.CHOKEPOINTS]
        return d


SERVICE_SPEED_KN = 15.5  # typical slow-steaming container service


def ocean_route(o_port: str, d_port: str, avoid: set[str] | None = None, lcl: bool = False,
                origin_inland_km: float = 0.0, dest_inland_km: float = 0.0, key="ocean", name="Ocean freight"):
    if o_port == d_port:
        return None
    res = _dijkstra("P:" + o_port, "P:" + d_port, avoid or set())
    if not res:
        return None
    km, pts, tags = res
    nm = km / KM_PER_NM
    sea_days = nm / (SERVICE_SPEED_KN * 24)
    # Port calls / transhipment: longer lanes call at more ports.
    port_days = 1.5 + min(4.0, nm / 3500.0)
    p2p = sea_days + port_days
    door = p2p + 4.0 + 4.0  # origin (stuffing, gate-in, cut-off) + destination (discharge, customs, delivery)
    door += origin_inland_km / 500.0 + dest_inland_km / 500.0
    if lcl:
        door += 6.0  # consolidation + deconsolidation at CFS
    return Route(key, name, "ocean", km, unwrap(pts), tags, round(door, 1), round(p2p, 1))


def ocean_routes(o_port: str, d_port: str, lcl: bool, o_inland: float, d_inland: float) -> list[Route]:
    """Primary route plus meaningful alternatives that avoid a chokepoint on the primary."""
    primary = ocean_route(o_port, d_port, lcl=lcl, origin_inland_km=o_inland, dest_inland_km=d_inland)
    if not primary:
        return []
    routes = [primary]
    alt_specs = []
    if "suez" in primary.chokepoints or "bab_el_mandeb" in primary.chokepoints:
        alt_specs.append(({"suez", "bab_el_mandeb", "panama"}, "ocean_cape", "Ocean via Cape of Good Hope (avoids Red Sea/Suez)"))
    if "panama" in primary.chokepoints:
        alt_specs.append(({"panama"}, "ocean_nopanama", "Ocean avoiding Panama Canal"))
    if "hormuz" in primary.chokepoints:
        pass  # no sea alternative into the Gulf
    if "taiwan" in primary.chokepoints:
        alt_specs.append(({"taiwan"}, "ocean_east_taiwan", "Ocean east of Taiwan"))
    for avoid, key, name in alt_specs:
        alt = ocean_route(o_port, d_port, avoid=avoid, lcl=lcl, origin_inland_km=o_inland,
                          dest_inland_km=d_inland, key=key, name=name)
        if alt and alt.distance_km > primary.distance_km * 1.02:
            if "cape" in alt.chokepoints and "cape" not in primary.chokepoints:
                alt.name = "Ocean via Cape of Good Hope"
            elif "panama" in alt.chokepoints and "panama" not in primary.chokepoints:
                alt.name = "Ocean via Panama Canal"
            elif "suez" in alt.chokepoints and "suez" not in primary.chokepoints:
                alt.name = "Ocean via Suez Canal"
            alt.note = "Avoids " + ", ".join(geo.CHOKEPOINTS[c]["name"] for c in sorted(avoid) if c in primary.chokepoints)
            routes.append(alt)
    return routes


def great_circle(a: tuple[float, float], b: tuple[float, float], n: int = 40) -> list[tuple[float, float]]:
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    d = 2 * math.asin(math.sqrt(math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2))
    if d == 0:
        return [a, b]
    pts = []
    for i in range(n + 1):
        f = i / n
        A = math.sin((1 - f) * d) / math.sin(d)
        B = math.sin(f * d) / math.sin(d)
        x = A * math.cos(la1) * math.cos(lo1) + B * math.cos(la2) * math.cos(lo2)
        y = A * math.cos(la1) * math.sin(lo1) + B * math.cos(la2) * math.sin(lo2)
        z = A * math.sin(la1) + B * math.sin(la2)
        pts.append((math.degrees(math.atan2(z, math.hypot(x, y))), math.degrees(math.atan2(y, x))))
    return pts


def air_route(o: Place, d: Place) -> Route:
    pts = great_circle((o.lat, o.lon), (d.lat, d.lon))
    km = path_km(pts) * 1.05
    days = 3.0 + km / 6000.0  # booking/handling + flight legs + customs
    return Route("air", "Air freight", "air", km, unwrap(pts), [], round(days, 1), round(1 + km / 9000, 1))


# China-Europe rail corridors
_RAIL_NORTH = [(44.2, 80.4), (43.25, 76.9), (51.17, 71.45), (55.75, 37.6), (53.9, 27.56), (52.1, 23.6)]
_RAIL_MIDDLE = [(44.2, 80.4), (43.25, 76.9), (43.65, 51.2), (40.4, 49.9), (41.7, 44.8), (41.0, 28.98)]


def rail_routes(o: Place, d: Place) -> list[Route]:
    ol = geo.COUNTRIES.get(o.country or "", ("", "", ""))
    dl = geo.COUNTRIES.get(d.country or "", ("", "", ""))
    cn_eu = {o.country, d.country} & {"CN"} and ({ol[2], dl[2]} & {"EUR", "MED"})
    if cn_eu:
        out = []
        for key, name, wp, extra in [("rail", "Rail - China-Europe northern corridor", _RAIL_NORTH, 0),
                                     ("rail_middle", "Rail - Middle Corridor (Kazakhstan-Caspian-Turkey)", _RAIL_MIDDLE, 8)]:
            pts = [(o.lat, o.lon), *wp, (d.lat, d.lon)]
            if o.country != "CN":
                pts = [(o.lat, o.lon), *reversed(wp), (d.lat, d.lon)]
            km = path_km(pts)
            days = 6 + km / 900.0 + extra
            out.append(Route(key, name, "rail", km, unwrap(pts), [], round(days, 1)))
        return out
    if ol[1] and ol[1] == dl[1]:
        km = haversine_km((o.lat, o.lon), (d.lat, d.lon)) * 1.3
        if km < 6000:
            return [Route("rail", "Rail", "rail", km, unwrap([(o.lat, o.lon), (d.lat, d.lon)]), [], round(4 + km / 700.0, 1))]
    return [Route("rail", "Rail", "rail", 0, [], [], 0, feasible=False,
                  note="No practical rail connection between these locations.")]


def road_route(o: Place, d: Place) -> Route:
    ol = geo.COUNTRIES.get(o.country or "", ("", "", ""))
    dl = geo.COUNTRIES.get(d.country or "", ("", "", ""))
    km = haversine_km((o.lat, o.lon), (d.lat, d.lon)) * 1.25
    if not ol[1] or ol[1] != dl[1] or km > 7000:
        return Route("road", "Road", "road", km, [], [], 0, feasible=False,
                     note="Origin and destination are not connected by road for practical freight.")
    border = 0 if o.country == d.country else 2.0
    days = 1.0 + km / 650.0 + border
    return Route("road", "Road (FTL truck)", "road", km, unwrap([(o.lat, o.lon), (d.lat, d.lon)]), [], round(days, 1))


def inland_km(place: Place) -> float:
    if not place.port or place.lat is None:
        return 0.0
    p = geo.PORTS[place.port]
    km = haversine_km((place.lat, place.lon), (p["lat"], p["lon"])) * 1.25
    return 0.0 if km < 40 else km


def all_routes(o: Place, d: Place, mode: str) -> list[Route]:
    """Return candidate routes; the first matching the requested mode is primary."""
    routes: list[Route] = []
    lcl = mode == "ocean_lcl"
    if o.port and d.port and o.port != d.port:
        routes += ocean_routes(o.port, d.port, lcl, inland_km(o), inland_km(d))
    if o.lat is not None and d.lat is not None:
        routes.append(air_route(o, d))
        routes += [r for r in rail_routes(o, d)]
        routes.append(road_route(o, d))
    want = {"ocean_fcl": "ocean", "ocean_lcl": "ocean", "air": "air", "rail": "rail", "road": "road"}.get(mode, "ocean")
    routes.sort(key=lambda r: (r.mode != want or not r.feasible, 0 if r.key == want or r.key == "ocean" else 1))
    return routes
