"""Bounded local checks. Only confirmed contradictions may trigger a correction."""
import local_rules
import math_checks
import solve_trace

def verify(stem, subject, kind, explanation, *, exact=None, part_id=None, corrected=False):
    with solve_trace.span("verification",kind="local",part_id=part_id) as span:
        checks=local_rules.inspect_stem(stem,kind)
        checks.extend(local_rules.check(stem,subject,kind,explanation))
        if exact is None and subject=="数学":
            exact=math_checks.local_math(stem,explanation["answer"])
        if exact:
            checks.append(exact)
        conflict=next((c for c in checks if c["result"]=="failed"),None)
        if conflict:
            result="failed"
        elif exact and exact["result"]=="passed" and not any(c["scope"]=="stem_integrity" for c in checks):
            result="passed"
        elif any(c["result"] in ("passed","partial") for c in checks):
            result="partial"
        elif any(c["result"]=="timeout" for c in checks):
            result="timeout"
        elif any(c["result"] in ("inconclusive","unavailable") for c in checks):
            result="inconclusive"
        else:
            result="unsupported"
        report=dict(scope=(conflict or exact or {}).get("scope","rules"),result=result,
                    corrected=bool(corrected and result=="passed"))
        span.update(**report,checks=checks)
        return report, (conflict.get("reason") or "答案与原式不符，请核对全部解和定义域。") if conflict else ""

def summarize(parts,reports):
    outcomes=[dict(part_id=p["id"],**reports.get(p["id"],dict(scope="missing",result="skipped"))) for p in parts]
    states={p["result"] for p in outcomes}
    result=("failed" if "failed" in states else next(iter(states)) if len(states)==1 else
            "partial" if states.intersection({"passed","partial"}) else
            "timeout" if "timeout" in states else "inconclusive")
    return dict(scope="parts",result=result,parts=outcomes,corrected=any(p.get("corrected") for p in outcomes))
