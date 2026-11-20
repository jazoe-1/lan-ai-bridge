"""Read documented, statically connected and recorded journeys from the audit."""
from __future__ import annotations

import ast
import hashlib
import json
import posixpath
import re
from collections import defaultdict
from functools import cached_property


_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_JOURNEY_HEADING = re.compile(r"端到端|流程|链路|主链|场景|架构|journey|workflow|architecture|pipeline|data flow", re.I)
_ORDERED_STEP = re.compile(r"^\s{0,3}(\d{1,2})[.)、]\s+(.+)\s*$")
_ARROW = re.compile(r"\s*(?:->|→|⇒)\s*")
_INLINE_CODE = re.compile(r"`([^`]+)`")
_NAMED_COMPONENT = re.compile(r"\b[A-Z][a-z]+(?:[A-Z][A-Za-z0-9]*)+\b")
_LINK = re.compile(r"!?\[([^\]]+)\]\(([^)]+)\)")
_IO_FIELD = re.compile(r"(?:^|(?<=[；;。]))\s*(输入|输出|inputs?|outputs?)\s*[:：]\s*([^；;。]+)", re.I)
_PROSE_INPUT = re.compile(r"(?:根据(.{2,100}?)(?:生成|选择|发起)|对([^，；。]{1,40}?)做)")
_PROSE_OUTPUT = re.compile(r"(?:封装|转换|转写|编码|解码|汇总)(?:成|为)([^，、；。]{1,65})|(?:生成|返回|输出)([^，；。]{2,85})$")
_DOC_NAMES = {"readme", "architecture", "design", "workflow", "workflows", "journey", "journeys", "overview"}
_AUXILIARY = {"test", "tests", "autotest", "docs", "build", "runtime", "example", "examples", "vendor", "third_party"}
_MAX_STEPS = 16


def _short(text, limit=220):
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _clean(text):
    return " ".join(_LINK.sub(r"\1", text).replace("`", "").replace("**", "").split())


def _evidence(record, line, raw, basis):
    return {"path": record.path, "line": line, "quote": _short(raw.strip(), 220), "basis": basis}


def _flow_id(basis, *identity):
    value = json.dumps(identity, ensure_ascii=False).encode("utf-8")
    return f"{basis}-{hashlib.sha256(value).hexdigest()[:18]}"


def _normal_name(name):
    return re.sub(r"[^\w]", "", name.replace("_", "")).casefold()


def _scope_contains(path, directory):
    return not directory or path == directory or path.startswith(directory + "/")


def _document_io(role):
    # Preserve objects stated explicitly in the document. Leave unmentioned I/O unknown.
    before = _PROSE_INPUT.search(role)
    # An input can itself be another component's "输出". Begin output
    # matching at the verb after the input, so that noun stays on its side.
    output_start = before.end(1) if before and before.group(1) else 0
    after = _PROSE_OUTPUT.search(role, output_start)
    inputs = [next(value for value in before.groups() if value).strip()] if before else []
    outputs = [next(value for value in after.groups() if value).strip()] if after else []
    return inputs, outputs


def _production(path):
    return not any(part.casefold() in _AUXILIARY for part in path.split("/")[:-1]) and not posixpath.basename(path).startswith("test_")


