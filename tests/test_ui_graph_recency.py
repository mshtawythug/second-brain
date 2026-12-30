"""GS-05. Date rules are calendar comparisons, independent of the host timezone."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from tests.graph_model_node import stage_graph_modules

pytestmark = pytest.mark.nodb

SETUP = """
import assert from "node:assert/strict";
import * as M from "./graph_model.mjs";
const {global:G,plain:P,local:L,workbench:W,rail:R}=M.VIEW_CONFIGS;
const today="2028-02-29", when="90d";
const recent={when,today,showUnconnected:false};
const graph=(dates,edges=[])=>M.normalise({nodes:dates.map((date,i)=>({
 id:String(i), title:"Record "+i, tags:["topic","topic"], date,
 source:i%2?"second":"first", tier:i===3?"ingested":"vault"
})), edges:edges.map(([src,dst])=>({src:String(src),dst:String(dst),kind:"wiki"}))});
const ids=g=>g.nodes.map(n=>n.id);
"""

CASES = {
    "range": """
assert.deepEqual(M.whenRange("1y",today),{from:"2027-02-28",to:today});
assert.deepEqual(M.whenRange("1y","2025-03-01"),{from:"2024-03-01",to:"2025-03-01"});
assert.deepEqual(M.whenRange("30d","2026-03-20"),{from:"2026-02-18",to:"2026-03-20"});
assert.deepEqual(M.whenRange("30d","2026-11-15"),{from:"2026-10-16",to:"2026-11-15"});
assert.equal(M.whenRange("any",today),null);
const g=graph(["2027-02-27","2027-02-28","2027-03-01","2028-03-01"]);
assert.deepEqual(ids(M.visible(g,{when:"1y",today},G)),["1","2"]);
""",
    "boundaries": """
const dates=["2027-11-30","2027-12-01","2027-12-02","2028-01-29","2028-01-30",
             "2028-01-31",today,"2028-03-01",null,undefined,"2025-02-29","bad","2027-02-01Z"];
const g=graph(dates);
for(const config of [G,P]){
 const visible=when=>ids(M.visible(g,{when,today},config));
 assert.deepEqual(visible("90d"),["1","2","3","4","5","6","8","9","10","11","12"]);
 assert.deepEqual(visible("30d"),["4","5","6","8","9","10","11","12"]);
 assert.deepEqual(visible("any"),ids(g));
}
for(const config of [L,W,R]) assert.deepEqual(ids(M.visible(g,{when,today},config)),ids(g));
""",
    "filter_order": """
const g=graph(["2026-01-01",today,null,today,today],[[0,1],[2,3],[2,4]]);
assert.deepEqual(ids(M.visible(g,recent,G)),["2","3","4"]);
for(const key of ["tiers","sources"]){
 const f={...recent,[key]:new Set([key==="tiers"?"vault":"first"])};
 assert.deepEqual(ids(M.visible(g,f,G)),["2","4"]);
}
const dates=[...Array(20).fill(today),"2026-01-01"];
const linked=graph(dates);
const draw=when=>M.visible(linked,{...recent,when,tags:"all"},P);
assert.equal(draw("any").edges.filter(e=>e.collapsed).length,21);
assert.equal(draw("90d").edges.length,20);
assert(!draw("90d").edges.some(e=>e.collapsed));
assert.equal(draw("any").edges.length,21);
assert.deepEqual(ids(M.visible({...g,meta:{corpusLinked:false}},recent,G)),["1","2","3","4"]);
""",
    "hubs": """
function cutoff(values){
 const nodes=values.map((d,i)=>({id:String(i),tier:"vault"}));
 const degrees=new Map(nodes.map((n,i)=>[n.id,values[i]]));
 for(let i=0;i<30;i++){nodes.push({id:"tag:"+i,tier:"tag"});degrees.set("tag:"+i,100);}
 return M.hubCutoff({nodes},degrees);
}
assert.equal(cutoff([]),6);
assert.equal(cutoff([1,5]),6);
assert.equal(cutoff([90,30]),20);
assert.equal(cutoff([50,...Array(18).fill(2),9]),9);
assert.equal(cutoff([50,...Array(19).fill(2),9]),9);
assert.equal(cutoff([50,...Array(17).fill(2),9]),20);
""",
    "strokes": """
for(const c of [G,P,L,W,R])for(const kind of ["wiki","derived","embed","group","tag"]){
 const e={kind,writtenCount:0};
 for(const lit of ["on","dim","active"]){
  const base=M.edgeLook(e,c,9000,lit,500);
  const hub=M.edgeLook(e,c,9000,lit,500,true);
  const dim=c.linkChoices&&lit!=="active";
  assert.deepEqual(hub,{...base,alpha:base.alpha*(dim ? 0.5 : 1)});
 }
}
""",
}


@pytest.mark.parametrize("case", CASES)
def test_graph_recency(tmp_path: Path, case: str) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    stage_graph_modules(tmp_path)
    script = tmp_path / "recency.mjs"
    script.write_text(SETUP + CASES[case], encoding="utf-8")
    run = subprocess.run(
        [node, script], cwd=tmp_path, capture_output=True, text=True, timeout=30,
    )
    assert run.returncode == 0, run.stdout + run.stderr
