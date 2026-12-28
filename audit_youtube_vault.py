"""Strumento di verifica e bonifica per le recensioni YouTube del Momo Vault.

Comandi:
- `--benchmark`: misura `video_verdict.judge` sul set umano (`tests/fixtures/verdict_gold.json`).
- `--structural-audit`: elenca le voci già nel Vault con errori oggettivi di titolo/formato/tipo
  (es. Se7en -> Scream 7, Shrek 4 -> Shrek 1, trilogie/doppi film, serie agganciate a film).
- `--audit-vault --limit N`: giudica con Gemini un lotto di recensioni singole già nel Vault
  e salva l'esito in `cine_db.json["video_verdicts"]` senza rimuovere nulla finché non si passa `--apply-removals`.
- `--requeue-discarded`: rimette in coda solo le recensioni singole scartate in passato senza motivo salvato.
"""

import argparse
from collections import Counter
import json
import os

import cine_dashboard as cd
import multi_creator_scanner as mcs
import video_verdict as vv


SINGLE_REVIEW_CREATORS = ("Francesco Alò", "Victorlaszlo88", "Mr. Marra", "I Criticoni")
GOLD_PATH = os.path.join(cd.BASE_DIR, "tests", "fixtures", "verdict_gold.json")


def run_benchmark(transcripts_cache=None):
    with open(GOLD_PATH, encoding="utf-8") as f:
        gold = json.load(f)

    cache_by_vid = {}
    if transcripts_cache and os.path.exists(transcripts_cache):
        raw_cache = json.load(open(transcripts_cache, encoding="utf-8"))
        for row in raw_cache:
            if row.get("v"):
                cache_by_vid[row["v"]] = row.get("full") or ""

    def cached_transcript(vid):
        if vid in cache_by_vid and cache_by_vid[vid]:
            return cache_by_vid[vid], "ok"
        return vv.fetch_transcript(vid)

    old_ok = 0
    new_ok = 0
    decided = 0
    false_pos = []
    false_neg = []
    details = []

    for idx, row in enumerate(gold, 1):
        vid = row["video_id"]
        want_in_vault = row["label"] == "positive"
        if bool(row["in_vault_before"]) == want_in_vault:
            old_ok += 1

        res = vv.judge(
            vid,
            row["title"],
            row["creator"],
            transcript_fn=cached_transcript,
        )
        got_in_vault = vv.is_recommended(res)
        if res.get("verdict") is not None:
            decided += 1
        if got_in_vault == want_in_vault:
            new_ok += 1
        elif got_in_vault and not want_in_vault:
            false_pos.append((row, res))
        else:
            false_neg.append((row, res))

        mark = "OK" if got_in_vault == want_in_vault else "DIFF"
        print(
            f"[{idx:02d}/{len(gold)}] {mark:4s} | umano={row['label']:12s} -> AI={str(res.get('verdict')):12s} "
            f"({res.get('source')}) | {row['creator']}: {row['title'][:65]}"
        )
        details.append({"gold": row, "ai": res})

    total = len(gold)
    print("\n=== RISULTATO BENCHMARK ===")
    print(f"Totale casi di riferimento : {total} (decisi da AI: {decided}/{total})")
    print(f"Prima (nel Vault)          : {old_ok}/{total} ({old_ok / total:.1%})")
    print(f"Adesso (AI verdetto)       : {new_ok}/{total} ({new_ok / total:.1%})")
    print(f"Falsi positivi (entrerebbero ma non positivi): {len(false_pos)}")
    for r, ai in false_pos:
        print(f"  - [{r['creator']}] {r['title']} | umano={r['label']} AI={ai.get('verdict')} ({ai.get('evidence', '')})")
    print(f"Falsi negativi (positivi ma tenuti fuori)    : {len(false_neg)}")
    for r, ai in false_neg:
        print(f"  - [{r['creator']}] {r['title']} | umano={r['label']} AI={ai.get('verdict')} ({ai.get('evidence', '')})")
    return details


def find_structural_anomalies(db_data):
    """Individua raccomandazioni YouTube nel Vault che il nuovo estrattore scarta o che hanno titolo/tipo incompatibile."""
    vid_counts = Counter(
        r.get("video_id")
        for it in db_data.get("items", {}).values()
        for r in it.get("recommendations", [])
        if r.get("creator") in SINGLE_REVIEW_CREATORS and r.get("video_id")
    )
    anomalies = []
    for k, it in db_data.get("items", {}).items():
        for r in it.get("recommendations", []):
            cr = r.get("creator", "")
            vt = r.get("video_title") or ""
            vid = r.get("video_id") or ""
            if cr not in SINGLE_REVIEW_CREATORS or not vt:
                continue
            if (r.get("seconds") or 0) > 0 or vid_counts.get(vid, 0) >= 3:
                continue
            is_list = any(
                w in vt.lower()
                for w in ("migliori film", "top ", "consigli", "film preferiti", "film del 20", "film del decennio")
            )
            if is_list:
                continue
            extracted, _ = mcs.extract_single_movie_from_creator_title(cr, vt)
            if not extracted:
                anomalies.append(
                    {
                        "reason": "non_single_review_format",
                        "item_key": k,
                        "vault_title": f"{it.get('it_title')} ({it.get('year')}) [{it.get('category')}]",
                        "creator": cr,
                        "video_id": vid,
                        "video_title": vt,
                    }
                )
                continue
            ex_norm = mcs.norm_key_title(extracted)
            it_norm = mcs.norm_key_title(it.get("it_title") or "")
            or_norm = mcs.norm_key_title(it.get("orig_title") or "")
            if ex_norm and it_norm and ex_norm not in (it_norm, or_norm):
                parts_norm = [mcs.norm_key_title(p) for p in extracted.replace(" - ", ": ").split(":") if mcs.norm_key_title(p)]
                # Non segnalare i titoli bilingui "After the Hunt: Dopo la Caccia" dove la 1ª parte è orig_title e l'anno è >=2022
                if len(parts_norm) >= 2 and parts_norm[0] == or_norm and it_norm != or_norm:
                    continue
                first_part = parts_norm[0] if parts_norm else ""
                if first_part and first_part in (it_norm, or_norm) and len(ex_norm) >= len(first_part) + 5:
                    anomalies.append(
                        {
                            "reason": "subtitle_collapsed_to_first_movie",
                            "extracted": extracted,
                            "item_key": k,
                            "vault_title": f"{it.get('it_title')} / {it.get('orig_title')} ({it.get('year')})",
                            "creator": cr,
                            "video_id": vid,
                            "video_title": vt,
                        }
                    )
                elif not (ex_norm in it_norm or it_norm in ex_norm or ex_norm in or_norm or or_norm in ex_norm):
                    anomalies.append(
                        {
                            "reason": "title_mismatch",
                            "extracted": extracted,
                            "item_key": k,
                            "vault_title": f"{it.get('it_title')} / {it.get('orig_title')} ({it.get('year')})",
                            "creator": cr,
                            "video_id": vid,
                            "video_title": vt,
                        }
                    )
    return anomalies