class BusinessFlows:
    """Join evidence inside an inventory snapshot without running the project."""

    def __init__(self, insights):
        self.insights = insights
        self.audit = insights.audit
        self.paths = insights.paths
        self._static_by_directory = {}

    @cached_property
    def _source_names(self):
        names = defaultdict(list)
        for record in self.paths.values():
            if record.kind != "source" or record.status != "read":
                continue
            stem = posixpath.splitext(posixpath.basename(record.path))[0]
            names[_normal_name(stem)].append((record.path, record.entries[0] if record.entries else 1, stem))
            for symbol in record.symbols:
                if symbol.name.startswith("_"):
                    continue
                name = symbol.name.rsplit(".", 1)[-1]
                names[_normal_name(name)].append((record.path, symbol.line, symbol.name))
        return names

    def _source_link(self, text, doc):
        """Return a checked local reference, with a name-only match marked inferred."""
        value = text.strip().replace("\\", "/").rstrip("/")
        root = self.audit.root.replace("\\", "/").rstrip("/")
        if value.casefold().startswith(root.casefold() + "/"):
            value = value[len(root) + 1:]
        if re.match(r"^[A-Za-z]:/", value) or value.startswith("/"):
            return None
        if value.casefold().startswith(self.insights.root_name.casefold() + "/"):
            value = value[len(self.insights.root_name) + 1:]
        local = self.insights._resolve(value, posixpath.dirname(doc.path))
        if local:
            record = self.paths.get(local)
            if record and record.kind == "source" and record.status == "read":
                line = record.entries[0] if record.entries else 1
                return {"path": local, "line": line, "symbol": posixpath.basename(local), "basis": "documented", "kind": "source"}
            if self.paths.get(local + "/") and self.paths[local + "/"].status == "directory":
                return {"path": local, "line": None, "symbol": posixpath.basename(local), "basis": "documented", "kind": "directory"}
            return None
        if not re.fullmatch(r"[A-Za-z_][\w.]*", value):
            return None
        name = posixpath.splitext(value)[0] if value.endswith((".py", ".js", ".ts")) else value.rsplit(".", 1)[-1]
        options = self._source_names.get(_normal_name(name), [])
        production = [option for option in options if _production(option[0])]
        options = production or options
        if len({path for path, _, _ in options}) != 1:
            return None
        # Prefer a named declaration to a file whose stem is the same token.
        path, line, symbol = min(options, key=lambda row: (row[2].casefold() != name.casefold(), row[1]))
        return {"path": path, "line": line, "symbol": symbol, "basis": "static", "kind": "source"}

    def _document_step(self, raw, doc, line):
        text = _clean(raw)
        candidates = [*_INLINE_CODE.findall(raw), *(link for _, link in _LINK.findall(raw)), *_NAMED_COMPONENT.findall(text)]
        matches = []
        external = []
        for candidate in dict.fromkeys(candidates):
            match = self._source_link(candidate, doc)
            if match and match not in matches:
                matches.append(match)
            elif not match and (re.search(r"[/\\]", candidate) or candidate.endswith((".py", ".cs")) or _NAMED_COMPONENT.fullmatch(candidate)) and not re.match(r"https?://", candidate):
                external.append(_short(candidate, 120))
        entries = [row for row in matches if row["kind"] == "source"]
        if not entries:
            for match in matches:
                if match["kind"] != "directory":
                    continue
                entry = self._launch_entry(match["path"])
                if entry:
                    entries.append(entry)
                    break
        explicit_inputs, explicit_outputs = [], []
        for marker, value in _IO_FIELD.findall(text):
            target = explicit_inputs if marker.casefold() in {"输入", "input", "inputs"} else explicit_outputs
            target.append(_short(value, 140))
        role = _clean(_IO_FIELD.sub("", text)).strip(" ;；。")
        first_component = _INLINE_CODE.match(raw)
        label = _short(first_component[1] if first_component else re.split(r"[。；;]", role, maxsplit=1)[0] or text, 56)
        prose_inputs, prose_outputs = _document_io(role)
        inputs, outputs = explicit_inputs or prose_inputs, explicit_outputs or prose_outputs
        return {"label": label, "role": _short(role), "inputs": inputs, "outputs": outputs,
                "io_basis": "documented" if inputs or outputs else None, "basis": "documented",
                "entry": entries[0] if entries else None, "modules": matches[:6], "unresolved_modules": external[:5],
                "evidence": [_evidence(doc, line, raw, "documented")], "connection": None}

    def _launch_entry(self, directory):
        for filename in ("__main__.py", "main.py"):
            path = posixpath.join(directory, filename)
            record = self.paths.get(path)
            if record and record.status == "read" and record.entries:
                return {"path": path, "line": record.entries[0], "symbol": filename, "basis": "static", "kind": "source", "launch": True}
        return None

    @cached_property
    def _documents(self):
        docs = []
        for file in self.paths.values():
            name = posixpath.splitext(posixpath.basename(file.path))[0].casefold()
            if file.kind == "document" and file.status == "read" and name in _DOC_NAMES:
                docs.append(file)
        return sorted(docs, key=lambda file: (file.path.count("/"), file.path.casefold()))

    @cached_property
    def _documented(self):
        flows = []
        for doc in self._documents:
            scope = posixpath.dirname(doc.path)
            if scope.split("/")[0] in {"docs", "doc"}:
                scope = ""
            headings, steps = [], []
            fenced = ""

            def add_flow(rows, title, key):
                if len(rows) < 2:
                    return
                if not title:
                    title = f"{rows[0]['label']} → {rows[-1]['label']}"
                flows.append({"id": _flow_id("documented", doc.path, title, key), "title": _short(title, 85),
                              "basis": "documented", "scope": scope, "steps": rows, "evidence": rows[0]["evidence"]})

            def flush():
                if steps:
                    title = re.sub(r"^\d+(?:\.\d+)*[.、]?\s+", "", headings[-1][1]) if headings else ""
                    add_flow([self._document_step(raw, doc, number) for number, raw in steps[:_MAX_STEPS]], title, steps[0][0])
                    steps.clear()

            for number, raw in enumerate(doc.text.splitlines(), 1):
                stripped = raw.strip()
                if stripped.startswith(("```", "~~~")):
                    flush()
                    mark = stripped[:3]
                    fenced = "" if fenced == mark else fenced or mark
                    continue
                if fenced:
                    continue
                heading = _HEADING.match(stripped)
                if heading:
                    flush()
                    level, name = len(heading[1]), _clean(heading[2])
                    while headings and headings[-1][0] >= level:
                        headings.pop()
                    headings.append((level, name))
                    continue
                if not stripped or not any(_JOURNEY_HEADING.search(name) for _, name in headings):
                    continue
                match = _ORDERED_STEP.fullmatch(raw)
                if match and (int(match[1]) == 1 or steps):
                    if int(match[1]) == 1:
                        flush()
                    steps.append((number, match[2]))
                    continue
                flush()
                parts = _ARROW.split(stripped)
                if stripped.startswith("`") and 3 <= len(parts) <= _MAX_STEPS and all(2 <= len(part) <= 145 for part in parts):
                    rows = [self._document_step(part, doc, number) for part in parts]
                    for row in rows:
                        row["evidence"] = [_evidence(doc, number, raw, "documented")]
                    add_flow(rows, "", number)
            flush()
        # Prefer workflows with prose plus anchors to broad one-line summaries.
        return sorted(flows, key=lambda flow: (not any(step["entry"] for step in flow["steps"]),
                                               -sum(bool(step["entry"]) for step in flow["steps"])))

    @cached_property
    def _calls(self):
        outgoing, by_path = defaultdict(list), defaultdict(list)
        for edge in self.audit.call_edges:
            outgoing[(edge["from"], edge["owner"])].append(edge)
            by_path[edge["from"]].append(edge)
        return outgoing, by_path

    @cached_property
    def _source_lines(self):
        return {}

    def _source_proof(self, path, line, basis):
        record = self.paths.get(path)
        if not record or record.status != "read" or not line:
            return None
        lines = self._source_lines.get(path)
        if lines is None:
            lines = record.text.splitlines()
            self._source_lines[path] = lines
        return _evidence(record, line, lines[line - 1], basis) if 0 < line <= len(lines) else None

    def _call_hint(self, edge):
        proof = self._source_proof(edge["from"], edge["line"], "static")
        return {"basis": "static", "label": f"{edge['owner']} 调用 {edge['symbol']}", "evidence": [proof] if proof else []}

    def _static_flows(self, directory):
        if directory in self._static_by_directory:
            return self._static_by_directory[directory]
        calls, by_path = self._calls
        roots = []
        for path, edges in by_path.items():
            record = self.paths.get(path)
            if not record or not _scope_contains(path, directory) or not _production(path):
                continue
            for edge in edges:
                if edge["from"] == edge["to"] or not _production(edge["to"]):
                    continue
                if edge["owner"] == "<module>" and not record.entries:
                    continue
                roots.append(edge)
        roots.sort(key=lambda edge: (not bool(self.paths[edge["from"]].entries), not bool(calls.get((edge["to"], edge["symbol"]))),
                                     edge["from"].count("/"), edge["from"], edge["line"]))
        seen = set()
        flows = []
        for first in roots[:160]:
            origin = (first["from"], first["owner"])
            if origin in seen:
                continue
            seen.add(origin)
            visited = {origin}
            chain, edge = [], first
            for _ in range(5):
                if not edge:
                    break
                target = (edge["to"], edge["symbol"])
                visited.add(target)
                chain.append(edge)
                edge = next((item for item in calls.get(target, ()) if (item["to"], item["symbol"]) not in visited and _production(item["to"])), None)
            steps = [self._static_step(*origin, first["line"])]
            for row in chain:
                steps.append(self._static_step(row["to"], row["symbol"], row["definition_line"], self._call_hint(row)))
            title = f"{posixpath.basename(origin[0])} → {chain[-1]['symbol']}"
            flows.append({"id": _flow_id("static", *origin), "title": _short(title, 85), "basis": "static", "scope": directory,
                          "steps": steps, "evidence": steps[0]["evidence"]})
            if len(flows) >= 8:
                break
        if len(self._static_by_directory) >= 32:
            self._static_by_directory.clear()
        self._static_by_directory[directory] = flows
        return flows

    @cached_property
    def _signatures(self):
        return {}

    def _signature(self, path, name, line):
        file = self.paths[path]
        if file.engine != "python-ast" or name == "<module>":
            return [], []
        if path not in self._signatures:
            try:
                self._signatures[path] = [node for node in ast.walk(ast.parse(file.text)) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
            except (ValueError, SyntaxError, RecursionError):
                self._signatures[path] = []
        candidates = [node for node in self._signatures[path] if node.name == name.rsplit(".", 1)[-1] and node.lineno <= line <= (node.end_lineno or node.lineno)]
        if len(candidates) != 1:
            return [], []
        function = candidates[0]
        args = function.args
        inputs = [arg.arg for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs] if arg.arg not in {"self", "cls"}]
        if args.vararg:
            inputs.append("*" + args.vararg.arg)
        if args.kwarg:
            inputs.append("**" + args.kwarg.arg)
        outputs = [_short(ast.unparse(function.returns), 110)] if function.returns else []
        return inputs[:10], outputs

    def _static_step(self, path, symbol, line, connection=None):
        label = posixpath.basename(path) if symbol == "<module>" else symbol
        record = self.paths[path]
        definition = next((item for item in record.symbols if item.name == symbol), None)
        role = definition.purpose if definition and definition.purpose else self.insights.file(path)["summary"]
        if definition:
            line = definition.line
        entry = {"path": path, "line": line, "symbol": label, "basis": "static", "kind": "source"}
        inputs, outputs = self._signature(path, symbol, line)
        proof = self._source_proof(path, line, "static")
        return {"label": label, "role": _short(_clean(role)), "inputs": inputs, "outputs": outputs,
                "io_basis": "static" if inputs or outputs else None, "basis": "static", "entry": entry,
                "modules": [entry], "unresolved_modules": [], "evidence": [proof] if proof else [], "connection": connection}

    def _recorded_step(self, record, label, statement, line, inputs, outputs):
        return {"label": _short(label, 76), "role": _short(statement), "inputs": inputs, "outputs": outputs,
                "io_basis": "observed" if inputs or outputs else None, "basis": "observed", "entry": None,
                "modules": [], "unresolved_modules": [], "evidence": [self._source_proof(record.path, line, "observed")], "connection": None}

    @cached_property
    def _observed(self):
        flows = []
        for record in self.paths.values():
            if record.status != "read" or not record.path.casefold().endswith(".json"):
                continue
            if not record.text.lstrip().startswith("{"):
                continue
            head = record.text[:2048]
            if '"agent-explain.runtime-flow/v1"' not in head and '"lapwing.microphone_desktop.same_qpc_experience.v1"' not in head:
                continue
            try:
                data = json.loads(record.text)
            except (ValueError, RecursionError):
                continue
            if not isinstance(data, dict) or data.get("verified") is not True:
                continue
            trace = data.get("trace_id") or data.get("turn_trace_id")
            if not isinstance(trace, str) or not trace.strip():
                continue
            steps = self._recorded_steps(record, data)
            if len(steps) < 2:
                continue
            title = data.get("title") if isinstance(data.get("title"), str) else "语音输入与角色反馈的实测记录"
            flows.append({"id": _flow_id("observed", record.path, trace), "title": _short(title, 85), "basis": "observed",
                          "scope": posixpath.dirname(record.path), "steps": steps, "evidence": steps[0]["evidence"], "trace_id": _short(trace, 140)})
        return flows

    def _recorded_steps(self, record, data):
        schema = data.get("schema")
        if schema == "lapwing.microphone_desktop.same_qpc_experience.v1":
            fields = (("simulated_speech_stop_click_to_visible_editable_preview", "模拟录音到可编辑转写"),
                      ("send_click_to_http_request", "发送到 HTTP 请求"),
                      ("send_click_to_first_matched_native_rendered_feedback", "发送到角色首次渲染反馈"),
                      ("send_click_to_independent_matched_sustained_speech", "发送到可匹配的连续声音"),
                      ("send_click_to_writer_natural_release", "发送到动作写入自然结束"))
            measured = data.get("latency_ms")
            if not isinstance(measured, dict):
                return []
            steps = []
            for key, label in fields:
                value = measured.get(key)
                if type(value) not in {int, float} or not 0 <= value < 3600000:
                    continue
                line = self._json_key_line(record, key)
                steps.append(self._recorded_step(record, label, "报告记录了同一轮中这两个观测点之间的时间。", line, [], [f"{value:,.2f} ms"]))
            return steps
        if schema != "agent-explain.runtime-flow/v1" or not isinstance(data.get("events"), list):
            return []
        steps, used = [], set()
        for event in data["events"][:_MAX_STEPS]:
            if not isinstance(event, dict):
                continue
            event_id, label = event.get("event_id"), event.get("label")
            when = event.get("observed_at")
            if not all(isinstance(part, str) and part.strip() for part in (event_id, label, when)) or event_id in used:
                continue
            line = self._json_key_line(record, "event_id", json.dumps(event_id, ensure_ascii=False))
            if not line:
                continue
            used.add(event_id)
            inputs = [_short(event["input"], 160)] if isinstance(event.get("input"), str) else []
            outputs = [_short(event["output"], 160)] if isinstance(event.get("output"), str) else []
            steps.append(self._recorded_step(record, label, f"事件 {event_id} · {when}", line, inputs, outputs))
        return steps

    def _json_key_line(self, record, key, value=None):
        key_text = json.dumps(key, ensure_ascii=False)
        pattern = re.compile(re.escape(key_text) + r"\s*:\s*" + (re.escape(value) if value is not None else ""))
        return next((i for i, line in enumerate(record.text.splitlines(), 1) if pattern.search(line)), 0)

    def _matches_directory(self, flow, directory):
        return _scope_contains(flow["scope"], directory) or any(
            _scope_contains(module["path"], directory) for step in flow["steps"] for module in step["modules"]
        )

    def _enrich(self, flow):
        steps = [dict(step) for step in flow["steps"]]
        _, calls_by_path = self._calls
        for index, step in enumerate(steps):
            entry = step["entry"]
            if flow["basis"] != "documented" or not entry:
                continue
            inputs, outputs = self._signature(entry["path"], entry["symbol"], entry["line"])
            step["code_io"] = {"inputs": inputs, "outputs": outputs} if inputs or outputs else None
            proof = self._source_proof(entry["path"], entry["line"], "static")
            if proof:
                step["evidence"] = [*step["evidence"], proof]
            previous = steps[index - 1]["entry"] if index else None
            if previous:
                edge = next((e for e in calls_by_path.get(previous["path"], ())
                             if e["owner"] == previous["symbol"] and e["to"] == entry["path"] and e["symbol"] == entry["symbol"]), None)
                if edge:
                    step["connection"] = self._call_hint(edge)
        return {**flow, "steps": steps}

    def view(self, directory="", flow_id=""):
        directory = directory.strip("/")
        documented = [flow for flow in self._documented if self._matches_directory(flow, directory)]
        observed = [flow for flow in self._observed if self._matches_directory(flow, directory)]
        groups = [*documented, *self._static_flows(directory), *observed]
        selected = next((flow for flow in groups if flow["id"] == flow_id), groups[0] if groups else None)
        return {"directory": directory, "complete": self.audit.complete,
                "flows": [{key: item[key] for key in ("id", "title", "basis", "evidence")} | {"step_count": len(item["steps"])} for item in groups],
                "totals": {"documented": len(documented), "static": sum(item["basis"] == "static" for item in groups), "observed": len(observed)},
                "selected": self._enrich(selected) if selected else None}
