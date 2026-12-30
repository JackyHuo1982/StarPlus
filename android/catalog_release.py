"""Bind the exact nine public payloads to the current standalone teaching edition."""
from pathlib import Path
from hashlib import sha256
import json
import sys


def metadata(folder, edition):
    files = "bank points nodes map links edges extra pv qv".split()
    digests = {name:sha256((folder/name).read_bytes()).digest() for name in files}
    digest = sha256(b"".join(digests.values())).hexdigest()
    vectors = sha256(digests["pv"]+digests["qv"]).hexdigest()
    return f"release={edition['catalog']}\ndigest={digest}\nvectors={vectors}\n"


if __name__ == "__main__":
    edition = json.loads((Path(__file__).resolve().parents[1]/"release/edition.json").read_bytes())
    Path(sys.argv[2]).write_bytes(metadata(Path(sys.argv[1]),edition).encode("ascii"))
