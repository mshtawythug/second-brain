"""Pure graph detail gates against the shipped model and synthetic group data."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.graph_model_node import stage_graph_modules
from tests.ui_graph_tab_harness import clique_graph

pytestmark = pytest.mark.nodb

SETUP = r"""
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import * as M from "./graph_model.mjs";
import { project, place } from "./overview_model.mjs";
import { boxTouchesDisc, graphemes } from "./graph_labels.mjs";
const measure = (text, size) => graphemes(text).length * size * 0.55;
const mode=M.VIEW_CONFIGS.global;
const width=375, height=370;
function input(nodes,points,zoom=1,extras={}) {
  const positions=new Map(nodes.map((n,i)=>[n.id,points[i]]));
  return {nodes,positions,width,height,measure,k:zoom*.25,config:mode,degree:new Map(),
    groupIds:new Set(nodes.filter(n=>n.tier==="group").map(n=>n.id)),
    overview:{fitZoom:.25,obstacles:[]},...extras};
}
const group=(id,title="Topic",size=5)=>({
  id:"group:"+id,tier:"group",title:title+" +"+(size-1),size});
const note=(i)=>({id:"n"+i,tier:"vault",title:"Title "+i});
const point=(x,y,r=6)=>({x,y,r});
const pad=l=>({x0:l.x0-2,y0:l.y0-2,x1:l.x1+2,y1:l.y1+2});
const overlaps=(a,b)=>a.x0<b.x1&&a.x1>b.x0&&a.y0<b.y1&&a.y1>b.y0;
function valid(scene,labels){
  const boxes=scene.overview.obstacles.slice();
  for(const l of labels){
    const b=pad(l);
    assert(l.alpha>0 && l.size>=(scene.width<360?11:12) && l.text.trim());
    assert(b.x0>=0&&b.x1<=scene.width&&b.y0>=0&&b.y1<=scene.height);
    assert(!boxes.some(other=>overlaps(b,other)),l.text);
    assert(![...scene.positions.values()].some(p=>boxTouchesDisc(b,p,0)),l.text);
    boxes.push(b);
    if(l.leader) assert(Object.values(l.leader).every(Number.isFinite));
  }
}
"""

CASES = {
    "legend": r"""
const n={...note(0),tags:["project"]};
const items=nodes=>M.legendItems({config:M.VIEW_CONFIGS.plain,nodes,edges:[],rootId:n.id});
assert(!items([n]).some(i=>i.label==="Tag"));
assert(items([n]).some(i=>i.label==="Current note"));
assert(items([{id:"tag:project",tier:"tag",tags:[]}]).some(i=>i.label==="Tag"));
""",
    "bounds": r"""
const nodes=[group(1,"North"),group(2,"South"),group(3,"Edge")];
const s=input(nodes,[point(12,5,3),point(180,362),point(355,27)]);
s.overview.obstacles=[{x0:0,y0:16,x1:104,y1:62}];
const labels=M.labelPlan(s);
valid(s,labels);
assert.equal(labels.length,3);
assert(labels.some(l=>l.leader));
""",
    "ring": r"""
for(const marker of ["focusedId","selectedId"]){
  const p=point(120,180);
  const s=input([group(0)],[p],1,{[marker]:"group:0"});
  const [label]=M.labelPlan(s);
  assert(label);
  assert(!boxTouchesDisc(pad(label),p,4.5));
}
""",
    "detail_names": r"""
const notes=[0,1,2].map(i=>({...note(i),community:5,
  title:"In progress ticket "+(100+i)+" review by operations team"}));
const s=input(notes,[point(110,60),point(154,140),point(180,300)],5);
const labels=M.labelPlan(s);
valid(s,labels);
assert.equal(labels.length,3);
assert(labels.every((l,i)=>l.text.includes("ticket "+(100+i))));
""",
    "zoom": r"""
