from collections import defaultdict
from pathlib import Path, PurePosixPath
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_audit import scan_project
from web_insights import ProjectInsights


class ProjectInsightsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name) / 'project'
        files = {
            'README.md': '''# Project

## Quick start

```powershell
powershell -File .\\scripts\\start.ps1
```

## Architecture

`Receive events` -> `Validate inputs` -> `Store records`

```text
project/
├─ scripts/  # Starts the user-facing services.
├─ app/
│  ├─ handler.py  # Validates events and sends them to storage.
│  └─ services/   # Application operations.
│     └─ archive.py  # Moves an event into the durable archive.
└─ store/    # Writes accepted events to disk.
```

```text
external_repo/
└─ app/      # This description belongs to a different repo.
```
''',
            'scripts/start.ps1': 'Write-Host "start"\n',
            'app/handler.py': 'from store.persist import save\n\ndef handle(item):\n    return save(item)\n\nif __name__ == "__main__":\n    handle(1)\n',
            'app/services/archive.py': 'def archive(item):\n    return item\n',
            'store/persist.py': 'from pathlib import Path\n\ndef save(item):\n    Path("ready").write_text(str(item))\n',
            'checks/schema.py': '"""检查请求字段是否满足协议。"""\n\ndef validate(item):\n    return bool(item)\n',
            'tools/migration/copy_data.py': '"""把旧数据写入新的归档目录。"""\n',
            'viewer/Assets/guide.txt': 'Project asset placeholder\n',
            'viewer/ProjectSettings/ProjectVersion.txt': 'm_EditorVersion: 6000.0.1f1\n',
            'vendor_example/README.md': '# Example\n\nThe example is a teaching project for a different package.\n',
            '.env': 'never use this content in a role',
        }
        for path, content in files.items():
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding='utf-8')
        self.audit = scan_project(root)
        self.paths = {file.path: file for file in self.audit.files}
        children, outgoing, incoming = defaultdict(list), defaultdict(list), defaultdict(list)
        for file in self.audit.files:
            children[str(PurePosixPath(file.path.rstrip('/')).parent)].append(file)
        for edge in self.audit.dependencies:
            outgoing[edge['from']].append(edge)
            incoming[edge['to']].append(edge)
        self.insights = ProjectInsights(self.audit, self.paths, children, outgoing, incoming)

    def test_known_and_inferred_roles_have_evidence(self):
        self.assertEqual(self.insights.folder('scripts')['summary'], 'Starts the user-facing services.')
        nested = self.insights.folder('app/services')
        self.assertEqual(nested['basis'], 'documented')
        self.assertEqual(nested['summary'], 'Application operations.')
        self.assertEqual(nested['evidence'][0]['path'], 'README.md')
        archive = self.insights.file('app/services/archive.py')
        self.assertEqual(archive['summary'], 'Moves an event into the durable archive.')
        inferred = self.insights.folder('checks')
        self.assertIn('检查请求字段', inferred['summary'])
        self.assertEqual(inferred['basis'], 'inferred')
        self.assertIn('把旧数据写入新的归档目录', self.insights.folder('tools')['summary'])
        self.assertIn('Unity 工程', self.insights.folder('viewer')['summary'])
        self.assertEqual(self.insights.folder('viewer')['evidence'][0]['path'], 'viewer/ProjectSettings/ProjectVersion.txt')
        self.assertIn('写入文本文件', self.insights.file('store/persist.py')['summary'])
        private = self.insights.file('.env')
        self.assertEqual(private['basis'], 'unknown')
        self.assertEqual(private['evidence'], [])

    def test_architecture_groups_call_and_import_and_labels_documented_flow(self):
        graph = self.insights.architecture()
        edge = next(row for row in graph['edges'] if row['from'] == 'app' and row['to'] == 'store')
        self.assertEqual((edge['imports'], edge['calls']), (1, 1))
        self.assertEqual(edge['evidence'][0]['from'], 'app/handler.py')
        self.assertEqual(edge['evidence'][0]['line'], 4)
        self.assertEqual(graph['entries'][0]['path'], 'scripts/start.ps1')
        self.assertEqual(graph['entries'][0]['kind'], 'documented')
        self.assertEqual(graph['documented_flows'][0]['stages'], ['Receive events', 'Validate inputs', 'Store records'])
        compact = self.insights.architecture(limit=1)
        self.assertTrue(compact['has_more'])
        self.assertEqual(compact['edge_total'], 1)
        self.assertEqual(compact['visible_edge_total'], 0)
        focused = self.insights.architecture(limit=1, focus='app')
        self.assertEqual(focused['focus'], 'app')
        self.assertEqual(focused['focus_edge_total'], 1)
        self.assertEqual(focused['page_edge_total'], 0)
        self.assertEqual({node['path'] for node in focused['related_nodes']}, {'app', 'store'})
        self.assertEqual([(row['from'], row['to']) for row in focused['edges']], [('app', 'store')])
        subgraph = self.insights.architecture('app')
        self.assertEqual({node['path'] for node in subgraph['nodes']}, {'app/handler.py', 'app/services'})

    def test_review_needs_current_digest_and_citation(self):
        path = 'store/persist.py'
        review = {'path': path, 'digest': self.paths[path].digest[:16], 'role': '保存已验证的记录', 'citations': [{'line': 4, 'quote': '.write_text(str(item))'}]}
        role = self.insights.file(path, review)
        self.assertEqual(role['basis'], 'ai-reviewed')
        self.assertEqual(role['summary'], review['role'])
        self.assertEqual(self.insights.file(path, dict(review, digest='old'))['basis'], 'source')


if __name__ == '__main__':
    unittest.main()
