"""Check the public examples without reading any private data."""
import json
from pathlib import Path
import sys
import zipfile
import re

root = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/"packaging"))
from examples import compile_examples

s = compile_examples()
assert set(s)=={"bank","points","nodes","edges","links","map","extra"}
assert set(s["extra"])=={"difficulty","points","nodes","mistakes","papers","indexes"}
assert not any(s["extra"][key] for key in ("mistakes","papers","indexes"))
for key in ("bank","points","nodes"):
    assert len({row[0] for row in s[key]})==len(s[key])==18
ids=lambda key:{row[0] for row in s[key]}
assert set(map(tuple,s["links"]))==set(zip([x[0] for x in s["bank"]],[x[0] for x in s["points"]]))
assert set(map(tuple,s["map"]))==set(zip([x[0] for x in s["points"]],[x[0] for x in s["nodes"]]))
assert len(s["edges"])==9 and {x for row in s["edges"] for x in row[:2]}==ids("nodes")
assert all(q[3] and q[4] and q[5] for q in s["bank"])
assert not any(key in json.dumps(s) for key in ("api_key","admin_code","model_configs","https://"))
import catalog
from tempfile import TemporaryDirectory

catalog.validate()
if len(sys.argv)>1:
    with TemporaryDirectory() as tmp, zipfile.ZipFile(sys.argv[1]) as apk:
        dest = Path(tmp)/"catalog"
        catalog.stage(dest,True)
        assert not apk.testzip() and not any(n.endswith(("family.bin","examples.json",".spx")) for n in apk.namelist())
        assert apk.read("assets/legacy-points.json")==b"{}"
        assert apk.read("assets/StarPlus.LICENSE").replace(b"\r\n",b"\n")==(root/"LICENSE").read_bytes().replace(b"\r\n",b"\n")
        edition=json.loads((root/"release/edition.json").read_bytes())
        assert f"{edition['version']}（{edition['android_code']}）" in apk.read("assets/app.js").decode()
        assert all("\\" not in item.orig_filename for item in apk.infolist())
        entries=[item.orig_filename for item in apk.infolist()]
        assert len(entries)==len(set(entries))
        fonts=set(re.findall(r"url\((fonts/[^)]+\.woff2)\)",apk.read("assets/katex.min.css").decode()))
        assert len(fonts)==20
        for font in fonts:
            assert "assets/"+font in entries
            assert apk.read("assets/"+font)==(root/"android/app/assets"/font).read_bytes()
        expected = set(catalog.COMMON+["pv","qv","NOTICE.txt"])
        assert {n.split("/")[-1] for n in apk.namelist() if n.startswith("assets/catalog/") and not n.endswith("/")}==expected
        for file in dest.iterdir():
            assert file.read_bytes()==(Path(sys.argv[2])/file.name).read_bytes(),file.name
            if file.name in expected:
                assert apk.read("assets/catalog/"+file.name)==file.read_bytes(),file.name
        print("PASS APK and Windows snapshot match")
