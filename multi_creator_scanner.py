from concurrent.futures import ThreadPoolExecutor
import json
import os
import re

import requests
import cine_dashboard as cd
import video_verdict as vv


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MULTI_INDEX_PATH = os.path.join(BASE_DIR, "multi_creators_index.json")

CHANNELS = [
    ("Francesco Alò", "VLUU64x__-nUk0PiHv4Vmzs0NA"),
    ("I Criticoni", "VLUUqhjRUQGCnX4Y22kR_KD-Yg"),
    ("Mr. Marra", "VLUU_FaoEnCojZYsumBP_MFgfw"),
    ("Victorlaszlo88", "VLUUIfXF2g-jES4VTAPQzgIRUw"),
]

CTX = {
    "client": {
        "clientName": "WEB",
        "clientVersion": "2.20250101.00.00",
        "hl": "it",
        "gl": "IT",
    }
}


def build_or_load_multi_creator_index():
    if os.path.exists(MULTI_INDEX_PATH):
        try:
            with open(MULTI_INDEX_PATH, encoding="utf-8") as f:
                data = json.load(f)
            if len(data) > 3000:
                return data
        except Exception:
            pass

    print("📥 Costruisco l'indice completo dei canali: Francesco Alò, I Criticoni, Mr. Marra, Victorlaszlo88...")
    all_vids = []
    seen = set()

    for creator, browse_id in CHANNELS:
        payload = {"browseId": browse_id, "context": CTX}
        ch_count = 0
        while True:
            try:
                r = requests.post(
                    "https://www.youtube.com/youtubei/v1/browse?prettyPrint=false",
                    json=payload,
                    headers={"User-Agent": "Mozilla/5.0"},
                    timeout=20,
                )
                if r.status_code != 200:
                    break
                txt = r.text
                for vid in re.findall(r'"videoId":"([a-zA-Z0-9_-]{11})"', txt):
                    if vid not in seen:
                        seen.add(vid)
                        ch_count += 1
                        all_vids.append({"video_id": vid, "creator": creator})
                cont = re.findall(r'"continuationCommand":\{"token":"([^"]+)"', txt)
                if not cont:
                    break
                payload = {"continuation": cont[-1], "context": CTX}
            except Exception:
                break
        print(f"   • {creator:18} -> {ch_count} video indicizzati")

    with open(MULTI_INDEX_PATH, "w", encoding="utf-8") as f:
        json.dump(all_vids, f, ensure_ascii=False, indent=2)
    print(f"✅ Indice multi-creator salvato ({len(all_vids)} video totali)!")
    return all_vids


TITLE_NOISE = re.compile(
    r"\s*(?:"
    r"\((?:[^)]*(?:spoiler|home video|cinema|netflix|prime|disney|paramount|sky|mubi|apple|al cinema|tuttora|diretta\s+oscar)[^)]*)\)"
    r"|\[[^\]]*\]"
    r"|#\S+"
    r"|\b(?:ft\.?|feat\.?|by)\s+.*$"
    r"|\+\s*partecipazione.*$"
    r"|[:\-–]?\s*\(?\s*(?:no|con|senza)\s+spoiler\s*\)?"
    r"|:\s*\(?spoiler\)?\s*$"
    r")",
    re.I,
)
QUOTE_RE = re.compile(r'["“«]([^"“”»]{2,65})["”»]')
CULT_PREFIX = re.compile(r"^\s*(?:movieblog\s+)?(?:cine(?:ma)?\s*)?cult(?:\s+con\s+[^:]+)?\s*[:\-–]\s*", re.I)
NOT_TITLES = {"no spoiler", "spoiler", "con spoiler", "recensione", "cult", "film", "trailer", "criticoni"}


def clean_creator_title(raw):
    t = (raw or "").strip()
    for _ in range(3):
        t2 = TITLE_NOISE.sub("", t).strip(" -–—:|\"“”….")
        if t2 == t:
            break
        t = t2
    t = re.sub(r"\s*\((?:19|20)\d{2}\)\s*$", "", t)
    t = re.sub(r"(\w)-\s+(?=\w)", r"\1: ", t)
    return re.sub(r"\s{2,}", " ", t).strip()


