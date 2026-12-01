"""Read-only, offline audit of a Nova journal. Prints aggregate diagnostics only."""
import argparse
import collections
import datetime as dt
import hashlib
import json
from pathlib import Path


def audit(folder):
    folder = Path(folder)
    events = [json.loads(line) for line in (folder / 'events.jsonl').read_text(encoding='utf-8').splitlines()]
    evidence = [json.loads(line) for line in (folder / 'evidence.jsonl').read_text(encoding='utf-8').splitlines()]
    kinds = lambda event: event.get('type', event.get('event'))
    decisions = [(index, event['detail']) for index, event in enumerate(events) if kinds(event) == 'PLANNER_DECISION']
    checkpoints = []
    for index, event in enumerate(events):
        if kinds(event) != 'EFFICIENCY':
            continue
        earlier = events[:index + 1]
        inspection = [item['detail'] for item in earlier if kinds(item) == 'PLANNER_DECISION' and item['detail'].get('status') == 'inspect_evidence']
        recalled = [item['message'] for item in earlier if kinds(item) == 'EVIDENCE_RECALLED']
        content_keys = [(item['evidence_id'], item.get('path', ''), item.get('offset', 0)) for item in inspection]
        checkpoints.append({
            'at_utc': event['at'], **event['detail'],
            'inspection_decisions': len(inspection), 'accepted_recalls': len(recalled),
            'repeated_inspection_decisions_ignoring_page_size': len(content_keys) - len(set(content_keys)),
            'inspections_by_evidence': dict(collections.Counter(item['evidence_id'] for item in inspection)),
            'accepted_by_evidence': dict(collections.Counter(recalled)),
            'wall_elapsed_ms': round((dt.datetime.fromisoformat(event['at']) - dt.datetime.fromisoformat(events[0]['at'])).total_seconds() * 1000),
            'has_briefing': any(kinds(item) in ('GOAL_COMPLETED', 'PARTIAL_ANSWER') for item in earlier),
        })
    sources = next((row['facts'].get('sources', {}).get('sources', []) for row in evidence if row['operation'] == 'connection.sources'), [])
    query_results = []
    for row in evidence:
        if row['operation'] != 'notion.query':
            continue
        data = row['facts'].get('data', {})
        dates = sorted({value['date']['start'] for result in data.get('results', []) for value in result.get('properties', {}).values() if value.get('type') == 'date' and value.get('date')})
        query_results.append({'id': row['id'], 'count': len(data.get('results', [])), 'has_more': data.get('has_more'), 'date_range': [dates[0], dates[-1]] if dates else None})
    return {
        'session': folder.name,
        'immutable_hashes': {name: hashlib.sha256((folder / name).read_bytes()).hexdigest() for name in ('events.jsonl', 'evidence.jsonl', 'state.json')},
        'events': len(events), 'evidence_records': len(evidence),
        'configured_source_count': len(sources), 'query_results': query_results,
        'checkpoints': checkpoints, 'persisted_planner_decisions': len(decisions),
        'schema_reads': sum(decision.get('operation', {}).get('name') == 'notion.read' and decision.get('operation', {}).get('parameters', {}).get('query') == 'data_source' for _, decision in decisions),
        'raw_per_call_inputs_available': any(folder.glob('planner-*')),
        'recognized_trigger_or_confidence_available': any(kinds(event) in ('VOICE_TRIGGER', 'VOICE_RECOGNITION', 'INTERRUPT_RECOGNIZED') for event in events),
        'notes': ['Full exact observations are retained; no live services were contacted.', 'Only checkpoint counters prove original prompt bytes/latency; precise historic prompts and cancelled provider responses are not journaled.'],
    }


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('session')
    args = parser.parse_args()
    print(json.dumps(audit(args.session), indent=2))
