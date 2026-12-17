"""V2 dashboard support. Canonical summaries are read, never rewritten or pooled."""
import json
from pathlib import Path

V2_KINDS = {'scheduler_choice', 'phase', 'task_wait', 'udp_processing', 'periodic_job',
            'workload_start', 'workload_end', 'controller_observation', 'controller_ack'}
CHOICE_U64 = ('selection_id', 'decision_id', 'slice_decision_id', 'decision_received_ns',
              'decision_age_ns', 'effective_slice_ns', 'remaining_ns', 'timer_ns',
              'requested_slice_ns', 'reference_slice_ns', 'reference_effective_slice_ns',
              'reference_remaining_ns', 'reference_id', 'wait_cpu_ns', 'wait_io_ns')

def validate_v2(e):
    kind = e['kind']
    if kind == 'scheduler_choice':
        for field in CHOICE_U64:
            value = e.get(field)
            if not isinstance(value, str) or not value.isdigit() or int(value) > 2**64-1:
                raise ValueError('scheduler_choice ' + field + ' requires decimal uint64 string')
        for field in ('selected_tid', 'selected_queue', 'running_tid', 'running_queue',
                      'runnable_cpu', 'runnable_io', 'waiting_cpu', 'waiting_io', 'reason',
                      'decision_used', 'fresh_slice', 'first_use', 'reference_valid',
                      'changed_queue', 'changed_slice', 'origin', 'slice_origin'):
            if type(e.get(field)) is not int:
                raise ValueError('scheduler_choice ' + field + ' requires integer')
    if kind == 'task_wait':
        if not isinstance(e.get('wait_ns'), str) or not e['wait_ns'].isdigit():
            raise ValueError('task_wait wait_ns requires decimal string')


def eligibility(summary, settings):
    split = settings.get('split', summary.get('settings', {}).get('split'))
    measured = summary.get('status') == 'completed' and summary.get('integrity', {}).get('valid') is True
    operational = measured and not summary.get('aborted_campaign')
    calibration = split in ('fit', 'selection') and not summary.get('not_training')
    acceptance = operational and split == 'final' and not summary.get('not_acceptance')
    return {'valid_measurement': measured, 'eligible_for_comparison': operational and (calibration or acceptance),
            'eligible_for_calibration': operational and calibration,
            'eligible_for_acceptance': acceptance,
            'exclusion_reason': summary.get('aborted_campaign_reason') if summary.get('aborted_campaign') else None}

def canonical_runs(root):
    """Only compact canonical files: never scan full v2 event histories for context."""
    root = Path(root)
    result = []
    if not root.exists():
        return result
    for directory in sorted(root.iterdir()):
        if not directory.is_dir() or directory.is_symlink():
            continue
        summary = directory / 'summary.json'
        if not summary.is_file():
            continue
        try:
            value = json.loads(summary.read_text())
            settings_path = directory / 'settings.json'
            settings = json.loads(settings_path.read_text()) if settings_path.is_file() else {}
            result.append({'run_id': value.get('run_id', directory.name),
                           'summary': value, 'settings': settings,
                           'summary_ref': str(summary), 'canonical': True,
                           **eligibility(value, settings)})
        except (ValueError, OSError) as error:
            result.append({'run_id': directory.name, 'summary_error': str(error),
                           'summary_ref': str(summary), 'canonical': True,
                           'eligible_for_comparison': not any(value.get(k) for k in ('aborted_campaign','not_training','not_acceptance')) and value.get('status') == 'completed' and value.get('integrity',{}).get('valid') is True,
                           'exclusion_reason': value.get('aborted_campaign_reason') if value.get('aborted_campaign') else ('Explicitly excluded by canonical summary' if any(value.get(k) for k in ('not_training','not_acceptance')) else None)})
    return result
