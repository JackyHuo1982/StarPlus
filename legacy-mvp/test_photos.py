"""Optional private pack verification, no installed app or external model required."""
import argparse,os,tempfile,threading,time
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
import uvicorn
from photo_pack import import_rows,load


def exercise(url,spec,rows):
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel="msedge",headless=True,chromium_sandbox=True)
        page=browser.new_page(viewport={"width":390,"height":844})
        page.set_default_timeout(5000)
        errors=[]
        solves=[]
        page.on("pageerror",lambda e: errors.append(str(e)))
        def inspect_request(r):
            if r.method=="POST" and r.url==url+"/api/v2/solve/stream":
                solves.append(r.post_data_json)
            elif r.url.startswith("http") and (not r.url.startswith(url+"/") or r.method!="GET"):
                errors.append(r.url)
        page.on("request",inspect_request)
        page.goto(url)
        get=page.locator
        checked=0
        for row in rows:
            with page.expect_response(url+"/api/photo-index"):
                page.set_input_files("#photo",dict(name="same.png",mimeType="image/png",buffer=row["raw"]))
            if row["id"] in spec["drafts"]:
                expect(get("#usePhotoMatch")).to_be_hidden()
                expect(get("#home")).to_be_visible()
                get("#removePhoto").click()
                assert len(solves)==checked
                continue
            # Exact matches go straight to a full solution without a second click or an image upload.
            expect(get("#practice")).to_be_visible()
            expect(get("#finalAnswer")).to_be_visible()
            checked+=1
            assert len(solves)==checked,row["id"]
            payload=solves[-1]
            assert payload["action"]=="solve" and payload["question_id"] and not payload.get("attempt")
            assert not any(payload.get(key) for key in ("image","asset_id","vision_id","model_id","diagram_id","embedding_id"))
            assert not get("#answer,#submit,#hint,#again").count()
            for field in ("#idea","#steps > li","#finalAnswer","#pitfalls > li"):
                assert get(field).first.inner_text().strip(),(row["id"],field)
            if "$" in row["answer"]:
                expect(get("#finalAnswer .katex").first).to_be_visible()
            else:
                expect(get("#finalAnswer")).to_contain_text(row["answer"].strip())
            assert get("#stem").input_value().strip()==row["stem"].strip()
            assert get("#subject").input_value()==row["subject"]
            assert int(get("#grade").input_value())==row["grade"]
            assert page.evaluate("document.documentElement.scrollWidth")<=390,row["id"]
            get("#back").click()
            expect(get("#preview")).to_be_visible()
            get("#clear").click()
        assert checked==len(rows)-len(spec["drafts"])
        example=next(r for r in rows if r["id"] not in spec["drafts"])
        get("#reviewFirst").click()
        page.set_input_files("#photo",dict(name="review.png",mimeType="image/png",buffer=example["raw"]))
        get("#usePhotoMatch").click()
        expect(get("#usePhotoMatch")).to_be_hidden()
        expect(get("#preview")).to_be_visible()
        assert get("#stem").input_value().strip()==example["stem"].strip()
        assert len(solves)==checked
        assert not errors,errors
        print("Mobile original photo match PASS",len(rows),"images,",checked,"automatic solutions, no uploads")
        browser.close()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("pack",type=Path)
    p.add_argument("photos",type=Path)
    args=p.parse_args()
    spec,rows=load(args.pack,args.photos)
    with tempfile.TemporaryDirectory() as tmp:
        for key in list(os.environ):
            if key.startswith("STARPLUS_") or key=="REDIS_URL":
                del os.environ[key]
        os.environ["STARPLUS_TEST_SQLITE"]="1"
        os.environ["STARPLUS_DATA"]=tmp
        import_rows(spec,rows,verify_hints=True)
        from server import app
        server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=0,log_level="error"))
        thread=threading.Thread(target=server.run,daemon=True)
        thread.start()
        try:
            for _ in range(200):
                if server.started:break
                time.sleep(.05)
            exercise("http://127.0.0.1:"+str(server.servers[0].sockets[0].getsockname()[1]),spec,rows)
        finally:
            server.should_exit=True
            thread.join(10)

if __name__=="__main__":
    main()
