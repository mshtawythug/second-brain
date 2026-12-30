"""Test resting line counts and rail placement independently of the DOM."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from tests.graph_model_node import stage_graph_modules

pytestmark = pytest.mark.nodb

BASE = """
import assert from "node:assert/strict";
import * as M from "./graph_model.mjs";
const rail=M.VIEW_CONFIGS.rail;
const node=(id,x,y,d=1,title=id,r=5)=>({id,x,y,d,title,r});
const plan=(nodes, opts={})=>M.labelPlan({
  config:rail,nodes,k:1,rootId:'root',measure:s=>s.length*6,width:480,height:440,
  depth1:new Set(nodes.filter(n=>n.d===1).map(n=>n.id)),
  positions:new Map(nodes.map(n=>[n.id,n])),degree:new Map(nodes.map(n=>[n.id,n.degree||1])),
  ...opts
});
const grid=n=>Array.from({length:n},(_,i)=>node("n"+i,30+60*(i%7),35+65*Math.floor(i/7)));
const root=node('root',450,370,0);
const far={...node('hub',360,370,2),degree:50};
"""

CASES = {
    "strict": """
for (const n of [0,1499,1500,1501]) for (const m of [4999,5000,5001]) {
  const drawn={nodes:Array(n),edges:Array(m).fill({kind:"wiki"})};
  assert.deepEqual(M.listOffer(drawn,false),n>1500||m>5000?{nodes:n,lines:m}:null);
}
""",
    "rest": """
const drawn={nodes:[{}],edges:Array(4999).fill({kind:'embed'})};
drawn.edges.push({kind:'group',writtenCount:1,derivedCount:8,count:9});
drawn.edges.push({kind:'tag',dst:'tag:t',collapsed:true});
assert.equal(M.listOffer(drawn,false),null);
drawn.edges.push({kind:'group',writtenCount:0,derivedCount:9,count:9});
assert.deepEqual(M.listOffer(drawn,false),{nodes:1,lines:5001});
drawn.edges.push({kind:'tag'},{kind:'derived'});
assert.equal(M.listOffer(drawn,true),null);
drawn.edges.push({kind:'wiki'});
assert.deepEqual(M.listOffer(drawn,true),{nodes:1,lines:5001});
""",
    "crossings": """
const {discGrid}=await import("./graph_labels.mjs");
const pair=[node("own",16,16),node("peer",32,32)];
const grid2=discGrid(pair,new Map(pair.map(n=>[n.id,n])),16);
const box={x0:8,y0:8,x1:48,y1:48};
assert.equal(grid2.cost(box,"own",box,9,new Set(["peer"])),9);
assert.equal(grid2.cost(box,"own",box,9,new Set()),5);
assert.equal(grid2.cost(box,"own",{...box,y1:30},9),3);
assert.equal(grid2.cost(box,"own",{...box,y1:26},9),1);
""",
    "retry": """
const a=node("same1",120,120),b=node("same2",140,120);
const labels=plan([a,b]);
const duplicate=plan([a,{...b,title:a.title}]);
assert.deepEqual(duplicate.map(n=>n.id),["same1","same2"]);
assert.equal(labels.length,2);
assert.ok(labels[0].y0>120 && labels[1].y1<120);
assert.equal(plan([a,b],{config:M.VIEW_CONFIGS.local}).length,1);
const blocked=plan([node('same1',120,9),node('same2',140,9)]);
assert.equal(blocked.length,1);
""",
    "budget": """
for (const count of [23,24,25]) {
  const names=grid(count);
  names[0].degree=7;
  const ns=[root,far,...names];
  const ids=plan(ns).map(l=>l.id);
  assert.deepEqual(ids,["root",...names.slice(0,24).map(n=>n.id),...(count<24?["hub"]:[])]);
  assert.deepEqual(plan(ns),plan(ns));
  if(count===25) assert.equal(plan(ns,{focusedId:'n24'})[0].id,'n24');
}
assert.deepEqual(plan([root]).map(l=>l.id),['root']);
const result=plan([root,node('skip',-80,120),...grid(23),far]);
assert.equal(result.length,25);
assert.equal(result.at(-1).id,'hub');
""",
    "bounds": """
const ns=[node('edge',15,430,1,'x'.repeat(100)),node('other',270,90),root];
for (const l of plan(ns)) {
  assert.ok(l.y0>=2 && l.y1<=438 && l.x0>=2 && l.x1<=478);
}
assert.equal(plan(ns).length,3);
const near=node('direct',130,100);
for (const [id,d] of [['root',0],['other',2]]) {
 const block=node(id,130,116,d);
 const placed=plan([block,near],{focusedId:d?id:null}).find(l=>l.id==='direct');
 assert.ok(placed && placed.y1<100);
}
""",
}


@pytest.mark.parametrize("case", CASES)
def test_graph_finish(tmp_path: Path, case: str) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    stage_graph_modules(tmp_path)
    script = tmp_path / "finish.mjs"
    script.write_text(BASE + CASES[case], encoding="utf-8")
    result = subprocess.run(
        [node, script], cwd=tmp_path, capture_output=True, text=True, timeout=12,
    )
    assert result.returncode == 0, result.stdout + result.stderr
