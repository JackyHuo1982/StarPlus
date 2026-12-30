"""Freeze the reviewed binary set and produce the HomeEdition distribution inventory."""
from pathlib import Path
import hashlib
import json
import argparse
from datetime import datetime,timezone

ROOT=Path(__file__).resolve().parents[1]
CFG=json.loads((ROOT/"release/edition.json").read_bytes())
PREFIX="StarPlus-V"+CFG["version"]+"-HomeEdition-"
EXE,UPDATE,APK=[PREFIX+s for s in ("Installer-x64.exe","Update-x64.exe","Android.apk")]
SBOM="HomeEdition-SBOM.spdx.json"
NOTES="HomeEdition-ReleaseNotes.md"
SUMS="HomeEdition-SHA256SUMS.txt"
FILES=[EXE,UPDATE,APK,SBOM,NOTES]
REPO="JackyHuo1982/StarPlus-V1.1.0-HomeEdition-Installer"
URL="https://github.com/"+REPO
TAG=CFG["tag"]


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def save(path,obj):
    path.write_bytes((json.dumps(obj,ensure_ascii=False,indent=2)+"\n").encode())


def inventory():
    packages=[]
    relations=[]
    def add(name,version,license_id="NOASSERTION",source="NOASSERTION",digest=None):
        ref="SPDXRef-Package-"+str(len(packages))
        packages.append(dict(name=name,versionInfo=version,SPDXID=ref,downloadLocation=source,
            licenseConcluded="NOASSERTION",licenseDeclared=license_id,copyrightText="NOASSERTION",
            filesAnalyzed=False))
        if digest:packages[-1]["checksums"]=[{"algorithm":"SHA256","checksumValue":digest}]
        relations.append(dict(spdxElementId="SPDXRef-Package-0" if len(packages)>1 else "SPDXRef-DOCUMENT",
            relationshipType="CONTAINS" if len(packages)>1 else "DESCRIBES",relatedSpdxElement=ref))
    add("StarPlus HomeEdition",TAG,"Apache-2.0",URL+"/tree/"+TAG)
    add("StarPlus teaching catalog",CFG["catalog"],"CC-BY-NC-4.0 AND CC-BY-NC-SA-4.0",
        URL+"/tree/"+TAG+"/data",sha(ROOT/"data/manifest.json"))
    for component,version in [("CPython","3.13.2"),("PostgreSQL","16.9"),("pgvector","1.0.0")]:
        add(component,version)
    for line in (ROOT/"windows/runtime-inventory.txt").read_text().splitlines():
        if "==" in line:
            name,version=line.split("==")
            add(name,version,source="https://pypi.org/project/"+name+"/"+version+"/")
    js=json.loads((ROOT/"android/tools/package-lock.json").read_bytes())["packages"]
    for name,license_id in [("jsqr","Apache-2.0"),("katex","MIT"),("marked","MIT"),("dompurify","Apache-2.0")]:
        entry=js["node_modules/"+name]
        add(name,entry["version"],license_id,entry["resolved"])
    add("solver-poster","NOASSERTION","MIT")
    return dict(spdxVersion="SPDX-2.3",SPDXID="SPDXRef-DOCUMENT",dataLicense="CC0-1.0",
        name="StarPlus-"+TAG,documentNamespace=URL+"/sbom/"+TAG+"/"+sha(ROOT/"data/manifest.json"),
        creationInfo=dict(created=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                          creators=["Tool: StarPlus-edition-1"]),
        comment="Release component inventory, not a transitive binary scan. Teaching catalog checksum covers its manifest. Unknown licenses require review.",
        packages=packages,relationships=relations)


def freeze(folder):
    save(ROOT/"SBOM.spdx.json",inventory())
    for name,path in [(SBOM,"SBOM.spdx.json"),(NOTES,"release/ReleaseNotes.md")]:
        (folder/name).write_bytes((ROOT/path).read_bytes())
    digests={n:sha(folder/n) for n in FILES}
    (folder/SUMS).write_bytes("".join(f"{v}  {k}\n" for k,v in digests.items()).encode())
    save(ROOT/"release/checksums.json",{"tag":TAG,"sha256":{**digests,SUMS:sha(folder/SUMS)}})


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("folder",type=Path)
    freeze(parser.parse_args().folder)
