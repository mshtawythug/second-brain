"""GS-12. Test the same edge policy and filtered projection used by the canvas."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.graph_model_node import stage_graph_modules
from tests.ui_graph_tab_harness import big_graph, clique_graph

pytestmark = pytest.mark.nodb

PRELUDE = r"""
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import * as M from "./graph_model.mjs";
import {project} from "./overview_model.mjs";
const {global:G,plain:P,workbench:W,local:L,rail:R} = M.VIEW_CONFIGS;
const wiki={kind:"wiki",src:"a",dst:"b"};
const embed={kind:"embed",src:"a",dst:"d"};
const d={kind:"derived",src:"b",dst:"a"};
const other={kind:"derived",src:"b",dst:"c"};
const tag={kind:"tag",src:"b",dst:"tag:t"};
const hub={kind:"tag",src:"a",dst:"tag:h",collapsed:true};
const edges=[wiki,embed,d,other,tag,hub];
const paint=(active=null,focus=null,on=true) => M.paintEdges(edges,on,active,focus);
"""

CASES = {
    "rest": """
assert.deepEqual(paint(),[wiki,embed]);
assert.deepEqual(paint(null,null,false),edges.slice(0,-1));
assert.deepEqual(paint("a"),[wiki,embed,d]);
assert.deepEqual(paint("b"),[wiki,embed,d,other,tag]);
assert.deepEqual(paint("tag:h"),[wiki,embed]);
assert.deepEqual(paint("tag:h","tag:h"),[wiki,embed,hub]);
assert.deepEqual(paint("a","tag:h"),[wiki,embed,d]);
assert.deepEqual(paint("tag:t"),[wiki,embed,tag]);
assert.equal(edges.length,6);
""",
    "density": """
const look=(cfg,n,w=1440,h=810,lit="on",edge=d) =>
  M.edgeLook(edge,cfg,n,lit,M.edgeBudget(cfg,w,h));
for(const [n,width] of [[0,1],[1500,1],[3000,Math.SQRT1_2],[6000,.5],[15000,.5]]){
 assert.equal(look(G,n).width,.5*width);
 assert.equal(look(P,n).width,width);
 assert.equal(look(G,n,1440,810,"on",wiki).alpha,G.wikiAlpha);
}
assert.equal(look(P,1500,720,405).width,.5);
assert.equal(look(P,1500,720,405).alpha,.5);
assert.equal(look(P,1500,2880,1620).alpha,1);
assert.equal(look(P,1500,0,200).width,1);
assert.equal(look(P,1500,NaN,200).width,1);
assert.equal(look(G,1e6,320,288).alpha,M.MIN_EDGE_ALPHA);
assert.equal(look(P,1e6,320,288,"dim").alpha,M.MIN_EDGE_ALPHA*M.EDGE_DIM);
assert.equal(look(G,15000,320,288,"active").alpha,1);
assert.equal(look(G,15000,320,288,"active").width,.75);
assert.equal(look(P,15000,320,288,"active").width,1.5);
assert.deepEqual(look(G,15000).dash,[4,3]);
assert.equal(look(P,15000).dash,null);
for(const config of [L,W,R])for(const lit of ["on","active","dim","lens","strong"])
 assert.deepEqual(look(config,15000,320,288,lit),M.edgeLook(d,config,15000,lit));
""",
    "groups": """
const nodes=["a","b","c","d"].map((id,i)=>({id,title:id,community:i<2?0:1,source:i%2?"x":"y"}));
const graph={nodes,byId:new Map(nodes.map(n=>[n.id,n])),
 communities:[0,1].map(id=>({id,size:2,hub_ids:[nodes[id*2].id]}))};
const links=[wiki,embed,other,{...other,src:"c",dst:"b"},d];
const projectEdges=(es,ids=[])=>project(graph,{nodes,edges:es},new Set(ids)).edges;
const both=projectEdges(links);
assert.equal(both.length,1);
assert.equal(both[0].count,3);
assert.equal(both[0].writtenCount,1);
assert.equal(both[0].derivedCount,2);
assert.equal(M.paintEdges(both,true,null,null).length,1);
const derivedOnly=projectEdges(links.filter(e=>e!==embed));
assert.equal(M.paintEdges(derivedOnly,true,null,null).length,0);
assert.equal(M.paintEdges(derivedOnly,true,"group:1","group:1").length,1);
assert.deepEqual(M.edgeLook(derivedOnly[0],G,1,"active").dash,[4,3]);
assert.equal(M.edgeLook(both[0],G,1,"on").dash,null);
assert.equal(projectEdges(links,[0,1]).length,links.length);
assert.equal(M.paintEdges(projectEdges(links,[0,1]),true,null,null).length,2);
""",
    "corpus": """
for (const [expected,raw] of JSON.parse(readFileSync("payloads.json","utf8"))) {
 const graph=M.normalise(raw);
 const flat=M.visible(graph,{showUnconnected:false},G);
 const written=flat.edges.filter(e=>["wiki","embed"].includes(e.kind));
 assert.equal(written.length,expected);
 assert.deepEqual(M.paintEdges(flat.edges,true,null,null),written);
 for (const n of flat.nodes.filter((_,i)=>i%59===0)){
  const incident=flat.edges.filter(e=>e.kind==="derived" && [e.src,e.dst].includes(n.id));
  const painted=M.paintEdges(flat.edges,true,n.id,n.id);
  assert.deepEqual(painted.filter(e=>e.kind==="derived"),incident);
 }
 assert.equal(flat.edges.length,raw.edges.length);
}
""",
}


@pytest.mark.parametrize("case", CASES)
def test_graph_density(tmp_path: Path, case: str) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    stage_graph_modules(tmp_path)
    if case == "corpus":
        data = [
            (expected, clique_graph(n, derived=mode))
            for n, expected in ((1100, 327), (2200, 642))
            for mode in ("strong", "backbone", "all")
        ]
        data.extend([(1304, big_graph(1100, 1304)), (15000, big_graph(3000, 15000))])
        (tmp_path / "payloads.json").write_text(json.dumps(data), encoding="utf-8")
    script = tmp_path / "density.mjs"
    script.write_text(PRELUDE + CASES[case], encoding="utf-8")
    result = subprocess.run(
        [node, script], cwd=tmp_path, capture_output=True, text=True, timeout=25,
    )
    assert result.returncode == 0, result.stdout + result.stderr