def _valid_title(t, max_len=65):
    low = (t or "").lower().strip()
    return (
        2 <= len(low) <= max_len
        and low not in NOT_TITLES
        and "#" not in low
        and not low.startswith(("con ", "recensione "))
        and not re.search(r"criticoni|frusciante|monologo|moccia", low)
    )


def _split_director(text, strict=True):
    """'Titolo di Nome Cognome' -> (Titolo, regista). Solo se il regista ha l'aspetto di un nome proprio."""
    pat = (
        r"^(.+?)\s+di\s+((?:[A-ZÀ-Ú][\w'.À-ú\-]*\.?\s+){1,3}[A-ZÀ-Ú][\w'À-ú\-]+)$"
        if strict
        else r"^(.+?)\s+di\s+([A-ZÀ-Ú][\w'.À-ú\-]+(?:\s+[A-ZÀ-Ú][\w'.À-ú\-]+){0,3})$"
    )
    m = re.match(pat, text)
    if not m:
        return text, ""
    director = cd.normalize_director_name(m.group(2))
    return (m.group(1).strip(" -–—\"“”"), director) if director else (text, "")


def extract_single_movie_from_creator_title(creator, title):
    """
    Riconosce i formati di recensione singola di ciascun creator:
    - Francesco Alò: '"Titolo" di Regista - recensione'
    - I Criticoni: 'CRITICONI su “Titolo” di Regista' / 'Cine-Deathmatch su “Titolo”'
    - Mr. Marra: 'Ho Visto “Titolo”' / 'RECENSIONE “Titolo”' / '“Titolo” di Regista'
    - Victorlaszlo88: 'MovieBlog- 1118: Recensione Titolo' / 'VENEZIA 82: Titolo di Regista'
    - Rubriche CULT: 'CULT: “Titolo” con ...' / 'CULT CON DARIO...: TITOLO- Parte 2'
    Restituisce (None, "") se il titolo del video non indica una singola opera recensita.
    """
    t_strip = re.sub(r"\s+", " ", title).strip()
    t_no_noise = TITLE_NOISE.sub("", t_strip)
    t_low = t_strip.lower()
    t_check_low = t_no_noise.lower()
    is_explicit_review = bool(
        re.search(
            r"recension|movieblog|flashvic|brevic|superflash|vicseries|criticoni su|deathmatch|ho visto|abbiamo visto|\bcult\b"
            r"|^(?:venezia|cannes|berlino|roma|torino)\s*(?:punk|\d{2,4})?\s*:",
            t_low,
        )
    )

    if re.search(
        r"peggior|pegigo|\bflop\b|box office|\boscar\b|classifica|\battesi\b|pesce d'aprile|schifat|book review"
        r"|top\s*(?:ten|10|5|3)\b|worst|road to|dal peggiore|vs\.?\s|\bversus\b|\bnasce\b"
        r"|\btrilogia\b|\bsaga\b|\b\d+\s*&\s*\d+\b",
        t_check_low,
    ):
        return None, ""
    if re.search(r"\b\d+\s*(?:film|serie)\b|\bconsiglio\s+\d|\b\d\s*x\s*\d{2}\b|\d+x\d+|stagione|season|episodi?\b", t_low):
        return None, ""

    if not is_explicit_review:
        if t_strip.endswith("?") or re.search(
            r"trailer|teaser|reaction|dettagli|sull'uscita|data di uscita|annunciat|casting|riprese|rinviat|boicott"
            r"|rumor|leak|la clip|clip con|poster|spiegat|polemica|variante|vero doom|cosa vedremo|che sta succedendo"
            r"|ma che (?:è|e')|ricorda|intervista",
            t_low,
        ):
            return None, ""

    # 1. Rubriche CULT: il film è dopo il prefisso, tra virgolette o fino a "- Parte N"
    if CULT_PREFIX.match(t_strip):
        rest = re.sub(r"^recensione\s+", "", CULT_PREFIX.sub("", t_strip), flags=re.I)
        m_q = QUOTE_RE.search(rest)
        cand = m_q.group(1) if m_q else re.split(r"\s+(?:con|e\.\.\.)\s+|\s*[-–]\s*parte\s*\d|\s*\(", rest, flags=re.I)[0]
        cand = clean_creator_title(cand)
        if "..." in rest and not m_q:
            return None, ""
        return (cand.title() if cand.isupper() else cand, "") if _valid_title(cand) else (None, "")

    # 2. Titolo tra virgolette ("..." o “...” o «...»): una sola opera
    quoted = QUOTE_RE.findall(t_strip)
    if quoted and (creator in ("Francesco Alò", "I Criticoni", "Mr. Marra") or is_explicit_review):
        if len(quoted) > 1:
            return None, ""
        movie_title = clean_creator_title(quoted[0])
        m_dir = re.search(r'["”»]\s+di\s+([^-|\n(]+)', t_strip, re.I)
        director = cd.normalize_director_name(m_dir.group(1)) if m_dir else ""
        if _valid_title(movie_title):
            return movie_title, director

    # 3. Formato con pipe: "<Titolo> [di Regista] | RECENSIONE [No Spoiler]"
    m_pipe = re.match(r"^\s*([^|]+?)\s*\|\s*recensione\b", t_strip, re.I)
    if m_pipe:
        left = m_pipe.group(1).strip(" -–—\"“”")
        left = re.split(r"\s*:\s*|\s+è\s+un\s+", left, flags=re.I)[0].strip()
        left, dir_h = _split_director(left, strict=False)
        left = clean_creator_title(left)
        if _valid_title(left, 60):
            return left, dir_h

    # 4. Victorlaszlo88 / generico: "MovieBlog - NNN: Recensione <Titolo>", "MovieBlog 547- Recensione <Titolo>"
    m_rec = re.search(
        r"(?:^|[:\-–]\s*|\b(?:movieblog|flashvic|brevic|superflash|vicseries)\b[^:\-–]*[:\-–]\s*)(?:recensione|viconsiglio|vi\s+consiglio)\s+(?!di\s|sociologica|del\s)([^|\n]+)",
        t_strip,
        re.I,
    )
    if m_rec:
        # Nessuna separazione del regista: "La Fine di Oak Street" è un titolo intero.
        cand = re.split(r"\s+-\s+(?:ft|feat|con)\b|\s+\((?!\d{4}\))", m_rec.group(1), flags=re.I)[0]
        cand = re.split(r"\s+con\s+(?=[A-ZÀ-Ú][a-zà-ú])", cand)[0]
        cand = clean_creator_title(cand)
        if _valid_title(cand):
            return cand, ""

    # 4b. Episodi numerati MovieBlog senza la parola "Recensione" (es. "MovieBlog- 319: Chi Ha Incastrato Roger Rabbit?")
    m_mb_num = re.match(r"^\s*movieblog\s*[-–]?\s*\d+\s*[:\-–]\s*([^|\n]+)$", t_strip, re.I)
    if m_mb_num:
        cand = re.split(r"\s+-\s+(?:ft|feat|con)\b|\s+\((?!\d{4}\))", m_mb_num.group(1), flags=re.I)[0]
        cand = clean_creator_title(cand)
        if _valid_title(cand):
            return cand, ""

    # 5. Festival di Victorlaszlo88: "VENEZIA 82: Titolo di Regista"
    m_fest = re.match(r"^(?:venezia|cannes|berlino|roma|torino)\s*(?:punk|\d{2,4})?\s*:\s*(.+)$", t_strip, re.I)
    if m_fest:
        cand, dir_h = _split_director(m_fest.group(1).strip(), strict=True)
        cand = clean_creator_title(cand)
        if dir_h and _valid_title(cand):
            return cand, dir_h

    return None, ""


