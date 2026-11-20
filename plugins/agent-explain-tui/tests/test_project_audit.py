import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
from project_audit import (ProjectAuditMonitor, scan_project, export_audit,
                           folder_map_lines, file_map_lines, file_detail_lines,
                           grounded_context)
from audit_ai import (SemanticAudit, plan_chunks, validate_reply, validate_review,
                      review_files, comparison_batches, validate_comparison)


BODY = '''def collect_files(folder):
    result = []
    for child in folder.iterdir():
        if child.is_file():
            result.append(child.name)
    return sorted(result)
'''


def valid_reply(chunks):
    items = []
    for chunk in chunks:
        citations = [{'line': chunk.start + i, 'quote': line.strip()} for i, line in enumerate(chunk.text.splitlines()) if len(''.join(line.split())) >= 6]
        items.append({'id': chunk.id, 'digest': chunk.digest, 'purpose': '列举文件供用户核对', 'principle': '目录遍历提取名称', 'boundary': '不能确认动态入口', 'citations': citations})
    return json.dumps({'items': items}, ensure_ascii=False)


def valid_review(audit):
    items = []
    for file in review_files(audit):
        line = next((i, line) for i, line in enumerate(file.text.splitlines(), 1) if len(''.join(line.split())) >= 6)
        items.append({'path': file.path, 'digest': file.digest[:16], 'role': '列举文件', 'flow': '目录输入 -> 文件名称输出', 'deployment': '调用入口，实际部署未知', 'boundary': '仅列举当前目录', 'citations': [{'line': line[0], 'quote': line[1]}]})
    return json.dumps({'files': items, 'overlaps': []}, ensure_ascii=False)


class AuditCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def write(self, path, text):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding='utf-8')
        return file


