# -*- coding: utf-8 -*-
"""Read-only Alpaca paper/backtest mirror (redwood-capital.net).

Two kinds of access:

* the HTML page at ``/alpaca/index`` uses the console session (or HTTP Basic
  Auth for scripts/curl);
* ``/alpaca/push`` is a machine-to-machine JSON endpoint requiring HTTP Basic
  Auth. It upserts the snapshot the local workspace publishes.

This controller never places, changes or cancels orders and never talks to a
broker. It only mirrors local research/paper artifacts in MySQL.
"""
import base64
import hmac
import json
import os

from gluon.html import XML

PAGES_MARKER = 'Alpaca Paper Trading'


def _private_text(name):
    try:
        with open(os.path.join(request.folder, 'private', name), encoding='utf-8') as handle:
            return handle.read().strip()
    except OSError:
        return ''


def _basic_ok():
    creds = {}
    for line in _private_text('console_auth.txt').splitlines():
        if ':' in line:
            key, _, value = line.partition(':')
            creds[key.strip()] = value.strip()
    header = request.env.http_authorization or ''
    if not header.startswith('Basic '):
        return False
    try:
        raw = base64.b64decode(header[6:]).decode('utf-8')
    except Exception:
        return False
    user, _, password = raw.partition(':')
    return (hmac.compare_digest(user, creds.get('user', ''))
            and hmac.compare_digest(password, creds.get('pass', '')))


def _authorised():
    if session.auth_user:
        return True
    if _basic_ok():
        session.auth_user = 'owner'
        return True
    return False


def _json_response(payload, status=200):
    response.status = status
    response.headers['Content-Type'] = 'application/json; charset=utf-8'
    response.headers['Cache-Control'] = 'no-store'
    return json.dumps(payload, default=str, sort_keys=True)


def _load_payload(row):
    try:
        doc = json.loads(row.get('payload') or '{}')
        return doc if isinstance(doc, dict) else {}
    except (TypeError, ValueError):
        return {}


def _open_issue_count(payload):
    count = 0
    for stage in (payload.get('stages') or {}).values():
        if not isinstance(stage, dict):
            continue
        for issue in stage.get('issues') or []:
            if isinstance(issue, dict) and issue.get('status') != 'closed':
                count += 1
    return count


def index():
    if not _authorised():
        redirect(URL('console', 'login', vars={'next': 'alpaca/index'}))
    db_ready = db is not None
    pipelines = []
    reports = []
    orders = []
    snapshot = {}
    synced_at = None
    if db_ready:
        try:
            for row in db(db.alpaca_pipeline.id > 0).select(
                    orderby=db.alpaca_pipeline.pipeline_id).as_list():
                payload = _load_payload(row)
                row['open_issues'] = _open_issue_count(payload)
                row['risk_limits_status'] = str(
                    (payload.get('risk_limits') or {}).get('status') or '-')
                pipelines.append(row)

            for row in db(db.alpaca_report.id > 0).select(
                    orderby=~db.alpaca_report.id, limitby=(0, 20)).as_list():
                body = row.get('body') or ''
                row['body_preview'] = body[:8000]
                row['body_truncated'] = len(body) > 8000
                reports.append(row)

            for row in db(db.alpaca_order.id > 0).select(
                    orderby=~db.alpaca_order.id, limitby=(0, 100)).as_list():
                orders.append(row)

            row = db(db.alpaca_snapshot.snapshot_key == 'latest').select().first()
            if row:
                synced_at = row.updated
                snapshot = _load_payload(row.as_dict())
        except Exception as exc:  # noqa: BLE001 - render an error, not a ticket
            return dict(
                db_ready=db_ready, db_error=str(exc)[:300],
                pipelines=[], reports=[], orders=[], snapshot={},
                synced_at=None, db_target=db_target if 'db_target' in globals() else '',
            )
    return dict(
        db_ready=db_ready,
        db_error=db_error if 'db_error' in globals() else '',
        db_target=db_target if 'db_target' in globals() else '',
        pipelines=pipelines,
        reports=reports,
        orders=orders,
        snapshot=snapshot,
        synced_at=synced_at,
    )


def data():
    if not _authorised():
        if _basic_ok():
            session.auth_user = 'owner'
        else:
            response.status = 401
            response.headers['WWW-Authenticate'] = 'Basic realm="alpaca mirror"'
            return _json_response({'error': 'unauthorized'}, 401)
    if db is None:
        return _json_response({'error': 'database unavailable'}, 503)
    try:
        reports = db(db.alpaca_report.id > 0).select(
            orderby=~db.alpaca_report.id, limitby=(0, 20)).as_list()
        for row in reports:
            row['payload'] = _load_payload(row)
        orders = db(db.alpaca_order.id > 0).select(
            orderby=~db.alpaca_order.id, limitby=(0, 100)).as_list()
        pipelines = db(db.alpaca_pipeline.id > 0).select(
            orderby=db.alpaca_pipeline.pipeline_id).as_list()
        for row in pipelines:
            row['payload'] = _load_payload(row)
        snap = db(db.alpaca_snapshot.snapshot_key == 'latest').select().first()
        return _json_response({
            'db_target': db_target if 'db_target' in globals() else '',
            'snapshot': _load_payload(snap.as_dict()) if snap else None,
            'reports': reports,
            'orders': orders,
            'pipelines': pipelines,
        })
    except Exception as exc:  # noqa: BLE001
        return _json_response({'error': str(exc)[:300]}, 500)