def process_creator_video(v_entry, judge_fn=vv.judge):
    vid = v_entry["video_id"]
    creator = v_entry["creator"]
    meta = cd.get_video_metadata(vid)
    if not meta:
        return vid, creator, None, []

    title = meta["title"]
    t_low = title.lower()
    if any(w in t_low for w in ("peggiori film", "il peggio", "flop dell")):
        meta["verdict_record"] = {
            "at": vv.now_iso(),
            "creator": creator,
            "video_title": title,
            "verdict": "negative",
            "status": "rejected_negative_list",
            "reason": "lista peggiori/flop",
        }
        return vid, creator, meta, []

    desc = meta["description"]
    explicit_title_yr = meta.get("inferred_year")
    max_yr = meta.get("max_video_year", 2026)

    # 1. Recensione singola: giudizio affidato a video_verdict (mai ai commenti dei fan!)
    single_title, dir_hint = extract_single_movie_from_creator_title(creator, title)
    if single_title:
        rec_v = judge_fn(vid, title, creator)
        rec_meta = {
            **rec_v,
            "creator": creator,
            "video_title": title,
            "extracted_title": single_title,
        }
        if rec_v.get("verdict") is None:
            rec_meta["status"] = "pending"
            meta["verdict_record"] = rec_meta
            meta["verdict_pending"] = True
            return vid, creator, meta, []

        if not vv.is_recommended(rec_v):
            v_lbl = rec_v.get("verdict") or "other"
            rec_meta["status"] = f"rejected_{v_lbl}"
            meta["verdict_record"] = rec_meta
            return vid, creator, meta, []

        work_yr = explicit_title_yr or vv.year_hint(rec_v)
        pub_yr = vv.published_year(rec_v)
        upper_yr = max([y for y in (pub_yr, work_yr) if isinstance(y, int)] or [max_yr])
        is_cult = bool(CULT_PREFIX.match(title)) or (isinstance(work_yr, int) and work_yr <= 2000)
        cat = (
            "show"
            if (
                rec_v.get("kind") == "show"
                or re.search(r"\bvicseries\b|\bminiserie\b|\bserie\s+animata\b", t_low)
            )
            else "movie"
        )
        final_dir = dir_hint or cd.normalize_director_name(rec_v.get("director") or "")
        orig_hint = (rec_v.get("original_title") or "").strip()

        rec_meta["status"] = "recommended"
        meta["verdict_record"] = rec_meta
        return (
            vid,
            creator,
            meta,
            [
                {
                    "raw_title": single_title,
                    "orig_title": orig_hint,
                    "category": cat,
                    "strict_category": True,
                    "timestamp": "00:00",
                    "seconds": 0,
                    "inferred_year": work_yr,
                    "max_video_year": upper_yr,
                    "is_classic": is_cult,
                    "director_hint": final_dir,
                }
            ],
        )

    # 2. Listoni / Classifiche positive coi timestamp in descrizione
    is_list_video = (
        any(
            w in t_low
            for w in (
                "migliori film",
                "top ",
                "consigli",
                "film preferiti",
                "film del 20",
                "film del decennio",
            )
        )
        and "attesi" not in t_low
        and "peggiori" not in t_low
    )
    if not is_list_video:
        return vid, creator, meta, []

    items = []
    in_neg = False
    for raw_line in desc.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        up = line.upper().strip(": -►•*")
        if up in {"PEGGIO", "IL PEGGIO", "FLOP", "SCONSIGLIATI", "I PEGGIORI"}:
            in_neg = True
            continue
        if up in {"MEGLIO", "IL MEGLIO", "TOP", "CONSIGLIATI", "I MIGLIORI"}:
            in_neg = False
            continue
        if in_neg:
            continue

        ts_m = re.search(r"\b(\d{1,2}:\d{2}(?::\d{2})?)\b", line)
        if not ts_m:
            continue
        ts = ts_m.group(1)
        cleaned = re.sub(r"https?://\S+", "", line).replace(ts, "")
        cleaned = re.sub(
            r"\([^\)]*(?:sky|netflix|prime|sala|noleggio|disney|mubi|apple|hbo|disponibile)[^\)]*\)",
            "",
            cleaned,
            flags=re.I,
        )
        m_quoted = re.search(r'["“«]([^"”»]{2,55})["”»]', cleaned)
        if m_quoted:
            cleaned = m_quoted.group(1).strip()
        else:
            cleaned = cleaned.strip(" -–—:•►*\t")

        c_low = cleaned.lower()
        bad_chapter_words = (
            "intro",
            "introduzione",
            "spiegazione",
            "conclusioni",
            "outro",
            "saluti",
            "considerazioni",
            "menzioni",
            "fine",
            "classifica",
            "bonus",
            "sponsor",
        )
        if (
            not cleaned
            or len(cleaned) < 2
            or len(cleaned) > 55
            or c_low in bad_chapter_words
            or any(c_low.startswith(bw + " ") for bw in bad_chapter_words)
            or "guardate tutti" in c_low
        ):
            continue
        items.append(
            {
                "raw_title": cleaned,
                "category": "movie",
                "timestamp": ts,
                "seconds": cd.timestamp_to_seconds(ts),
                "inferred_year": explicit_title_yr,
                "max_video_year": max_yr,
                "is_classic": False,
                "director_hint": "",
            }
        )

    return vid, creator, meta, (items if len(items) >= 3 else [])