class AuditTests(AuditCase):
    def test_every_file_and_hidden_config_have_ledger_and_two_maps(self):
        for i in range(135):
            self.write(f'src/module_{i}.py', f'VALUE = {i}\n')
        self.write('.github/workflows/test.yml', 'name: tests\n')
        self.write('README.md', '# 文件审计\n')
        (self.root / 'empty').mkdir()
        audit = scan_project(self.root)
        self.assertEqual(audit.coverage()['inventoried_files'], 137)
        self.assertEqual(audit.coverage()['source_read'], 135)
        self.assertIn('.github/workflows/test.yml', '\n'.join(file_map_lines(audit)))
        self.assertIn('module_134.py', '\n'.join(file_map_lines(audit)))
        self.assertIn('empty/', '\n'.join(folder_map_lines(audit)))

    def test_read_gaps_are_never_hidden_as_success(self):
        self.write('large.py', 'x' * 101)
        self.write('broken.py', 'def broken(:\n')
        self.write('.env', 'SECRET=never read')
        self.write('node_modules/dep.js', 'secret_dependency')
        self.write('.env.example', 'API_URL=example')
        (self.root / 'image.png').write_bytes(b'\x89PNG\0data')
        audit = scan_project(self.root, max_bytes=100)
        records = {file.path: file for file in audit.files}
        self.assertEqual(records['large.py'].status, 'too_large')
        self.assertEqual(records['broken.py'].engine, 'python-parse-error')
        self.assertEqual(records['.env'].text, '')
        self.assertEqual(records['.env.example'].status, 'read')
        self.assertEqual(records['image.png'].status, 'binary')
        self.assertNotIn('node_modules/dep.js', records)
        self.assertEqual(audit.coverage()['excluded_directories'], 1)
        self.assertEqual(audit.coverage()['gaps'], 1)

    def test_real_import_call_lines_and_effects_without_running_source(self):
        self.write('src/helper.py', BODY)
        self.write('src/main.py', 'from helper import collect_files as collect\n\ndef run(path):\n    return collect(path)\n\nif __name__ == "__main__":\n    raise RuntimeError("do not execute")\n')
        self.write('src/writer.py', 'from pathlib import Path\nPath("target").write_text("x")\n')
        audit = scan_project(self.root)
        edge = next(edge for edge in audit.call_edges if edge['owner'] == 'run')
        self.assertEqual((edge['to'], edge['symbol'], edge['line']), ('src/helper.py', 'collect_files', 4))
        main = next(file for file in audit.files if file.path == 'src/main.py')
        self.assertEqual(main.entries, [6])
        writer = next(file for file in audit.files if file.path == 'src/writer.py')
        self.assertTrue(writer.boundaries)
        self.assertFalse((self.root / 'target').exists())

    def test_package_relative_and_dotted_imports_and_same_name_modules(self):
        self.write('pkg/__init__.py', '')
        self.write('pkg/helper.py', BODY)
        self.write('pkg/main.py', 'from . import helper\nhelper.collect_files(None)\n')
        self.write('entry.py', 'import pkg.helper\npkg.helper.collect_files(None)\n')
        self.write('other/helper.py', 'def collect_files(x):\n    return 0\n')
        audit = scan_project(self.root)
        edges = [edge for edge in audit.call_edges if edge['symbol'] == 'collect_files']
        self.assertEqual({edge['from'] for edge in edges}, {'pkg/main.py', 'entry.py'})
        self.assertTrue(all(edge['to'] == 'pkg/helper.py' for edge in edges))

    def test_duplicates_find_alternate_scripts_and_preserve_behavior_differences(self):
        self.write('first.py', BODY)
        self.write('alternate.py', BODY.replace('collect_files', 'enumerate_files').replace('result', 'output').replace('folder', 'directory').replace('child', 'item'))
        self.write('different.py', BODY.replace('collect_files', 'collect_directories').replace('is_file', 'is_dir'))
        self.write('decorated.py', '@cache\n' + BODY.replace('collect_files', 'cached_files'))
        audit = scan_project(self.root)
        groups = [item for item in audit.duplicates if item['kind'] == 'renamed-implementation']
        self.assertEqual(len(groups), 1)
        self.assertEqual({member['path'] for member in groups[0]['members']}, {'first.py', 'alternate.py'})
        self.assertFalse(any(member['path'] in {'different.py', 'decorated.py'} for item in audit.duplicates for member in item['members']))

    def test_exact_file_group_and_unknown_external_entry_are_distinct(self):
        self.write('one.py', BODY)
        self.write('two.py', BODY)
        audit = scan_project(self.root)
        self.assertEqual(audit.duplicates[0]['kind'], 'identical-file')
        self.assertIn('外部 API', audit.unreferenced[0]['reason'])

    def test_clone_search_includes_short_functions_and_files_already_in_an_exact_group(self):
        short = 'def load_record(store, key):\n    record = store.read(key)\n    return record.strip()\n'
        self.write('current.py', short)
        self.write('backup.py', short)
        self.write('adapter.py', short.replace('load_record', 'read_item').replace('record', 'item').replace('store', 'storage'))
        audit = scan_project(self.root)
        groups = {group['kind']: {member['path'] for member in group['members']} for group in audit.duplicates}
        self.assertEqual(groups['identical-file'], {'current.py', 'backup.py'})
        self.assertEqual(groups['renamed-implementation'], {'current.py', 'backup.py', 'adapter.py'})
        self.assertEqual(audit.duplicate_coverage()['eligible_functions'], 3)

    def test_copied_block_is_coalesced_and_keeps_real_line_ranges(self):
        block = ('    payload = store.read(key)\n'
                 '    data = decode(payload)\n'
                 '    record = validate(data)\n'
                 '    result = format_record(record)\n'
                 '    cache.put(key, result)\n')
        self.write('first.py', 'def update(store, key):\n' + block + '    return result\n')
        self.write('second.py', 'def rebuild(store, key):\n    prepare(store)\n' + block + '    return 0\n')
        audit = scan_project(self.root)
        matches = [group for group in audit.duplicates if group['kind'] == 'copied-block']
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]['evidence']['statements'], 5)
        self.assertEqual([(member['line'], member['end']) for member in matches[0]['members']], [(2, 6), (3, 7)])

    def test_different_function_names_with_common_operations_are_candidates(self):
        first = 'def make_customer(store, key):\n    payload = store.read(key)\n    data = decode_customer(payload)\n    return validate_customer(data)\n'
        second = first.replace('make_customer', 'hydrate_record').replace('    return validate_customer(data)', '    result = validate_customer(data)\n    return result')
        self.write('current.py', first)
        self.write('adapter.py', second)
        self.write('other.py', second.replace('validate_customer', 'validate_order'))
        audit = scan_project(self.root)
        matches = [group for group in audit.duplicates if group['kind'] == 'similar-implementation']
        self.assertEqual(len(matches), 1)
        self.assertEqual({member['path'] for member in matches[0]['members']}, {'current.py', 'adapter.py'})
        self.assertIn('decode_customer', matches[0]['evidence']['shared_calls'])

    def test_js_cosmetic_clones_preserve_newline_and_literal_differences(self):
        text = 'export function getLabel(data) {\n    const value = data.trim();\n    return value + "hello";\n}\n'
        self.write('first.ts', text)
        self.write('alternate.ts', text.replace('    ', '  ').replace('data.trim()', 'data . trim() /* note */'))
        self.write('different.ts', text.replace('return value', 'return\n    value'))
        self.write('literal.ts', text.replace('hello', 'world'))
        audit = scan_project(self.root)
        groups = [group for group in audit.duplicates if group['kind'] == 'normalized-file']
        self.assertEqual(len(groups), 1)
        self.assertEqual({member['path'] for member in groups[0]['members']}, {'first.ts', 'alternate.ts'})
        self.assertEqual(audit.duplicate_coverage()['tokenized_sources'], 4)

    def test_rescan_reuses_comparison_only_with_unchanged_source_content(self):
        self.write('first.py', BODY)
        self.write('second.py', BODY)
        initial = scan_project(self.root)
        same = scan_project(self.root, previous_files=initial.files, previous_audit=initial)
        self.assertIs(same, initial)
        self.write('second.py', BODY.replace('is_file', 'is_link'))
        changed = scan_project(self.root, previous_files=initial.files, previous_audit=initial)
        self.assertIsNot(changed, initial)
        self.assertFalse(any(group['kind'] == 'identical-file' for group in changed.duplicates))

    def test_lexical_language_explicitly_reports_lower_resolution(self):
        self.write('src/main.ts', 'import { helper } from "./helper";\nexport function startApp() { helper(); }\n')
        self.write('src/helper.ts', 'export const helper = () => 42;\n')
        audit = scan_project(self.root)
        file = next(file for file in audit.files if file.path == 'src/main.ts')
        self.assertEqual(file.engine, 'lexical')
        self.assertTrue(any(edge['kind'] == 'lexical-import' for edge in audit.dependencies))
        self.assertIn('startApp', [symbol.name for symbol in file.symbols])

    def test_export_contains_all_files_but_no_source_contents(self):
        self.write('a.py', '"""Audit entry"""\n' + BODY)
        self.write('.env', 'private_password')
        audit = scan_project(self.root)
        output = self.root / '.agent-explain-audit'
        export_audit(audit, output)
        payload = json.loads((output / 'audit.json').read_text(encoding='utf-8'))
        self.assertNotIn('text', payload['files'][0])
        self.assertNotIn('private_password', (output / 'REPORT.md').read_text(encoding='utf-8'))
        for name in ('flow-map.mmd', 'file-map.mmd', 'flow-map.txt', 'file-map.txt', 'REPORT.md'):
            self.assertTrue((output / name).is_file())
        self.assertEqual(scan_project(self.root).coverage()['inventoried_files'], 2)

    def test_followup_contains_actual_selected_file_and_honest_limits(self):
        self.write('chosen.py', BODY)
        audit = scan_project(self.root)
        context = grounded_context(audit, '这个脚本做什么', 'chosen.py')
        self.assertIn('child.is_file()', context)
        self.assertIn('chosen.py', context)
        self.assertIn('不能声称', context)

    def test_live_monitor_reads_changes_even_same_size_without_blocking(self):
        file = self.write('x.py', 'VALUE = 1\n')
        monitor = ProjectAuditMonitor(self.root, interval=.1)
        monitor.start()
        try:
            deadline = time.monotonic() + 4
            while not monitor.snapshot().complete and time.monotonic() < deadline:
                time.sleep(.02)
            old = monitor.snapshot().files[0].digest
            file.write_text('VALUE = 2\n', encoding='utf-8')
            monitor.request_refresh()
            while monitor.snapshot().files[0].digest == old and time.monotonic() < deadline:
                time.sleep(.02)
            self.assertNotEqual(old, monitor.snapshot().files[0].digest)
            self.assertGreaterEqual(monitor.version, 2)
        finally:
            monitor.stop()

    def test_cancelled_scan_never_claims_inventory_complete(self):
        self.write('x.py', BODY)
        stop = threading.Event()
        stop.set()
        self.assertFalse(scan_project(self.root, cancelled=stop).complete)

    def test_external_link_not_followed_or_counted_read(self):
        with tempfile.TemporaryDirectory() as outside:
            target = Path(outside)
            (target / 'hidden.py').write_text(BODY)
            link = self.root / 'alias'
            if os.name == 'nt':
                import subprocess
                command = "$null = New-Item -ItemType Junction -Path '" + str(link).replace("'", "''") + "' -Target '" + str(target).replace("'", "''") + "'"
                subprocess.run(['powershell', '-NoProfile', '-Command', command], check=True, capture_output=True)
            else:
                link.symlink_to(target, target_is_directory=True)
            try:
                audit = scan_project(self.root)
                self.assertEqual(audit.files[0].status, 'linked')
                self.assertEqual(len(audit.files), 1)
            finally:
                if os.name == 'nt':
                    link.rmdir()
                else:
                    link.unlink()