def audit_vault_batch(db_data, limit=30):
    verdicts_map = db_data.setdefault("video_verdicts", {})
    todo = []
    seen = set()
    for k, it in db_data.get("items", {}).items():
        for r in it.get("recommendations", []):
            cr = r.get("creator", "")
            vid = r.get("video_id", "")
            vt = r.get("video_title", "")
            if cr not in SINGLE_REVIEW_CREATORS or not vid or (cr, vid) in seen:
                continue
            seen.add((cr, vid))
            ex_t, _ = mcs.extract_single_movie_from_creator_title(cr, vt)
            if not ex_t:
                continue
            prev = verdicts_map.get(vid) or {}
            if prev.get("verdict") in vv.VERDICTS:
                continue
            todo.append((vid, cr, vt, k, it.get("it_title"), it.get("year")))

    batch = todo[:limit]
    print(f"Da verificare nel Vault: {len(todo)} recensioni singole. Eseguo lotto da {len(batch)}...")
    flagged = []
    for idx, (vid, cr, vt, k, it_t, yr) in enumerate(batch, 1):
        res = vv.judge(vid, vt, cr)
        verdicts_map[vid] = {
            **res,
            "creator": cr,
            "video_title": vt,
            "vault_item_key": k,
            "status": "audit_ok" if vv.is_recommended(res) else f"audit_{res.get('verdict') or 'pending'}",
        }
        print(f"[{idx:02d}/{len(batch)}] {str(res.get('verdict')):12s} | {cr}: {vt[:55]} -> {it_t} ({yr})")
        if res.get("verdict") in ("negative", "mixed", "not_a_review"):
            flagged.append((vid, cr, vt, k, it_t, yr, res))

    cd.write_db(db_data)
    print(f"\nSalvati {len(batch)} verdetti in cine_db.json. Segnalati non positivi in questo lotto: {len(flagged)}")
    return flagged


def requeue_discarded_single_reviews(db_data, dry_run=True):
    all_multi = mcs.build_or_load_multi_creator_index()
    in_vault_vids = {
        r.get("video_id")
        for it in db_data.get("items", {}).values()
        for r in it.get("recommendations", [])
        if r.get("video_id")
    }
    verdicts_map = db_data.get("video_verdicts") or {}
    processed = set(db_data.get("processed_videos") or [])

    requeued_by_cr = Counter()
    to_remove = set()
    for entry in all_multi:
        vid = entry["video_id"]
        if vid not in processed or vid in in_vault_vids or vid in verdicts_map:
            continue
        to_remove.add(vid)
        requeued_by_cr[entry["creator"]] += 1

    print(f"Video già in processed_videos fuori dal Vault e senza motivo salvato: {len(to_remove)} ({dict(requeued_by_cr)})")
    if not dry_run and to_remove:
        db_data["processed_videos"] = [v for v in db_data.get("processed_videos", []) if v not in to_remove]
        cd.write_db(db_data)
        print("Rimessi in coda con successo.")
    return to_remove


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--benchmark", action="store_true")
    ap.add_argument("--transcripts-cache", default="")
    ap.add_argument("--structural-audit", action="store_true")
    ap.add_argument("--audit-vault", action="store_true")
    ap.add_argument("--limit", type=int, default=30)
    ap.add_argument("--requeue-discarded", action="store_true")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    if args.benchmark:
        run_benchmark(transcripts_cache=args.transcripts_cache or None)
        return

    with open(cd.DB_PATH, encoding="utf-8") as f:
        db_data = json.load(f)

    if args.structural_audit:
        anom = find_structural_anomalies(db_data)
        by_reason = Counter(x["reason"] for x in anom)
        print(f"Anomalie strutturali trovate nel Vault: {len(anom)} -> {dict(by_reason)}")
        for x in anom[:60]:
            print(f"  • [{x['reason']}] {x['creator']}: {x['video_title']} => {x['vault_title']}")
    if args.audit_vault:
        audit_vault_batch(db_data, limit=args.limit)
    if args.requeue_discarded:
        requeue_discarded_single_reviews(db_data, dry_run=not args.apply)


if __name__ == "__main__":
    main()
