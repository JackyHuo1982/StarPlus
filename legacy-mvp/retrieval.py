"""Published snapshots are authoritative. Index hits are only candidate IDs."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import model_limits
import hashlib
import json
import logging
from contextlib import closing, suppress
from contextvars import ContextVar
from time import monotonic
import math
import re
import threading
import sys
import unicodedata
from uuid import NAMESPACE_URL, uuid5

import backend
import recall_signals
import recall_glossary
from store import db, model, using_postgres


_KINDS = ("points", "questions")
_FIELDS = {
    "points": ("code", "name", "tip", "pitfall", "topic", "subject", "grade", "school_stage"),
    "questions": ("id", "stem", "codes", "subject", "grade", "school_stage", "question_type", "difficulty"),
}
_LOG = logging.getLogger(__name__)
_worker = None
_lock = threading.Lock()
_scheduled = False
_dirty = False
_stopping = threading.Event()
_http_lock = threading.Lock()
_http_pools = {}
_observation = ContextVar("retrieval_observation", default=None)


def observe_search(stats):
    """The caller owns a single search branch. Never log the query or credentials."""
    _observation.set(stats)


def _observe_error(exc):
    stats = _observation.get()
    if stats is not None:
        stats["retrieval_error"] = "timeout" if isinstance(exc, TimeoutError) or "超时" in str(exc) else "unavailable"


def _observe_selection(hits, selected):
    stats = _observation.get()
    if stats is None:
        return
    stats["retrieval_source"] = hits["source"]
    ranked = {p["code"]: p for p in hits["points"]}
    stats["retrieval_scores"] = [
        {"code": code, "lexical": ranked.get(code, {}).get("lexical_score", 0),
         "semantic": ranked.get(code, {}).get("vector_score", 0),
         "glossary": code in hits.get("glossary", ()),
         "support": sum(code in q.get("codes", ()) for q in hits["questions"])}
        for code in selected
    ]


def _measure(name, fn, *args, **kw):
    import solve_trace
    start = monotonic()
    try:
        with solve_trace.span(name.removesuffix("_ms")):
            return fn(*args, **kw)
    finally:
        stats = _observation.get()
        if stats is not None:
            stats[name] = round((monotonic()-start)*1000, 1)


def school_stage(grade):
    """Only the question's grade may supply a stage. Unknown stays unknown."""
    if grade in ("primary", "junior_high", "high_school"):
        return grade
    if type(grade) is int and 1 <= grade <= 12:
        return "primary" if grade <= 6 else "junior_high" if grade <= 9 else "high_school"
    return None


def _in_scope(meta, subject, grade):
    if meta["subject"] != subject:
        return False
    if type(grade) is int:
        return meta["grade_level"] == grade
    return grade is None or grade == meta["school_stage"]


def _features(text):
    text = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text).casefold())
    counts = Counter(text)
    for size in (2, 3):
        counts.update(text[i:i + size] for i in range(len(text) - size + 1))
    return counts


def _cosine(a, b):
    dot = sum(v * b.get(k, 0) for k, v in a.items())
    return dot / ((math.hypot(*a.values()) * math.hypot(*b.values())) or 1)


def warmup():
    if not using_postgres():
        return
    backend.warmup()
    try:
        import backend_vector
        with db() as c:
            if all(c.execute("SELECT to_regclass(?)", (table,)).fetchone()[0]
                   for table in backend_vector.TABLES.values()):
                backend_vector.warmup()
    except Exception as exc:
        _LOG.warning("Vector warmup unavailable (%s).", type(exc).__name__)


def shutdown():
    global _worker
    _stopping.set()
    with _lock:
        worker, _worker = _worker, None
    if worker:
        worker.shutdown(wait=True)
    with _http_lock:
        for client in _http_pools.values():
            client.close()
        _http_pools.clear()
    if "backend_vector" in sys.modules:
        sys.modules["backend_vector"].shutdown()
    backend.shutdown()


