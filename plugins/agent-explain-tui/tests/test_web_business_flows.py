import json
import sys
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_audit import scan_project
from web_business_flows import BusinessFlows
from web_insights import ProjectInsights


def fixtures_for(root):
    audit = scan_project(root)
    paths = {record.path: record for record in audit.files}
    children, outgoing, incoming = defaultdict(list), defaultdict(list), defaultdict(list)
    for record in audit.files:
        children[str(PurePosixPath(record.path.rstrip('/')).parent)].append(record)
    for edge in audit.dependencies:
        outgoing[edge['from']].append(edge)
        incoming[edge['to']].append(edge)
    return BusinessFlows(ProjectInsights(audit, paths, children, outgoing, incoming))


class BusinessFlowsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name) / 'project'
        for name, content in {
            'README.md': '''# Demo

## 2. 端到端链路

### 2.1 桌面录音与保存

1. `SubmitAudio` 接收桌面请求。输入：PCM 音频；输出：已转写文本。
2. `StoreTranscript` 根据识别器输出、时间戳生成用户记录。
3. `E:/avatar/runtime.cs` 在外部播放器展示接收状态。

### 2.2 回归链

`提交` → `校验` → `运行报告`

```text
1. Fenced pseudo step
2. Fenced pseudo step
```
''',
            'desktop.py': '''from storage import StoreTranscript

def SubmitAudio(samples: bytes) -> str:
    """接受桌面请求并派发后续处理。"""
    return StoreTranscript(samples.decode())

if __name__ == '__main__':
    SubmitAudio(b'hello')
''',
            'storage.py': '''def StoreTranscript(text: str) -> str:
    """保存标准化文本。"""
    return text.strip()
''',
            'tests/test_runtime.py': 'def StoreTranscript(text): return "fixture"\n',
        }.items():
            self.write(name, content)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')

    def test_documented_steps_preserve_order_and_distinguish_static_evidence(self):
        view = fixtures_for(self.root).view()
        selected = view['selected']
        self.assertEqual(selected['title'], '桌面录音与保存')
        one, two, three = selected['steps']
        self.assertEqual(one['basis'], 'documented')
        self.assertEqual(one['inputs'], ['PCM 音频'])
        self.assertEqual(one['outputs'], ['已转写文本'])
        self.assertEqual(one['entry']['path'], 'desktop.py')
        self.assertEqual(one['entry']['line'], 3)
        self.assertTrue(all(item['line'] for item in one['evidence']))
        self.assertEqual(two['code_io'], {'inputs': ['text'], 'outputs': ['str']})
        self.assertEqual(two['inputs'], ['识别器输出、时间戳'])
        self.assertEqual(two['outputs'], ['用户记录'])
        self.assertEqual(two['connection']['basis'], 'static')
        self.assertEqual(two['connection']['evidence'][0]['line'], 5)
        self.assertEqual(three['unresolved_modules'], ['E:/avatar/runtime.cs'])
        self.assertIsNone(three['entry'])
        self.assertEqual(view['totals']['documented'], 2)
        self.assertEqual(view['totals']['observed'], 0)

    def test_static_flow_follows_cross_file_calls_from_source(self):
        flows = fixtures_for(self.root)
        available = flows.view()
        static = next(item for item in available['flows'] if item['basis'] == 'static')
        selected = flows.view(flow_id=static['id'])['selected']
        self.assertEqual(selected['basis'], 'static')
        self.assertEqual([step['entry']['path'] for step in selected['steps']], ['desktop.py', 'storage.py'])
        self.assertEqual(selected['steps'][0]['inputs'], ['samples'])
        self.assertEqual(selected['steps'][1]['connection']['evidence'][0]['line'], 5)

    def test_only_recorded_eligible_events_show_as_observed(self):
        data = {'schema': 'agent-explain.runtime-flow/v1', 'verified': True, 'trace_id': 'trial-9', 'title': '一次桌面采样',
                'events': [{'event_id': 'recording', 'label': '获取录制输入', 'observed_at': '2026-11-20T10:12:00Z', 'output': '音频'},
                           {'event_id': 'result', 'label': '返回文本', 'observed_at': '2026-11-20T10:12:02Z', 'input': '音频'}]}
        self.write('receipts/run.json', json.dumps(data, ensure_ascii=False, indent=2))
        self.write('receipts/unverified.json', json.dumps({**data, 'verified': False}, ensure_ascii=False, indent=2))
        self.write('receipts/README.md', '# Architecture\n\n1. This prose claims a run.\n2. Architecture text cannot prove observations.\n')
        flows = fixtures_for(self.root)
        result = flows.view('receipts')
        recorded = [item for item in result['flows'] if item['basis'] == 'observed']
        self.assertEqual(len(recorded), 1)
        selected = flows.view('receipts', recorded[0]['id'])['selected']
        self.assertEqual(selected['trace_id'], 'trial-9')
        self.assertEqual(selected['steps'][0]['outputs'], ['音频'])
        self.assertIn('"event_id": "recording"', selected['steps'][0]['evidence'][0]['quote'])
        self.assertIsNone(selected['steps'][0]['entry'])
        self.assertEqual(flows.view('other')['flows'], [])


if __name__ == '__main__':
    unittest.main()