def health():
    if not _authorised():
        response.status = 401
        response.headers['WWW-Authenticate'] = 'Basic realm="alpaca mirror"'
        return _json_response({'error': 'unauthorized'}, 401)
    if db is None:
        return _json_response({'db_ready': False, 'error': db_error if 'db_error' in globals() else ''}, 503)
    counts = {}
    for name in ('alpaca_report', 'alpaca_order', 'alpaca_pipeline', 'alpaca_snapshot'):
        try:
            counts[name] = db(db[name].id > 0).count()
        except Exception:
            counts[name] = 0
    return _json_response({
        'db_ready': True,
        'db_target': db_target if 'db_target' in globals() else '',
        'counts': counts,
        'marker': PAGES_MARKER,
    })


def _upsert(table, key_field, key_value, values, now):
    row = db(table[key_field] == key_value).select().first()
    if row:
        db(table.id == row.id).update(updated=now, **values)
        return 'updated'
    table.insert(**{key_field: key_value, 'updated': now, **values})
    return 'new'


def push():
    """Accept a JSON snapshot from the local workspace (Basic Auth only)."""
    if not _basic_ok():
        response.status = 401
        response.headers['WWW-Authenticate'] = 'Basic realm="alpaca push"'
        return XML('<h1>401</h1>')
    if request.method != 'POST':
        return XML('<h1>405</h1><p>POST a JSON snapshot here.</p>')
    if db is None:
        response.status = 503
        return XML('no database')
    try:
        raw = request.body.read()
        payload = json.loads(raw.decode('utf-8') if isinstance(raw, bytes) else raw)
    except Exception as exc:  # noqa: BLE001
        response.status = 400
        return XML('bad json: ' + str(exc)[:160])
    if not isinstance(payload, dict) or payload.get('schema_version') != 1:
        response.status = 400
        return XML('unsupported snapshot schema')
    if not isinstance(payload.get('reports') or [], list):
        response.status = 400
        return XML('reports must be a list')

    now = request.now
    counts = {'reports': 0, 'orders': 0, 'pipelines': 0, 'snapshots': 0}
    try:
        for report in payload.get('reports') or []:
            if not isinstance(report, dict) or not report.get('report_key'):
                continue
            _upsert(db.alpaca_report, 'report_key', str(report['report_key'])[:128], dict(
                kind=str(report.get('kind') or '')[:40],
                name=str(report.get('name') or '')[:160],
                title=str(report.get('title') or '')[:400],
                generated_at=str(report.get('generated_at') or '')[:40],
                body=str(report.get('body') or ''),
                payload=json.dumps(report.get('payload') or {}, default=str, sort_keys=True),
            ), now)
            counts['reports'] += 1
        for order in payload.get('orders') or []:
            if not isinstance(order, dict) or not order.get('client_order_id'):
                continue
            _upsert(db.alpaca_order, 'client_order_id', str(order['client_order_id'])[:120], dict(
                symbol=str(order.get('symbol') or '')[:16],
                side=str(order.get('side') or '')[:8],
                qty=order.get('qty'),
                limit_price=order.get('limit_price'),
                time_in_force=str(order.get('time_in_force') or '')[:16],
                order_id=order.get('order_id'),
                status=str(order.get('status') or '')[:32],
                filled_qty=order.get('filled_qty'),
                filled_avg_price=order.get('filled_avg_price'),
                submitted_at=str(order.get('submitted_at') or '')[:40],
                journal_updated_at=str(order.get('updated_at') or '')[:40],
                note=str(order.get('note') or ''),
                payload=json.dumps(order.get('payload') or {}, default=str, sort_keys=True),
            ), now)
            counts['orders'] += 1
        for pipeline in payload.get('pipelines') or []:
            if not isinstance(pipeline, dict) or not pipeline.get('pipeline_id'):
                continue
            _upsert(db.alpaca_pipeline, 'pipeline_id', str(pipeline['pipeline_id'])[:64], dict(
                name=str(pipeline.get('name') or '')[:240],
                summary=str(pipeline.get('summary') or ''),
                lifecycle_status=str(pipeline.get('lifecycle_status') or '')[:24],
                current_stage=str(pipeline.get('current_stage') or '')[:24],
                next_step=str(pipeline.get('next_step') or ''),
                stages_summary=str(pipeline.get('stages_summary') or '')[:240],
                pipeline_updated_at=str(pipeline.get('updated_at') or '')[:32],
                payload=json.dumps(pipeline.get('payload') or {}, default=str, sort_keys=True),
            ), now)
            counts['pipelines'] += 1
        _upsert(db.alpaca_snapshot, 'snapshot_key', 'latest', dict(
            generated_at=str(payload.get('generated_at') or '')[:40],
            payload=json.dumps(payload, default=str, sort_keys=True),
        ), now)
        counts['snapshots'] = 1
        try:
            log_event('publisher', 'alpaca_push',
                      '%d reports, %d orders, %d pipelines' % (
                          counts['reports'], counts['orders'], counts['pipelines']))
        except Exception:
            pass
    except Exception as exc:  # noqa: BLE001
        try:
            db.rollback()
        except Exception:
            pass
        response.status = 500
        return _json_response({'error': str(exc)[:300]}, 500)
    return _json_response({
        'ok': True,
        'counts': counts,
        'db_target': db_target if 'db_target' in globals() else '',
        'generated_at': payload.get('generated_at'),
    })