const nodes=[group(0),note(0),note(1),note(2),note(3)];
const points=[point(180,150),point(64,70),point(294,70),point(105,275),point(270,274)];
const at=k=>M.labelPlan(input(nodes,points,k));
const members=ls=>ls.filter(l=>!l.hub).length;
assert.equal(members(at(1)),0);
assert(members(at(2))>0);
assert(members(at(5))>members(at(2)));
assert.deepEqual(at(1),at(1));
const expanded=input(nodes.slice(1),points.slice(1),1,{k:1,overview:{fitZoom:1,obstacles:[]}});
assert.equal(M.labelPlan(expanded).length,0);
expanded.focusedId="n1";
assert.equal(M.labelPlan(expanded)[0].text,"Title 1");
""",
    "identity": r"""
const names=["Research meetings for accounting North","Research meetings for accounting South",
             "Review 👩‍💻 café","Review 👩‍💻 café west"];
const ns=names.map((n,i)=>group(i,n,17));
const s=input(ns,[point(50,70),point(230,66),point(39,270),point(309,270)]);
const ls=M.labelPlan(s);
valid(s,ls);
assert.equal(ls.length,4);
assert.equal(new Set(ls.map(l=>l.text)).size,4);
assert(ls.every(l=>l.text.endsWith(" +16")&&!l.text.includes("�")));
assert(ls.some(l=>l.text.includes("North"))&&ls.some(l=>l.text.includes("South")));
const focused=M.labelPlan({...s,hoveredId:"group:0"});
assert.equal(focused[0].id,"group:0");
""",
    "coverage": r"""
const graph=M.normalise(JSON.parse(readFileSync("fixture.json")));
const shown=M.visible(graph,{showUnconnected:false},mode);
const missed=[];
for(const expanded of [false,true]){
  const projection=project(graph,shown,new Set(expanded?[0]:[]));
  const pts=place(graph,projection);
  const {nodes}=projection;
  const groups=nodes.filter(n=>n.tier==="group").length;
  for(const [width,height] of [[320,288],[320,326],[320,346],[375,288],
                                 [375,330],[375,370],[1024,600],[1440,690]]){
    const cam=M.fitTransform([...pts.values()],width,height,10);
    const xs=[...pts.values()].map(p=>p.x),ys=[...pts.values()].map(p=>p.y);
    const mid=v=>(Math.min(...v)+Math.max(...v))/2;
    const unit=Math.min(width/(Math.max(...xs)-Math.min(...xs)),
      height/(Math.max(...ys)-Math.min(...ys)))*(1-2*M.FIT_PADDING);
    const points=nodes.map(n=>{
      const p=pts.get(n.id);
      return point((p.x-mid(xs))*unit+width/2,(p.y-mid(ys))*unit+height/2,n.tier==="group"?5.25:1);
    });
    const s=input(nodes,points,1,{width,height,k:cam.k,overview:{fitZoom:cam.k,obstacles:[]}});
    for(const em of [.55,.64]){
      s.measure=(text,size)=>graphemes(text).length*size*em;
      const labels=M.labelPlan(s);
      valid(s,labels);
      for(const label of labels){
        const title=nodes.find(n=>n.id===label.id).title;
        assert(label.text.includes(title.match(/\d{4}/)[0]));
        assert(label.text.match(/[a-z]{2}/i));
        assert(label.text.endsWith(title.match(/\+\d+$/)[0]));
      }
      assert.equal(new Set(labels.map(l=>l.text)).size,labels.length);
      assert(labels.every(l=>l.hub&&l.text.includes("+")));
      console.log(width,height,groups,labels.length,em,labels[0]?.text);
      if(labels.length<Math.ceil(groups*.8)) missed.push([width,height,labels.length,em]);
    }
  }
}
assert.deepEqual(missed,[]);
""",
}


@pytest.mark.parametrize("case", CASES)
def test_graph_detail(tmp_path: Path, case: str) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    stage_graph_modules(tmp_path)
    if case == "coverage":
        (tmp_path / "fixture.json").write_text(json.dumps(clique_graph(2200)), encoding="utf-8")
    script = tmp_path / "detail.mjs"
    script.write_text(SETUP + CASES[case], encoding="utf-8")
    run = subprocess.run(
        [node, script], cwd=tmp_path, capture_output=True, text=True, timeout=30,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    if run.stdout:
        print(run.stdout)
