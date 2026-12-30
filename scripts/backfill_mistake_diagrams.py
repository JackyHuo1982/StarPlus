"""一次性回填脚本：从 solve_runs / solve_snapshots 找回历史错题关联的配图与原图资产。

用法：
  python scripts/backfill_mistake_diagrams.py --dry-run
  python scripts/backfill_mistake_diagrams.py --apply
"""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API_DIR = ROOT / "apps" / "api"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from sqlalchemy import desc, select

from app.api.v2_mistakes import _extract_asset_uuid, _normalize_diagram_refs
from app.db.models import MediaAsset, SolveRun, SolveSnapshot, UserMistake
from app.db.session import get_session_factory


def _norm_text(text: str | None) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", "", text).strip().lower()


async def run_backfill(*, apply_changes: bool) -> None:
    factory = get_session_factory()
    keep_until = datetime.now(timezone.utc) + timedelta(days=3650)

    async with factory() as session:
        mistakes = list(
            (
                await session.execute(
                    select(UserMistake).where(UserMistake.status == "active")
                )
            )
            .scalars()
            .all()
        )
        snaps = list(
            (
                await session.execute(
                    select(SolveSnapshot).order_by(desc(SolveSnapshot.updated_at))
                )
            )
            .scalars()
            .all()
        )
        runs_map: dict[uuid.UUID, SolveRun] = {
            r.solve_id: r
            for r in (await session.execute(select(SolveRun))).scalars().all()
        }

        print(f"TOTAL_MISTAKES={len(mistakes)} TOTAL_SNAPS={len(snaps)}")
        matched_count = 0
        pinned_assets: set[uuid.UUID] = set()

        for m in mistakes:
            if m.diagram_refs_json and m.original_media_key:
                continue
            if not m.private_stem_md:
                continue
            m_norm = _norm_text(m.private_stem_md)
            if len(m_norm) < 8:
                continue

            best_snap: SolveSnapshot | None = None
            best_run: SolveRun | None = None
            for sn in snaps:
                run = runs_map.get(sn.solve_id)
                if run is None or run.owner_id != m.user_id:
                    continue
                p_stem = ""
                if isinstance(sn.perception_json, dict):
                    p_stem = str(sn.perception_json.get("stem_md") or "")
                s_norm = _norm_text(p_stem)
                if not s_norm:
                    continue
                if s_norm == m_norm or s_norm[:40] == m_norm[:40]:
                    best_snap = sn
                    best_run = run
                    break

            if best_snap is None or best_run is None:
                print(f"[MISS] {str(m.id)[:8]} stem={m.private_stem_md[:28]!r}")
                continue

            raw_diags = list(best_snap.cropped_diagrams_json or [])
            norm_diags = _normalize_diagram_refs(raw_diags)
            orig_id = best_run.asset_id

            cand_ids: set[uuid.UUID] = set()
            if orig_id is not None:
                cand_ids.add(orig_id)
            for d in norm_diags:
                du = _extract_asset_uuid(d.get("asset_id") or d.get("url"))
                if du is not None:
                    cand_ids.add(du)

            if not cand_ids:
                print(f"[NO_MEDIA] {str(m.id)[:8]} matched solve={str(best_run.solve_id)[:8]} (text-only solve)")
                continue

            assets = list(
                (
                    await session.execute(
                        select(MediaAsset).where(
                            MediaAsset.id.in_(cand_ids),
                            MediaAsset.owner_id == m.user_id,
                            MediaAsset.deleted_at.is_(None),
                        )
                    )
                )
                .scalars()
                .all()
            )
            valid_ids = {a.id for a in assets}
            safe_diags = [
                d
                for d in norm_diags
                if (du := _extract_asset_uuid(d.get("asset_id") or d.get("url"))) in valid_ids
            ]
            safe_orig = f"/api/v2/assets/{orig_id}" if orig_id in valid_ids else None

            if not safe_diags and not safe_orig:
                print(f"[EXPIRED_OR_DELETED] {str(m.id)[:8]} solve={str(best_run.solve_id)[:8]} cands={len(cand_ids)}")
                continue

            matched_count += 1
            print(
                f"[MATCH] {str(m.id)[:8]} solve={str(best_run.solve_id)[:8]} "
                f"diagrams={len(safe_diags)} orig={bool(safe_orig)} stem={m.private_stem_md[:24]!r}"
            )

            if apply_changes:
                if safe_diags and not m.diagram_refs_json:
                    m.diagram_refs_json = safe_diags
                if safe_orig and not m.original_media_key:
                    m.original_media_key = safe_orig
                for a in assets:
                    cur_exp = a.expires_at
                    if cur_exp.tzinfo is None:
                        cur_exp = cur_exp.replace(tzinfo=timezone.utc)
                    if cur_exp < keep_until:
                        a.expires_at = keep_until
                    pinned_assets.add(a.id)

        if apply_changes:
            await session.commit()
            print(f"APPLIED matched={matched_count} pinned_assets={len(pinned_assets)}")
        else:
            print(f"DRY_RUN matched={matched_count}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="真正写回数据库")
    parser.add_argument("--dry-run", action="store_true", help="仅预览匹配结果")
    args = parser.parse_args()
    if not os.environ.get("STARPLUS_DATABASE_URL"):
        os.environ["STARPLUS_DATABASE_URL"] = "postgresql+asyncpg://starplus:starplus_dev_change_me@127.0.0.1:55436/starplus"
    asyncio.run(run_backfill(apply_changes=bool(args.apply and not args.dry_run)))


if __name__ == "__main__":
    main()
