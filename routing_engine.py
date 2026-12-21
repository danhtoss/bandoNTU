# -*- coding: utf-8 -*-
"""
Core GIS & Dijkstra Routing Engine reading directly from ntu_campus.gpkg (EPSG:32649).
Provides:
- WKB geometry parser (Point, LineString, Polygon)
- Accurate UTM Zone 49N -> WGS84 (lat, lon) inverse projection
- Search & lookup for toa_nha, tang, phong_hoc, tien_ich_poi
- Dijkstra shortest-path routing (shortest geometric length in meters)
"""

import sqlite3
import struct
import math
import heapq
import networkx as nx


def utm49n_to_wgs84(easting, northing):
    """Inverse Transverse Mercator projection: EPSG:32649 -> WGS84 (lat, lon)."""
    a = 6378137.0
    f = 1 / 298.257223563
    b = a * (1 - f)
    e2 = (a**2 - b**2) / (a**2)
    ep2 = (a**2 - b**2) / (b**2)
    k0 = 0.9996
    lon0 = math.radians(111.0)
    false_easting = 500000.0
    false_northing = 0.0

    x = easting - false_easting
    y = northing - false_northing

    M = y / k0
    mu = M / (a * (1 - e2 / 4 - 3 * e2**2 / 64 - 5 * e2**3 / 256))
    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))

    phi1 = (
        mu
        + (3 * e1 / 2 - 27 * e1**3 / 32) * math.sin(2 * mu)
        + (21 * e1**2 / 16 - 55 * e1**4 / 32) * math.sin(4 * mu)
        + (151 * e1**3 / 96) * math.sin(6 * mu)
        + (1097 * e1**4 / 512) * math.sin(8 * mu)
    )

    N1 = a / math.sqrt(1 - e2 * math.sin(phi1)**2)
    T1 = math.tan(phi1)**2
    C1 = ep2 * math.cos(phi1)**2
    R1 = a * (1 - e2) / ((1 - e2 * math.sin(phi1)**2) ** 1.5)
    D = x / (N1 * k0)

    lat = phi1 - (N1 * math.tan(phi1) / R1) * (
        D**2 / 2
        - (5 + 3 * T1 + 10 * C1 - 4 * C1**2 - 9 * ep2) * D**4 / 24
        + (61 + 90 * T1 + 298 * C1 + 45 * T1**2 - 252 * ep2 - 3 * C1**2) * D**6 / 720
    )
    lon = lon0 + (
        D
        - (1 + 2 * T1 + C1) * D**3 / 6
        + (5 - 2 * C1 + 28 * T1 - 3 * C1**2 + 8 * ep2 + 24 * T1**2) * D**5 / 120
    ) / math.cos(phi1)

    return round(math.degrees(lat), 7), round(math.degrees(lon), 7)


def wgs84_to_utm49n(lat, lon):
    """Forward Transverse Mercator projection: WGS84 (lat, lon) -> EPSG:32649."""
    a = 6378137.0
    f = 1 / 298.257223563
    b = a * (1 - f)
    e2 = (a**2 - b**2) / (a**2)
    ep2 = (a**2 - b**2) / (b**2)
    k0 = 0.9996
    lon0 = math.radians(111.0)
    phi = math.radians(lat)
    lam = math.radians(lon)
    N = a / math.sqrt(1 - e2 * math.sin(phi)**2)
    T = math.tan(phi)**2
    C = ep2 * math.cos(phi)**2
    A = (lam - lon0) * math.cos(phi)
    M = a * ((1 - e2 / 4 - 3 * e2**2 / 64 - 5 * e2**3 / 256) * phi
             - (3 * e2 / 8 + 3 * e2**2 / 32 + 45 * e2**3 / 1024) * math.sin(2 * phi)
             + (15 * e2**2 / 256 + 45 * e2**3 / 1024) * math.sin(4 * phi)
             - (35 * e2**3 / 3072) * math.sin(6 * phi))
    easting = 500000.0 + k0 * N * (A + (1 - T + C) * A**3 / 6 + (5 - 18 * T + T**2 + 72 * C - 58 * ep2) * A**5 / 120)
    northing = k0 * (M + N * math.tan(phi) * (A**2 / 2 + (5 - T + 9 * C + 4 * C**2) * A**4 / 24 + (61 - 58 * T + T**2 + 600 * C - 330 * ep2) * A**6 / 720))
    return round(easting, 3), round(northing, 3)


