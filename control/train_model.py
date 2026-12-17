#!/usr/bin/env python3
"""Fit tiny action-conditioned ridge regressors from recorded board calibration.

No training is performed from fixtures. Unit tests exercise fit/validation helpers
without writing an operational model. A whole run is withheld from fitting.
"""
import argparse
import hashlib
import json
import math
import pathlib

NF = 9
NA = 6
RIDGE = 0.1
FEATURES = ['bias', 'q_cpu/8 clamped0..4', 'q_io/4 clamped0..4',
            'wait_cpu_ns/20ms clamped0..4', 'wait_io_ns/20ms clamped0..4',
            'wakeups_hz/5000 clamped0..4', 'prior_p99_ns/1ms clamped0..100',
            'prior_preferred_queue', 'prior_slice_ns/4ms']
ACTIONS = [{'preferred_queue': i % 2, 'slice_ns': [250000, 1000000, 4000000][i // 2]} for i in range(NA)]


def solve(a, b):
    a = [list(r) + [v] for r, v in zip(a, b)]
    for j in range(len(b)):
        p = max(range(j, len(b)), key=lambda i: abs(a[i][j]))
        a[j], a[p] = a[p], a[j]
        if abs(a[j][j]) < 1e-15:
            raise ValueError('singular fit')
        divisor = a[j][j]
        a[j] = [v / divisor for v in a[j]]
        for i in range(len(b)):
            if i != j:
                scale = a[i][j]
                a[i] = [v - scale * w for v, w in zip(a[i], a[j])]
    return [r[-1] for r in a]


def fit(rows, key):
    a = [[0.0] * NF for _ in range(NF)]
    b = [0.0] * NF
    for row in rows:
        x, y = row['features'], row[key]
        for j in range(NF):
            b[j] += x[j] * y
            for k in range(NF):
                a[j][k] += x[j] * x[k]
    for j in range(NF):
        a[j][j] += RIDGE
    return solve(a, b)


def validate_row(r):
    if r.get('synthetic') or r.get('demo') or r.get('origin') != 'board_calibration':
        raise ValueError('operational training requires board_calibration provenance; fixtures forbidden')
    if r.get('v') != 1 or r.get('window_valid') is not True or not r.get('run_id'):
        raise ValueError('invalid observation metadata')
    if type(r.get('action')) is not int or not 0 <= r['action'] < NA:
        raise ValueError('invalid action')
    x = r.get('features', [])
    if len(x) != NF or any(type(v) not in (int, float) or not math.isfinite(v) for v in x):
        raise ValueError('invalid features')
    if x[0] != 1 or any(v < 0 for v in x):
        raise ValueError('invalid normalized features')
    for key in ('latency_ns', 'throughput'):
        if type(r.get(key)) not in (int, float) or not math.isfinite(r[key]) or r[key] < 0:
            raise ValueError(f'invalid {key}')
    if r['throughput'] <= 0 or r.get('udp_wait_count', 0) <= 0:
        raise ValueError('observation has no measured compute or UDP outcomes')
    begin, end, elapsed, now = (int(r[k]) for k in ('action_start_ns', 'window_end_ns', 'window_elapsed_ns', 'ts_ns'))
    if elapsed <= 0 or end - elapsed < begin or end > now or now - end > 1500000000:
        raise ValueError('mixed-action, future, or stale UDP observation window')
    cend, celapsed = int(r['compute_window_end_ns']), int(r['compute_window_elapsed_ns'])
    if celapsed <= 0 or cend - celapsed < begin or cend > now or now - cend > 1500000000:
        raise ValueError('mixed-action, future, or stale compute observation window')
    return r


def train(rows, holdout):
    training = [r for r in rows if r['run_id'] != holdout]
    test = [r for r in rows if r['run_id'] == holdout]
    if not test or not training:
        raise ValueError('distinct training and held-out board runs required')
    counts = [sum(r['action'] == i for r in training) for i in range(NA)]
    if min(counts) < NF + 2:
        raise ValueError(f'need >=11 training observations per action, got {counts}; extend calibration')
    if set(r['action'] for r in test) != set(range(NA)):
        raise ValueError('held-out run must cover all six actions')
    models = {key: [fit([r for r in training if r['action'] == i], key) for i in range(NA)]
              for key in ('latency_ns', 'throughput')}
    validation = {}
    for key, coeff in models.items():
        errors = [sum(c * x for c, x in zip(coeff[r['action']], r['features'])) - r[key] for r in test]
        validation[key] = {'mae': sum(abs(e) for e in errors) / len(errors),
                           'rmse': math.sqrt(sum(e * e for e in errors) / len(errors)),
                           'n': len(errors)}
    return models, validation, counts, training, test


def emit_header(models, ident):
    lines = ['#ifndef A10_MODEL_H', '#define A10_MODEL_H', '#define A10_MODEL_TRAINED 1',
             f'#define A10_MODEL_ID "{ident}"', f'#define NF {NF}', f'#define NA {NA}']
    for key, cname in [('latency_ns', 'model_latency'), ('throughput', 'model_throughput')]:
        lines += ['static const double ' + cname + '[NA][NF] = {']
        lines += [' {' + ','.join(format(v, '.17g') for v in row) + '},' for row in models[key]]
        lines += ['};']
    return '\n'.join(lines + ['#endif', ''])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('logs', nargs='+')
    p.add_argument('--holdout-run', required=True)
    p.add_argument('--board-evidence', required=True, help='Recorded board identity from evidence/board-identity.txt')
    p.add_argument('--out', default='.')
    args = p.parse_args()
    board = pathlib.Path(args.board_evidence).read_bytes()
    if b'armv7l' not in board or b'Linux' not in board:
        raise ValueError('board identity evidence does not identify Linux ARMv7')
    rows, hashes = [], {}
    seen = set()
    for name in args.logs:
        data = pathlib.Path(name).read_bytes()
        hashes[name] = hashlib.sha256(data).hexdigest()
        for line in data.splitlines():
            r = json.loads(line)
            if r.get('kind') != 'training_observation':
                continue
            validate_row(r)
            unique = (r['run_id'], r['window_end_ns'])
            if unique in seen:
                raise ValueError('duplicate training observation')
            seen.add(unique)
            rows.append(r)
    models, validation, counts, training, test = train(rows, args.holdout_run)
    manifest = {'schema': 1, 'trained': True, 'source': 'real_board_calibration',
                'training_runs': sorted({r['run_id'] for r in training}), 'heldout_run': args.holdout_run,
                'observations_per_action': counts, 'heldout_observations': len(test),
                'ridge_lambda': RIDGE, 'features': FEATURES, 'actions': ACTIONS,
                'normalization': 'fixed/clamped as features; no fitting on held-out run',
                'source_sha256': hashes, 'board_evidence_path': args.board_evidence,
                'board_evidence_sha256': hashlib.sha256(board).hexdigest(),
                'coefficients': models, 'validation': validation,
                'coefficient_bytes': NA * NF * 2 * 8,
                'selection': 'min predicted UDP p99 among predicted throughput >= supplied 0.95*EEVDF floor; otherwise maximal predicted throughput',
                'limits': 'A constrained predictor is not a measured throughput guarantee. Acceptance uses measured p99 and throughput.'}
    ident = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    manifest['model_hash'] = ident
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / 'model_manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    (out / 'model.h').write_text(emit_header(models, ident))
    print(json.dumps({'model_hash': ident, 'observations_per_action': counts, 'validation': validation}))


if __name__ == '__main__':
    main()