def _doc(kind, key, raw, encoder, mapped=None, uid=None):
    public = json.loads(raw)
    if kind == "points":
        public.setdefault("subject", "数学")
        public.setdefault("grade", 7)
        public["code"] = key
        text = " ".join(public.get(k, "") for k in ("name", "topic", "chapter", "tip", "pitfall"))
        uid = uid or str(uuid5(NAMESPACE_URL, "starplus:point:" + key))
    else:
        public["id"] = key
        text = public["stem"]
        uid = uid or key
    codes = public.get("codes", [key])
    public["school_stage"] = school_stage(public["grade"])
    nodes = sorted({node for code in codes for node in (mapped or {}).get(code, [])})
    revision = json.dumps(["v2",encoder,raw,nodes], ensure_ascii=False)
    rev = hashlib.sha256(revision.encode()).hexdigest()
    meta = dict(subject=public["subject"], grade_level=public["grade"], revision=rev,
                school_stage=public["school_stage"],
                kp_codes=codes, knowledge_codes=nodes, difficulty=public.get("difficulty", 0),
                question_type=public.get("question_type",""))
    return dict(id=uid, key=key, text=text, meta=meta,
                public={k: public[k] for k in _FIELDS[kind] if k in public})


def _mapping(c):
    mapping = {}
    for code,node in c.execute("SELECT point_code,node_code FROM exam_point_knowledge_map"):
        mapping.setdefault(code,[]).append(node)
    return mapping


def _published(c, kind, encoder, scope=None, ids=None, mapped=None):
    pg = isinstance(c, backend.Postgres)
    if kind == "points":
        field = "id::text" if pg else "NULL"
        sql, params = f"SELECT code,live,{field} FROM points WHERE live IS NOT NULL", ()
        if pg and scope:
            sql += " AND coalesce(published->>'subject','数学')=?"
            params = (scope[0],)
            if type(scope[1]) is int:
                sql += " AND coalesce((published->>'grade')::integer,7)=?"
                params = scope
            elif scope[1]:
                sql += " AND school_stage=?"
                params = scope
    else:
        field = "business_id::text" if pg else "id"
        sql, params = f"SELECT id,live,{field} FROM questions WHERE live IS NOT NULL", ()
        if scope:
            sql += " AND subject=?"
            params = (scope[0],)
            if type(scope[1]) is int:
                sql += " AND grade=?"
                params = scope
            elif pg and scope[1]:
                sql += " AND school_stage=?"
                params = scope
        if ids:
            sql += f" AND ({field} IN (" + ",".join("?" * len(ids)) + ") OR vector_sync_status<>'synced')"
            params += tuple(ids)
    for key, raw, uid in c.execute(sql, params):
        doc = _doc(kind, key, raw, encoder, mapped, uid)
        if not scope or _in_scope(doc["meta"], *scope):
            yield doc


MIN_LEXICAL = 0.12
MIN_SEMANTIC = 0.58
MIN_POINT_SEMANTIC = 0.45
MIN_NGRAM = 0.25


def _rank(stem, topic, docs, hits, limit, semantic=False, *, online_subject=None):
    query = _features(stem + " " + topic)
    exercise_query = _features(recall_signals.normalize(stem+" "+topic,online_subject)) if online_subject else None
    terms=recall_signals.keywords(stem,online_subject) if online_subject else ""
    topical=_features(terms)
    phrases=recall_signals.shared_terms(terms)
    ranked = []
    for doc in docs:
        item = doc["public"]
        exact = bool(topic and item.get("topic") == topic) or item.get("stem") == stem
        if online_subject and "stem" in item:
            lexical=_cosine(exercise_query,_features(recall_signals.normalize(doc["text"],online_subject)))
        else:
            lexical=_cosine(query,_features(doc["text"]))
        if online_subject and "code" in item and phrases and item["name"] not in {"引言","绪论","前言"}:
            # A distractor or repeated formula delimiters must not drown out
            # the topic expressed by the question's lead and the textbook tip.
            label=recall_signals.keywords(item["name"]+" "+item.get("tip",""),online_subject)
            if not phrases.isdisjoint(recall_signals.shared_terms(label)):
                lexical=max(lexical,_cosine(topical,_features(label)))
        revision, score = hits.get(doc["id"], (None, 0))
        score = max(0.0,min(1.0,score)) if revision == doc["meta"]["revision"] else 0
        # Formula-heavy stems often have little literal overlap with the concept name.
        point=semantic and "code" in item
        trusted = score >= (MIN_POINT_SEMANTIC if point else MIN_SEMANTIC if semantic else MIN_NGRAM)
        if exact or lexical >= MIN_LEXICAL or trusted:
            combined = (score+lexical*0.5 if point else lexical + (score if trusted else 0))
            ranked.append((not exact, -combined, doc["key"],
                           dict(item, lexical_score=round(lexical,4), vector_score=round(score,4))))
    return [r[-1] for r in sorted(ranked)[:limit]]


