"""Exercise signed release APKs on an initially empty, disposable emulator only."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import time
import xml.etree.ElementTree as ET
from zipfile import ZipFile

pkg = "cn.starplus.tutor"
root = Path(__file__).resolve().parents[2]
edition = json.loads((root / "release/edition.json").read_bytes())
parser = argparse.ArgumentParser()
parser.add_argument("current", type=Path)
parser.add_argument("previous", type=Path)
parser.add_argument("--out", type=Path, required=True)
parser.add_argument("--serial", required=True)
args = parser.parse_args()
if not re.fullmatch(r"emulator-[0-9]+", args.serial):
    raise SystemExit("Expected a disposable emulator")
args.out.mkdir(exist_ok=True, parents=True)
if sha256(args.previous.read_bytes()).hexdigest() != edition["previous_apk"]:
    raise SystemExit("Unexpected upgrade base")
with ZipFile(args.current) as z:
    first = json.loads(z.read("assets/catalog/bank"))[0][3].splitlines()[0][:8]
    version = edition["catalog"]
    assert ("release="+version+"\n").encode() in z.read("assets/catalog.properties")
    assert z.read("assets/StarPlus.LICENSE").replace(b"\r\n", b"\n") == (root / "LICENSE").read_bytes().replace(b"\r\n", b"\n")
    assert z.read("assets/catalog/NOTICE.txt") == (root / "data/NOTICE.txt").read_bytes()
    assert len([k for k in z.namelist() if k.endswith(".woff2")]) == 20


def adb(*cmd, timeout=100):
    for attempt in range(3):
        result=subprocess.run(["adb", "-s", args.serial, *cmd], capture_output=True, timeout=timeout)
        if not result.returncode:
            return result.stdout
        if attempt<2 and b"cannot connect to daemon" in result.stderr:
            subprocess.run(["adb","start-server"],timeout=60)
            time.sleep(3)
            continue
        raise RuntimeError((cmd[0],result.stderr[-300:],result.stdout[:140]))


def shell(*cmd):
    return adb("shell", *cmd).decode("utf-8", "replace").strip()


def capture(name):
    png=adb("exec-out", "screencap", "-p")
    if not png.startswith(b"\x89PNG") or len(png)<10000:
        raise RuntimeError("No valid screenshot")
    (args.out / (name+".png")).write_bytes(png)


def launch(name):
    shell("am", "force-stop", pkg)
    result = shell("am", "start", "-W", "-n", pkg+"/.Main")
    assert "Status: ok" in result, result
    time.sleep(11)
    find("拍照辅导", tries=14)
    capture(name+"-home")


def find(label, *, click=False, scroll=False, tries=7):
    last=[]
    for i in range(tries):
        tmp="/sdcard/starplus-ci.xml"
        try:
            shell("rm", "-f", tmp)
            shell("uiautomator", "dump", tmp)
            tree=ET.fromstring(adb("exec-out","cat",tmp))
        except (ET.ParseError, RuntimeError):
            time.sleep(1)
            continue
        last=[]
        for node in tree.iter("node"):
            if node.get("package")!=pkg:
                continue
            value=node.get("text") or node.get("content-desc") or ""
            if not value:
                continue
            left,top,right,bottom = map(int, re.findall(r"-?\d+", node.get("bounds")))
            if top>=bottom or left>=right:
                continue
            last.append(value)
            if label in value and (label!='浏览公共题库' or label==value.strip()):
                if click:
                    print("Tap",label,left,top,right,bottom,flush=True)
                    time.sleep(.8)
                    shell("input","tap",str((left+right)//2),str((top+bottom)//2))
                    time.sleep(.65)
                return value
        if scroll and len(last)>2:
            shell("input","swipe",str(w//2),str(h*3//4),str(w//2),str(h//4),"380")
        time.sleep(.45)
    raise AssertionError((label,last[:12]))


def install(apk):
    result = adb("install","-r",str(apk)).decode()
    if "Success" not in result:
        raise RuntimeError(result)
    if apk==args.current:
        assert "versionCode="+str(edition["android_code"])+" " in shell("dumpsys","package",pkg)


def question(name, mode):
    for attempt in range(3):
        find("浏览公共题库", click=True,scroll=True)
        try:
            entry=find(first,tries=4)
            break
        except AssertionError:
            if attempt==2: raise
    if mode!="before":
        assert "选择题" in entry, entry
    capture(name+"-bank")
    find(first,click=True)
    find("题目演练")
    capture(name+"-question")
    if mode=="before":
        find("斩获此题",scroll=True,click=True)
        time.sleep(1)
    if mode=="after":
        find("已斩获",scroll=True)
        capture(name+"-retained")


if shell("getprop", "ro.kernel.qemu")!="1":
    raise SystemExit("Unexpected device")
if shell("pm","list","packages",pkg):
    raise SystemExit("Use a fresh AVD. Existing installations are never reset.")
w,h=map(int,re.findall(r"(\d+)x(\d+)",shell("wm","size"))[-1])
shell("cmd", "connectivity", "airplane-mode", "enable")
shell("input","keyevent","82")
try:
    install(args.previous)
    launch("prior")
    question("prior","before")
    install(args.current)
    launch("upgrade")
    question("upgrade","after")
    launch("restarted")
    print("PASS signed APK upgrade, learned-state retention and restart",flush=True)
    # Only this test's installation on a verified, previously empty emulator.
    assert b"Success" in adb("uninstall",pkg)
    install(args.current)
    launch("fresh")
    question("fresh","new")
    launch("clean-restart")
    find("我的辅导",click=True)
    find(version)
    find("教师语音",scroll=True)
    find("开源组件许可",scroll=True,click=True)
    find("教学数据署名与许可",scroll=True)
    find("Apache-2.0",click=True)
    find("Apache License",scroll=True)
    capture("license")
    print("PASS new installation, public bank, release metadata, teacher audio settings and license",flush=True)
except Exception:
    capture("failure")
    raise
