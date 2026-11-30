"""Read-only, device-scoped evidence for assistant tool calls."""

import math
import re
from datetime import date, datetime, timedelta

from . import db

SLOTS = ('pagi', 'siang', 'sore', 'malam')
KINDS = ('beri', 'tahan', 'buang', 'isi_ulang')


def _schema(name, description, properties, required):
    return {
        'type': 'function',
        'function': {
            'name': name, 'description': description,
            'parameters': {
                'type': 'object', 'properties': properties,
                'required': required, 'additionalProperties': False,
            },
        },
    }


_DATE = {'type': 'string', 'format': 'date', 'description': 'Tanggal YYYY-MM-DD (zona waktu server).'}
_SLOT = {'type': 'string', 'enum': list(SLOTS),
         'description': 'pagi 05–09, siang 10–14, sore 15–18, malam 19–04; tanggal tetap tanggal kalender.'}
TOOLS = [
    _schema('query_history',
            'Baca riwayat alat/mode aktif, agregat seluruh hasil dan detail terbatas. '
            'Tanggal akhir inklusif, maksimal 92 hari, bukan tanggal mendatang. Kelengkapan telemetri tidak diketahui.',
            {'start_date': dict(_DATE), 'end_date': dict(_DATE), 'slot': dict(_SLOT),
             'kind': {'type': 'string', 'enum': list(KINDS)},
             'limit': {'type': 'integer', 'minimum': 1, 'maximum': 30, 'default': 10}},
            ['start_date', 'end_date']),
    _schema('compare_periods',
            'Bandingkan gram/kali beri yang tercatat pada dua rentang inklusif (masing-masing maksimal 92 hari). '
            'Tidak membuktikan kelengkapan telemetri atau gerakan servo.',
            {'start_date': dict(_DATE), 'end_date': dict(_DATE),
             'previous_start_date': dict(_DATE), 'previous_end_date': dict(_DATE), 'slot': dict(_SLOT)},
            ['start_date', 'end_date', 'previous_start_date', 'previous_end_date']),
    _schema('diagnose_feeder',
            'Baca stok simulasi, klasifikasi/penahanan terakhir dan umur kamera bila diamati. '
            'Alasan historis/tau tidak tersimpan; eksekusi servo tidak dapat diverifikasi. Tidak mengubah alat.',
            {}, []),
]

_SCOPE = 'code = ? AND (mode = ? OR mode IS NULL)'
_DETAIL = 'id, ts, kind, grams, label, confidence, mode, source, elapsed_ms, ref_id'
_SLOT_SQL = (
    "CASE WHEN CAST(substr(ts, 12, 2) AS INTEGER) BETWEEN 5 AND 9 THEN 'pagi' "
    "WHEN CAST(substr(ts, 12, 2) AS INTEGER) BETWEEN 10 AND 14 THEN 'siang' "
    "WHEN CAST(substr(ts, 12, 2) AS INTEGER) BETWEEN 15 AND 18 THEN 'sore' ELSE 'malam' END"
)


def _validate(name, arguments):
    schema = next((t['function']['parameters'] for t in TOOLS if t['function']['name'] == name), None)
    if schema is None:
        raise ValueError('Tool tidak dikenal.')
    if not isinstance(arguments, dict):
        raise ValueError('Argumen harus berupa objek JSON.')
    if set(arguments) - schema['properties'].keys():
        raise ValueError('Argumen tidak dikenal.')
    if any(key not in arguments for key in schema['required']):
        raise ValueError('Argumen wajib belum lengkap.')
    for key, value in arguments.items():
        if key.endswith('_date'):
            if not isinstance(value, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value):
                raise ValueError(f'{key} harus YYYY-MM-DD.')
            try:
                date.fromisoformat(value)
            except ValueError:
                raise ValueError(f'{key} bukan tanggal valid.') from None
        elif key in ('slot', 'kind'):
            allowed = SLOTS if key == 'slot' else KINDS
            if not isinstance(value, str) or value not in allowed:
                raise ValueError(f'{key} tidak valid.')
        elif key == 'limit' and (type(value) is not int or not 1 <= value <= 30):
            raise ValueError('limit harus bilangan bulat 1–30.')
    for prefix in ('', 'previous_'):
        if prefix + 'start_date' not in arguments:
            continue
        start = date.fromisoformat(arguments[prefix + 'start_date'])
        end = date.fromisoformat(arguments[prefix + 'end_date'])
        if end < start:
            raise ValueError('Tanggal akhir sebelum tanggal awal.')
        if end > date.today():
            raise ValueError('Tanggal mendatang tidak diperbolehkan (zona waktu server).')
        if (end - start).days + 1 > 92:
            raise ValueError('Setiap rentang maksimal 92 hari inklusif.')


