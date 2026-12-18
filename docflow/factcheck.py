"""Fact check: is every acceptance criterion backed by evidence the SME approved?

  supported    an approved evidence item covers the criterion
  pending      only candidate (not yet reviewed) evidence covers it
  unsupported  no evidence covers it; the SME must add a source or a note
"""
from __future__ import annotations

from .coverage import overlap

THRESHOLD = 0.5


def check(brief: dict) -> dict:
    evidence = brief.get("evidence") or []
    rows = []
    for criterion in brief.get("must_cover") or []:
        scored = sorted(((overlap(criterion, f"{e.get('claim', '')} {e.get('locator', '')}"), e) for e in evidence
                         if e.get("status") != "rejected"), key=lambda x: -x[0])
        support = [(s, e) for s, e in scored if s >= THRESHOLD]
        approved = [e for s, e in support if e.get("status") == "approved"]
        status = "supported" if approved else "pending" if support else "unsupported"
        rows.append({"criterion": criterion, "status": status,
                     "evidence": [{"id": e["id"], "status": e["status"], "score": round(s, 2), "source": e.get("source", ""),
                                   "claim": e.get("claim", "")[:240]} for s, e in support[:3]]})
    open_conflicts = [c for c in brief.get("conflicts") or [] if c.get("status") == "open"]
    counts = {k: sum(1 for r in rows if r["status"] == k) for k in ("supported", "pending", "unsupported")}
    ready = counts["unsupported"] == 0 and counts["pending"] == 0 and not open_conflicts \
        and any(e.get("status") == "approved" for e in evidence)
    return {"criteria": rows, "counts": counts, "open_conflicts": len(open_conflicts), "ready_for_sme_signoff": ready}
