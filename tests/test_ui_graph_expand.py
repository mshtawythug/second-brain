"""Local graph expansion against synthetic rooted responses, in the pure JS model."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from tests.graph_model_node import stage_graph_modules

pytestmark = pytest.mark.nodb

SETUP = r"""
import assert from "node:assert/strict";
import { normalise } from "./graph_model.mjs";
import { mergeExpansion as merge } from "./graph_expand.mjs";
const id=i=>"b0000000-0000-4000-8000-"+String(i).padStart(12,"0");
const edge=(a,b,kind="wiki")=>({src:id(a),dst:id(b),kind});
const derived=(a,b,rule="shared_thread")=>({...edge(a,b,"derived"),rule,weight:.7});
function star(r,...ids) {
  return {
    scope:"note",root:id(r),depth:1,total_nodes:ids.length+1,
    truncated_nodes:0,truncated_edges:0,corpus_linked:true,derived_built:true,
    hidden_derived:0,derived_mode:"backbone",
    nodes:[r,...ids].map(i=>({id:id(i),title:"Synthetic "+i,tier:"ingested",
      source:null,content_type:"note",tags:["example"],folder:null,
      date:null,distance:i===r?0:1})),
    edges:ids.map(i=>edge(r,i))
  };
}
const base=normalise(star(0,1));
const reply=star(1,2);
const attempt=(p=reply,c=base,t=id(1))=>merge(c,p,t);
function ok(result) { assert.equal(result.status,"ok"); return result.graph; }
"""
CASES = {
    "distance": r"""
const before=structuredClone(base);
const p=star(1,2,3);
p.edges=[edge(2,1),edge(3,1,"embed"),edge(2,3)];
const g=ok(attempt(p));
assert.deepEqual(g.nodes.map(n=>n.distance),[0,1,2,2]);
const h=ok(merge(g,star(3,4),id(3)));
const i=ok(merge(h,star(4,5),id(4)));
assert.deepEqual(i.nodes.map(n=>n.distance),[0,1,2,2,3,4]);
const shortcut=merge(i,star(0,3),id(0));
assert.deepEqual(ok(shortcut).nodes.map(n=>n.distance),[0,1,2,1,2,3]);
assert.equal(shortcut.addedEdges,1);
assert.deepEqual(shortcut.addedIds,[]);
assert.deepEqual(base,before);
assert.deepEqual(reply,star(1,2));
""",
    "identity": r"""
const p=star(1,0,2);
p.edges.push(edge(0,1),edge(0,1,"embed"),edge(1,0,"embed"),
  derived(1,0),derived(0,1),derived(1,0,"same_day_participant"));
const result=attempt(p);
const g=ok(result);
assert.equal(result.addedEdges,6);
assert.deepEqual(result.addedIds,[id(2)]);
assert.equal(g.edges.length,7);
assert.equal(g.nodes.length,3);
assert(g.nodes.every(n=>Object.isFrozen(n)&&g.byId.get(n.id)===n));
assert(g.edges.every(e=>Object.isFrozen(e)&&(e.kind!=="derived"||e.src<e.dst)));
assert.deepEqual(merge(g,p,id(1)),{status:"ok",graph:g,addedIds:[],addedEdges:0});
""",
    "invalid": r"""
const bad=p=>assert.deepEqual(attempt(p),{status:"invalid"});
for (const p of [null,2,[],{},star(2,1)]) bad(p);
for (const patch of [{scope:"all"},{depth:2},{root:id(2)},{derived_mode:"strong"},
  {derived_mode:undefined},{total_nodes:1},{truncated_edges:-1},{hidden_derived:false},
  {revision:"a".repeat(64)},{communities:[]},{ranked:[]},{lit_nodes:[]},
  {derived_built:"yes"},{edges:[]},
  {nodes:[...reply.nodes,reply.nodes[0]],total_nodes:3}]) bad({...reply,...patch});
for (const patch of [{tier:"group"},{id:"tag:1"},{id:"group:2"},{id:2},{distance:0},
  {tags:[1]},{date:false},{title:null},{community:2},{source:[]},{content_type:{}}]) {
  const p=star(1,2); Object.assign(p.nodes[1],patch); bad(p);
}
for (const e of [edge(1,1),edge(1,3),edge(1,2,"other"),null,edge(1,2,"derived"),
  derived(1,2,"other"),{...derived(1,2),weight:2},{...derived(1,2),evidence:[]},
  {...derived(1,2),evidence:{shared_count:true}},{...derived(1,2),evidence:{day_delta:2}}])
  bad({...reply,edges:[e]});
const absent=star(1,2); absent.edges=[edge(0,2)]; bad(absent);
const tampered=star(1,2); tampered.edges[0].rule="shared_thread"; bad(tampered);
const indirect=star(1,2,3); indirect.edges[1]=edge(2,3); bad(indirect);
assert.deepEqual(attempt(star(3,2),base,id(3)),{status:"invalid"});
for(const c of [null,{},normalise({...star(0,1),scope:"all"}),normalise(star(0))])
  assert.deepEqual(attempt(reply,c),{status:"invalid"});
""",
    "origin": r"""
