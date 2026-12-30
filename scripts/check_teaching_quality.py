"""Audit the public catalog offline. Optional --kg-dir verifies four K12-KGraph source files."""
import argparse
from collections import Counter, defaultdict, deque
import hashlib
import json
from pathlib import Path
import re


def check(value, message):
    if not value:
        raise ValueError(message)


def check_draw_condition(stem, uid):
    """Flag explicit presence and zero possibility for the same item in a first draw."""
    match = re.search(r"有([\u4e00-\u9fff]{1,6})(?:和|与)([\u4e00-\u9fff]{1,6})[，。]", stem)
    if not match:
        return
    tail = stem[match.end():]
    if re.search(r"取走|拿走|放回|依次|第二次|第[二三四五]轮", tail):
        return
    for item in match.groups():
        check(not re.search(r"(?:不可能|绝不可能)(?:摸|抽|拿|取)到" + re.escape(item), tail),
              "Presence conflicts with impossibility " + uid)


def verify(directory, kg_dir=None):
    def load(name):
        return json.loads((directory / (name + ".json")).read_bytes())

    evidence = load("quality-evidence")
    extra = load("extra")
    nodes = {v[0]: v for v in load("nodes")}
    bank = {v[0]: v for v in load("bank")}
    points = {v[0]: v for v in load("points")}
    links = load("links")
    primary = dict(reversed(links))
    secondary = {tuple(v) for v in evidence["secondary"]}
    check({(q, p) for q, p in links if p != primary[q]} == secondary,
          "Secondary evidence differs from additional teaching links")
    for q, p in secondary:
        check(points[p][3] in bank[q][5], "Missing concept in solution " + q)
        check(points[p][1:3] == bank[q][1:3], "Out of scope point " + q)
    for q, _, _, stem, answer, solution, kind in bank.values():
        check(all(field.strip() for field in (stem, answer, solution)), "Empty field " + q)
        if kind == "choice":
            options = re.findall(r"(?m)^- \*\*([A-Z])\.\*\* ([^\n]+)", stem)
            check(len(options) >= 2 and len(dict(options)) == len(options) and
                  len({v.strip() for _, v in options}) == len(options) and answer in dict(options),
                  "Invalid choice structure " + q)
        if kind != "choice":
            check_draw_condition(stem, q)
    details = {v[0]: v for v in load("detail")}
    for q in evidence["corrected"]:
        _, subject, grade, stem, *_ = bank[q]
        digest = hashlib.sha256(f"{subject}|{grade}|{stem}".encode()).hexdigest()
        check(details[q][1:] == [stem, digest], "Incorrect edited metadata " + q)

    sources = {}
    appearances = set()
    if kg_dir is not None:
        for name, digest in evidence["source"].items():
            check(name in {"math.json", "physics.json", "biology.json", "chemistry.json"},
                  "Unexpected source name")
            raw = (kg_dir / name).read_bytes()
            check(hashlib.sha256(raw).hexdigest() == digest, "Unreviewed source " + name)
            data = json.loads(raw)
            sources.update((v["id"], v) for v in data["nodes"])
            appearances.update((v["source"], v["target"]) for v in data["edges"]
                               if v["type"] == "appears_in")

    catalog = load("textbooks")
    books = {v[0]: v for v in catalog["books"]}
    indexed = {}
    for key, book in evidence["books"].items():
        raw = json.dumps(book, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        row = books[key]
        check(hashlib.sha256(raw.encode()).hexdigest() == row[1], "Directory digest " + key)
        check(row[8] == "K12-KGraph 章节索引" and row[10] == 0, "Ambiguous edition " + key)
        indexed[book["id"]] = key
        if kg_dir is not None:
            check(sources[book["id"]] == book, "Source volume " + key)

    by_node = defaultdict(set)
    for uid, key, chapter, page, method, score in catalog["refs"]:
        if key not in evidence["books"]:
            continue
        check((page, method, score) == (None, "exact", 1.0), "Unsupported page " + uid)
        check(books[key][2:4] == nodes[uid][2:][::-1], "Scope mismatch " + uid)
        display = "K12-KGraph 人教版 " + evidence["books"][key]["name"] + " " + chapter
        check(display in extra["nodes"][uid]["books"], "Missing mobile location " + uid)
        by_node[uid].add((key, chapter))
    locations = evidence["locations"]
    check(set(locations) == set(by_node), "Locations without evidence")
    for uid, sections in locations.items():
        code = extra["nodes"][uid]["code"].removeprefix("k12kg_")
        if kg_dir is not None:
            check(nodes[uid][1] == sources[code]["name"], "Unexpected concept " + code)
        expected = set()
        for key in sections:
            book = key.split("_ch")[0]
            check(code.startswith(book + "_") and book in indexed, "Cross-volume link " + code)
            if kg_dir is not None:
                check((code, key) in appearances, "Missing appears_in " + code)
                title = sources[key.split("_s")[0]]["name"]
                if sources[key]["label"] == "Section":
                    title += " · " + sources[key]["name"]
                expected.add((indexed[book], title))
        if kg_dir is not None:
            check(expected == by_node[uid], "Source title mismatch " + code)

    related = set()
    adjacency = defaultdict(set)
    for left, right, kind in load("edges"):
        adjacency[left].add(right)
        adjacency[right].add(left)
        if kind == "RELATED":
            related.add((left, right))
    for left, right, kind, reason in evidence["bridges"]:
        check((left, right) in related and nodes[left][2:] == nodes[right][2:],
              "Invalid topic bridge " + left)
        if kind == "teacher":
            check(reason.strip(), "Missing teaching rationale")
        else:
            check(kind in ("chapter", "section"), "Unknown topic link")
            for uid in (left, right):
                options = locations[uid]
                if kind == "chapter":
                    options = {s.split("_s")[0] for s in options}
                check(reason in options, "Chapter or section mismatch " + uid)
    assigned = {point for _, point in links}
    check(assigned == set(points), "Exam point with no exercise")
    distance = {node: 0 for point, node in load("map") if point in assigned}
    todo = deque(distance)
    while todo:
        node = todo.popleft()
        for neighbor in adjacency[node]:
            if neighbor not in distance:
                distance[neighbor] = distance[node] + 1
                todo.append(neighbor)
    check(set(distance) == set(nodes), "Unreachable knowledge component")
    print("Question labels", dict(Counter(extra["task_types"].values())))
    print("Distance to nearest exercise-linked concept (undirected)", sorted(Counter(distance.values()).items()))
    print("Direct textbook locations", len({v[0] for v in catalog["refs"]}), "of", len(nodes))
    print("Evidence verified", "against K12-KGraph" if kg_dir is not None else "offline")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--kg-dir", type=Path)
    parser.add_argument("--data", type=Path, default=Path(__file__).resolve().parents[1] / "data")
    options = parser.parse_args()
    verify(options.data, options.kg_dir)
