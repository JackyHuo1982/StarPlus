"""Check the public examples without reading any private data."""
import json
from pathlib import Path
import sys
import zipfile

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
if len(sys.argv)>1:
    with zipfile.ZipFile(sys.argv[1]) as apk:
        assert not apk.testzip() and "family.bin" not in apk.namelist()
        assert apk.read("assets/legacy-points.json")==b"{}"
        assert json.loads(apk.read("assets/examples.json"))==s
        assert "1.1.0（9）" in apk.read("assets/app.js").decode()
        assert apk.read("assets/examples.json")==Path(sys.argv[2]).read_bytes()
print("PASS original examples, 9 subjects, 18 linked questions, 9 edges")