def _batch(c, subject, stage, stem, topic, encoder, hits, cancelled=None):
    """Read both published corpora, authoritative tags and graph versions in one snapshot."""
    import catalog
    pg = isinstance(c, backend.Postgres)
    qid = "q.business_id::text" if pg else "q.id"
    pid = "p.id::text" if pg else "NULL"
    qfilter, pfilter = "", ""
    params = [subject]
    if pg and stage:
        qfilter += " AND q.school_stage=?"
        params.append(stage)
    if pg and hits.get("questions"):
        ids = list(hits["questions"])
        qfilter += f""" AND ({qid} IN ({','.join('?' * len(ids))}) OR q.stem_plain=?
                             OR q.vector_sync_status<>'synced')"""
        params.extend([*ids, catalog.plain(stem)])
    if pg:
        pfilter += " AND coalesce(p.published->>'subject','数学')=?"
        params.append(subject)
        if stage:
            pfilter += " AND p.school_stage=?"
            params.append(stage)
        # Keep the full scoped point whitelist in this single round trip.
        # Vector top-k can miss a literal concept expressed in formula notation.
    rows = c.execute(f"""
        WITH qs AS (
            SELECT q.id,q.live,q.version,{qid} AS uid
            FROM questions q WHERE q.live IS NOT NULL AND q.subject=? {qfilter}
        ), tags AS (
            SELECT a.question_id,a.point_code,a.position
            FROM question_exam_points a JOIN qs ON a.question_id=qs.id AND a.version=qs.version
        ), ps AS (
            SELECT p.code,p.live,{pid} AS uid FROM points p WHERE p.live IS NOT NULL {pfilter}
        )
        SELECT 'questions',id,live,uid,0 FROM qs
        UNION ALL SELECT 'points',code,live,uid,0 FROM ps
        UNION ALL SELECT 'tag',question_id,point_code,NULL,position FROM tags
        UNION ALL SELECT 'node',m.point_code,m.node_code,NULL,0
            FROM exam_point_knowledge_map m JOIN ps ON m.point_code=ps.code
    """, tuple(params))
    raw, tags, mapping = [], {}, {}
    for kind, key, value, uid, position in rows:
        if cancelled is not None and cancelled.is_set():
            return None
        if kind == "node":
            mapping.setdefault(key, []).append(value)
        elif kind == "tag":
            tags.setdefault(key, []).append((position, value))
        else:
            raw.append((kind, key, value, uid))
    docs = {kind: [] for kind in _KINDS}
    for kind, key, value, uid in raw:
        if cancelled is not None and cancelled.is_set():
            return None
        doc = _doc(kind, key, value, encoder, mapping, uid)
        if not _in_scope(doc["meta"], subject, stage):
            continue
        if kind == "questions":
            doc["public"]["codes"] = [v for _, v in sorted(tags.get(key, []))]
            doc["public"]["has_media"] = bool(json.loads(value).get("media_urls"))
        docs[kind].append(doc)
    return docs