def parse_gpkg_wkb(blob):
    """Parse OGC GeoPackage binary geometry into (geom_type, coords_utm)."""
    if not blob or len(blob) < 8 or blob[:2] != b'GP':
        raise ValueError("Invalid GeoPackage geometry blob")
    flags = blob[3]
    envelope_indicator = (flags >> 1) & 0x07
    env_sizes = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}
    header_len = 8 + env_sizes.get(envelope_indicator, 0)
    wkb = blob[header_len:]

    byte_order = wkb[0]
    endian = '<' if byte_order == 1 else '>'
    geom_type = struct.unpack(endian + 'I', wkb[1:5])[0]

    if geom_type == 1:  # Point
        x, y = struct.unpack(endian + 'dd', wkb[5:21])
        return 'Point', (x, y)
    elif geom_type == 2:  # LineString
        n_pts = struct.unpack(endian + 'I', wkb[5:9])[0]
        pts = []
        offset = 9
        for _ in range(n_pts):
            x, y = struct.unpack(endian + 'dd', wkb[offset:offset + 16])
            pts.append((x, y))
            offset += 16
        return 'LineString', pts
    elif geom_type == 3:  # Polygon
        n_rings = struct.unpack(endian + 'I', wkb[5:9])[0]
        offset = 9
        rings = []
        for _ in range(n_rings):
            n_pts = struct.unpack(endian + 'I', wkb[offset:offset + 4])[0]
            offset += 4
            ring = []
            for _ in range(n_pts):
                x, y = struct.unpack(endian + 'dd', wkb[offset:offset + 16])
                ring.append((x, y))
                offset += 16
            rings.append(ring)
        return 'Polygon', rings[0] if rings else []
    else:
        raise ValueError(f"Unsupported WKB geometry type: {geom_type}")