def norm_key_title(s):
    s = (s or "").lower()
    s = re.sub(r"[-–—:]", " ", s)
    s = re.sub(r"\b(e|ed|il|lo|la|i|gli|le|del|dello|della|dei|degli|delle|the|of|and)\b", " ", s)
    return re.sub(r"[^a-z0-9]+", "", s)


def find_matching_movie_key(
    items_dict,
    raw_title,
    target_year=None,
    dir_hint="",
    category=None,
    orig_title="",
    is_classic=False,
):
    """
    Cerca un'opera già presente nel Vault verificando tipo (film/serie), anno e regista
    per non agganciare mai omonimi sbagliati (es. serie 'Invincible' vs film 2001).
    """
    allowed_cats = (category,) if category in ("movie", "show") else ("movie", "show")
    raw_set = {x.lower().strip() for x in (raw_title, orig_title) if x and x.strip()}
    norm_set = {norm_key_title(x) for x in (raw_title, orig_title) if norm_key_title(x)}
    if not raw_set:
        return None

    candidates = []
    for k, it in items_dict.items():
        if it.get("category") not in allowed_cats:
            continue
        it_t = (it.get("it_title") or "").lower().strip()
        or_t = (it.get("orig_title") or "").lower().strip()
        if (raw_set & {it_t, or_t}) or (norm_set & ({norm_key_title(it_t), norm_key_title(or_t)} - {""})):
            candidates.append((k, it))

    if not candidates:
        return None

    if dir_hint:
        dh_low = dir_hint.lower()
        for k, it in candidates:
            inferred_dirs = " ".join(cd.infer_item_metadata_for_ui(it)[0]).lower()
            if dh_low in (it.get("director") or "").lower() or dh_low in inferred_dirs:
                return k

    if target_year:
        near = [
            (k, it)
            for k, it in candidates
            if isinstance(it.get("year"), int)
            and abs(it["year"] - target_year) <= 2
        ]
        if near:
            return near[0][0]
        if any(
            isinstance(it.get("year"), int) and abs(it["year"] - target_year) > 5
            for _, it in candidates
        ):
            return None

    if is_classic:
        classic_cands = [
            (k, it)
            for k, it in candidates
            if isinstance(it.get("year"), int) and it["year"] <= 2005
        ]
        if classic_cands:
            classic_cands.sort(key=lambda x: x[1].get("year") or 0)
            return classic_cands[0][0]
        if any(isinstance(it.get("year"), int) and it["year"] > 2010 for _, it in candidates):
            return None

    # Se ci sono più omonimi di epoche lontane e non abbiamo né anno né regista, non indovinare alla cieca
    known_years = [it["year"] for _, it in candidates if isinstance(it.get("year"), int)]
    if len(known_years) >= 2 and (max(known_years) - min(known_years)) > 4:
        return None

    candidates.sort(key=lambda x: x[1].get("year") or 0, reverse=True)
    return candidates[0][0]