def search(stem, subject, grade, topic="", limit=10, allow_external=False, *, expand=True,
           online=False, question_type="", cancelled=None, part_queries=None):
    if cancelled is not None and cancelled.is_set():
        return {"source": "cancelled", "points": [], "questions": []}
    limit = min(max(int(limit), 1), 50)
    query = recall_signals.enrich(stem,subject) if online else stem
    if question_type:
        query+="\n题型：" + question_type
    hits, encoder, source = {}, "", "lexical"
    pg = using_postgres()
    if pg or allow_external:
        try:
            if pg:
                hits, encoder, source = _retrieve(query, subject, grade, topic, limit, allow_external, cancelled,
                                                  **({"parts":part_queries} if part_queries else {}))
            else:
                from test_support import fixture_search
                hits, encoder, source = fixture_search(query, subject, grade, topic, allow_external)
        except Exception as exc:
            if online:
                _observe_error(exc)
            _LOG.warning("Vector retrieval unavailable (%s). Using published snapshots.", type(exc).__name__)
    result = {"source": source}
    if cancelled is not None and cancelled.is_set():
        return {"source": "cancelled", "points": [], "questions": []}
    with db() as c:
        if online:
            docs = _batch(c, subject, grade, stem, topic, encoder, hits, cancelled)
            if docs is None:
                return {"source": "cancelled", "points": [], "questions": []}
            for kind in _KINDS:
                result[kind] = _rank(stem, topic, docs[kind], hits.get(kind, {}), limit,
                                     source.endswith("-embedding"),online_subject=subject)
            result["published"] = {d["key"]:d["public"] for d in docs["points"]}
            if part_queries:
                result["parts"]={}
                for key,text in part_queries.items():
                    if cancelled and cancelled.is_set():
                        break
                    scores=hits.get("parts",{}).get(key,{})
                    result["parts"][key]=dict(source=source,published=result["published"],questions=[],
                        points=_rank(text,"",docs["points"],scores,limit,
                                     source.endswith("-embedding"),online_subject=subject))
            return result
        mapped = _mapping(c)
        for kind in _KINDS:
            candidates = hits.get(kind, {})
            docs = _published(c, kind, encoder, (subject, grade), candidates, mapped)
            result[kind] = _rank(stem, topic, docs, candidates, limit, source.endswith("-embedding"))
        if expand and result["points"]:
            from catalog import expand_graph
            codes = [p["code"] for p in result["points"][:3]
                     if (topic and p["topic"]==topic) or p["lexical_score"]>=0.25
                     or (source.endswith("-embedding") and p["vector_score"]>=MIN_SEMANTIC)]
            if codes:
                adjacent = expand_graph(c,codes,subject,grade,stem,limit)
                primary = result["questions"]
                # Preserve the exact question and the best text match. Interleave
                # graph-based practice before weaker lexical matches.
                ordered = primary[:2] + adjacent[:2] + primary[2:] + adjacent[2:]
                unique = {}
                for q in ordered:
                    unique.setdefault(q["id"], q)
                result["questions"] = list(unique.values())[:limit]
    return result


def for_solution(stem, subject, grade, *, question_type="", question_id=None, topic="",
                 allow_external=False, cancelled=None, part_queries=None):
    """Online branch. Only labels backed by current published material may reach SSE."""
    if not subject or not stem.strip():
        return [], []
    from catalog import plain
    stage = school_stage(grade)
    hits = search(stem, subject, stage, topic=topic, limit=10, allow_external=allow_external,
                  expand=False, online=True, question_type=question_type, cancelled=cancelled,
                  **({"part_queries":part_queries} if part_queries else {}))
    if cancelled is not None and cancelled.is_set():
        return [], []
    published = hits.get("published")
    if published is None:
        with db() as c:
            docs = _batch(c, subject, stage, stem, topic, "", {}, cancelled)
        if docs is None:
            return [], []
        published = {d["key"]:d["public"] for d in docs["points"]}
    main=_select(hits,stem,subject,stage,published,topic,question_id)
    if not part_queries:
        return main
    return (*main,{key:_select(part,part_queries[key],subject,stage,published,"",None,scoped=True)[0]
                   for key,part in hits.get("parts",{}).items()})