const bare=star(0);
for(const field of ["nodes","edges","scope","root","depth","total_nodes","truncated_nodes",
    "truncated_edges","corpus_linked","derived_built","derived_mode","hidden_derived"]) {
  const p=star(1,2); delete p[field]; assert.deepEqual(attempt(p),{status:"invalid"});
}
for(const part of [null,{},1,[],false,"bad"]) {
  assert.deepEqual(attempt({...reply,nodes:[reply.nodes[0],part]}),{status:"invalid"});
  assert.deepEqual(attempt({...reply,edges:[part]}),{status:"invalid"});
}
assert.equal(ok(merge(normalise(bare),bare,id(0))).nodes[0].distance,0);
const g=normalise(star(0,1));
assert.deepEqual(attempt({...star(1,0),edges:[edge(1,0)]},g,id(0)),{status:"invalid"});
""",
    "stale": r"""
const stale=(p,c=base)=>assert.deepEqual(attempt(p,c),{status:"stale"});
stale({...star(1),nodes:[],total_nodes:0});
stale({...reply,nodes:[reply.nodes[1]],total_nodes:1});
for(const patch of [{title:"Changed"},{tier:"vault"},{source:"manual"},{tags:[]},
  {date:"2026-04-01"},{folder:"other"},{content_type:"pdf"}]) {
  const p=star(1,0); Object.assign(p.nodes[1],patch); stale(p);
}
const prior=star(0,1);
prior.edges=[{...derived(0,1),evidence:{shared_count:2}}];
for(const patch of [{},{weight:.8,evidence:{shared_count:2}},
  {evidence:{shared_count:1}},{evidence:{}}])
  stale({...star(1,0),edges:[{...derived(1,0),...patch}]},normalise(prior));
""",
    "privacy": r"""
const prior=star(0,1);
prior.edges=[{...derived(0,1),evidence:{participant:"OMIT"}}];
const c=normalise(prior);
c.meta.extra="OMIT";
reply.extra="OMIT";
reply.nodes[1].sensitivity="OMIT";
reply.nodes[1].body="OMIT";
reply.edges=[{...derived(1,2),text:"OMIT",evidence:{day_delta:0,thread_id:"OMIT",
  shared_count:3}},{...derived(1,2,"shared_participant")}];
const g=ok(attempt(reply,c));
assert(!JSON.stringify(g).includes("OMIT"));
assert.deepEqual(g.edges[0].evidence,{});
assert.deepEqual(g.edges[1].evidence,{shared_count:3,day_delta:0});
assert(!("evidence" in g.edges[2]));
reply.nodes[1].tags.push("OMIT");reply.edges[0].evidence.shared_count=4;
assert.equal(g.edges[1].evidence.shared_count,3);
assert.deepEqual(g.byId.get(id(2)).tags,["example"]);
""",
    "provenance": r"""
const p={...star(0,1),depth:2,total_nodes:9,truncated_nodes:7,truncated_edges:4,
  hidden_derived:11};
const c=normalise(p);
const r={...reply,total_nodes:3,truncated_nodes:1,hidden_derived:9};
const g=ok(attempt(r,c));
assert.deepEqual(g.meta,{...c.meta,expanded:true,baseNodes:2,expansionCapped:true});
assert.deepEqual(ok(attempt(reply,g)).meta,g.meta);
assert.equal(ok(attempt()).meta.expansionCapped,false);
assert.deepEqual(attempt(reply,normalise({...star(0,1),total_nodes:3})),{status:"invalid"});
const cut=normalise({...star(0,1),truncated_edges:1,edges:[]});
assert.deepEqual(attempt(reply,cut),{status:"limit",kind:"edges"});
assert.equal(ok(attempt({...reply,truncated_edges:3})).meta.expansionCapped,true);
assert.deepEqual(attempt({...reply,edges:[],truncated_edges:1}),{status:"limit",kind:"edges"});
""",
    "nodes": r"""
const p=star(1,...Array.from({length:398},(_,i)=>i+2));
const g=ok(attempt(p));
assert.equal(g.nodes.length,400);
assert.equal(ok(attempt(p,g)).nodes.length,400);
assert.deepEqual(attempt(star(1,400),g),{status:"limit",kind:"nodes"});
assert.deepEqual(attempt(star(1,401,...p.nodes.slice(1).map((_,i)=>i+2))),
  {status:"limit",kind:"nodes"});
assert.equal(g.nodes.length,400);
""",
    "edges": r"""
const p=star(1,...Array.from({length:398},(_,i)=>i+2));
for(let i=2;p.edges.length<3999;i++)
  for(let j=i+1;j<400&&p.edges.length<3999;j++) p.edges.push(edge(i,j));
const g=ok(attempt(p));
assert.equal(g.edges.length,4000);
const samples=[];
for(let i=0;i<25;i++){
  const t=performance.now();
  assert.equal(ok(attempt(p,g)).edges.length,4000);
  samples.push(performance.now()-t);
}
console.log("400 nodes / 4000 edges median ms",samples.sort((a,b)=>a-b)[12]);
p.edges.push(edge(1,2,"embed"));
assert.deepEqual(attempt(p),{status:"limit",kind:"edges"});
assert.equal(g.edges.length,4000);
""",
}


@pytest.mark.parametrize("case", CASES)
def test_graph_expand(tmp_path: Path, case: str) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    stage_graph_modules(tmp_path)
    script = tmp_path / "expand.mjs"
    script.write_text(SETUP + CASES[case], encoding="utf-8")
    result = subprocess.run(
        [node, script], cwd=tmp_path, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    if result.stdout:
        print(result.stdout)
