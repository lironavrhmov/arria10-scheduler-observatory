#!/usr/bin/env python3
"""Round2 fit/selection only; no final run is read, no missing target is imputed."""
import argparse, collections, hashlib, itertools, json, math, pathlib, importlib.metadata
import numpy as np
from sklearn.linear_model import Ridge
from sklearn.tree import DecisionTreeRegressor
from sklearn.ensemble import GradientBoostingRegressor
import sklearn
NF, NA, NH = 22, 6, 4
HEADS = ['wake_p99_ms', 'compute_ratio', 'processing_wall_p99_ms', 'periodic_miss_fraction']
LABEL_VERSION='raw_udp_wait_completion_board_ts_v2'
ORIGINS = {'linear': 2, 'dt': 3, 'gbt': 4}
GRIDS = {'linear': [{'alpha': a} for a in [.1, 1.]],
         'dt': [{'max_depth': d, 'min_samples_leaf': l} for d, l in itertools.product([2, 3, 4], [4, 8])],
         'gbt': [{'n_estimators': n, 'max_depth': d, 'learning_rate': lr, 'min_samples_leaf': 4}
                 for n, d, lr in itertools.product([8, 16], [1, 2], [.05, .1])]}


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def load_dataset(path):
    rows = []
    with pathlib.Path(path).open() as source:
        for n, line in enumerate(source, 1):
            if not line.strip(): continue
            r = json.loads(line)
            if r.get('origin') not in ('actual_board_constant_action','actual_board_randomized_exploration') or r.get('synthetic') or r.get('demo'):
                raise ValueError(f'row {n}: operational training requires actual board constant-action provenance')
            if r.get('label_version')!=LABEL_VERSION:
                raise ValueError(f'row {n}: raw board-completion label version required')
            if r.get('split') not in ('fit', 'selection'):
                raise ValueError(f'row {n}: final/unknown split forbidden in training/selection')
            if r.get('window_valid') is not True or len(r.get('features', [])) != NF:
                raise ValueError(f'row {n}: invalid feature/window')
            x = r['features']
            if any(type(v) not in (int, float) or not math.isfinite(v) for v in x) or x[0] != 1:
                raise ValueError(f'row {n}: invalid feature value')
            starts = [int(r['udp_window_start_ns']), int(r['compute_window_start_ns'])]
            ends = [int(r['udp_window_end_ns']), int(r['compute_window_end_ns'])]
            if int(r['features_available_ns']) > min(starts) or any(end<=start for start,end in zip(starts,ends)):
                raise ValueError(f'row {n}: future features or invalid outcomes')
            if not r.get('baseline_run_id') or r['baseline_run_id'] == r['run_id']:
                raise ValueError(f'row {n}: independent matched EEVDF baseline missing')
            if type(r.get('action')) is not int or not 0 <= r['action'] < NA:
                raise ValueError(f'row {n}: invalid action')
            if len(r.get('targets', [])) != NH or len(r.get('target_mask', [])) != NH:
                raise ValueError(f'row {n}: target masks required')
            for h, (target, mask) in enumerate(zip(r['targets'], r['target_mask'])):
                if type(mask) is not bool or (mask and (type(target) not in (int, float) or not math.isfinite(target) or target < 0)) or (not mask and target is not None):
                    raise ValueError(f'row {n}: missing/nonfinite target must remain masked null')
            if not r['target_mask'][1] or r['targets'][1] <= 0:
                raise ValueError(f'row {n}: compute head is required even without UDP wakes')
            if r['target_mask'][0] != (r.get('udp_wait_count', 0) > 0):
                raise ValueError(f'row {n}: wake mask/count mismatch')
            rows.append(r)
    fit = [r for r in rows if r['split'] == 'fit']; selection = [r for r in rows if r['split'] == 'selection']
    if not fit or not selection: raise ValueError('nonempty fit and selection whole runs required')
    if {r['run_id'] for r in fit} & {r['run_id'] for r in selection}: raise ValueError('run leakage between fit and selection')
    if {r['profile_id'] for r in fit} & {r['profile_id'] for r in selection}: raise ValueError('selection must use unseen complete profiles')
    for split in (fit, selection):
        if {r['action'] for r in split} != set(range(NA)): raise ValueError('each split must cover all six identical actions')
    return rows, fit, selection


def new_regressor(kind, params):
    if kind == 'linear': return Ridge(alpha=params['alpha'], fit_intercept=False, solver='svd')
    if kind == 'dt': return DecisionTreeRegressor(random_state=731, **params)
    return GradientBoostingRegressor(random_state=731, loss='squared_error', n_iter_no_change=None, **params)