def _select(hits,stem,subject,stage,published,topic,question_id,scoped=False):
    from catalog import plain
    semantic = hits["source"].endswith("-embedding")
    selected, related = {}, []
    exact = plain(stem)
    votes=recall_signals.support(hits["questions"],published,subject,stage,exact,question_id,
                                 semantic,MIN_SEMANTIC)
    for q in hits["questions"]:
        if plain(q["stem"]) == exact:
            # A shared stem alone cannot identify a diagram-based question.
            if (question_id and q.get("id") != question_id) or (not question_id and q.get("has_media")):
                continue
            for code in q.get("codes", []):
                if code in published:
                    selected[code] = published[code]
        elif q.get("id") != question_id and len(related) < 3:
            related.append({k:q[k] for k in ("id","stem","subject","grade","school_stage") if k in q})
    terms = recall_glossary.glossary(stem,subject) if stage else set()
    anchors = {code for code,p in published.items() if p["name"] in terms}
    if subject=="语文" and stage:
        source=recall_glossary.title_source(stem)
        anchors.update(code for code,p in published.items()
                       if recall_glossary.title_match(p["name"],source))
    hits["glossary"] = anchors
    ranked={code:1.0 for code in anchors}
    for p in hits["points"]:
        code = p["code"]
        if code not in published:
            continue
        lexical = p["lexical_score"]
        score = p["vector_score"] if semantic else 0
        if not recall_glossary.compatible(p["name"],stem,subject):
            continue
        if code in anchors:
            ranked[code]+=score+lexical*.5+.1*votes[code]
            continue
        # With a precise textbook match, do not pad with loosely similar chapters.
        if anchors and (scoped or (votes[code]<3 and score < .60)):
            continue
        if ((topic and topic == p.get("topic")) or lexical >= (.25 if stage else .42)
            or score >= (MIN_POINT_SEMANTIC if stage else MIN_SEMANTIC)):
            ranked[code]=score+lexical*.5+.1*votes[code]
    # A single similar exercise never transfers its labels. Unanimous support
    # also needs a shared four-character phrase in the published point text.
    if votes and stage:
        phrases=recall_signals.shared_terms(recall_signals.keywords(stem,subject))
        for code,count in votes.items():
            point=published[code]
            label=recall_signals.keywords(point["name"]+" "+point.get("tip",""),subject)
            if (count==3 and recall_glossary.compatible(point["name"],stem,subject)
                    and not phrases.isdisjoint(recall_signals.shared_terms(label))):
                ranked.setdefault(code,.1*count)
    for code in sorted(ranked,key=lambda k:(not(topic and published[k].get("topic")==topic),-ranked[k],k)):
        selected.setdefault(code,published[code])
    if not scoped:
        _observe_selection(hits,list(selected)[:3])
    if not selected:
        _LOG.info("No trusted exam points (source=%s).", hits["source"])
    return [dict(p, common_pitfalls=[p["pitfall"]] if p.get("pitfall") else [],
                 general_tips=[p["tip"]] if p.get("tip") else [])
            for p in list(selected.values())[:3]], related


def _report(error="", **extra):
    return dict(ok=not error, backend="postgres" if using_postgres() else "sqlite",
                source=extra.pop("source", "lexical"), error=error,
                points=extra.pop("points", 0), questions=extra.pop("questions", 0),
                pending=extra.pop("pending", 0), **extra)


def _sync_worker():
    global _dirty, _scheduled
    failures = 0
    while True:
        with _lock:
            _dirty = False
        result = sync()
        failures = 0 if result["ok"] else failures + 1
        with _lock:
            more = _dirty or (result["ok"] and result.get("pending")) or failures in (1, 2, 3)
            if _stopping.is_set() or not more:
                _scheduled = False
                return
        if failures:
            _stopping.wait(min(8, 2 ** (failures - 1)))


def schedule_sync():
    global _dirty, _scheduled, _worker
    with _lock:
        if _scheduled:
            _dirty = True
            return
        _scheduled = True
        if _worker is None:
            _stopping.clear()
            _worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="index")
        _worker.submit(_sync_worker)


def health():
    return _process(write=False)


def sync():
    return _process(write=True)


def rebuild():
    return _process(write=True, full=True)


def _process(write, full=False):
    try:
        return _index(write, full)
    except Exception as exc:
        _LOG.warning("Index operation unavailable (%s).", type(exc).__name__)
        error = "索引未就绪，请核对数据库、扩展和向量模型后重新同步。"
        if write:
            with suppress(Exception), db(True) as c:
                c.execute("""INSERT INTO retrieval_config(id,encoder,error) VALUES(1,'',?)
                             ON CONFLICT(id) DO UPDATE SET error=excluded.error""", (error,))
                if isinstance(c, backend.Postgres):
                    c.execute("UPDATE retrieval_pending SET attempts=attempts+1")
                c.execute("""UPDATE questions SET vector_sync_status='failed'
                             WHERE live IS NOT NULL AND vector_sync_status='pending'""")
        return _report(error, changed=0, removed=0)


def _encoder(c):
    if not using_postgres():
        return "lexical", None
    row = c.execute("SELECT model_id FROM settings WHERE kind='embedding'").fetchone()
    if not row or not row[0]:
        return "ngram-v1", None
    cfg = model(c, row[0])
    return hashlib.sha256(f"embedding-768:{cfg.url}:{cfg.model}".encode()).hexdigest(), cfg