class AiCoverageTests(AuditCase):
    # These use deterministic fake answers; real CLI verification is separate.
    def test_chunk_plan_reads_tail_and_long_minified_lines(self):
        self.write('large.py', '\n'.join(f'VALUE_{i} = {i}' for i in range(250)))
        self.write('minified.js', 'x' * 20001)
        chunks = plan_chunks(scan_project(self.root), max_chars=1000, max_lines=40)
        self.assertTrue(any('VALUE_249' in chunk.text for chunk in chunks))
        self.assertEqual(sum(len(chunk.text) for chunk in chunks if chunk.path == 'minified.js'), 20001)
        self.assertEqual(len({chunk.id for chunk in chunks}), len(chunks))

    def test_lazy_partial_answer_wrong_hash_or_invented_quote_rejected(self):
        self.write('x.py', BODY)
        self.write('y.py', BODY.replace('collect_files', 'other_files'))
        chunks = plan_chunks(scan_project(self.root))
        with self.assertRaisesRegex(ValueError, '遗漏'):
            validate_reply(valid_reply(chunks[:1]), chunks)
        data = json.loads(valid_reply(chunks))
        data['items'][0]['digest'] = 'invented'
        with self.assertRaisesRegex(ValueError, '摘要'):
            validate_reply(json.dumps(data), chunks)
        data = json.loads(valid_reply(chunks))
        data['items'][0]['citations'][0]['quote'] = 'does not exist'
        with self.assertRaisesRegex(ValueError, '真实行'):
            validate_reply(json.dumps(data), chunks)

    def test_only_reading_top_of_long_chunk_cannot_pass(self):
        self.write('x.py', '\n'.join(f'VALUE_{i} = {i}' for i in range(80)))
        chunks = plan_chunks(scan_project(self.root))
        data = json.loads(valid_reply(chunks))
        data['items'][0]['citations'] = data['items'][0]['citations'][:1]
        with self.assertRaisesRegex(ValueError, '后半段'):
            validate_reply(json.dumps(data), chunks)

    def test_short_placeholder_and_blank_tail_do_not_require_invented_quotes(self):
        self.write('placeholder.py', 'pass\n')
        self.write('tail.py', 'VALUE = 1\n' + '\n' * 65)
        audit = scan_project(self.root)
        for chunk in plan_chunks(audit):
            first = next((i, line) for i, line in enumerate(chunk.text.splitlines(), chunk.start) if line.strip())
            item = {'id': chunk.id, 'digest': chunk.digest, 'purpose': '占位或常量', 'principle': '模块声明', 'boundary': '没有业务调用', 'citations': [{'line': first[0], 'quote': first[1]}]}
            self.assertTrue(validate_reply(json.dumps({'items': [item]}), [chunk]))

    def test_failed_ai_does_not_complete_and_cache_invalidates_after_edit(self):
        self.write('x.py', BODY)
        audit = scan_project(self.root)
        class Runner:
            calls = 0
            def ask(self, prompt):
                self.calls += 1
                if '交叉检查' in prompt:
                    return json.dumps({'checked': [{'path': file.path, 'digest': file.digest[:16]} for file in review_files(audit)], 'overlaps': []})
                return valid_review(audit) if '架构审查员' in prompt else valid_reply(plan_chunks(audit))
            def close(self):
                pass
        runner = Runner()
        worker = SemanticAudit(runner, self.root / '.agent-explain-audit/ai-ledger.json')
        worker.run(audit)
        self.assertTrue(worker.snapshot(audit)['complete'])
        self.assertEqual(runner.calls, 3)
        worker.run(audit)
        self.assertEqual(runner.calls, 3)
        self.write('x.py', BODY.replace('sorted(result)', 'list(result)'))
        new_audit = scan_project(self.root)
        self.assertEqual(worker.snapshot(new_audit)['validated'], 0)
        reloaded = SemanticAudit(runner, worker.ledger_path)
        self.assertEqual(reloaded.snapshot(new_audit)['validated'], 0)
        runner.ask = lambda prompt: '{"items": []}'
        worker.run(new_audit)
        state = worker.snapshot(new_audit)
        self.assertFalse(state['complete'])
        self.assertEqual(state['failed'], 1)
        self.assertEqual(state['validated'], 0)

    def test_cross_file_review_rejects_skipped_script_and_fake_comparison(self):
        self.write('one.py', BODY)
        self.write('two.py', BODY.replace('collect_files', 'find_files'))
        audit = scan_project(self.root)
        files = review_files(audit)
        data = json.loads(valid_review(audit))
        data['files'].pop()
        with self.assertRaisesRegex(ValueError, '全部脚本'):
            validate_review(json.dumps(data), files)
        data = json.loads(valid_review(audit))
        data['overlaps'] = [{'members': [{'path': file.path, 'line': 1, 'quote': 'invented code'} for file in files], 'reason': 'same functionality', 'relationship': 'duplicate_candidate'}]
        with self.assertRaisesRegex(ValueError, '引用'):
            validate_review(json.dumps(data), files)

    def test_different_batches_still_cover_every_script_pair(self):
        for index in range(7):
            self.write(f'script_{index}.py', BODY.replace('collect_files', f'collect_{index}'))
        audit = scan_project(self.root)
        files = review_files(audit)
        reviews = json.loads(valid_review(audit))['files']
        batches = comparison_batches(files, reviews, max_chars=450)
        pairs = {tuple(sorted((left.path, right.path))) for batch in batches for index, (left, _) in enumerate(batch) for right, _ in batch[index+1:]}
        self.assertEqual(len(pairs), 21)
        self.assertGreater(len(batches), 1)
        batch = batches[0]
        data = {'checked': [{'path': file.path, 'digest': file.digest[:16]} for file, _ in batch], 'overlaps': []}
        self.assertTrue(validate_comparison(json.dumps(data), batch, reviews))
        data['checked'].pop()
        with self.assertRaisesRegex(ValueError, '遗漏'):
            validate_comparison(json.dumps(data), batch, reviews)


if __name__ == '__main__':
    unittest.main()
