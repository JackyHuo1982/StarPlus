"""Enforce release identity without rewriting historical snapshot versions."""
from pathlib import Path
import re
import xml.etree.ElementTree as ET

v = Path("VERSION").read_text().strip()
assert re.fullmatch(r"\d+\.\d+\.\d+",v)
assert Path("windows/bundle/VERSION").read_text().strip() == v
ns = "{http://schemas.android.com/apk/res/android}"
a = ET.parse("android/app/AndroidManifest.xml").getroot()
assert a.get(ns+"versionName") == v and int(a.get(ns+"versionCode")) > 7
for name in ("README.md","README_EN.md","site/.vitepress/theme/Home.vue","site/public/banner.svg"):
    assert Path(name).read_text("utf8").count(v) >= 2, name
for name in ("windows/mobile.iss","windows/update13.iss","packaging/clean.iss"):
    assert "AppVersion={#ReleaseVersion}" in Path(name).read_text("utf-8-sig")
print("Version verified", v)
