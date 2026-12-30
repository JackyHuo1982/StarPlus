"""Synthetic loopback test called exclusively by windows_pg.py on a fresh cluster."""
import json
import struct
import subprocess
import urllib.error
import urllib.request
import uuid
import zlib


def run(url, data_root, pg_port):
    assert url.startswith("http://127.0.0.1:") and data_root.name.startswith("starplus-test-")
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def request(path, status=200, body=None, method=None, mime="application/json"):
        if isinstance(body, dict):
            body = json.dumps(body).encode()
        req = urllib.request.Request(url + path, data=body, method=method, headers={"Content-Type": mime})
        try:
            response = client.open(req, timeout=40)
        except urllib.error.HTTPError as e:
            response = e
        with response:
            raw = response.read()
            assert response.status in (status if isinstance(status, tuple) else (status,)), (path, response.status, raw[:180])
            return raw

    assert json.loads(request("/healthz"))["mock_mode"]
    request("/")
    request("/admin")
    request("/api/admin/speech", (401, 403))
    for endpoint in ("/api/options", "/api/v2/speech/config"):
        config = json.loads(request(endpoint))
        assert "api_key_encrypted" not in str(config)
    print("PASS UI, options, speech and admin boundary", flush=True)

    def chunk(tag, payload):
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", zlib.crc32(tag + payload))

    def upload(data, status):
        body = b'--test\r\nContent-Disposition: form-data; name="file"; filename="test.png"\r\nContent-Type: image/png\r\n\r\n' + data + b'\r\n--test--\r\n'
        return request("/api/v2/assets", status, body, mime="multipart/form-data; boundary=test")

    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 512, 256, 8, 0, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress((b"\0" + b"\xff"*512)*256)) + chunk(b"IEND", b""))
    upload(b"not an image", (400, 415, 422))
    asset = json.loads(upload(png, 201))["asset_id"]
    path = "/api/v2/assets/" + asset
    assert request(path)
    for suffix, args in [("", {"asset_id":asset}), ("text/", {"stem_md":"求12和18的最大公因数。","action":"text_re_solve"})]:
        body = dict(args, request_id=str(uuid.uuid4()))
        stream = request("/api/v2/solve/" + suffix + "stream", body=body).decode()
        events = [s[6:].strip() for s in stream.splitlines() if s.startswith("event:")]
        print("SSE", suffix or "photo", sorted(set(events)), flush=True)
        assert events.count("solve_done")==1 and events[-1]=="solve_done"
        assert {"perception_done","exam_points_ready","llm_chunk"} <= set(events)
        assert events and "completed" in stream and "error" not in events, stream[-380:]
    assert json.loads(request(path, method="DELETE"))["deleted"]
    request(path, (404,410))
    print("PASS synthetic asset, mock photo and text streams, deletion", flush=True)


    # Never run fault injection against an existing cluster.
    import starplus_launcher as launcher
    assert launcher.PG_DATA_DIR.resolve() == (data_root / "pgdata").resolve()

    def sql(query):
        return subprocess.check_output([launcher.PG_BIN_DIR/"psql.exe", "-XAt", "-h", "127.0.0.1",
            "-U","starplus","-p",str(pg_port),"-d","starplus","-v","ON_ERROR_STOP=1","-c",query]).decode().strip()

    from pathlib import Path
    assert Path(sql("SHOW data_directory")).samefile(launcher.PG_DATA_DIR)
    sql("ALTER TABLE learning_notes RENAME TO test_hidden_notes")
    try:
        unhealthy = json.loads(request("/healthz"))
        assert unhealthy["connection_ok"] and not unhealthy["schema_ok"] and not unhealthy["db_ok"]
        assert unhealthy["status"] == "error"
    finally:
        sql("ALTER TABLE test_hidden_notes RENAME TO learning_notes")
    assert json.loads(request("/healthz"))["db_ok"]
    print("PASS missing schema reported despite successful connection, then recovered")
