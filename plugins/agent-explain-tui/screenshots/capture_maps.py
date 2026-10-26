"""Render and exercise offline audit maps in a separate headless Edge/Chrome.

This is a development screenshot check, not a runtime plugin dependency.
All profiles and injected test pages are temporary. No existing browser/profile
is read or controlled. The PNGs show the actual rendered exported HTML.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from project_audit import export_audit, scan_project


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project-root', default=str(HERE.parents[2]))
    parser.add_argument('--browser', help='headless-capable Edge/Chrome executable')
    parser.add_argument('--report-directory', help='capture an already exported report, without scanning a new project')
    parser.add_argument('--prefix', default='runtime-map', help='screenshot filename prefix')
    args = parser.parse_args()
    executable = args.browser or shutil.which('chromium') or shutil.which('google-chrome') or shutil.which('msedge')
    if not executable and os.name == 'nt':
        candidate = Path(os.environ.get('ProgramFiles(x86)', 'C:/Program Files (x86)')) / 'Microsoft/Edge/Application/msedge.exe'
        executable = str(candidate) if candidate.is_file() else None
    if not executable and sys.platform == 'darwin':
        candidate = Path('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
        executable = str(candidate) if candidate.is_file() else None
    if not executable:
        parser.error('specify --browser pointing to Edge/Chrome/Chromium')
    root = Path(args.project_root).resolve()
    output = root / '.agent-explain-audit'
    audit = scan_project(root) if not args.report_directory else None
    semantic = None
    ledger = output / 'ai-ledger.json'
    if ledger.is_file() and audit is not None:
        from audit_ai import SemanticAudit
        from ai_chat import AssistantRunner
        semantic = SemanticAudit(AssistantRunner('local'), ledger).snapshot(audit)
    if args.report_directory:
        output = Path(args.report_directory).resolve()
    else:
        export_audit(audit, output, semantic)
    html = (output / 'index.html').read_text(encoding='utf-8')
    payload = json.loads((output / 'audit.json').read_text(encoding='utf-8'))
    test_file = next(file['path'].rsplit('/', 1)[-1] for file in payload['files'] if file['kind'] == 'source')
    test = r'''
<script>
try {
 document.querySelector('button[data-mode="files"]').click();
 if (!document.querySelectorAll('svg .node').length) throw Error('no file nodes');
 const q=document.getElementById('search');q.value=__TEST_FILE__;q.dispatchEvent(new Event('input'));
 if (!document.querySelector('svg').textContent.includes(__TEST_FILE__)) throw Error('filter did not find file');
 const nodes=document.querySelectorAll('svg .node');nodes[nodes.length-1].dispatchEvent(new Event('click'));
 if (!document.getElementById('detail').textContent.includes('能力边界')) throw Error('file detail missing');
 q.value='';q.dispatchEvent(new Event('input'));
 document.querySelector('button[data-mode="duplicates"]').click();
 if (!document.getElementById('graph').textContent.includes('候选')) throw Error('duplicate view missing');
 document.querySelector('button[data-mode="__MODE__"]').click();
 document.body.setAttribute('data-ui-check', 'passed');
} catch(e) { document.body.setAttribute('data-ui-check', 'FAILED '+e.message); }
</script>'''
    records = []
    with tempfile.TemporaryDirectory(prefix='audit-map-browser-') as folder:
        temporary = Path(folder)
        for mode in ['flow', 'files', 'duplicates']:
            page = temporary / (mode + '.html')
            page.write_text(html + test.replace('__MODE__', mode).replace('__TEST_FILE__', json.dumps(test_file)), encoding='utf-8')
            screenshot = HERE / (args.prefix + '-' + mode + '.png')
            command = [executable, '--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check', '--user-data-dir=' + str(temporary / ('profile-' + mode)), '--window-size=1600,1050', '--hide-scrollbars', '--virtual-time-budget=2000', '--screenshot=' + str(screenshot), '--dump-dom', page.as_uri()]
            options = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}
            result = subprocess.run(command, text=True, encoding='utf-8', errors='replace', capture_output=True, timeout=45, **options)
            if result.returncode or 'data-ui-check="passed"' not in result.stdout or not screenshot.is_file():
                raise RuntimeError(f'{mode}: headless UI check failed (exit {result.returncode}); ' + result.stderr[-1200:])
            records.append({'file': screenshot.name, 'mode': mode, 'kind': 'actual rendered offline HTML in isolated headless browser', 'interaction_checks': 'file map, path filter, file detail, duplicate map', 'source': str(output / 'index.html')})
    (HERE / (args.prefix + '-capture.json')).write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(records, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