def _metadata(device):
    return {
        'device_code': device['code'], 'mode': device['mode'],
        'generated_at': datetime.now().astimezone().isoformat(),
        'server_today': date.today().isoformat(), 'date_basis': 'server_local_calendar',
        'simulated': True,
        'limitations': [
            'Gram pakan dan stok adalah simulasi, bukan pengukuran fisik.',
            'Kelengkapan telemetri tidak diketahui; tidak ada catatan bukan bukti tidak ada aktivitas.',
            'Tidak ada data konfirmasi gerakan servo yang tersimpan.',
        ],
    }


def _scope_params(device):
    return (device['code'], device['mode'])


def _coverage(device):
    row = db.get_db().execute(
        f'SELECT MIN(ts) AS earliest_available_ts, MAX(ts) AS latest_available_ts, '
        f'COUNT(*) AS available_count FROM events WHERE {_SCOPE}', _scope_params(device),
    ).fetchone()
    return {**dict(row), 'completeness': 'unknown'}


def _window(device, arguments, prefix=''):
    start = arguments[prefix + 'start_date']
    end_exclusive = (date.fromisoformat(arguments[prefix + 'end_date']) + timedelta(days=1)).isoformat()
    where = _SCOPE + ' AND ts >= ? AND ts < ?'
    params = [*_scope_params(device), start + ' 00:00:00', end_exclusive + ' 00:00:00']
    if 'slot' in arguments:
        where += f' AND ({_SLOT_SQL}) = ?'
        params.append(arguments['slot'])
    if 'kind' in arguments:
        where += ' AND kind = ?'
        params.append(arguments['kind'])
    return where, params


def _summary(where, params):
    rows = db.get_db().execute(
        f'SELECT kind, COUNT(*) AS n, SUM(grams) AS grams FROM events WHERE {where} GROUP BY kind', params,
    ).fetchall()
    counts, grams = dict.fromkeys(KINDS, 0), dict.fromkeys(KINDS, 0.0)
    for row in rows:
        counts[row['kind']] = row['n']
        grams[row['kind']] = row['grams']
    bounds = db.get_db().execute(
        f'SELECT MIN(ts) AS earliest_matched_ts, MAX(ts) AS latest_matched_ts '
        f'FROM events WHERE {where}', params,
    ).fetchone()
    confidence = db.get_db().execute(
        'SELECT COUNT(confidence) AS classification_count, AVG(confidence) AS average_confidence, '
        'MIN(confidence) AS minimum_confidence, MAX(confidence) AS maximum_confidence '
        f'FROM events WHERE {where} AND kind IN (?, ?)', (*params, 'beri', 'tahan'),
    ).fetchone()
    return {'matched_count': sum(counts.values()), 'feed_count': counts['beri'],
            'fed_grams': grams['beri'], 'counts_by_kind': counts, 'grams_by_kind': grams,
            **dict(bounds), **dict(confidence)}


def _grouped_history(where, params):
    # Missing calendar days stay absent: zero-filling would suggest complete telemetry.
    aggregates = (
        'COUNT(*) AS matched_count, SUM(CASE WHEN kind = ? THEN 1 ELSE 0 END) AS feed_count, '
        'SUM(CASE WHEN kind = ? THEN 1 ELSE 0 END) AS held_count, '
        'SUM(CASE WHEN kind = ? THEN grams ELSE 0 END) AS fed_grams, '
        'SUM(CASE WHEN kind = ? THEN grams ELSE 0 END) AS wasted_grams'
    )
    results = {}
    for key, field, expression in (('daily', 'day', 'substr(ts, 1, 10)'), ('slots', 'slot', _SLOT_SQL)):
        rows = db.get_db().execute(
            f'SELECT {expression} AS {field}, {aggregates} FROM events WHERE {where} '
            f'GROUP BY {expression} ORDER BY {field}', ('beri', 'tahan', 'beri', 'buang', *params),
        ).fetchall()
        results[key] = [dict(row) for row in rows]
    return results


