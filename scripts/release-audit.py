"""Read-only review of Git's index. No network, working files, secrets or databases."""
import argparse
from collections import Counter
from pathlib import Path, PurePosixPath
import hashlib
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PRIVATE_PATHS = {
    "pgdata", "profile13", "starplusandroidprivate", "recovery-key",
    "family-key-import.pending", "h5_devices.json", "family.bin",
    "admin_code.local.txt", "sign.password", "家庭导入密码.txt", "media",
    "runtime_state.json", "pgpass.conf", ".env", "keys.enc",
}
DENY_SUFFIXES = {
    ".key", ".p12", ".pfx", ".jks", ".spx", ".apk", ".aab", ".exe",
    ".dump", ".sqlite", ".sqlite3", ".db", ".aes", ".bundle", ".log",
    ".password", ".zip", ".bak", ".sql.gz", ".tar", ".7z", ".keystore",
}
PATTERNS = {
    "private-key": rb"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----",
    "known-token": rb"(?:\bgh[pours]_[a-zA-Z0-9]{25,}|\bgithub_pat_[a-zA-Z0-9_]{30,}|\bsk-[a-zA-Z0-9_-]{20,}|\bAKIA[A-Z0-9]{16})",
    "assigned-secret": rb"""(?i)(?:api[_-]?key|admin[_-]?code|starplus_secret_key|authorization|access[_-]?token|api_key_encrypted)["']?\s*[:=]\s*["']?(?:bearer\s+)?[A-Z0-9_./+=:-]{24,}""",
    "local-cipher": rb"(?:dpapi:v1:|fernet:v1:)[A-Za-z0-9_+/=-]{24,}",
    "db-credential": rb"postgres(?:ql)?(?:\+\w+)?://[^/:\s]+:[a-zA-Z0-9@_./+=-]{16,}@",
}
CANDIDATE_BLOCKS = {
    "windows/mobile.iss": "private Windows profile installer",
    "windows/update13.iss": "family updater",
    "android/bundle_family.py": "family payload bundler",
    "android/build.ps1": "family signing workflow",
    "android/app/assets/legacy-points.json": "knowledge identifiers review",
    "android/app/assets/intro.mp3": "sound provenance review",
    "windows/bundle/assets/welcome.wav": "sound provenance review",
}
RULES = {k: re.compile(v) for k,v in PATTERNS.items()}


def inspect(name, data):
    path = PurePosixPath(name.lower())
    reasons = set()
    if (set(path.parts) & PRIVATE_PATHS or any(path.name.endswith(s) for s in DENY_SUFFIXES)
            or (path.name.startswith(".env.") and path.name != ".env.example")):
        reasons.add("private-path")
    if data.startswith((b"PGDMP", b"SQLite format 3\x00", b"SPX2", b"PK\x03\x04", b"MZ")):
        reasons.add("private-format")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        data = data.decode("utf-16", errors="replace").encode()
    if b"\x00" not in data[:8192]:
        for rule, pattern in RULES.items():
            if pattern.search(data):
                reasons.add(rule)
    return reasons


def self_test():
    cases = [
        ("folder/.ENV.local", b"", "private-path"),
        ("payload", b"PGDMP", "private-format"),
        ("src/sample", b"sk-" + b"1"*27, "known-token"),
        ("config", ("api_key=" + "Z"*28).encode("utf-16"), "assigned-secret"),
        ("key", b"-----BEGIN " + b"PRIVATE KEY-----", "private-key"),
        ("log", b"dpapi:v1:" + b"x"*44, "local-cipher"),
        ("uri", b"postgresql://test:" + b"x"*20 + b"@host", "db-credential"),
    ]
    for name, data, expected in cases:
        if expected not in inspect(name, data):
            raise RuntimeError("missed " + expected)
    if inspect(".env.example", b"API_KEY="):
        raise RuntimeError("empty example")
    print("PASS: 8 synthetic scanner cases")


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, stderr=subprocess.DEVNULL)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--public", action="store_true", help="apply extra publication blockers")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return 0
    files = {}
    for line in git("ls-files","--stage","-z").split(b"\x00"):
        if not line:
            continue
        desc, raw = line.split(b"\t",1)
        mode, oid, stage = desc.split()
        if stage != b"0" or mode not in (b"100644", b"100755"):
            raise ValueError("unmerged or non-regular entry")
        files[raw.decode("utf-8")] = oid
    if not files:
        raise ValueError("empty index")
    expected = "8486a10c4393cee1c25392769ddd3b2d6c242d6ec7928e1414efff7dfb2f07ef"
    if "LICENSE" not in files or hashlib.sha256(git("show", ":LICENSE").replace(b"\r\n", b"\n")).hexdigest() != expected:
        print("BLOCK: missing or altered GNU AGPL v3 text")
        return 1
    for doc in ["LICENSING.md", "README.md", "README_EN.md"]:
        if doc not in files or b"AGPL-3.0-only" not in git("show", ":" + doc):
            print("BLOCK: missing version-3-only notice", doc)
            return 1
    print("PASS: GNU AGPL-3.0-only license text and notices")
    counts = Counter()
    # One binary Git subprocess, no checkout, no content filters.
    with subprocess.Popen(["git","cat-file","--batch"],cwd=ROOT,stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as proc:
        for path, oid in files.items():
            proc.stdin.write(oid+b"\n")
            proc.stdin.flush()
            header = proc.stdout.readline().split()
            if len(header)!=3 or header[:2] != [oid,b"blob"]:
                raise ValueError("object unavailable")
            size = int(header[2])
            if size > 32*1024*1024:
                proc.kill()
                raise ValueError("unexpected large blob")
            body = proc.stdout.read(size)
            if len(body)!=size or proc.stdout.read(1)!=b"\n":
                raise ValueError("truncated object")
            for reason in sorted(inspect(path,body)):
                # Only the exact d9907a5 development template has the two
                # reviewed local DSNs. A changed blob must be re-examined.
                if (reason == "db-credential"
                    and path == "windows/bundle/app/apps/api/app/core/config.py"
                    and oid == b"0a1b93779348252394d996c2ce6b7bc53fd0ea88"):
                    print("REVIEWED: localhost development defaults in frozen config")
                    continue
                # No contents, credential fragments or raw user-controlled filenames.
                print("BLOCK", reason, "path-id", hashlib.sha256(path.encode()).hexdigest()[:12])
                counts[reason] += 1
        proc.stdin.close()
        if proc.wait():
            raise ValueError("read error")
    print("Scanned index files", len(files), "findings", sum(counts.values()))
    if counts:
        return 1
    if args.public:
        for name, reason in CANDIDATE_BLOCKS.items():
            if name in files:
                print("HOLD:", reason)
        print("HOLD: private phase. Independent approval, history and artifact checks required.")
        return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.CalledProcessError, RuntimeError) as exc:
        print("Audit incomplete", type(exc).__name__, file=sys.stderr)
        sys.exit(3)
