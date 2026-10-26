"""Opt-in end-to-end AI coverage and different-implementation overlap check."""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ai_chat import AssistantRunner
from audit_ai import SemanticAudit
from project_audit import scan_project, export_audit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--assistant', choices=['codex', 'claude'], required=True)
    parser.add_argument('--timeout', type=float, default=90)
    parser.add_argument('--output', help='optional validation summary JSON')
    parser.add_argument('--reuse', action='store_true', help='reuse previously validated demonstration chunks/reviews from --output')
    parser.add_argument('--report-directory', help='export an interactive snapshot of the labelled demonstration project')
    args = parser.parse_args()
    previous_runs = []
    with tempfile.TemporaryDirectory(prefix='source-audit-real-check-') as directory:
        root = Path(directory)
        (root / 'collector.py').write_text('''def collect_names(folder):
    result = []
    for child in folder.iterdir():
        if child.is_file():
            result.append(child.name)
    return sorted(result)
''', encoding='utf-8')
        (root / 'listing.py').write_text('''def list_documents(directory):
    items = filter(lambda item: item.is_file(), directory.iterdir())
    names = map(lambda item: item.name, items)
    return sorted(names)
''', encoding='utf-8')
        audit = scan_project(root)
        ledger = root / '.agent-explain-audit/ledger.json'
        if args.reuse and args.output and Path(args.output).is_file():
            previous = json.loads(Path(args.output).read_text(encoding='utf-8'))
            previous_runs = previous.get('verification_runs', [])
            ledger.parent.mkdir()
            ledger.write_text(json.dumps(previous['semantic'], ensure_ascii=False), encoding='utf-8')
        runner = AssistantRunner(args.assistant, timeout=args.timeout)
        model_calls = 0
        native_ask = runner.ask
        def counted_ask(prompt):
            nonlocal model_calls
            model_calls += 1
            return native_ask(prompt)
        runner.ask = counted_ask
        worker = SemanticAudit(runner, ledger)
        started = time.monotonic()
        try:
            worker.run(audit, lambda state: print(f"{state['validated']}/{state['total']} chunks; {state['reviewed_files']}/{state['review_total']} scripts; {state['status']}", flush=True))
            state = worker.snapshot(audit)
            run = {'seconds': round(time.monotonic()-started, 2), 'new_model_calls': model_calls, 'reused_cache': args.reuse, 'complete': state['complete']}
            result = {'backend': args.assistant, **run, 'verification_runs': [*previous_runs, run], 'source': 'two temporary demonstration scripts; no private conversations', 'static_duplicate_groups': len(audit.duplicates), 'semantic': state}
            if args.output:
                output = Path(args.output)
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
            if args.report_directory:
                audit.root = '临时演示项目：两份不同写法的文件清单脚本（非主项目）'
                export_audit(audit, args.report_directory, state)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            found = any(item['relationship'] == 'duplicate_candidate' for item in state['feature_overlaps'])
            return 0 if state['complete'] and found else 1
        finally:
            worker.close()


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(main())
