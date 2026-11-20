"""Project explanations derived from the reader's current verified inventory."""
from __future__ import annotations

import posixpath
import re
from collections import Counter, defaultdict
from functools import cached_property
from itertools import chain
from pathlib import Path


_DOC_NAMES = {"readme", "architecture", "design", "project_structure", "overview"}
_TREE_ITEM = re.compile(r"^([│| ]*)((?:├|└|\+)[─-]+)\s+(.+?)\s*$")
_PATH_NOTE = re.compile(r"^\s*(?:[-*+]\s+)?`([^`]+)`\s*(?:[:：]|[—–]|\s+-\s+|负责|用于)\s*(.+)$")
_PATH_PROSE = re.compile(r"^\s*(?:[-*+]\s+)?`([^`]+)`\s+((?:owns|provides|implements|resolves|loads|handles|stores|validates|starts|serves)\b.{8,260})", re.I)
_INLINE_PATH = re.compile(r"`([^`]+)`")
_SCRIPT = re.compile(r"(?<![\w/])(?:\.[/\\])?([\w./\\-]+\.(?:pyw?|ps1|sh|cmd|bat|[cm]?js|tsx?))\b", re.I)
_ENTRY_HEADING = re.compile(r"启动|运行|使用|联调|安装|入口|入门|在本机|launch|start|usage|quick.?start|getting started|run\b", re.I)
_STRUCTURE_HEADING = re.compile(r"架构|主链|总览|分工|项目定位|项目结构|architecture|workflow|overview|structure", re.I)
_FLOW = re.compile(r"\s*(?:->|→|⇒)\s*")
_AUXILIARY = {"benchmarks", "build", "docs", "examples", "logs", "outputs", "reports", "research", "runtime", "tests"}
_SUPPORT_MODULES = {"__init__", "__main__", "constants", "fakes", "fixtures", "mocks", "types"}
_OPERATIONS = {
    "read_text": "读取文本文件", "read_bytes": "读取二进制文件", "write_text": "写入文本文件",
    "write_bytes": "写入二进制文件", "urlopen": "发起 HTTP 请求", "serve_forever": "接收服务请求",
    "add_argument": "解析命令行参数", "create_subprocess_exec": "启动子进程", "Popen": "启动子进程",
    "iterdir": "遍历目录", "rglob": "搜索目录中的文件", "load_dotenv": "加载环境配置",
}


def _clean(text):
    text = re.sub(r"!?\[([^]]+)\]\([^)]*\)", r"\1", text)
    return " ".join(text.replace("`", "").replace("**", "").split())


def _short(text, limit=236):
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _proof(path, line, quote):
    return {"path": path, "line": line, "quote": _short(quote.strip(), 180)}


def _role(summary, basis, *evidence):
    return {"summary": _short(summary), "basis": basis, "evidence": list(evidence)}


def _source_evidence(file, line_numbers):
    lines = file.text.splitlines()
    return [_proof(file.path, line, lines[line - 1]) for line in dict.fromkeys(line_numbers) if 0 < line <= len(lines)]


