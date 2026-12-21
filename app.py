# -*- coding: utf-8 -*-
"""
NTU Campus WebGIS Application
Reads directly from OGC GeoPackage (02_DuAn_QGIS/ntu_campus.gpkg) and runs Dijkstra routing.
Run: python app.py -> Open http://127.0.0.1:5000
"""

import os
import sys
from flask import Flask, jsonify, render_template, request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

GPKG_PATH = os.path.join(BASE_DIR, 'ntu_campus.gpkg')

if not os.path.exists(GPKG_PATH):
    print(f"[LOI] Khong tim thay tep CSDL GeoPackage: {GPKG_PATH}", file=sys.stderr)
    sys.exit(1)

try:
    from routing_engine import NTUCampusGIS
    gis = NTUCampusGIS(GPKG_PATH)
except Exception as exc:
    print(f"[LOI] Khong the khoi tao CSDL/he thong tim duong: {exc}", file=sys.stderr)
    sys.exit(1)

app = Flask(__name__, template_folder=os.path.join(BASE_DIR, 'templates'), static_folder=os.path.join(BASE_DIR, 'static'))
if os.environ.get('FLASK_DEBUG') == '1':
    app.config['TEMPLATES_AUTO_RELOAD'] = True

PHOTOS_BY_CODE = {}
_photos_dir = os.path.join(BASE_DIR, 'static', 'photos')
if os.path.isdir(_photos_dir):
    for _fn in sorted(os.listdir(_photos_dir)):
        if _fn.lower().endswith(('.webp', '.jpg', '.jpeg', '.png')) and '_' in _fn:
            _code = _fn.rsplit('_', 1)[0]
            PHOTOS_BY_CODE.setdefault(_code, []).append(f'/static/photos/{_fn}')


@app.errorhandler(404)
def handle_not_found(err):
    if request.path.startswith('/api/'):
        return jsonify({'error': 'Không tìm thấy endpoint API yêu cầu.'}), 404
    return 'Không tìm thấy trang yêu cầu (404).', 404


@app.errorhandler(500)
def handle_server_error(err):
    if request.path.startswith('/api/'):
        return jsonify({'error': 'Lỗi hệ thống nội bộ khi xử lý yêu cầu.'}), 500
    return 'Lỗi hệ thống nội bộ (500).', 500


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/campus-data')
def api_campus_data():
    buildings_out = []
    for b in gis.buildings:
        buildings_out.append({
            'ma_toanha': b['ma_toanha'],
            'ten_toanha': b['ten_toanha'],
            'so_tang': b['so_tang'],
            'chuc_nang': b['chuc_nang'],
            'dien_tich_m2': b['dien_tich_m2'],
            'wgs_ring': b['wgs_ring'],
            'center_wgs': b['center_wgs'],
            'room_count': len(gis.rooms_by_bldg.get(b['ma_toanha'], [])),
            # Named official buildings follow custom NTU codes or non-generic names
            'is_named': not b['ten_toanha'].startswith('Khối công trình phụ'),
        })

    roads_out = [
        {
            'ma_doan': r['ma_doan'],
            'ten_duong': r['ten_duong'],
            'loai_duong': r['loai_duong'],
            'chieu_dai_m': r['chieu_dai_m'],
            'he_so_chi_phi': r['he_so_chi_phi'],
            'wgs_pts': r['wgs_pts'],
        }
        for r in gis.roads
    ]

    entrances_out = [
        {
            'ma_loivao': e['ma_loivao'],
            'ma_toanha': e['ma_toanha'],
            'ten_loivao': e['ten_loivao'],
            'wgs': e['wgs'],
        }
        for e in gis.entrances
    ]

    pois_out = [
        {
            'ma_poi': p['ma_poi'],
            'ten_poi': p['ten_poi'],
            'loai_poi': p['loai_poi'],
            'wgs': p['wgs'],
            'photos': PHOTOS_BY_CODE.get(p['ma_poi'], []),
        }
        for p in gis.pois
    ]

    return jsonify({
        'stats': {
            'buildings': len(gis.buildings),
            'entrances': len(gis.entrances),
            'roads': len(gis.roads),
            'pois': len(gis.pois),
            'rooms': len(gis.rooms),
            'nodes': gis.graph.number_of_nodes(),
            'edges': gis.graph.number_of_edges(),
            'srs': 'EPSG:32649 (WGS 84 / UTM zone 49N)',
        },
        'buildings': buildings_out,
        'roads': roads_out,
        'entrances': entrances_out,
        'pois': pois_out,
    })


@app.route('/api/building/<ma_toanha>')
def api_building_detail(ma_toanha):
    b = gis.buildings_by_code.get(ma_toanha)
    if not b:
        return jsonify({'error': f'Không tìm thấy tòa nhà {ma_toanha}'}), 404

    rooms = gis.rooms_by_bldg.get(ma_toanha, [])
    entrances = gis.entrances_by_bldg.get(ma_toanha, [])
    return jsonify({
        'ma_toanha': b['ma_toanha'],
        'ten_toanha': b['ten_toanha'],
        'so_tang': b['so_tang'],
        'chuc_nang': b['chuc_nang'],
        'dien_tich_m2': b['dien_tich_m2'],
        'center_wgs': b['center_wgs'],
        'entrances': [{'ma_loivao': e['ma_loivao'], 'ten_loivao': e['ten_loivao'], 'wgs': e['wgs']} for e in entrances],
        'rooms': rooms,
        'photos': PHOTOS_BY_CODE.get(b['ma_toanha'], []),
    })


@app.route('/api/search')
def api_search():
    q = request.args.get('q', '').strip()[:100]
    return jsonify(gis.search(q))


@app.route('/api/route')
def api_route():
    start_id = request.args.get('start', '').strip()
    end_id = request.args.get('end', '').strip()
    mode = 'shortest'
    if not start_id or not end_id:
        return jsonify({'error': 'Vui lòng chọn cả điểm xuất phát và điểm đích.'}), 400
    try:
        result = gis.find_shortest_path(start_id, end_id, mode=mode)
        return jsonify(result)
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400
    except Exception:
        return jsonify({'error': 'Không thể tính toán lộ trình cho cặp điểm đã chọn.'}), 500


if __name__ == '__main__':
    raw_port = os.environ.get('PORT', '5000')
    try:
        port = int(raw_port)
        if not (1 <= port <= 65535):
            raise ValueError('Port out of range')
    except ValueError:
        print(f"[CANH BAO] PORT '{raw_port}' khong hop le, su dung cong mac dinh 5000.")
        port = 5000

    host = os.environ.get('HOST', '127.0.0.1').strip() or '127.0.0.1'
    print(f"NTU Campus WebGIS running at http://{host}:{port}")
    try:
        app.run(host=host, port=port, debug=False)
    except OSError as exc:
        print(f"[LOI] Khong the mo cong {port} (co the da bi chuong trinh khac chiem dung): {exc}", file=sys.stderr)
        sys.exit(1)
