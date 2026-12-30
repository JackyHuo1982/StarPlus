"""Check a private draft against the tested commit. Never publishes on its own."""
import json
import subprocess
from edition import ROOT, REPO, TAG
from verify_release import gh, check


def require_run(sha,workflow,jobs):
    runs=json.loads(gh("run","list","--workflow",workflow,"--commit",sha,"-R",REPO,
                       "--limit","1","--json","databaseId,conclusion,headSha"))
    check(runs and runs[0]["headSha"]==sha and runs[0]["conclusion"]=="success",workflow)
    result=json.loads(gh("run","view",str(runs[0]["databaseId"]),"-R",REPO,"--json","jobs,url"))
    check(all(any(j["name"]==name and j["conclusion"]=="success" for j in result["jobs"]) for name in jobs),
          "missing or skipped test job")
    print(result["url"])


if __name__=="__main__":
    import argparse,sys
    parser=argparse.ArgumentParser()
    parser.add_argument("--local",required=True)
    args=parser.parse_args()
    sha=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT).decode().strip()
    check(not subprocess.check_output(["git","status","--porcelain"],cwd=ROOT),"Uncommitted changes")
    require_run(sha,"docs.yml",["docs","windows"])
    require_run(sha,"release.yml",["windows-install","android-install"])
    subprocess.run([sys.executable,"-B",str(ROOT/"scripts/verify_release.py"),"--draft","--local",args.local],check=True)
    print("Ready for review",TAG,sha)