def _local_vector(text):
    vector = [0.0] * 768
    for token, count in _features(text).items():
        h = int.from_bytes(hashlib.blake2s(token.encode(), digest_size=4).digest(), "little")
        vector[(h >> 1) % len(vector)] += count if h & 1 else -count
    norm = math.hypot(*vector)
    return [v / norm for v in vector] if norm else [1.0] + vector[1:]


def embedding_endpoint(url):
    """Allow the native Model Studio base URL while using the compatible payload."""
    from urllib.parse import urlsplit
    parsed=urlsplit(url)
    host=parsed.hostname or ""
    if parsed.path=="/api/v1" and host.endswith((".maas.qianwenaiapi.com",".maas.aliyuncs.com",
                                                 ".dashscope.aliyuncs.com")):
        url=parsed._replace(path="/compatible-mode/v1").geturl()
    return url if url.endswith("/embeddings") else url+"/embeddings"


def _embedding_client(url):
    """Resolve proxies as urllib did, including Windows bypass rules."""
    import ssl
    from urllib.parse import urlsplit
    from urllib.request import getproxies, proxy_bypass
    import httpx
    target = urlsplit(url)
    proxy = getproxies().get(target.scheme)
    if target.hostname in ("127.0.0.1","::1","localhost") or (proxy and proxy_bypass(target.netloc)):
        proxy = None
    if proxy and "://" not in proxy:
        proxy = "http://" + proxy
    with _http_lock:
        if proxy not in _http_pools:
            _http_pools[proxy] = httpx.Client(
                verify=ssl.create_default_context(),proxy=proxy,trust_env=False,follow_redirects=False,
                limits=httpx.Limits(max_connections=12,max_keepalive_connections=8,keepalive_expiry=180))
        return _http_pools[proxy]


def warm_embedding_connection():
    """Prime TLS in the background. HEAD has no token, student text or model inference."""
    try:
        with db() as c:
            _, cfg = _encoder(c)
        if not cfg or _stopping.is_set():
            return
        url = embedding_endpoint(cfg.url)
        client = _embedding_client(url)
        request = client.build_request("HEAD", url, timeout=3)
        request.headers.pop("cookie", None)
        # Method-not-allowed/auth responses can still establish a reusable connection.
        with closing(client.send(request, follow_redirects=False)):
            pass
    except Exception as exc:
        _LOG.info("Optional embedding connection warmup skipped (%s).", type(exc).__name__)


def _embedding_http(url, payload, headers, timeout):
    import httpx
    import solve_trace
    with solve_trace.span("model_call",role="embedding",body=json.loads(payload)) as trace:
        try:
            try:
                client = _embedding_client(url)
            except ValueError:
                raise ValueError("无法使用系统代理配置。") from None
            request = client.build_request("POST",url,content=payload,timeout=timeout,
                                           headers={**headers,"Accept-Encoding":"identity"})
            # Reuse sockets only. Neither credentials nor cookies are inherited.
            request.headers.pop("cookie",None)
            with closing(client.send(request,stream=True,follow_redirects=False)) as response:
                trace.mark("headers")
                trace.update(http_status=response.status_code)
                if not response.is_success:
                    trace.update(error_kind="rate_limit" if response.status_code==429 else "http_error")
                if response.status_code==429:
                    raise model_limits.RateLimited(response.headers.get("Retry-After"))
                if response.status_code in (401,403):
                    raise ValueError("向量模型拒绝访问，请核对密钥及调用权限。")
                if not response.is_success:
                    raise ValueError(f"向量模型请求失败（HTTP {response.status_code}）。")
                raw = bytearray()
                for chunk in response.iter_raw():
                    if chunk and not raw:trace.mark("first_packet")
                    if len(raw)+len(chunk)>2_000_000:
                        raise ValueError("向量模型响应过大。")
                    raw.extend(chunk)
                trace.mark("first_content")
                try:
                    usage=json.loads(raw).get("usage")
                    if isinstance(usage,dict):trace.update(usage=usage)
                except (ValueError,AttributeError):
                    trace.update(error_kind="format")
                return raw
        except httpx.TimeoutException:
            trace.update(error_kind="network_timeout")
            raise ValueError("向量模型响应超时。") from None
        except (httpx.HTTPError,OSError,ImportError,httpx.InvalidURL):
            trace.update(error_kind="network")
            raise ValueError("向量模型连接失败，请核对地址、证书和系统代理。") from None


