"""Offline checks. Optional --previous-apk points to the signed code 10 catalog APK."""
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import json
import argparse
import sys

root = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root.parent/"packaging"))
from examples import compile_examples

parser = argparse.ArgumentParser()
parser.add_argument("--previous-apk", type=Path)
args = parser.parse_args()
with TemporaryDirectory() as base:
    tmp = Path(base)
    examples = compile_examples()
    empty = {k:[] for k in examples}
    empty["extra"] = dict(nodes={}, points={}, difficulty={}, mistakes={}, papers=[], indexes=[])
    for name,source in (("empty",empty),("example",examples)):
        dest=tmp/name
        dest.mkdir()
        for k,v in source.items():
            (dest/k).write_bytes(json.dumps(v,ensure_ascii=False,separators=(",",":")).encode())
        for k in ("pv","qv"):
            (dest/k).write_bytes(b"")
    files = [root/"app"/(f+".java") for f in ("StreamState","Provider","CatalogUpgrade","VectorRows")]
    subprocess.run(["javac","-encoding","UTF-8","-d",tmp,*files,root/"tests/HomeEditionTest.java"],check=True)
    argv = [args.previous_apk.resolve()] if args.previous_apk else []
    subprocess.run(["java","-ea","-cp",tmp,"cn.starplus.tutor.HomeEditionTest",*argv],cwd=tmp,check=True)
    assert len(json.loads((tmp/"live/bank").read_bytes()))==19

js=(root/"app/assets/app.js").read_text("utf8")
partial=js[js.index("async function getPoints("):js.index("return evidence",js.index("async function getPoints("))] + "return evidence\n}"
scenario = """
const assert=require("node:assert/strict");
const ticket=7,current={},own=[],log={note(){},log:{status:'running'}};
const tags={};
let releaseBank, resolveSearch, pointReady;
const ui=new Promise(resolve=>{pointReady=resolve});
const $=()=>tags;
function pointTags(r){pointReady();return r.points.join(',')}
function alignPoints(){}
const parse=JSON.parse;
async function ref(key){
 if(key==='bank')return new Promise(resolve=>{releaseBank=resolve});
 return [['P','math','primary','factor']];
}
const result={points:[['P',1]],related:[['Q',1]],baseActive:true};
const Solver={
 tracked(log,role,req,onpart){
  queueMicrotask(()=>onpart(JSON.stringify({points:result.points,baseActive:true})));
  return new Promise(resolve=>{resolveSearch=resolve})
 },
 async ranked(m,hits,data){return data.map(row=>({row}))},
 references(p,q){return [p.length,q.length]}
};
(async()=>{
 let finished=false;
 const running=getPoints({stem_md:'a'},ticket,current,log).then(value=>{finished=true;return value});
 const alarm=setTimeout(()=>{throw new Error('point card blocked on question scan')},2000);
 await ui;
 assert.equal(tags.innerHTML,'factor');
 assert.equal(finished,false);
 resolveSearch(JSON.stringify(result));releaseBank([['Q','math','primary','related']]);
 assert.deepEqual(await running,[1,1]);
 assert.deepEqual(current.related,['Q']);
 clearTimeout(alarm);
 console.log("PASS early point card before related questions finish");
})().catch(e=>{console.error(e);process.exit(1)});
"""
subprocess.run(["node","-"],input=(partial+scenario).encode(),check=True)
