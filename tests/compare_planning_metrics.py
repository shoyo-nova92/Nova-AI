"""Aggregate an immutable incident audit and controlled CTest measurements.

No provider traffic. These are different workloads; report labels deliberately
do not present fixture latency as a live-model performance improvement.
"""
import argparse
import datetime as dt
import json
from pathlib import Path
from audit_planning_session import audit


def compare(session, test_log):
    incident=audit(session)
    checkpoints=[row for row in incident['checkpoints'] if row['inspection_decisions'] and not row['has_briefing']]
    baseline=checkpoints[0] if checkpoints else incident['checkpoints'][-1]
    events=[json.loads(line) for line in (Path(session)/'events.jsonl').read_text(encoding='utf-8').splitlines()]
    action_at=None
    windows=0
    for event in events:
        kind=event.get('type',event.get('event'))
        if kind=='EXPLORING': action_at=dt.datetime.fromisoformat(event['at'])
        if kind=='EVIDENCE' and action_at:
            windows+=round((dt.datetime.fromisoformat(event['at'])-action_at).total_seconds()*1000)
            action_at=None
        if kind=='EFFICIENCY' and event['at']==baseline['at_utc']: break
    fixtures=[]
    for line in Path(test_log).read_text(encoding='utf-8',errors='replace').splitlines():
        if 'INDEPENDENT_FIXTURE_METRICS ' in line:
            fixtures.append(json.loads(line.split('INDEPENDENT_FIXTURE_METRICS ',1)[1]))
    return {
        'comparison_kind':'historical_live_failure_vs_controlled_offline_acceptance_not_same_workload',
        'baseline':{'kind':'historical_live_journal','session':incident['session'],**baseline,
                    'primitive_event_window_ms':windows,'result_correctness':'No briefing produced; two empty scoped queries and unchecked sources did not support global completion.'},
        'after':fixtures,
        'original_immutable_hashes':incident['immutable_hashes'],
        'limits':['No live-model or live-Notion acceptance was run.',
                  'Fixture elapsed times include no model/provider latency and cannot establish a live speedup.',
                  'Fixture source identities, dates, schemas and records are synthetic; they are not claims about the user workspace.',
                  'Original byte-exact per-call prompts and historic recognized microphone triggers were not recorded.'],
    }


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('session',type=Path)
    parser.add_argument('ctest_log',type=Path)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    result=compare(args.session,args.ctest_log)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps({'after_fixtures':len(result['after']),'baseline_planner_calls':result['baseline']['planner_calls'],'output':str(args.output)}))
