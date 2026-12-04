from math import asin, cos, radians, sin, sqrt

EARTH_RADIUS_M = 6371000
METERS_PER_DEGREE = 111_320


def haversine_m(lat1, lon1, lat2, lon2):
    p1, p2 = radians(lat1), radians(lat2)
    a = sin((p2 - p1) / 2) ** 2 + cos(p1) * cos(p2) * sin(radians(lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_M * asin(sqrt(a))


def decode_polyline(encoded, precision=5):
    factor = 10 ** precision
    points, index, lat, lon = [], 0, 0, 0
    n = len(encoded)
    while index < n:
        values = []
        for _ in range(2):
            shift = result = 0
            while True:
                if index >= n:
                    return points
                b = ord(encoded[index]) - 63
                index += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            values.append(~(result >> 1) if result & 1 else result >> 1)
        lat += values[0]
        lon += values[1]
        points.append((lat / factor, lon / factor))
    return points


def point_segment_distance_m(plat, plon, alat, alon, blat, blon):
    k = cos(radians((alat + blat) / 2))
    ax, ay = radians(alon) * k * EARTH_RADIUS_M, radians(alat) * EARTH_RADIUS_M
    bx, by = radians(blon) * k * EARTH_RADIUS_M, radians(blat) * EARTH_RADIUS_M
    px, py = radians(plon) * k * EARTH_RADIUS_M, radians(plat) * EARTH_RADIUS_M
    dx, dy = bx - ax, by - ay
    seg2 = dx * dx + dy * dy
    t = 0.0 if seg2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg2))
    cx, cy = ax + t * dx, ay + t * dy
    return sqrt((px - cx) ** 2 + (py - cy) ** 2), t


def cumulative_lengths(points):
    cum = [0.0]
    for (a_lat, a_lon), (b_lat, b_lon) in zip(points, points[1:]):
        cum.append(cum[-1] + haversine_m(a_lat, a_lon, b_lat, b_lon))
    return cum


def locate_on_route(points, cum, lat, lon, radius_m):
    dlat = radius_m / METERS_PER_DEGREE
    dlon = radius_m / (METERS_PER_DEGREE * max(cos(radians(lat)), 0.01))
    best = None
    for i in range(len(points) - 1):
        a_lat, a_lon = points[i]
        b_lat, b_lon = points[i + 1]
        if lat < min(a_lat, b_lat) - dlat or lat > max(a_lat, b_lat) + dlat:
            continue
        if lon < min(a_lon, b_lon) - dlon or lon > max(a_lon, b_lon) + dlon:
            continue
        dist, t = point_segment_distance_m(lat, lon, a_lat, a_lon, b_lat, b_lon)
        if dist <= radius_m and (best is None or dist < best[0]):
            best = (dist, cum[i] + t * (cum[i + 1] - cum[i]))
    return best


def reports_along_route(points, reports, radius_m):
    if len(points) < 2:
        return []
    cum = cumulative_lengths(points)
    found = []
    for r in reports:
        hit = locate_on_route(points, cum, r.lat, r.lon, radius_m)
        if hit:
            found.append((r, round(hit[0]), round(hit[1])))
    found.sort(key=lambda x: x[2])
    return found


MK_LAT, MK_LON = (40.8, 42.4), (20.4, 23.1)


def in_macedonia(lat, lon):
    return MK_LAT[0] <= lat <= MK_LAT[1] and MK_LON[0] <= lon <= MK_LON[1]


objects_along_route = reports_along_route