class ProjectInsights:
    """Use only records already read by the project scanner, including quote paths."""

    def __init__(self, audit, paths, children, outgoing, incoming):
        self.audit = audit
        self.paths = paths
        self.children = children
        self.outgoing = outgoing
        self.incoming = incoming
        self.root_name = Path(audit.root).name

    def _resolve(self, value, base=""):
        clean = value.strip("` ").replace("\\", "/").rstrip("/")
        if not clean or ":" in clean or clean.startswith("/"):
            return None
        for prefix in dict.fromkeys((base, "")):
            candidate = posixpath.normpath(posixpath.join(prefix, clean))
            if candidate in self.paths or candidate + "/" in self.paths:
                return candidate
        return None

    @cached_property
    def _documentation(self):
        notes, intros, launches, flows = {}, {}, {}, defaultdict(list)
        candidates = []
        for file in self.paths.values():
            if file.kind != "document" or file.status != "read":
                continue
            stem = posixpath.basename(file.path).rsplit(".", 1)[0].casefold()
            if stem in _DOC_NAMES:
                candidates.append(file)
        # Prefer the project README, then the nearest README, over historical documents.
        candidates.sort(key=lambda f: (f.path.count("/"), not posixpath.basename(f.path).lower().startswith("readme"), f.path.casefold()))
        for doc in candidates:
            parent = posixpath.dirname(doc.path)
            scope = "" if parent.split("/")[0] in {"docs", "doc"} else parent
            is_readme = posixpath.basename(doc.path).lower().startswith("readme")
            tree = None
            tree_width = 4
            heading = ""
            list_group = None
            seen_flows = set()
            for number, raw in enumerate(doc.text.splitlines(), 1):
                stripped = raw.strip()
                if not stripped:
                    continue
                evidence = _proof(doc.path, number, raw)
                if re.match(r"^#{1,6}\s", stripped):
                    heading = stripped
                    tree = None
                    list_group = None
                    continue
                if stripped.startswith(("```", "~~~")):
                    tree = None
                    continue
                match = _TREE_ITEM.fullmatch(raw.expandtabs(4))
                if match:
                    if tree is None:
                        continue
                    if not match[1]:
                        tree_width = len(match[2]) + 1
                    level = len(match[1]) // tree_width
                    pieces = re.split(r"\s+(?:#|//)\s*", match[3], maxsplit=1)
                    filename = pieces[0].strip("` /")
                    description = _clean(pieces[1]) if len(pieces) == 2 else ""
                    if level >= len(tree):
                        continue
                    tree = tree[:level + 1]
                    location = self._resolve(posixpath.join(tree[-1], filename)) if tree[-1] is not None else None
                    tree.append(location)
                    if location and description:
                        notes.setdefault(location, _role(description, "documented", evidence))
                    continue
                if re.fullmatch(r"[\w.\-/]+/", stripped):
                    folder = stripped.rstrip("/")
                    location = parent if folder == (posixpath.basename(parent) or self.root_name) else self._resolve(folder, parent)
                    tree = [location] if location is not None else None
                    continue
                tree = None
                match = _PATH_NOTE.match(raw) or _PATH_PROSE.match(raw)
                if match:
                    location = self._resolve(match[1], parent)
                    if location:
                        notes.setdefault(location, _role(_clean(match[2]), "documented", evidence))
                elif stripped.startswith("|"):
                    cells = [cell.strip() for cell in stripped.strip("|").split("|")]
                    if len(cells) > 1 and _INLINE_PATH.fullmatch(cells[0]):
                        location = self._resolve(cells[0].strip("`"), parent)
                        if location and cells[1]:
                            notes.setdefault(location, _role(_clean(cells[1]), "documented", evidence))
                group = re.match(r"^([-*+]\s+[^`：:]{2,32})[：:]$", stripped)
                member = re.match(r"^\s+[-*+]\s+`([^`]+)`\s*$", raw)
                if group:
                    list_group = (group[1][2:].strip(), len(raw) - len(raw.lstrip()), evidence)
                elif member and list_group and len(raw) - len(raw.lstrip()) > list_group[1]:
                    location = self._resolve(member[1], parent)
                    if location:
                        notes.setdefault(location, _role(f"项目文档将其列在「{list_group[0]}」下。", "documented", list_group[2], evidence))
                else:
                    list_group = None
                if is_readme and number < 110 and len(stripped) >= 16 and not stripped.startswith(("-", "|", "<", "!", "[", "`", "* ")):
                    summary = _clean(stripped)
                    if re.search(r"本目录|本项目|是(?:一个|一套|用于|负责)|\b(?:is a|provides|contains|used to)\b", summary, re.I):
                        intros.setdefault(parent, _role(summary, "documented", evidence))
                command = bool(re.search(r"(?:python[\d.]*|pwsh|powershell|node|bash|sh)\b|(?:^|\s)[.&]?\s*\.[/\\]", stripped, re.I))
                if command and (not heading or _ENTRY_HEADING.search(heading)) and not stripped.startswith("|"):
                    for script in _SCRIPT.findall(stripped):
                        location = self._resolve(script, parent)
                        if location and self.paths.get(location) and self.paths[location].kind == "source":
                            launches.setdefault(location, evidence)
                if not _STRUCTURE_HEADING.search(heading) or len(stripped) > 550:
                    continue
                # Flow rows are kept as documented stages and never turned into code claims.
                if not (stripped.startswith("`") and stripped.endswith("`")):
                    continue
                stages = [_clean(stage).strip() for stage in _FLOW.split(stripped)]
                if 3 <= len(stages) <= 12 and all(stage and len(stage) <= 110 for stage in stages):
                    key = tuple(stages)
                    if key not in seen_flows:
                        flows[scope].append({"stages": stages, "evidence": evidence})
                        seen_flows.add(key)
        return notes, intros, launches, flows

    def file(self, path, review=None):
        file = self.paths.get(path)
        if file is None:
            return _role("此文件尚未出现在扫描结果中。", "unknown")
        if file.status != "read":
            return _role(file.reason or "内容未读取，暂无职责证据。", "unknown")
        if review and review.get("path") == path and review.get("digest") == file.digest[:16] and review.get("role"):
            citations = [_proof(path, item["line"], item["quote"]) for item in review.get("citations", [])[:3]]
            if citations:
                return _role(_clean(review["role"]), "ai-reviewed", *citations)
        notes, _, launches, _ = self._documentation
        if path in notes:
            return notes[path]
        if not file.text.strip():
            return _role("空文件；当前没有代码或文档内容。", "source")
        # Inspect only the opening lines, avoiding copies of large sources.
        lines = file.text.split("\n", 45)[:45]
        for number, raw in enumerate(lines, 1):
            stripped = raw.strip()
            if stripped.upper() in {".SYNOPSIS", ".DESCRIPTION"} and number < len(lines):
                headline = lines[number].strip()
                if len(headline) > 8:
                    return _role(_clean(headline), "source", _proof(path, number + 1, lines[number]))
        purpose = _clean(file.purpose)
        if purpose and not re.search(r"coding\s*[:=]", purpose) and not purpose.startswith(("定义：", "脚本/源码", "项目说明文档", "配置/数据", "文本资源")):
            first = file.purpose.splitlines()[0]
            for number, raw in enumerate(lines, 1):
                if first and first in raw:
                    return _role(purpose, "source", _proof(path, number, raw))
        symbols = [s for s in file.symbols if not s.name.startswith("_") and "." not in s.name][:4]
        descriptions = [s for s in symbols if s.purpose][:2]
        if descriptions:
            evidence = _source_evidence(file, (s.line for s in descriptions))
            return _role("；".join(f"{s.name}：{_clean(s.purpose)}" for s in descriptions), "source", *evidence)
        operations = {}
        for call in file.calls:
            action = _OPERATIONS.get(call["target"].rsplit(".", 1)[-1])
            if action:
                operations.setdefault(action, call)
                if len(operations) >= 3:
                    break
        if operations:
            evidence = _source_evidence(file, (c["line"] for c in operations.values()))
            header = "可解析到的操作包括" + "、".join(operations) + "。"
            if path in launches:
                return _role("项目文档在启动步骤引用此脚本。" + header, "documented", launches[path], *evidence[:2])
            return _role(header, "source", *evidence)
        if path in launches:
            return _role("项目文档在启动步骤引用此脚本。", "documented", launches[path])
        if symbols:
            evidence = _source_evidence(file, (s.line for s in symbols[:3]))
            prefix = "验证用例" if all(s.name.startswith("test_") for s in symbols) else "此文件提供"
            return _role(prefix + "、".join(s.name for s in symbols) + "。", "source", *evidence)
        if self.incoming.get(path):
            callers = list(dict.fromkeys(e["from"] for e in self.incoming[path]))[:3]
            proof = []
            for edge in self.incoming[path][:3]:
                if edge["from"] in self.paths:
                    proof.extend(_source_evidence(self.paths[edge["from"]], [edge["line"]]))
            return _role("被 " + "、".join(callers) + " 引用。", "source", *proof)
        if file.kind == "config":
            fields = []
            for number, raw in enumerate(lines, 1):
                field = re.match(r'^\s*(?:["\']([^"\']+)["\']|([\w.-]+))\s*[:=]', raw)
                if field:
                    fields.append((number, field[1] or field[2]))
                if len(fields) == 4:
                    break
            if fields:
                return _role("保存 " + "、".join(key for _, key in fields) + " 等字段。", "source", *[_proof(path, line, key) for line, key in fields])
        return _role("当前文件中没有找到足以说明职责的注释、定义或项目引用。", "unknown")

    def folder(self, path):
        path = path.strip("/")
        record = self.paths.get(path + "/")
        if record and record.status == "excluded":
            return _role(record.reason or "已排除，内部内容未扫描。", "unknown")
        notes, intros, _, _ = self._documentation
        if path in notes:
            return notes[path]
        if path in intros:
            return intros[path]
        version_path = posixpath.join(path, "ProjectSettings/ProjectVersion.txt")
        version = self.paths.get(version_path)
        if version and version.status == "read" and posixpath.join(path, "Assets/") in self.paths:
            for line, text in enumerate(version.text.splitlines(), 1):
                if text.startswith("m_EditorVersion:"):
                    return _role("Unity 工程。Assets 存放运行资源与脚本，ProjectSettings 保存工程配置。", "inferred", _proof(version_path, line, text))
        records = self.children.get(path or ".", ())
        direct = [f for f in records if f.kind == "source" and f.status == "read"]
        def representative_order(file):
            stem = posixpath.splitext(posixpath.basename(file.path))[0].casefold()
            callers = {edge["from"] for edge in self.incoming.get(file.path, ())}
            support = stem in _SUPPORT_MODULES or stem.startswith(("test_", "tmp_"))
            return (support, -len(callers), file.path not in notes, -bool(file.entries), file.path.casefold())

        ranks = sorted(direct, key=representative_order)
        package = self.paths.get(posixpath.join(path, "__init__.py"))
        summary, proof = [], []
        if package and package.status == "read" and package.text.lstrip().startswith(('"""', "'''")):
            package_role = self.file(package.path)
            if package_role["basis"] == "source" and package_role["evidence"]:
                summary.append(package_role["summary"])
                proof.extend(package_role["evidence"][:1])
        examples = []
        for file in ranks[:10]:
            if summary and file is package:
                continue
            role = self.file(file.path)
            if role["basis"] != "unknown":
                examples.append((file, role))
            if len(examples) == 2:
                break
        if examples:
            descriptions = [f"{posixpath.basename(f.path)}（{_short(role['summary'], 68)}）" for f, role in examples]
            summary.append("代表文件包括" + "、".join(descriptions) + "。")
            proof.extend(item for _, role in examples for item in role["evidence"][:1])
        if summary:
            return _role(" ".join(summary), "inferred", *proof)
        contained = [f.path.rstrip("/") for f in records if f.path.rstrip("/") in notes][:3]
        if contained:
            core = [f"{posixpath.basename(child)}（{_short(notes[child]['summary'], 55)}）" for child in contained]
            return _role("组织了" + "、".join(core) + "。", "inferred", *(notes[child]["evidence"][0] for child in contained))
        if not direct:
            descendants = []
            for child in records:
                if child.kind != "directory" or child.status == "excluded":
                    continue
                child_path = child.path.rstrip("/")
                if child_path in intros:
                    descendants.append((child_path, intros[child_path]))
                else:
                    files = [f for f in self.children.get(child_path, ()) if f.kind == "source" and f.status == "read"]
                    for file in sorted(files, key=representative_order)[:3]:
                        role = self.file(file.path)
                        if role["evidence"]:
                            descendants.append((file.path, role))
                            break
                if len(descendants) == 2:
                    break
            if descendants:
                descriptions = [f"{posixpath.relpath(child, path or '.')}（{_short(role['summary'], 62)}）" for child, role in descendants]
                return _role("下级内容包括" + "、".join(descriptions) + "。", "inferred", *(role["evidence"][0] for _, role in descendants))
        extension = Counter(posixpath.splitext(f.path)[1].casefold() for f in records if f.kind != "directory")
        extension.pop("", None)
        if extension:
            summary = "包含" + "、".join(suffix for suffix, _ in extension.most_common(3)) + " 文件，当前证据只确认了内容类型。"
            return _role(summary, "inferred", *[_proof(f.path, 0, "台账中的文件") for f in records if f.kind != "directory"][:2])
        return _role("当前目录没有可用于确认用途的说明或直接文件。", "unknown")

    @property
    def documented_entries(self):
        return self._documentation[2]

    def architecture(self, directory="", offset=0, limit=12, focus=""):
        """Group evidence under the immediate child modules of the selected scope."""
        directory = directory.strip("/")
        prefix = directory + "/" if directory else ""
        records = self.children.get(directory or ".", ())
        modules = {f.path.rstrip("/"): f for f in records if f.kind in {"source", "directory"} and f.status != "excluded"}

        def group(path):
            if path.startswith(prefix):
                return prefix + path[len(prefix):].split("/", 1)[0]
            return None

        grouped = {}
        for edge in chain(self.audit.call_edges, self.audit.dependencies):
            origin, target = group(edge["from"]), group(edge["to"])
            if origin == target or origin not in modules or target not in modules:
                continue
            row = grouped.setdefault((origin, target), {"from": origin, "to": target, "count": 0, "imports": 0, "calls": 0, "evidence": []})
            row["count"] += 1
            row["calls" if edge["kind"] == "static-call" else "imports"] += 1
            if len(row["evidence"]) < 3:
                row["evidence"].append(edge)
        _, _, launches, flows = self._documentation
        entries = []
        for file in self.paths.values():
            if file.kind != "source" or file.status != "read" or group(file.path) not in modules:
                continue
            documented = launches.get(file.path)
            if documented or file.entries:
                entries.append((file, documented))
        def entry_order(item):
            file, evidence = item
            doc_path = evidence["path"] if evidence else ""
            doc_line = evidence["line"] if evidence else 0
            return (not bool(evidence), doc_path.count("/"), doc_path, doc_line, posixpath.basename(group(file.path)) in _AUXILIARY,
                    file.path.count("/"), -len(self.outgoing.get(file.path, ())), file.path.casefold())
        entries.sort(key=entry_order)
        documented_modules = {group(f.path) for f, evidence in entries if evidence}
        connection_counts = Counter(path for pair in grouped for path in pair)
        order = sorted(modules, key=lambda path: (path not in documented_modules, posixpath.basename(path).casefold() in _AUXILIARY, -connection_counts[path], modules[path].kind != "directory", path.casefold()))
        selected = order[offset:offset + limit]
        selected_set = set(selected)

        def node(path):
            record = modules[path]
            folder = record.kind == "directory"
            responsibility = self.folder(path) if folder else self.file(path)
            return {"path": path, "name": posixpath.basename(path), "kind": "directory" if folder else "file", "status": record.status, "responsibility": responsibility, "purpose": responsibility["summary"]}

        if focus not in modules:
            notes, intros, _, _ = self._documentation
            focus = min(selected, key=lambda path: (not connection_counts[path], posixpath.basename(path).casefold() in _AUXILIARY,
                        modules[path].kind != "directory", path not in notes and path not in intros, -connection_counts[path]), default="")
        page_edges = {pair for pair in grouped if all(path in selected_set for path in pair)}
        focus_edges = {pair for pair in grouped if focus in pair}
        related = {path for pair in focus_edges for path in pair} - selected_set
        if focus and focus not in selected_set:
            related.add(focus)
        visible_edges = [grouped[pair] for pair in page_edges | focus_edges]
        visible_edges.sort(key=lambda e: (-e["calls"], -e["imports"], e["from"], e["to"]))
        visible_entries = [(f, evidence) for f, evidence in entries if group(f.path) in selected_set]
        return {"directory": directory, "complete": self.audit.complete, "nodes": [node(path) for path in selected], "related_nodes": [node(path) for path in order if path in related],
                "focus": focus, "edges": visible_edges, "page_edge_total": len(page_edges), "focus_edge_total": len(focus_edges), "total": len(order), "offset": offset,
                "has_more": offset + limit < len(order), "edge_total": len(grouped), "visible_edge_total": len(visible_edges), "entry_total": len(entries),
                "visible_entry_total": len(visible_entries), "responsibility": self.folder(directory),
                "entries": [{"path": f.path, "name": posixpath.basename(f.path), "line": f.entries[0] if f.entries else 1,
                             "kind": "documented" if evidence else "python-main", "responsibility": self.file(f.path), "evidence": evidence}
                            for f, evidence in visible_entries[:8]], "documented_flows": flows.get(directory, [])[:4]}