def _embeddings(texts, cfg, query=False):
    if not cfg:
        return [_local_vector(t) for t in texts]
    headers = {"Content-Type": "application/json"}
    if cfg.key:
        headers["Authorization"] = "Bearer " + cfg.key
    body = dict(input=texts, model=cfg.model, dimensions=768)
    raw = model_limits.invoke("embedding",model_limits.estimate(texts),
            lambda: _embedding_http(embedding_endpoint(cfg.url),json.dumps(body).encode(),headers,
                                    min(4,cfg.timeout) if query else cfg.timeout),query=query)
    try:
        data = json.loads(raw)["data"]
        vectors = [row["embedding"] for row in sorted(data, key=lambda r: r["index"])]
        if (any(type(r["index"]) is not int for r in data)
            or sorted(r["index"] for r in data) != list(range(len(texts)))
            or any(len(v) != 768 or any(type(n) not in (int,float) for n in v)
                   or not math.isfinite(math.hypot(*v)) or not any(v) for v in vectors)):
            raise ValueError
    except (TypeError,KeyError,ValueError,OverflowError):
        raise ValueError("向量响应格式不正确，需支持 768 维。") from None
    return vectors


def _source(cfg):
    if not using_postgres():
        return "lexical"
    return "haystack-pgvector-" + ("embedding" if cfg else "ngram")


def _has_published(c):
    return c.execute("""SELECT EXISTS(SELECT 1 FROM points WHERE live IS NOT NULL)
                           OR EXISTS(SELECT 1 FROM questions WHERE live IS NOT NULL)""").fetchone()[0]


def _retrieve(stem, subject, grade, topic, limit, allow_external, cancelled=None, *, parts=None):
    with db() as c:
        if not _has_published(c):
            return {}, "", "empty"
        encoder, cfg = _encoder(c)
        if cfg and (not allow_external or (allow_external is not True and
                c.execute("SELECT model_id FROM settings WHERE kind='embedding'").fetchone()[0]!=allow_external)):
            return {}, "", "lexical"
        active = c.execute("SELECT encoder FROM retrieval_config WHERE id=1").fetchone()
        if not active or active[0] != encoder:
            return {}, "", "lexical"
        import backend_vector
        for table in backend_vector.TABLES.values():
            if not c.execute("SELECT to_regclass(?)", (table,)).fetchone()[0]:
                return {}, "", "lexical"
    texts=[(stem+" "+topic).strip(),*(parts or {}).values()]
    def embed():
        vectors=[]
        for start in range(0,len(texts),10):
            if cancelled and cancelled.is_set():
                break
            vectors.extend(_embeddings(texts[start:start+10],cfg,query=True))
        return vectors
    vectors=_measure("embedding_ms",embed)
    if cancelled is not None and cancelled.is_set():
        return {}, "", "cancelled"
    def search_all():
        hits=backend_vector.retrieve(vectors[0],subject,grade,limit)
        for key,v in zip(parts or {},vectors[1:]):
            if cancelled and cancelled.is_set():
                break
            hits.setdefault("parts",{})[key]=backend_vector.retrieve(v,subject,grade,limit)["points"]
        return hits
    hits = _measure("vector_search_ms", search_all)
    # _rank compares every candidate to a fresh published revision including
    # the encoder identity and graph mappings. No per-candidate SQL here.
    return hits, encoder, _source(cfg)