def record_verdict_outcome(verdicts_map, processed_set, vid, meta):
    """Salva il verdetto/motivo dello scarto in db_data['video_verdicts'] e gestisce i tentativi in sospeso."""
    vrec = (meta or {}).get("verdict_record")
    if not vrec:
        processed_set.add(vid)
        return False
    prev = verdicts_map.get(vid) or {}
    if meta.get("verdict_pending"):
        attempts = int(prev.get("attempts") or 0) + 1
        gave_up = attempts >= vv.MAX_ATTEMPTS
        verdicts_map[vid] = {
            **vrec,
            "attempts": attempts,
            "status": "gave_up" if gave_up else "pending",
        }
        if gave_up:
            processed_set.add(vid)
        return False
    verdicts_map[vid] = {**vrec, "attempts": int(prev.get("attempts") or 0) + 1}
    processed_set.add(vid)
    return True


def main():
    headers = cd.get_trakt_headers()
    with open(cd.DB_PATH, encoding="utf-8") as f:
        db_data = json.load(f)
    watched_imdb = set(db_data.get("watched_imdb", []))
    ratings_imdb = db_data.get("ratings_imdb", {})

    processed_set = set(db_data.get("processed_videos", []))
    verdicts_map = db_data.setdefault("video_verdicts", {})
    all_multi = build_or_load_multi_creator_index()
    total_multi = len(all_multi)

    pending = [
        (idx + 1, entry)
        for idx, entry in enumerate(all_multi)
        if entry["video_id"] not in processed_set
    ]
    print(
        f"📊 Multi-Creator Scanner: {total_multi - len(pending)}/{total_multi} già completati. "
        f"In coda: {len(pending)} video."
    )

    by_imdb = {
        it["imdb_id"]: k
        for k, it in db_data["items"].items()
        if it.get("category") in ("movie", "show") and it.get("imdb_id")
    }

    batch_size = 25
    for b_start in range(0, len(pending), batch_size):
        batch = pending[b_start : b_start + batch_size]
        f_idx = batch[0][0]
        l_idx = batch[-1][0]
        cr_name = batch[0][1]["creator"]
        print(f"\n--- [{cr_name}] Video #{f_idx}..#{l_idx} / {total_multi} ---")
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(process_creator_video, [x[1] for x in batch]))

        new_to_enrich = []
        for vid, creator, meta, items in results:
            if not meta:
                continue
            if not record_verdict_outcome(verdicts_map, processed_set, vid, meta):
                continue
            for raw in items:
                explicit_yr = raw.get("inferred_year")
                k = find_matching_movie_key(
                    db_data["items"],
                    raw["raw_title"],
                    target_year=explicit_yr,
                    dir_hint=raw.get("director_hint", ""),
                    category=raw.get("category"),
                    orig_title=raw.get("orig_title", ""),
                    is_classic=raw.get("is_classic", False),
                )
                rec = {
                    "creator": creator,
                    "video_id": vid,
                    "video_title": meta["title"],
                    "timestamp": raw["timestamp"],
                    "seconds": raw["seconds"],
                    "mentioned_as": raw["raw_title"],
                }
                if k and k in db_data["items"]:
                    db_data["items"][k]["recommendations"].append(rec)
                    if vid in verdicts_map:
                        verdicts_map[vid]["status"] = "accepted"
                        verdicts_map[vid]["imdb_id"] = db_data["items"][k].get("imdb_id")
                else:
                    raw["inferred_year"] = explicit_yr
                    new_to_enrich.append((raw, rec))

        if new_to_enrich:
            print(f"    + Arricchisco {len(new_to_enrich)} opere consigliate da {cr_name}...")
            with ThreadPoolExecutor(max_workers=8) as pool:
                enriched = list(
                    pool.map(
                        lambda x: (
                            cd.enrich_movie(x[0], headers, {}, check_ch=False),
                            x[1],
                        ),
                        new_to_enrich,
                    )
                )
            for info, rec in enriched:
                tt = info.get("imdb_id")
                vid_r = rec["video_id"]
                if not tt:
                    if vid_r in verdicts_map:
                        verdicts_map[vid_r]["status"] = "not_found"
                    continue
                if tt in by_imdb and by_imdb[tt] in db_data["items"]:
                    db_data["items"][by_imdb[tt]]["recommendations"].append(rec)
                else:
                    info["recommendations"] = [rec]
                    db_data["items"][info["id"]] = info
                    by_imdb[tt] = info["id"]
                if vid_r in verdicts_map:
                    verdicts_map[vid_r]["status"] = "accepted"
                    verdicts_map[vid_r]["imdb_id"] = tt

        db_data["processed_videos"] = list(processed_set)
        cd.save_db(db_data)
        cd.generate_html(db_data, watched_imdb, ratings_imdb)
        print(
            f"    💾 Salvato checkpoint multi-creator (#{l_idx}/{total_multi}) — Opere nel Vault: {len(db_data['items'])}"
        )


if __name__ == "__main__":
    main()