def fit_candidate(kind, params, rows):
    models = [[None] * NH for _ in range(NA)]
    counts = [[0] * NH for _ in range(NA)]
    for a in range(NA):
        for h in range(NH):
            data = [r for r in rows if r['action'] == a and r['target_mask'][h]]; counts[a][h] = len(data)
            if len(data) < 8: continue
            x = np.asarray([r['features'] for r in data], dtype=np.float32).astype(np.float64)
            x[:,7:9]=0
            y = np.asarray([r['targets'][h] for r in data], dtype=np.float64)
            weights = np.asarray([r.get('target_weights', [1] * NH)[h] for r in data], dtype=np.float64)
            if np.any(~np.isfinite(weights)) or np.any(weights <= 0): raise ValueError('invalid target weights')
            models[a][h] = new_regressor(kind, params).fit(x, y, sample_weight=weights)
    if any(models[a][1] is None for a in range(NA)): raise ValueError(f'insufficient all-window compute training data: {counts}')
    if not any(models[a][0] is not None for a in range(NA)): raise ValueError('no measured UDP wake targets in training corpus')
    return models, counts


def predict(models, features):
    x = np.asarray(features, dtype=np.float32).astype(np.float64)
    x[:,7:9]=0
    out = np.full((len(features), NA, NH), np.nan)
    for a in range(NA):
        for h in range(NH):
            if models[a][h] is not None:
                v = np.maximum(0, models[a][h].predict(x)); out[:, a, h] = np.minimum(1, v) if h == 3 else v
    return out


def choose(pred, objective):
    ratio = pred[:, 1]; obj = -ratio if objective == 1 else pred[:, objective]
    eligible = [a for a in range(NA) if math.isfinite(ratio[a]) and ratio[a] >= .95 and math.isfinite(obj[a])]
    if eligible: return min(eligible, key=lambda a: (obj[a], -ratio[a])), True
    valid = [a for a in range(NA) if math.isfinite(ratio[a])]
    return (max(valid, key=lambda a: ratio[a]), max(ratio[a] for a in valid)>=.95) if valid else (-1, False)


def selection_score(models, rows):
    prediction = predict(models, [r['features'] for r in rows])
    phases = collections.defaultdict(list)
    for i, r in enumerate(rows):
        phases[(r['mixture'], r['profile_id'], r['repetition'], r['cycle_id'], r['phase_index'])].append((i, r))
    outcomes = {}
    for key, data in phases.items():
        actions = {}
        for a in range(NA):
            ar = [r for _, r in data if r['action'] == a]
            if ar:
                supplied = ar[0].get('phase_outcomes')
                actions[a] = supplied or {HEADS[h]: float(np.median([r['targets'][h] for r in ar if r['target_mask'][h]])) if any(r['target_mask'][h] for r in ar) else None for h in range(NH)}
        if len(actions) == NA: outcomes[key] = actions
    if not outcomes: raise ValueError('selection lacks any complete matched-action phase group')
    group_scores = []; prediction_errors = [[] for _ in range(NH)]
    for key, actions in outcomes.items():
        failures = []; costs = []; misses = []; drops = []; pps = []; compute = []
        for i, row in phases[key]:
            objective = int(row.get('objective_head', 0)); a, _ = choose(prediction[i], objective)
            if a < 0: failures.append(1); continue
            actual = actions[a]; ratio = actual['compute_ratio']; failures.append(float(ratio < .95)); compute.append(ratio)
            # Validation surrogate uses measured matched-phase action outcomes.
            # These are NOT a counterfactual complete policy execution history.
            base_wake = row.get('baseline_wake_p99_ms'); wake = actual.get('wake_p99_ms')
            if wake is not None and base_wake and actual.get('udp_wait_count', 100) >= 100 and row.get('baseline_udp_wait_count',100)>=100:
                costs.append(wake / base_wake)
            else:
                proc = actual.get('processing_wall_p99_ms'); base_proc = row.get('baseline_processing_wall_p99_ms')
                if proc is not None and base_proc: costs.append(proc / base_proc)
            if actual.get('periodic_miss_fraction') is not None: misses.append(actual['periodic_miss_fraction'])
            drops.append(actual.get('packet_drop_fraction', 0)); pps.append(actual.get('received_pps', 0))
        group_scores.append({'phase_key': list(key), 'constraint_fail_fraction': float(np.mean(failures)) if failures else 1,
                             'normalized_latency_cost': float(np.mean(costs)) if costs else None,
                             'periodic_misses': float(np.mean(misses)) if misses else 0,
                             'packet_drops': float(np.mean(drops)) if drops else 0,
                             'received_pps': float(np.mean(pps)) if pps else 0,
                             'compute_ratio': float(np.mean(compute)) if compute else 0})
    for i, row in enumerate(rows):
        for h in range(NH):
            pred = prediction[i, row['action'], h]
            if row['target_mask'][h] and math.isfinite(pred): prediction_errors[h].append(abs(float(pred) - row['targets'][h]))
    costs = [g['normalized_latency_cost'] for g in group_scores if g['normalized_latency_cost'] is not None]
    errors = {HEADS[h]: {'n': len(v), 'mae': float(np.mean(v)) if v else None} for h, v in enumerate(prediction_errors)}
    if not costs: raise ValueError('selection has no measured wake or processing latency outcome')
    score = [max(g['constraint_fail_fraction'] for g in group_scores), max(costs),
             float(np.mean([g['periodic_misses'] for g in group_scores])),
             float(np.mean([g['packet_drops'] for g in group_scores])),
             -float(np.mean([g['received_pps'] for g in group_scores])),
             -float(np.mean([g['compute_ratio'] for g in group_scores])),
             sum(v['mae'] or 0 for v in errors.values())]
    return score, {'kind': 'offline_matched_action_phase_surrogate_not_actual_policy_execution', 'score_lexicographic': score,
                   'whole_selection_runs': len({r['run_id'] for r in rows}), 'matched_phase_groups': len(group_scores),
                   'contexts_are_not_independent_trials': True, 'predictive_errors': errors, 'phase_groups': group_scores}


