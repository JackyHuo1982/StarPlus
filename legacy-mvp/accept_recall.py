"""Opt-in 35-photo acceptance on the installed desktop app. Never copy source images."""
import argparse, asyncio, hashlib, json, time
from pathlib import Path
from playwright.async_api import async_playwright

async def run(folder,out,workers,only=None,formulas=False):
    files=sorted(folder.glob("*.png"))
    manifest={int(f.stem.split("_")[-2]):f for f in files}
    assert len(files)==len(manifest)==35 and set(manifest)==set(range(252,289))-{284,285}
    if only:
        manifest={n:manifest[n] for n in only}
    out.mkdir(parents=True,exist_ok=True)
    gate=asyncio.Semaphore(workers)
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(channel="msedge",headless=True,chromium_sandbox=True)
        async def check(n,f):
            path=out/f"{n}.json"
            digest=hashlib.sha256(f.read_bytes()).hexdigest()
            if path.exists():
                assert json.loads(path.read_text("utf8"))["sha256"]==digest
                return
            async with gate:
                row=dict(n=n,sha256=digest,errors=[])
                page=await browser.new_page(viewport=dict(width=1280,height=900))
                page.set_default_timeout(15000)
                page.on("pageerror",lambda err:row["errors"].append(type(err).__name__))
                start=time.monotonic()
                try:
                    await page.goto("http://127.0.0.1:8765/")
                    await page.locator("#photo").wait_for(state="attached")
                    async with page.expect_response("**/api/v2/solve/stream",timeout=35000) as pending:
                        await page.set_input_files("#photo",f)
                    response=await pending.value
                    data=response.request.post_data_json
                    row["image_only"]=bool(data.get("image")) and not any(data.get(k) for k in ("subject","grade","question_id","attempt","stem"))
                    row["http"]=response.status
                    raw=await asyncio.wait_for(response.text(),175)
                    for line in raw.splitlines():
                        if line.startswith("event: "):event=line[7:]
                        elif line.startswith("data: "):
                            value=json.loads(line[6:])
                            if event=="solve_started":
                                row["sid"]=value["solve_id"]
                            elif event=="perception_done":
                                row.update({k:value.get(k) for k in ("subject","school_stage","has_diagram","question_type")})
                            elif event=="exam_points_ready":
                                row["points"]=[(p["code"],p["name"]) for p in value]
                            elif event=="solve_done":
                                row.update({k:v for k,v in value.items() if k not in ("method","solve_id")})
                    if row.get("status")=="solved":
                        await page.wait_for_selector("#finalAnswer")
                        row["four_parts"]=all([bool((await page.locator("#"+k).inner_text()).strip()) for k in ("idea","steps","finalAnswer","pitfalls")])
                    await page.wait_for_timeout(250)
                    row["shown"]=await page.locator("#points .point h3").all_inner_texts()
                    row["match"]=row["shown"]==[x[1] for x in row.get("points",[])]
                    row["empty_notice"]=await page.locator("#pointStatus").is_visible()
                    if formulas and row.get("four_parts"):
                        from formula_audit import audit
                        row["render"]=await audit(page)
                except Exception as e:
                    row["errors"].append(type(e).__name__+" "+str(e).splitlines()[0][:100])
                finally:
                    row["seconds"]=round(time.monotonic()-start,2)
                    path.write_text(json.dumps(row,ensure_ascii=False,indent=2),"utf8")
                    print(n,row.get("status"),row.get("retrieval_status"),row.get("retrieval_source"),row.get("embedding_ms"),[x[1] for x in row.get("points",[])],row["errors"],flush=True)
                    await page.close()
        await asyncio.gather(*(check(n,f) for n,f in manifest.items()))
        await browser.close()

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--photos",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--workers",type=int,choices=range(1,6),default=3)
    parser.add_argument("--only",type=int,nargs="+",help="Retest a subset; use a fresh output folder")
    parser.add_argument("--live",action="store_true",required=True,help="Use active paid providers on loopback")
    parser.add_argument("--formulas",action="store_true",help="Audit desktop and mobile math after the final event")
    args=parser.parse_args()
    asyncio.run(run(args.photos,args.out,args.workers,args.only,args.formulas))