def _index(write, full):
    counts = {"changed": 0, "removed": 0, "pending": 0}
    pg = using_postgres()
    with db(write and not pg) as c:
        if pg:
            import backend_vector
            if write:
                # Only competing synchronizers take this lock. Publishing and
                # solving must stay available during remote embedding requests.
                c.execute("SELECT pg_advisory_xact_lock(178091,2)")
            if not c.execute("SELECT 1 FROM pg_extension WHERE extname='vector'").fetchone():
                return _report("请先启用 vector 扩展。", changed=0, removed=0)
        encoder, cfg = _encoder(c)
        queued = []
        previous_encoder = None
        switching = False
        if pg:
            queued = list(c.execute("SELECT kind,entity,event_id FROM retrieval_pending"))
            row = c.execute("SELECT encoder FROM retrieval_config WHERE id=1").fetchone()
            previous_encoder = row[0] if row else None
            switching = bool(previous_encoder and previous_encoder != encoder
                             and all(c.execute("SELECT to_regclass(?)", (t,)).fetchone()[0]
                                     for t in backend_vector.TABLES.values()))
        mapped = _mapping(c)
        for kind in _KINDS:
            docs = {d["id"]: d for d in _published(c, kind, encoder, mapped=mapped)}
            counts[kind] = len(docs)
            previous = dict(c.execute("SELECT doc_id,revision FROM retrieval_state WHERE kind=?", (kind,)))
            actual = backend_vector.inventory(c, kind) if pg else previous
            updates = [d for uid, d in docs.items() if full or switching or
                       previous.get(uid) != d["meta"]["revision"] or actual.get(uid) != d["meta"]["revision"]]
            removed = (previous.keys() | actual.keys()) - docs.keys()
            if not write:
                counts["pending"] += len(updates) + len(removed)
                continue
            if pg:
                hnsw = backend_vector.TABLES[kind] + ("_next" if switching else "") + "_hnsw"
                setup = not c.execute("SELECT to_regclass(?)", (hnsw,)).fetchone()[0]
                if updates or removed or setup or switching:
                    stale = backend_vector.inventory(c, kind, staged=True).keys() - docs.keys() if switching else removed
                    backend_vector.update(kind, updates, sorted(stale), lambda texts: _embeddings(texts, cfg),
                                          setup, staged=switching)
                    expected = {k:d["meta"]["revision"] for k,d in docs.items()}
                    if backend_vector.inventory(c, kind, staged=switching, created=True) != expected:
                        raise RuntimeError("向量与业务版本不一致，已保留待处理任务。")
            for uid in removed:
                c.execute("DELETE FROM retrieval_state WHERE doc_id=?", (uid,))
            for d in updates:
                c.execute("""INSERT INTO retrieval_state(kind,entity,revision,doc_id) VALUES (?,?,?,?)
                             ON CONFLICT(kind,entity) DO UPDATE SET revision=excluded.revision,
                             doc_id=excluded.doc_id""", (kind, d["key"], d["meta"]["revision"], d["id"]))
            if kind == "questions":
                keyed = {d["key"]:d["meta"]["revision"] for d in docs.values()}
                for row in c.execute("SELECT id,live FROM questions WHERE live IS NOT NULL AND vector_sync_status<>'synced'"):
                    key, live = row
                    if keyed.get(key) == _doc(kind,key,live,encoder,mapped)["meta"]["revision"]:
                        c.execute("UPDATE questions SET vector_sync_status='synced' WHERE id=? AND live=?", (key, live))
            counts["changed"] += len(updates)
            counts["removed"] += len(removed)
        if write:
            if pg:
                if _encoder(c)[0] != encoder:
                    raise RuntimeError("同步期间编码器变更。")
                if switching:
                    backend_vector.activate(c, previous_encoder)
                # A concurrent publish produces a new event_id, which this
                # worker must never acknowledge on behalf of the next version.
                c.executemany("DELETE FROM retrieval_pending WHERE kind=? AND entity=? AND event_id=?", queued)
                counts["pending"] = c.execute("SELECT count(*) FROM retrieval_pending").fetchone()[0]
            c.execute("""INSERT INTO retrieval_config(id,encoder,error) VALUES(1,?,'')
                         ON CONFLICT(id) DO UPDATE SET encoder=excluded.encoder,
                         error='',updated=CURRENT_TIMESTAMP""", (encoder,))
        elif pg:
            counts["pending"] = max(counts["pending"], len(queued))
            counts["attempts"] = c.execute("SELECT coalesce(max(attempts),0) FROM retrieval_pending").fetchone()[0]
        state = c.execute("SELECT encoder,error,updated FROM retrieval_config WHERE id=1").fetchone()
        error = state["error"] if state else ""
        if state and state["encoder"] != encoder and not error:
            error = "向量编码设置发生变化，请重新同步。"
        if pg and write and counts["changed"]:
            backend_vector.warmup()
        return _report(error, source=_source(cfg) if not error else "lexical",
                       updated=state["updated"] if state else None, **counts)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="检查、同步或重建已发布内容的检索索引")
    parser.add_argument("action", choices=("health", "sync", "rebuild"))
    command = parser.parse_args().action
    report = {"health": health, "sync": sync, "rebuild": rebuild}[command]()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(0 if report["ok"] else 1)