def tree_dict(tree):
    t = tree.tree_
    return {'left': t.children_left.tolist(), 'right': t.children_right.tolist(), 'feature': t.feature.tolist(),
            'threshold': t.threshold.tolist(), 'value': t.value[:, 0, 0].tolist()}


def model_dict(models, kind):
    heads = []
    for a in range(NA):
        hs = []
        for h in range(NH):
            m = models[a][h]
            if m is None: hs.append(None)
            elif kind == 'linear': hs.append({'kind': 'linear', 'coef': m.coef_.tolist()})
            elif kind == 'dt': hs.append({'kind': 'forest', 'bias': 0., 'learning_rate': 1., 'trees': [tree_dict(m)]})
            else: hs.append({'kind': 'forest', 'bias': float(m.init_.constant_[0, 0]), 'learning_rate': m.learning_rate, 'trees': [tree_dict(t[0]) for t in m.estimators_]})
        heads.append(hs)
    return heads


def cnum(v):
    if not math.isfinite(float(v)): raise ValueError('nonfinite export')
    return format(float(v), '.17g')


def export_model(kind, payload, manifest, out):
    prefix = 'a10_' + kind; lines = []
    heads = payload['heads']; head_init = []; node_count = 0; coef_count = 0
    for a in range(NA):
        inits = []
        for h in range(NH):
            item = heads[a][h]; name = f'{prefix}_a{a}_h{h}'
            if item is None: inits.append('{.present=0}'); continue
            if item['kind'] == 'linear':
                lines.append(f'static const double {name}_coef[V2_NF]={{'+','.join(cnum(v) for v in item['coef'])+'};')
                inits.append('{.present=1,.linear='+name+'_coef}'); coef_count += NF
            else:
                refs = []
                for k, tree in enumerate(item['trees']):
                    tn = f'{name}_t{k}'; n = len(tree['left']); node_count += n
                    if n > 32767: raise ValueError('tree exceeds C index representation')
                    lines.append(f'static const struct a10_node {tn}_nodes[]={{')
                    for i in range(n): lines.append('{'+','.join([str(tree['left'][i]), str(tree['right'][i]), str(tree['feature'][i]), '0', cnum(tree['threshold'][i]), cnum(tree['value'][i])])+'},')
                    lines.append('};'); refs.append('{'+tn+'_nodes,'+str(n)+'}')
                lines.append(f'static const struct a10_tree {name}_trees[]={{'+','.join(refs)+'};')
                inits.append('{.present=1,.trees='+name+'_trees,.tree_count='+str(len(refs))+',.bias='+cnum(item['bias'])+',.learning_rate='+cnum(item['learning_rate'])+'}')
        head_init.append('{'+','.join(inits)+'}')
    lines.append(f'static const struct a10_model {prefix}={{.name="{kind}",.hash="{manifest["model_hash"]}",.trained=1,.origin={ORIGINS[kind]},.heads={{'+','.join(head_init)+'}};')
    (out / f'{kind}.h').write_text('\n'.join(lines)+'\n')
    manifest['export'] = {'node_count': node_count, 'coefficient_count': coef_count, 'payload_bytes_without_pointers_or_descriptors': node_count * 24 + coef_count * 8,
                          'input_cast': 'float32; raw input7/8 then masked0 for every new model comparison/dot product', 'masked_input_indices':[7,8], 'active_feature_count':20, 'head_units': HEADS}
    if manifest['export']['payload_bytes_without_pointers_or_descriptors'] > 262144: raise ValueError('model exceeds frozen256KiB payload budget')
    (out / f'{kind}.json').write_text(json.dumps({'manifest': manifest, **payload}, indent=2)+'\n')


