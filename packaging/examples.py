"""Compile only reviewed original exercises. No network, credentials or user data."""
from pathlib import Path
import json
import sys
import uuid


def compile_examples():
    output = {k: [] for k in ("bank", "nodes", "points", "edges", "links", "map")}
    extra = dict(difficulty={}, points={}, nodes={}, mistakes={}, papers=[], indexes=[])
    seen = set()
    previous = {}
    for line in Path(__file__).with_suffix(".txt").read_text("utf-8-sig").splitlines():
        subject, grade, typ, name, definition, stem, answer, steps, pitfall, tip = line.split("|")
        if stem in seen or not all(line.split("|")):
            raise ValueError("Duplicate or incomplete exercise")
        seen.add(stem)
        q, p, n = [str(uuid.uuid5(uuid.NAMESPACE_URL, "starplus/home/" + key + "/" + stem))
                   for key in ("question", "point", "node")]
        output["bank"].append([q, subject, grade, stem, answer, steps, typ])
        output["points"].append([p, subject, grade, name, definition, [pitfall], [tip]])
        output["nodes"].append([n, name, subject, grade])
        output["links"].append([q, p])
        output["map"].append([p, n])
        if subject in previous:
            rel = "PREREQUISITE" if subject in {"geography","history","chemistry","physics"} else "RELATED"
            output["edges"].append([previous[subject], n, rel])
        previous[subject] = n
        extra["difficulty"][q] = 1 if grade == "primary" else 2
        extra["points"][p] = dict(code="EX-"+p, hint=pitfall)
        extra["nodes"][n] = dict(code="KN-"+n, type="concept", books=[])
    assert len(previous) == 9 and len(seen) == 18
    return dict(output, extra=extra)


if __name__ == "__main__":
    Path(sys.argv[1]).write_bytes(json.dumps(compile_examples(),ensure_ascii=False,indent=2).encode())
