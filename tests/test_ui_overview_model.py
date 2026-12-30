"""GS-03 document grouping and placement, from the same modules as the browser."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.graph_model_node import stage_graph_modules
from tests.ui_graph_tab_harness import clique_graph

pytestmark = pytest.mark.nodb

_PREFIX = r"""
import assert from "node:assert/strict";
import * as M from "./graph_model.mjs";
const note = (id, community, source = null, tags = []) =>
  ({ id, title: id.toUpperCase(), community, source, tags });
const link = (src, dst, kind = "wiki") => ({ src, dst, kind });
const wire = {
  scope: "all", truncated_edges: 12,
  nodes: [note("a", 0, "mail", ["one"]), note("b", 0, "file", ["one"]),
    note("c", 1), note("d", 1), note("e", null)],
  edges: [link("a","b"), link("b","c"), link("c","b","embed"), link("a","c","derived"),
    link("c","d"), link("e","a")],
  communities: [
    {id:0, size:2, hub_ids:["a","b"], edge_counts:[{to:1,n:3}]},
    {id:1, size:2, hub_ids:["d","c"], edge_counts:[{to:0,n:3}]},
  ],
};
const graph = M.normalise(wire);
assert.equal(graph.byId.get("a").community, 0);
const {project, place, reconcile} = await import("./overview_model.mjs");
const visible = (g, f={}) => M.visible(g, f, M.VIEW_CONFIGS.plain);
const shown = visible(graph);
"""

_CASES = {
    "validation": r"""
assert.equal(graph.communities.length, 2);
assert.equal(graph.byId.get("e").community, null);
for (const edit of [
  x=>x.root="a", x=>delete x.communities, x=>x.communities=[],
  x=>x.nodes[2].community=2, x=>x.nodes[0].id="group:1",
  x=>x.communities[0].size=3, x=>x.communities[1].hub_ids=["a"],
  x=>x.communities[0].edge_counts[0].to=2, x=>x.communities[1].id=0,
  x=>x.communities[1].edge_counts[0].n=-1, x=>x.communities[1].hub_ids=null,
  x=>x.nodes.push(x.nodes[0]), x=>delete x.nodes[1].community,
]) {
  const raw=structuredClone(wire); edit(raw);
  const legacy=M.normalise(raw);
  assert.equal(legacy.communities, undefined);
  assert(!("community" in legacy.nodes[0]));
  assert.equal(project(legacy, visible(legacy)).groups.length, 0);
}
""",
    "projection": r"""
const before = JSON.stringify(graph);
const p=project(graph,shown);
assert.deepEqual(p.groups.map(g=>[g.key,g.title,g.connections]),[
  ["group:0","A +1",4],["group:1","D +1",3]]);
assert.equal(p.representative.get("a"),"group:0");
assert.equal(p.representative.get("e"),"e");
assert.equal(p.byId.get("group:0").tier,"group");
assert.deepEqual(p.edges.map(e=>e.count).sort(),[1,3]);
const one=project(graph,shown,new Set([0]));
assert.equal(one.groups[0].expanded,true);
assert.equal(one.representative.get("a"),"a");
assert.equal(one.edges.find(e=>e.src==="b" && e.dst==="group:1").count,2);
const all=project(graph,shown,new Set([0,1]));
assert.deepEqual(all.edges,graph.edges);
assert.equal(JSON.stringify(graph),before);
assert.equal(project(graph,{nodes:[],edges:[]}).nodes.length,0);
""",
    "filters": r"""
const filtered=visible(graph,{sources:new Set(["file"]),tags:"all"});
const p=project(graph,filtered);
assert.equal(p.groups[0].id,1);
const one=p.groups[1];
assert.equal(one.title,"B");
assert.equal(one.size,1);
assert.equal(one.connections,2);
assert.equal(one.hubId,"b");
assert.equal(p.edges.find(e=>e.kind==="group").count,2);
assert.equal(p.edges.find(e=>e.kind==="tag").count,1);
assert(!p.representative.has("a"));
assert(!p.byId.has("e") || p.byId.get("e").community===null);
const duplicate=structuredClone(wire);
duplicate.nodes[3].title="A";
const g=M.normalise(duplicate);
assert.equal(new Set(project(g,visible(g)).groups.map(x=>x.title)).size,2);
""",
    "tags": r"""
const ids=Array.from({length:21},(_,i)=>String(i));
const g=M.normalise({nodes:ids.map((id,i)=>note(id,i===20?null:0,null,["t","t"])),
 edges:[], communities:[{id:0,size:20,hub_ids:["0","1"],edge_counts:[]}]});