def main():
    p = argparse.ArgumentParser(description=__doc__); p.add_argument('--dataset', required=True); p.add_argument('--out', required=True); p.add_argument('--board-evidence', required=True); args = p.parse_args()
    dataset = pathlib.Path(args.dataset); board = pathlib.Path(args.board_evidence).read_bytes()
    if b'Linux' not in board or b'armv7l' not in board: raise ValueError('actual Linux ARMv7 identity evidence required')
    rows, fit, selection = load_dataset(dataset); out = pathlib.Path(args.out); out.mkdir(parents=True, exist_ok=True)
    dataset_sha = hashlib.sha256(dataset.read_bytes()).hexdigest(); all_manifest = {'schema_version': 2, 'status': 'trained_selected_on_separate_whole_runs', 'dataset_path': str(dataset), 'dataset_sha256': dataset_sha,
      'fit_runs': sorted({r['run_id'] for r in fit}), 'selection_runs': sorted({r['run_id'] for r in selection}), 'final_runs_read': [], 'fit_profiles': sorted({r['profile_id'] for r in fit}), 'selection_profiles': sorted({r['profile_id'] for r in selection}),
      'board_evidence': args.board_evidence, 'board_evidence_sha256': hashlib.sha256(board).hexdigest(), 'dependencies': {name:importlib.metadata.version(name)for name in ['numpy','scipy','scikit-learn','joblib','threadpoolctl']}, 'feature_count': NF, 'label_version':LABEL_VERSION, 'head_names': HEADS, 'fit_rows':len(fit),'selection_rows':len(selection),'feature_contract_sha256':hashlib.sha256((pathlib.Path(__file__).resolve().parent.parent/'common/features.json').read_bytes()).hexdigest(),
      'head_target_mask_counts': [sum(r['target_mask'][h] for r in fit) for h in range(NH)], 'valid_zero_wake_windows_retained': sum(not r['target_mask'][0] for r in fit),'fit_origin_counts':dict(collections.Counter(r['origin']for r in fit)), 'refit_on_selection': False,
      'objective': 'throughputratio>=.95;wake>=20elseprocessingwall/periodicmiss/compute;nooraclephase', 'candidates': {}, 'models': {}}
    for kind, grid in GRIDS.items():
        candidates = []; best = None
        for params in grid:
            models, counts = fit_candidate(kind, params, fit); score, report = selection_score(models, selection)
            candidates.append({'parameters': params, 'score': score, 'selection': report})
            if best is None or tuple(score) < tuple(best[0]): best = (score, params, models, counts, report)
        _, params, models, counts, report = best; payload = {'kind': kind, 'heads': model_dict(models, kind)}
        manifest = {'schema_version': 2, 'label_version': LABEL_VERSION, 'kind': kind, 'selected_parameters': params, 'fit_rows_per_action_head': counts, 'selection': report,
                    'dataset_sha256': dataset_sha, 'fit_runs': all_manifest['fit_runs'], 'selection_runs': all_manifest['selection_runs'], 'final_runs_read': [], 'missing_targets': 'masked_not_imputed', 'input_preprocessing':{'float32':True,'mask_indices':[7,8],'active_feature_count':20,'logged_feature_count':22}, 'seed': 731}
        manifest['model_hash'] = hashlib.sha256(canonical({'payload': payload, 'manifest': manifest})).hexdigest()
        export_model(kind, payload, manifest, out); all_manifest['models'][kind] = manifest; all_manifest['candidates'][kind] = candidates
        print(json.dumps({'model': kind, 'model_hash': manifest['model_hash'], 'parameters': params, 'score': report['score_lexicographic'], 'export': manifest['export']}), flush=True)
    (out / 'model_bundle.h').write_text('#ifndef A10_V2_MODEL_BUNDLE_H\n#define A10_V2_MODEL_BUNDLE_H\n#include "linear.h"\n#include "dt.h"\n#include "gbt.h"\n#endif\n')
    (out / 'training_manifest.json').write_text(json.dumps(all_manifest, indent=2)+'\n')
    compact={k:all_manifest[k]for k in ['schema_version','label_version','status','dataset_path','dataset_sha256','fit_runs','selection_runs','final_runs_read','fit_profiles','selection_profiles','fit_rows','selection_rows','head_target_mask_counts','valid_zero_wake_windows_retained','dependencies']}
    compact['models']={kind:{k:m[k]for k in ['model_hash','selected_parameters','export']}|{'selection_score':m['selection']['score_lexicographic'],'predictive_errors':m['selection']['predictive_errors']}for kind,m in all_manifest['models'].items()}
    (out/'training-summary.json').write_text(json.dumps(compact,indent=2)+'\n')


if __name__ == '__main__': main()