class NTUCampusGIS:
    def __init__(self, gpkg_path='ntu_campus.gpkg'):
        self.gpkg_path = gpkg_path
        self.buildings = []
        self.buildings_by_code = {}
        self.entrances = []
        self.entrances_by_bldg = {}
        self.roads = []
        self.pois = []
        self.pois_by_code = {}
        self.rooms = []
        self.rooms_by_code = {}
        self.rooms_by_bldg = {}
        self.graph = nx.Graph()
        self.load_from_gpkg()

    def load_from_gpkg(self):
        conn = sqlite3.connect(self.gpkg_path)
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()

        # 1. Load buildings
        for r in cur.execute("SELECT * FROM toa_nha ORDER BY ten_toanha"):
            _, utm_ring = parse_gpkg_wkb(r['geom'])
            wgs_ring = [list(utm49n_to_wgs84(x, y)) for x, y in utm_ring]
            # Centroid
            cx = sum(p[0] for p in utm_ring) / len(utm_ring)
            cy = sum(p[1] for p in utm_ring) / len(utm_ring)
            clat, clon = utm49n_to_wgs84(cx, cy)

            b = {
                'fid': r['fid'],
                'ma_toanha': r['ma_toanha'],
                'ten_toanha': r['ten_toanha'],
                'so_tang': r['so_tang'],
                'chuc_nang': r['chuc_nang'],
                'dien_tich_m2': r['dien_tich_m2'],
                'utm_ring': utm_ring,
                'wgs_ring': wgs_ring,
                'center_utm': (cx, cy),
                'center_wgs': [clat, clon],
            }
            self.buildings.append(b)
            self.buildings_by_code[b['ma_toanha']] = b

        # 2. Load entrances
        for r in cur.execute("SELECT * FROM loi_vao"):
            _, pt_utm = parse_gpkg_wkb(r['geom'])
            pt_utm = (round(pt_utm[0], 3), round(pt_utm[1], 3))
            pt_wgs = list(utm49n_to_wgs84(*pt_utm))
            ent = {
                'fid': r['fid'],
                'ma_loivao': r['ma_loivao'],
                'ma_toanha': r['ma_toanha'],
                'ten_loivao': r['ten_loivao'],
                'loai_loivao': r['loai_loivao'],
                'utm': pt_utm,
                'wgs': pt_wgs,
            }
            self.entrances.append(ent)
            self.entrances_by_bldg.setdefault(ent['ma_toanha'], []).append(ent)

        # 3. Load roads & build topological graph
        for r in cur.execute("SELECT * FROM mang_duong_di_bo"):
            _, pts_utm = parse_gpkg_wkb(r['geom'])
            p1 = (round(pts_utm[0][0], 3), round(pts_utm[0][1], 3))
            p2 = (round(pts_utm[-1][0], 3), round(pts_utm[-1][1], 3))
            pts_wgs = [list(utm49n_to_wgs84(x, y)) for x, y in pts_utm]
            road = {
                'fid': r['fid'],
                'ma_doan': r['ma_doan'],
                'ten_duong': r['ten_duong'],
                'loai_duong': r['loai_duong'],
                'be_rong_m': r['be_rong_m'],
                'chieu_dai_m': r['chieu_dai_m'],
                'he_so_chi_phi': r['he_so_chi_phi'],
                'chi_phi_cost': r['chi_phi_cost'],
                'utm_pts': pts_utm,
                'wgs_pts': pts_wgs,
                'u': p1,
                'v': p2,
            }
            self.roads.append(road)
            self.graph.add_edge(
                p1, p2,
                length=road['chieu_dai_m'],
                cost=road['chi_phi_cost'],
                road=road,
            )

        # 4. Load POIs & Gates
        for r in cur.execute("SELECT * FROM tien_ich_poi"):
            _, pt_utm = parse_gpkg_wkb(r['geom'])
            pt_utm = (round(pt_utm[0], 3), round(pt_utm[1], 3))
            pt_wgs = list(utm49n_to_wgs84(*pt_utm))
            poi = {
                'fid': r['fid'],
                'ma_poi': r['ma_poi'],
                'ten_poi': r['ten_poi'],
                'loai_poi': r['loai_poi'],
                'utm': pt_utm,
                'wgs': pt_wgs,
            }
            self.pois.append(poi)
            self.pois_by_code[poi['ma_poi']] = poi

        # 5. Load Rooms
        for r in cur.execute("SELECT * FROM phong_hoc ORDER BY ma_toanha, so_tang, ma_phong"):
            rm = dict(r)
            self.rooms.append(rm)
            self.rooms_by_code[rm['ma_phong']] = rm
            self.rooms_by_bldg.setdefault(rm['ma_toanha'], []).append(rm)

        conn.close()

    def resolve_target_node(self, target_id):
        """Resolve a building code (e.g. 'NHA_G3') or gate/POI code (e.g. 'CONG_CHINH_NTU') to graph node + metadata."""
        if target_id in self.buildings_by_code:
            b = self.buildings_by_code[target_id]
            ents = self.entrances_by_bldg.get(target_id, [])
            if not ents:
                raise ValueError(f"Tòa nhà {target_id} chưa có điểm lối vào.")
            ent = ents[0]
            node = self._nearest_graph_node(ent['utm'])
            return {
                'id': target_id,
                'name': b['ten_toanha'],
                'entrance_name': ent['ten_loivao'],
                'node': node,
                'wgs': ent['wgs'],
                'type': 'building',
            }
        elif target_id in self.pois_by_code:
            p = self.pois_by_code[target_id]
            node = self._nearest_graph_node(p['utm'])
            return {
                'id': target_id,
                'name': p['ten_poi'],
                'entrance_name': p['ten_poi'],
                'node': node,
                'wgs': p['wgs'],
                'type': 'poi',
            }
        elif target_id in self.rooms_by_code:
            rm = self.rooms_by_code[target_id]
            b_code = rm['ma_toanha']
            b = self.buildings_by_code.get(b_code)
            ents = self.entrances_by_bldg.get(b_code, [])
            if not b or not ents:
                raise ValueError(f"Phòng {target_id} thuộc tòa nhà {b_code} chưa có điểm lối vào.")
            ent = ents[0]
            node = self._nearest_graph_node(ent['utm'])
            return {
                'id': target_id,
                'name': f"{rm['ten_phong']} ({b['ten_toanha']})",
                'entrance_name': ent['ten_loivao'],
                'node': node,
                'wgs': ent['wgs'],
                'type': 'room',
            }
        elif target_id.startswith('COORD:'):
            try:
                lat_s, lon_s = target_id[6:].split(',', 1)
                lat, lon = float(lat_s), float(lon_s)
            except ValueError:
                raise ValueError("Định dạng tọa độ không hợp lệ (cần COORD:lat,lon).")
            if not (12.260 <= lat <= 12.275 and 109.190 <= lon <= 109.210):
                raise ValueError("Vị trí tọa độ nằm ngoài phạm vi khuôn viên ĐH Nha Trang.")
            node = self._nearest_graph_node(wgs84_to_utm49n(lat, lon))
            return {
                'id': target_id,
                'name': f"Vị trí chọn ({lat:.5f}, {lon:.5f})",
                'entrance_name': 'Nút mạng đường gần nhất',
                'node': node,
                'wgs': list(utm49n_to_wgs84(*node)),
                'type': 'coord',
            }
        else:
            raise ValueError(f"Không tìm thấy đối tượng mã '{target_id}'")

    def _nearest_graph_node(self, pt_utm):
        if pt_utm in self.graph:
            return pt_utm
        best_node = None
        best_d = 1e12
        for n in self.graph.nodes:
            d = math.hypot(n[0] - pt_utm[0], n[1] - pt_utm[1])
            if d < best_d:
                best_d = d
                best_node = n
        return best_node

    def dijkstra_manual(self, start_node, end_node, weight_key='length'):
        """
        Explicit Dijkstra algorithm using Min-Heap (Priority Queue).
        Returns (total_weight, node_path).
        """
        dist_map = {start_node: 0.0}
        prev_map = {}
        pq = [(0.0, start_node)]
        visited = set()

        while pq:
            cur_d, u = heapq.heappop(pq)
            if u in visited:
                continue
            visited.add(u)
            if u == end_node:
                break

            for v, attr in self.graph[u].items():
                if v in visited:
                    continue
                w = attr.get(weight_key, 1.0)
                nd = cur_d + w
                if nd < dist_map.get(v, float('inf')):
                    dist_map[v] = nd
                    prev_map[v] = u
                    heapq.heappush(pq, (nd, v))

        if end_node not in dist_map:
            return None, []

        path = []
        curr = end_node
        while curr is not None:
            path.append(curr)
            curr = prev_map.get(curr)
        path.reverse()
        return dist_map[end_node], path

    def find_shortest_path(self, start_id, end_id, mode='shortest'):
        """Compute shortest walking route (meters) between start_id and end_id."""
        if start_id == end_id:
            raise ValueError("Điểm xuất phát và điểm đích phải khác nhau.")

        start_info = self.resolve_target_node(start_id)
        end_info = self.resolve_target_node(end_id)

        weight_key = 'length'
        total_weight, node_path = self.dijkstra_manual(start_info['node'], end_info['node'], weight_key)

        if not node_path:
            raise RuntimeError(f"Không tìm thấy đường đi liên thông từ {start_id} đến {end_id}")

        # Build detailed route geometry, metrics, and segment breakdown
        route_coords_wgs = []
        route_coords_utm = []
        total_distance_m = 0.0
        total_cost = 0.0
        steps_count = 0
        steps_length_m = 0.0
        segments_detail = []

        for i in range(len(node_path) - 1):
            u = node_path[i]
            v = node_path[i + 1]
            edge_data = self.graph[u][v]
            road = edge_data['road']
            seg_len = road['chieu_dai_m']
            seg_cost = edge_data[weight_key]

            total_distance_m += seg_len
            total_cost += seg_cost
            if road['loai_duong'] == 'Bậc thang dốc':
                steps_count += 1
                steps_length_m += seg_len

            # Orient edge coordinates from u -> v
            pts_utm = list(road['utm_pts'])
            pts_wgs = list(road['wgs_pts'])
            if math.hypot(pts_utm[0][0] - u[0], pts_utm[0][1] - u[1]) > math.hypot(pts_utm[-1][0] - u[0], pts_utm[-1][1] - u[1]):
                pts_utm.reverse()
                pts_wgs.reverse()

            if i == 0:
                route_coords_utm.extend(pts_utm)
                route_coords_wgs.extend(pts_wgs)
            else:
                route_coords_utm.extend(pts_utm[1:])
                route_coords_wgs.extend(pts_wgs[1:])

            # Merge consecutive segments of same type & name for cleaner step-by-step instructions
            if segments_detail and segments_detail[-1]['loai_duong'] == road['loai_duong'] and segments_detail[-1]['ten_duong'] == road['ten_duong']:
                segments_detail[-1]['chieu_dai_m'] = round(segments_detail[-1]['chieu_dai_m'] + seg_len, 1)
            else:
                segments_detail.append({
                    'ten_duong': road['ten_duong'],
                    'loai_duong': road['loai_duong'],
                    'chieu_dai_m': round(seg_len, 1),
                    'he_so': road['he_so_chi_phi'],
                })

        # Walking speed ~ 1.25 m/s (75 m/min); stairs slower ~ 0.85 m/s
        flat_len = max(0.0, total_distance_m - steps_length_m)
        est_seconds = round(flat_len / 1.25 + steps_length_m / 0.85)
        est_minutes = round(est_seconds / 60.0, 1)

        return {
            'start': start_info,
            'end': end_info,
            'mode': 'shortest',
            'total_distance_m': round(total_distance_m, 1),
            'total_cost': round(total_cost, 1),
            'estimated_seconds': est_seconds,
            'estimated_minutes': est_minutes,
            'steps_segments': steps_count,
            'steps_length_m': round(steps_length_m, 1),
            'nodes_visited': len(node_path),
            'route_wgs': route_coords_wgs,
            'route_utm': route_coords_utm,
            'instructions': segments_detail,
        }

    def search(self, query):
        q = (query or '').strip().lower()
        if not q:
            return {'buildings': [], 'rooms': [], 'pois': []}

        matched_bldgs = [
            {
                'ma_toanha': b['ma_toanha'],
                'ten_toanha': b['ten_toanha'],
                'chuc_nang': b['chuc_nang'],
                'so_tang': b['so_tang'],
                'dien_tich_m2': b['dien_tich_m2'],
                'center_wgs': b['center_wgs'],
            }
            for b in self.buildings
            if q in b['ten_toanha'].lower() or q in b['ma_toanha'].lower() or q in (b['chuc_nang'] or '').lower()
        ]

        matched_rooms = []
        for rm in self.rooms:
            if q in rm['ma_phong'].lower() or q in rm['ten_phong'].lower() or q in rm['loai_phong'].lower():
                b = self.buildings_by_code.get(rm['ma_toanha'], {})
                matched_rooms.append({
                    **rm,
                    'ten_toanha': b.get('ten_toanha', rm['ma_toanha']),
                    'center_wgs': b.get('center_wgs'),
                })

        matched_pois = [
            {
                'ma_poi': p['ma_poi'],
                'ten_poi': p['ten_poi'],
                'loai_poi': p['loai_poi'],
                'wgs': p['wgs'],
            }
            for p in self.pois
            if q in p['ten_poi'].lower() or q in p['loai_poi'].lower()
        ]

        return {
            'buildings': matched_bldgs[:25],
            'rooms': matched_rooms[:25],
            'pois': matched_pois[:15],
        }