const tagged=visible(g,{tags:"all",showUnconnected:false});
const p=project(g,tagged);
assert.equal(p.groups[0].connections,0);
assert.equal(p.nodes.length,3);
assert.equal(p.byId.get("tag:t").hub,true);
assert.deepEqual(p.edges.map(e=>e.count).sort((a,b)=>a-b),[1,20]);
assert(p.edges.every(e=>e.kind==="tag" && e.dst==="tag:t" && e.collapsed));
assert.equal(project(g,tagged,new Set([0])).edges.length,21);
""",
    "reconcile": r"""
const next=structuredClone(wire);
for(const n of next.nodes) if(n.community!==null)n.community=1-n.community;
next.communities[0].hub_ids=["c","d"];
next.communities[1].hub_ids=["a","b"];
assert.deepEqual([...reconcile(graph,M.normalise(next),new Set([0]))],[1]);
next.nodes[0].id="replacement"; next.communities[1].hub_ids[0]="replacement";
assert.equal(reconcile(graph,M.normalise(next),new Set([0])).size,0);
assert.equal(reconcile(graph,null,new Set([0])).size,0);
""",
    "style": r"""
const n=project(graph,shown).byId.get("group:0");
const config=M.VIEW_CONFIGS.global;
assert.deepEqual(M.nodeColour(n,{config}),{fill:"--paper",ring:"--ink-muted"});
assert.equal(M.nodeColour(n,{config,rootId:n.id}).fill,"--accent");
""",
    "labels": r"""
const n=project(graph,shown).byId.get("group:0");
const labels=M.labelPlan({config:M.VIEW_CONFIGS.global, nodes:[n], degree:new Map([[n.id,0]]),
  groupIds:new Set([n.id]), k:0.15, hoveredId:null, rootId:null, measure:()=>35,
  positions:new Map([[n.id,{x:200,y:100,r:12}]]), depth1:new Set(), width:1440, height:900,
  inkFor:()=>null});
assert.equal(labels.length,1);
assert(labels[0].hub);
""",
    "periphery": r"""
const raw=structuredClone(wire);
raw.nodes.push(note("z",null));
const diagram=M.normalise(raw);
const full=visible(diagram,{tags:"all"});
const filtered=visible(diagram,{tags:"all",sources:new Set(["unknown"])});
const first=place(diagram,project(diagram,filtered));
const after=place(diagram,project(diagram,full),first);
assert.deepEqual(after.get("e"),first.get("e"));
assert.notDeepEqual(after.get("tag:one"),after.get("z"));
""",
    "placement": r"""
const p=project(graph,shown);
const at=place(graph,p);
assert.equal(at.size,p.nodes.length);
at.get("group:0").x+=20;
const expanded=project(graph,shown,new Set([0]));
const opened=place(graph,expanded,at);
assert.deepEqual(opened.get("group:1"),at.get("group:1"));
assert.deepEqual(opened.get("e"),at.get("e"));
const closed=place(graph,p,opened);
assert.deepEqual(closed.get("group:0"),at.get("group:0"));
assert.deepEqual(place(graph,expanded,closed),opened);
assert.equal(place(graph,project(graph,{nodes:[],edges:[]})).size,0);
""",
}


def _run(tmp_path: Path, case: str) -> str:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    stage_graph_modules(tmp_path)
    script = tmp_path / "overview.mjs"
    script.write_text(_PREFIX + case, encoding="utf-8")
    result = subprocess.run(
        [node, script], cwd=tmp_path, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


@pytest.mark.parametrize("case", _CASES)
def test_overview_model(tmp_path: Path, case: str) -> None:
    _run(tmp_path, _CASES[case])


def test_overview_clique(tmp_path: Path) -> None:
    (tmp_path / "graph.json").write_text(json.dumps(clique_graph(2200)), encoding="utf-8")
    print(_run(tmp_path, r"""
const {readFileSync}=await import("node:fs");
const g=M.normalise(JSON.parse(readFileSync("graph.json")));
const filtered=visible(g,{showUnconnected:false});
const start=performance.now();
const p=project(g,filtered), positions=place(g,p);
const painted=performance.now();
const biggest=p.groups[0];
const opened=project(g,filtered,new Set([biggest.id]));
const after=place(g,opened,positions);
const end=performance.now();
// The seeded partition may differ across supported NetworkX versions.
assert.equal(p.groups.length,g.communities.length);
assert.equal(biggest.size,g.communities[0].size);
assert.equal(positions.size,p.groups.length);
const crossings=g.communities.flatMap(c=>c.edge_counts);
assert.equal(p.edges.length,crossings.length/2);
assert.equal(p.edges.reduce((s,e)=>s+e.count,0),crossings.reduce((s,e)=>s+e.n,0)/2);
const expected=p.groups.length-1+biggest.size;
assert.equal(after.size,expected);
assert.equal(new Set([...after.values()].map(pt=>JSON.stringify(pt))).size,expected);
for(const [key,pt] of positions)if(key!==biggest.key)assert.deepEqual(after.get(key),pt);
console.log("Model ms, projection and largest expansion",painted-start,end-painted);
"""))
