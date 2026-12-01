import sqlite3
from collections import deque
from pathlib import Path

from .config import AgentError, canonical, digest, file_hash, read_json


class Graph:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS nodes (
                id TEXT PRIMARY KEY, kind TEXT NOT NULL, data TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS edges (
                source TEXT REFERENCES nodes(id), relation TEXT NOT NULL,
                target TEXT REFERENCES nodes(id), PRIMARY KEY(source, relation, target)
            );
            CREATE INDEX IF NOT EXISTS edges_target ON edges(target);
        """)

    def close(self):
        self.db.close()

    def put(self, kind, data):
        node_id = f"{kind}:{digest(data)}"
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO nodes VALUES (?, ?, ?)", (node_id, kind, canonical(data)))
        return node_id

    def link(self, source, relation, target):
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO edges VALUES (?, ?, ?)", (source, relation, target))

    def node(self, node_id):
        row = self.db.execute("SELECT kind, data FROM nodes WHERE id=?", (node_id,)).fetchone()
        if row is None:
            raise AgentError("Unknown graph node")
        edges = self.db.execute("SELECT relation, target FROM edges WHERE source=? ORDER BY relation, target", (node_id,)).fetchall()
        return {"id": node_id, "kind": row[0], "data": read_json(row[1]), "edges": edges}

    def walk(self, start, depth=2, limit=100):
        pending, seen, result = deque([(start, 0)]), set(), []
        while pending and len(result) < limit:
            node_id, level = pending.popleft()
            if node_id in seen:
                continue
            seen.add(node_id)
            node = self.node(node_id)
            result.append(node)
            if level < depth:
                pending.extend((target, level + 1) for _, target in node["edges"])
        return result

    def children(self, source, relation):
        return [self.node(row[0]) for row in self.db.execute(
            "SELECT target FROM edges WHERE source=? AND relation=? ORDER BY rowid", (source, relation)
        ).fetchall()]

    def register(self, project, tools):
        resources = []
        design_inputs = {str(path.relative_to(project.root)) for path in project.rtl_files} | {project.data["sdc"]}
        for path in project.resources():
            relative = str(path.relative_to(project.root))
            if relative.startswith(project.data["platform"] + "/"):
                category = "pdk"
            elif relative in design_inputs:
                category = "design_input"
            elif path.suffix in (".py", ".tcl"):
                category = "code"
            else:
                category = "documentation"
            data = {"path": relative, "sha256": file_hash(path), "bytes": path.stat().st_size, "category": category}
            if path.suffix in (".py", ".tcl", ".md", ".sdc", ".v", ".vars", ".rc", ".tracks"):
                # shortcut: snapshots hold 24 KB of each text file; increase for larger recipes.
                data["text"] = path.read_text(errors="replace")[:24000]
            resources.append(self.put("resource", data))
        config_node = self.put("requirements", project.native_config())
        tool_nodes = [self.put("tool", tool) for tool in tools]
        project_id = self.put("project", {"requirements": config_node, "resources": resources, "tools": tool_nodes})
        self.link(project_id, "requires", config_node)
        for node_id in resources:
            self.link(project_id, "uses", node_id)
        for node_id in tool_nodes:
            self.link(project_id, "runs_with", node_id)
        return project_id

    def failures(self, project_id, limit=4):
        return self.children(project_id, "observed_failure")[-limit:]