def _query_history(device, arguments):
    where, params = _window(device, arguments)
    summary = _summary(where, params)
    rows = db.get_db().execute(
        f'SELECT {_DETAIL} FROM events WHERE {where} ORDER BY ts DESC, id DESC LIMIT ?',
        (*params, arguments.get('limit', 10)),
    ).fetchall()
    return {**_metadata(device), 'start_date': arguments['start_date'], 'end_date': arguments['end_date'],
            'slot': arguments.get('slot'), 'kind': arguments.get('kind'),
            'summary': summary, 'matched_count': summary['matched_count'], 'returned_count': len(rows),
            'truncated': summary['matched_count'] > len(rows), 'events': [dict(row) for row in rows],
            'coverage': _coverage(device), **_grouped_history(where, params)}


def _compare_periods(device, arguments):
    periods = {}
    for key, prefix in (('current', ''), ('previous', 'previous_')):
        where, params = _window(device, arguments, prefix)
        summary = _summary(where, params)
        periods[key] = {
            'start_date': arguments[prefix + 'start_date'], 'end_date': arguments[prefix + 'end_date'],
            'summary': summary,
            'coverage': {'completeness': 'unknown', 'matched_count': summary['matched_count'],
                         'earliest_matched_ts': summary['earliest_matched_ts'],
                         'latest_matched_ts': summary['latest_matched_ts']},
        }
    current, previous = periods['current']['summary'], periods['previous']['summary']
    delta = {}
    for field in ('fed_grams', 'feed_count'):
        delta[field] = current[field] - previous[field]
        delta[field + '_percent'] = (100 * delta[field] / previous[field]) if previous[field] else None
    return {**_metadata(device), **periods, 'slot': arguments.get('slot'), 'delta': delta,
            'comparison_basis': 'recorded_events_only', 'coverage': _coverage(device)}


def _camera_evidence(device, camera):
    unknown = {'status': 'unknown', 'age_seconds': None, 'frame_count': None}
    if not isinstance(camera, dict) or camera.get('code', device['code']) != device['code']:
        return unknown
    age = camera.get('umur_s')
    if not isinstance(age, (int, float)) or isinstance(age, bool):
        return unknown
    if not math.isfinite(age) or age < 0:
        return unknown
    count = camera.get('n')
    return {'status': 'observed', 'age_seconds': age,
            'frame_count': count if type(count) is int and count >= 0 else None}


def _diagnose_feeder(device, camera):
    conn = db.get_db()
    stock = conn.execute(
        'SELECT stock_g, capacity_g, portion_g FROM devices WHERE code = ? AND mode = ?',
        _scope_params(device),
    ).fetchone()
    if stock is None:
        return {'error': 'Alat/mode aktif tidak ditemukan; muat ulang data alat.'}
    classifications = conn.execute(
        f"SELECT {_DETAIL} FROM events WHERE {_SCOPE} AND kind IN (?, ?) AND confidence IS NOT NULL "
        'ORDER BY ts DESC, id DESC LIMIT ?', (*_scope_params(device), 'beri', 'tahan', 5),
    ).fetchall()
    held = conn.execute(
        f'SELECT COUNT(*) AS n, COALESCE(SUM(CASE WHEN label = ? THEN 1 ELSE 0 END), 0) AS target_n '
        f'FROM events WHERE {_SCOPE} AND kind = ?',
        (device['mode'], *_scope_params(device), 'tahan'),
    ).fetchone()
    held_rows = conn.execute(
        f'SELECT {_DETAIL} FROM events WHERE {_SCOPE} AND kind = ? ORDER BY ts DESC, id DESC LIMIT ?',
        (*_scope_params(device), 'tahan', 5),
    ).fetchall()
    return {
        **_metadata(device), 'stock': {**dict(stock), 'simulated': True},
        'last_classifications': [dict(row) for row in classifications],
        'held_evidence': {
            'count': held['n'], 'target_label_count': held['target_n'],
            'events': [dict(row) for row in held_rows], 'truncated': held['n'] > len(held_rows),
            'historical_reason': 'unknown', 'reason_persisted': False, 'tau_persisted': False,
            'explanation': 'Catatan tahan adalah bukti keputusan tercatat, bukan alasan pasti. '
                           'Confidence rendah saja tidak membuktikan penyebab; alasan dan tau historis tidak tersimpan.',
        },
        'camera': _camera_evidence(device, camera),
        'servo_acknowledgment': 'unknown_not_persisted', 'coverage': _coverage(device),
    }


def execute(device, name, arguments, camera=None):
    """Execute validated read-only arguments; callers supply the authorized device, never the model."""
    try:
        _validate(name, arguments)
    except ValueError as error:
        return {'error': str(error)}
    if name == 'query_history':
        return _query_history(device, arguments)
    if name == 'compare_periods':
        return _compare_periods(device, arguments)
    return _diagnose_feeder(device, camera)
