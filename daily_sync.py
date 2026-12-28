"""
Momo Vault — Daily Autonomous Production Sync (GitHub Actions & Local Cron)
Controlla i nuovi video pubblicati dai 5 canali YouTube, sincronizza Trakt (visti + voti)
e rigenera il catalogo, le recensioni e la pagina web. Con --offline usa solo i dati locali.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import argparse
import html
import json
import os
import re
import time
from zoneinfo import ZoneInfo
import requests

import cine_dashboard as cd
import multi_creator_scanner as mcs
import personal_recommender as pr
import video_verdict as vv

ALL_CHANNELS = [
    ("Federico Frusciante", "UCeiW1AdgyfDyW5wPLjZqH2Q"),
    ("Francesco Alò", "UC64x__-nUk0PiHv4Vmzs0NA"),
    ("I Criticoni", "UCqhjRUQGCnX4Y22kR_KD-Yg"),
    ("Mr. Marra", "UC_FaoEnCojZYsumBP_MFgfw"),
    ("Victorlaszlo88", "UCIfXF2g-jES4VTAPQzgIRUw"),
]

CREATOR_BADGES = {
    "Federico Frusciante": "🔴 **Federico Frusciante**",
    "Victorlaszlo88": "🔵 **Victorlaszlo88**",
    "Francesco Alò": "🩵 **Francesco Alò**",
    "Piero Scaruffi": "🟣 **Piero Scaruffi**",
    "Roger Ebert": "🟡 **Roger Ebert**",
    "Mr. Marra": "🟠 **Mr. Marra**",
    "I Criticoni": "🟢 **I Criticoni**",
}


def today_ch_str():
    return datetime.now(ZoneInfo("Europe/Zurich")).strftime("%Y-%m-%d")


def clean_md_link_text(text):
    t = html.unescape(str(text or ""))
    t = re.sub(r"\s+", " ", t).strip()
    return t.replace("|", "·").replace("[", "(").replace("]", ")")


def clean_md_url(url):
    u = str(url or "").strip()
    return u.replace(" ", "%20").replace("(", "%28").replace(")", "%29")


def format_work_title(item):
    cat = item.get("category") or "movie"
    title = item.get("it_title") or item.get("title") or item.get("raw_title") or "Opera"
    year = item.get("year")
    is_show = cat == "show" or item.get("media_type") == "show"
    suffix = " 📺" if is_show else ""
    return f"{title} ({year}){suffix}" if year else f"{title}{suffix}"


def format_work_url(item):
    tt = item.get("imdb_id", "")
    if tt:
        slug = "shows" if (item.get("category") == "show" or item.get("media_type") == "show") else "movies"
        return f"https://app.trakt.tv/{slug}/{tt}"
    return item.get("external_url", "")


def make_log_entry(creator, work_title, work_url, source_label, source_url, date_str=None):
    return {
        "date": date_str or today_ch_str(),
        "creator": creator,
        "work_title": work_title,
        "work_url": work_url,
        "source_label": source_label,
        "source_url": source_url,
    }


def fetch_latest_channel_videos(creator, channel_id, max_vids=15):
    """
    Recupera gli ultimi video pubblicati sul canale tramite RSS ufficiale YouTube
    (zero blocchi IP su GitHub Actions) con fallback su InnerTube browse.
    """
    vids = []
    try:
        r = requests.get(
            f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}",
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=10,
        )
        if r.status_code == 200:
            vids = list(
                dict.fromkeys(re.findall(r"<yt:videoId>([^<]+)</yt:videoId>", r.text))
            )
    except Exception:
        pass

    if not vids:
        try:
            r = requests.post(
                "https://www.youtube.com/youtubei/v1/browse?prettyPrint=false",
                json={"browseId": channel_id, "context": mcs.CTX},
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=12,
            )
            if r.status_code == 200:
                vids = list(
                    dict.fromkeys(re.findall(r'"videoId":"([a-zA-Z0-9_-]{11})"', r.text))
                )
        except Exception:
            pass

    return [{"video_id": v, "creator": creator} for v in vids[:max_vids]]


EBERT_POS_WORDS = (
    "masterpiece",
    "triumph",
    "brilliant",
    "extraordinary",
    "gem",
    "thrilling",
    "magnificent",
    "wonderful",
    "compelling",
    "stunning",
    "superb",
    "essential",
    "tour de force",
    "riveting",
    "exquisite",
    "unforgettable",
    "crowd-pleasing",
    "more heart",
    "exalting",
    "entertainingly",
    "emotional center",
    "terrific",
    "gripping",
    "captivating",
    "impressive",
)
EBERT_NEG_WORDS = (
    "forgets to",
    "fun enough if",
    "incorporeal",
    "watered-down",
    "suffers from",
    "disappointing",
    "tedious",
    "dull",
    "mess",
    "mediocre",
    "fails",
    "forgettable",
    "uninspired",
    "clunky",
    "lifeless",
    "boring",
    "disaster",
    "shallow",
    "hollow",
    "squanders",
    "tiresome",
    "misfire",
)


def sync_latest_rogerebert_feed(db_data, headers, ch_map, daily_log=None):
    """
    Scarica le ultime recensioni da https://www.rogerebert.com usando il bypass
    Cloudflare/WordPress (/reviews/feed?feed=&_rating_filter=30%2C40&_paged=N
    e /reviews/<slug>/feed?feed=) per filtrare SOLO sulle vere STELLE (>= 3.0 su 4)!
    """
    if daily_log is None:
        daily_log = []
    processed_set = set(db_data.get("processed_videos", []))
    new_ebert = []
    ua_headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"}

    # 1. Leggi le prime 3 pagine dell'archivio filtrato direttamente per >= 3.0 stelle (30..40)
    candidate_links = []
    for pg in (1, 2, 3):
        u = f"https://www.rogerebert.com/reviews/feed?feed=&_rating_filter=30%2C40&_paged={pg}"
        try:
            r = requests.get(u, headers=ua_headers, timeout=15)
            if r.status_code == 200:
                cards = re.findall(
                    r'<a href="(https://www\.rogerebert\.com/reviews/[^"]+)"[^>]*>.*?<span>(.*?)</span>.*?filled\s+(star\d+)',
                    r.text,
                    re.S,
                )
                for link, raw_t, star_cls in cards:
                    stars = 0.5 if star_cls == "star5" else int(star_cls.replace("star", "")) / 10.0
                    if stars >= 3.0:
                        candidate_links.append((link.strip().rstrip("/"), html.unescape(raw_t).strip(), stars, False))
        except Exception:
            pass

    # 2. Controlla anche il feed Great Movies (sempre 4.0 stelle)
    try:
        r_gm = requests.get("https://www.rogerebert.com/category/great-movies/feed", headers=ua_headers, timeout=12)
        if r_gm.status_code == 200:
            for item_xml in re.findall(r"<item>(.*?)</item>", r_gm.text, re.S):
                m_t = re.search(r"<title>(.*?)</title>", item_xml)
                m_l = re.search(r"<link>(.*?)</link>", item_xml)
                if m_t and m_l:
                    candidate_links.append((m_l.group(1).strip().rstrip("/"), m_t.group(1).strip(), 4.0, True))
    except Exception:
        pass

    seen_slugs = set()
    for link, raw_title, stars, is_great in candidate_links:
        slug = link.split("/")[-1]
        if slug in seen_slugs:
            continue
        seen_slugs.add(slug)
        vid = f"ebert_{slug}"
        if vid in processed_set:
            continue

        # Verifica JSON-LD della singola recensione via /feed?feed= per leggere ratingValue, regista e anno
        title = re.sub(r"\s*\(\d{4}\)\s*$", "", raw_title).strip()
        m_yr = re.search(r"-(202\d)$", slug)
        yr = int(m_yr.group(1)) if m_yr else 2026
        director_hint = ""
        try:
            r_det = requests.get(f"{link}/feed?feed=", headers=ua_headers, timeout=12, allow_redirects=False)
            if r_det.status_code == 200:
                m_rv = re.search(r'"ratingValue":\s*([0-9.]+)', r_det.text)
                if m_rv:
                    stars = float(m_rv.group(1))
                if not is_great and stars < 3.0:
                    processed_set.add(vid)
                    continue
                m_dir = re.search(r'"director":\s*\{"@type":\s*"Person",\s*"name":\s*"([^"]+)"\}', r_det.text)
                if m_dir:
                    director_hint = m_dir.group(1).strip()
                m_dc = re.search(r'"dateCreated":\s*"(\d{4})-', r_det.text)
                if m_dc:
                    yr = int(m_dc.group(1))
        except Exception:
            pass

        badge = "★ Great Movie" if is_great else f"★ {stars:g}/4"
        new_ebert.append((vid, title, yr, link, badge, director_hint))

    print(f"  • {'RogerEbert.com':20s}: {len(new_ebert)} nuove recensioni >= 3.0★ verificate")
    for vid, title, yr, link, badge, director_hint in new_ebert:
        processed_set.add(vid)
        rec = {
            "creator": "Roger Ebert",
            "video_id": vid,
            "video_title": "Roger Ebert",
            "timestamp": "",
            "seconds": 0,
            "external_rec_url": link,
            "mentioned_as": title,
        }
        is_tv = "-tv-review-" in link
        cat = "show" if is_tv else "movie"
        m_slug = "shows" if is_tv else "movies"
        k = mcs.find_matching_movie_key(db_data["items"], title, target_year=yr, category=cat)
        if k and k in db_data["items"]:
            existing_eb = [r for r in db_data["items"][k].get("recommendations", []) if r.get("creator") == "Roger Ebert"]
            if existing_eb:
                existing_eb[0]["external_rec_url"] = link
            else:
                db_data["items"][k]["recommendations"].append(rec)
                tt = db_data["items"][k].get("imdb_id", "")
                daily_log.append(
                    make_log_entry(
                        "Roger Ebert",
                        format_work_title(db_data["items"][k]),
                        f"https://app.trakt.tv/{m_slug}/{tt}" if tt else "",
                        f"🔗 Recensione ({badge})",
                        link,
                    )
                )
        else:
            enr = cd.enrich_movie(
                {
                    "raw_title": title,
                    "category": cat,
                    "inferred_year": yr,
                    "max_video_year": 2026,
                    "is_classic": False,
                    "director_hint": director_hint,
                },
                headers,
                ch_map,
                check_ch=True,
            )
            if enr.get("imdb_id"):
                if is_tv:
                    enr["category"] = "show"
                    enr["media_type"] = "show"
                fid = enr["id"]
                if fid not in db_data["items"]:
                    enr["recommendations"] = [rec]
                    db_data["items"][fid] = enr
                else:
                    db_data["items"][fid]["recommendations"].append(rec)
                daily_log.append(
                    make_log_entry(
                        "Roger Ebert",
                        format_work_title(enr),
                        f"https://app.trakt.tv/{m_slug}/{enr.get('imdb_id')}",
                        f"🔗 Recensione ({badge})",
                        link,
                    )
                )

    db_data["processed_videos"] = list(processed_set)

def sync_latest_scaruffi_cinema(db_data, headers, ch_map, daily_log=None):
    """
    Controlla https://www.scaruffi.com/cinema/best26.html e chro020.html
    per eventuali nuovi film >= 7.0 aggiunti da Piero Scaruffi.
    """
    if daily_log is None:
        daily_log = []
    processed_set = set(db_data.get("processed_videos", []))
    new_scar = []
    for p_name, def_yr in (("best26.html", 2026), ("best25.html", 2025), ("chro020.html", 2025)):
        u = f"https://www.scaruffi.com/cinema/{p_name}"
        try:
            r = requests.get(u, headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
            if r.status_code != 200:
                continue
            for line in r.text.splitlines():
                m = re.search(
                    r"(?:<br>|^)\s*([789]\.\d)\s+(?:<a\s+href=([^>]+)>)?([^<:]+?)(?:</a>)?\s*:?\s*<b>(.*?)</b>(?:\s*\(([^\)]+)\))?",
                    line,
                    re.I,
                )
                if not m:
                    continue
                score = m.group(1).strip()
                href = (m.group(2) or "").strip("\"'").lstrip("./")
                director = re.sub(r"<.*?>", "", m.group(3)).strip()
                raw_titles = re.sub(r"<.*?>", "", m.group(4)).strip()
                raw_titles = re.sub(r"\s+review\s*$", "", raw_titles, flags=re.I).strip()
                parts = [p.strip(" `") for p in raw_titles.split("/") if p.strip(" `")]
                if not parts:
                    continue
                paren = (m.group(5) or "").strip()
                m_yr = re.search(r"\b(202\d)\b", paren)
                yr = int(m_yr.group(1)) if m_yr else def_yr
                slug = re.sub(r"\W+", "", parts[-1].lower())
                vid = f"scaruffi_{slug}_{yr}"
                if vid in processed_set:
                    continue
                link = f"https://www.scaruffi.com/{href}" if (href and not href.startswith("http")) else u
                new_scar.append((vid, parts[-1], director, yr, link, score))
        except Exception:
            pass

    print(f"  • {'Piero Scaruffi':20s}: {len(new_scar)} nuovi film >=7.0 da verificare")
    for vid, title, director, yr, link, score in new_scar:
        processed_set.add(vid)
        rec = {
            "creator": "Piero Scaruffi",
            "video_id": vid,
            "video_title": "Piero Scaruffi",
            "timestamp": "",
            "seconds": 0,
            "external_rec_url": link,
            "mentioned_as": title,
        }
        k = mcs.find_matching_movie_key(db_data["items"], title, target_year=yr, dir_hint=director)
        if k and k in db_data["items"]:
            if not any(r.get("creator") == "Piero Scaruffi" for r in db_data["items"][k].get("recommendations", [])):
                db_data["items"][k]["recommendations"].append(rec)
                tt = db_data["items"][k].get("imdb_id", "")
                daily_log.append(
                    make_log_entry(
                        "Piero Scaruffi",
                        format_work_title(db_data["items"][k]),
                        f"https://app.trakt.tv/movies/{tt}" if tt else "",
                        f"🔗 Scheda Scaruffi ({score}/10)",
                        link,
                    )
                )
        else:
            enr = cd.enrich_movie(
                {
                    "raw_title": title,
                    "category": "movie",
                    "inferred_year": yr,
                    "max_video_year": 2026,
                    "is_classic": False,
                    "director_hint": director,
                },
                headers,
                ch_map,
                check_ch=True,
            )
            if enr.get("imdb_id"):
                fid = enr["id"]
                if fid not in db_data["items"]:
                    enr["recommendations"] = [rec]
                    db_data["items"][fid] = enr
                else:
                    db_data["items"][fid]["recommendations"].append(rec)
                daily_log.append(
                    make_log_entry(
                        "Piero Scaruffi",
                        format_work_title(enr),
                        f"https://app.trakt.tv/movies/{enr.get('imdb_id')}",
                        f"🔗 Scheda Scaruffi ({score}/10)",
                        link,
                    )
                )

    db_data["processed_videos"] = list(processed_set)


def _extract_frusciante_single_subject(meta):
    title = meta["title"]
    desc = meta["description"]
    if "meglio del peggio" in title.lower():
        return "", "", ""
    if re.search(r"lista dei (?:dischi|libri) citati\s*:", desc, re.I):
        return "", "", ""

    director_from_title = ""
    m_dir = re.search(
        r"\(\d{4}\)\s*(?:di|-)\s*([^-(\n]+?)(?:\s*-\s*(?:minirece|richiest|febbraio|marzo|aprile|maggio|giugno|luglio|agosto|settembre|ottobre|novembre|dicembre|gennaio)|$)",
        title,
        re.I,
    )
    if m_dir:
        director_from_title = cd.normalize_director_name(m_dir.group(1).strip())

    subject_title = ""
    amazon_url = ""
    m_desc = re.search(
        r"Lista dei film citati:\s*\n\s*([^\n►]+)(?:►\s*(https?://\S+))?",
        desc,
        re.I,
    )
    if m_desc:
        subject_title = m_desc.group(1).strip(" -•*")
        subject_title = re.sub(r"\(\s*(?:19\d{2}|20\d{2})\s*\).*$", "", subject_title).strip(" -–—")
        amazon_url = m_desc.group(2) or ""
    elif re.search(r"\((?:19\d{2}|20\d{2})\)", title) or re.match(
        r"^(?:patreon|frusciante al cinema|minirece)\b", title, re.I
    ):
        t_clean = re.sub(
            r"^(?:patreon|frusciante al cinema|minirece[^\:]*)\s*:\s*",
            "",
            title,
            flags=re.I,
        )
        t_clean = re.sub(r"\(\d{4}\).*$", "", t_clean)
        t_clean = re.split(r"\s+di\s+[A-ZÀ-Ú]", t_clean)[0].strip(" -–—\"“”")
        subject_title = t_clean

    bad_titles = {"le recensioni", "frusciante", "best of", "il meglio"}
    if not subject_title or len(subject_title) < 2 or any(b in subject_title.lower() for b in bad_titles):
        return "", "", ""
    return subject_title, director_from_title, amazon_url


def process_candidate_video(v_entry, judge_fn=vv.judge):
    vid = v_entry["video_id"]
    creator = v_entry["creator"]
    if creator == "Federico Frusciante":
        meta = cd.get_video_metadata(vid)
        if not meta:
            return vid, creator, None, []
        if meta.get("format") == "single_review" and meta.get("category") == "movie":
            ts_items = cd.extract_timestamped_lines(
                meta["description"],
                meta["category"],
                meta.get("inferred_year"),
                video_id=vid,
                is_classic=meta.get("is_classic", False),
                max_video_year=meta.get("max_video_year", 2026),
                director_hint=cd.extract_director_hint_from_video_title(meta["title"]),
            )
            if len(ts_items) >= 2:
                return (
                    vid,
                    creator,
                    meta,
                    [x for x in ts_items if (x.get("category") or "movie") in ("movie", "show")],
                )
            subj, dir_h, amz_url = _extract_frusciante_single_subject(meta)
            if not subj:
                return vid, creator, meta, []
            rec_v = judge_fn(vid, meta["title"], creator)
            rec_meta = {
                **rec_v,
                "creator": creator,
                "video_title": meta["title"],
                "extracted_title": subj,
            }
            if rec_v.get("verdict") is None:
                rec_meta["status"] = "pending"
                meta["verdict_record"] = rec_meta
                meta["verdict_pending"] = True
                return vid, creator, meta, []
            if not vv.is_recommended(rec_v):
                rec_meta["status"] = f"rejected_{rec_v.get('verdict') or 'other'}"
                meta["verdict_record"] = rec_meta
                return vid, creator, meta, []

            work_yr = meta.get("inferred_year") or vv.year_hint(rec_v)
            pub_yr = vv.published_year(rec_v)
            upper_yr = max([y for y in (pub_yr, work_yr) if isinstance(y, int)] or [meta.get("max_video_year", 2026)])
            cat = "show" if rec_v.get("kind") == "show" else "movie"
            rec_meta["status"] = "recommended"
            meta["verdict_record"] = rec_meta
            return (
                vid,
                creator,
                meta,
                [
                    {
                        "raw_title": subj,
                        "orig_title": (rec_v.get("original_title") or "").strip(),
                        "category": cat,
                        "strict_category": True,
                        "timestamp": "00:00",
                        "seconds": 0,
                        "inferred_year": work_yr,
                        "max_video_year": upper_yr,
                        "is_classic": bool(work_yr and work_yr <= 2000),
                        "director_hint": dir_h or cd.normalize_director_name(rec_v.get("director") or ""),
                        "amazon_url": amz_url,
                    }
                ],
            )
        items = [
            x
            for x in cd.extract_positive_items_from_video(vid, meta, verify_transcripts=True)
            if (x.get("category") or "movie") in ("movie", "show")
        ]
        return vid, creator, meta, items
    return mcs.process_creator_video(v_entry, judge_fn=judge_fn)


def _apply_offers(item, ch_f, it_f, no_f):
    old_ch = [p.get("name") for p in (item.get("ch_flatrate") or [])]
    item["ch_flatrate"] = ch_f
    item["it_flatrate"] = it_f
    item["no_flatrate"] = no_f
    return old_ch != [p.get("name") for p in ch_f]


def refresh_streaming_catalog(db_data, max_search=200, id_chunk=300):
    """
    Aggiorna OGNI GIORNO le piattaforme CH / IT / NO di tutti i titoli del Vault senza rate-limit:
    1) Valida i jw_id (tm=film, ts=serie), rimuove vecchi link watchnow.trakt.tv e separa i canali extra.
    2) Titoli con ID JustWatch noto: refresh completo via `nodes(ids)` da 300 titoli/richiesta (~35 richieste totali).
    3) Titoli senza ID: ricerca filtrata per tipo (MOVIE/SHOW) con IMDb + fallback titolo/anno.
    """
    cd._JW_STATE["blocked"] = False
    jw_checked = db_data.setdefault("jw_checked", {})
    today_str = today_ch_str()
    items = db_data.get("items", {})
    watched = set(db_data.get("watched_imdb") or [])

    av_items = [
        (k, it) for k, it in items.items()
        if it.get("category") in ("movie", "show") and it.get("imdb_id")
    ]
    for _, it in av_items:
        jid = it.get("jw_id") or ""
        expected_pfx = "ts" if it.get("category") == "show" else "tm"
        if jid and not jid.startswith(expected_pfx):
            # Era agganciato al tipo sbagliato (es. film omonimo invece della serie): riazzera
            it.pop("jw_id", None)
            it["ch_flatrate"] = []
            it["it_flatrate"] = []
            it["no_flatrate"] = []
            jw_checked.pop(it["imdb_id"], None)
        for fk in ("ch_flatrate", "it_flatrate", "no_flatrate"):
            if it.get(fk):
                it[fk] = cd.clean_offer_list(it[fk])

    with_id = [(k, it) for k, it in av_items if it.get("jw_id")]
    chunks = [with_id[i:i + id_chunk] for i in range(0, len(with_id), id_chunk)]

    updated_ch = refreshed = failed = 0
    for idx, chunk in enumerate(chunks):
        if idx > 0:
            time.sleep(0.25)
        try:
            res = cd.fetch_justwatch_offers_by_ids([it["jw_id"] for _, it in chunk])
        except Exception:
            failed += len(chunk)
            continue
        for _, it in chunk:
            offers = res.get(it["jw_id"])
            if offers is None:
                it.pop("jw_id", None)
                continue
            updated_ch += _apply_offers(it, *offers)
            jw_checked[it["imdb_id"]] = today_str
            refreshed += 1

    candidates = []
    for k, it in av_items:
        if it.get("jw_id"):
            continue
        tt = it["imdb_id"]
        q_title = it.get("orig_title") or it.get("it_title")
        if not q_title or jw_checked.get(tt) == today_str:
            continue
        yr = it.get("year") if isinstance(it.get("year"), int) else 0
        has_unverified_offers = bool(it.get("ch_flatrate") or it.get("it_flatrate") or it.get("no_flatrate"))
        candidates.append((
            not has_unverified_offers,
            tt in watched,
            jw_checked.get(tt, ""),
            -yr,
            k,
            tt,
            q_title,
            it.get("it_title") or "",
            yr or None,
            it.get("category") or "movie",
        ))
    candidates.sort(key=lambda x: (x[0], x[1], x[2], x[3]))
    batch = candidates[:max_search]

    def _search_one(row):
        *_, item_key, imdb_id, q_t, it_t, yr_val, cat_val = row
        time.sleep(0.2)
        res = cd.fetch_justwatch_offers(
            imdb_id,
            q_t,
            return_id=True,
            year=yr_val,
            category=cat_val,
            alt_title=it_t,
        )
        return (item_key, imdb_id) + tuple(res)

    found = 0
    with ThreadPoolExecutor(max_workers=2) as pool:
        for item_key, imdb_id, ch_f, it_f, no_f, matched, jw_id in pool.map(_search_one, batch):
            if cd._JW_STATE.get("blocked"):
                break
            jw_checked[imdb_id] = today_str
            if matched and item_key in items:
                updated_ch += _apply_offers(items[item_key], ch_f, it_f, no_f)
                if jw_id:
                    items[item_key]["jw_id"] = jw_id
                found += 1

    if refreshed and failed == 0:
        db_data["jw_refreshed_at"] = today_str
    elif refreshed and not db_data.get("jw_refreshed_at"):
        db_data["jw_refreshed_at"] = today_str
    missing = sum(1 for _, it in av_items if not it.get("jw_id"))
    print(
        f"  • {'JustWatch CH/IT/NO':20s}: {refreshed} titoli aggiornati via ID"
        f"{f' ({failed} falliti)' if failed else ''}, {found}/{len(batch)} agganciati via ricerca,"
        f" {missing} ancora senza ID ({updated_ch} variazioni CH)"
    )
    return updated_ch


def _extract_imdb_id(url):
    m = re.search(r"(tt\d+)", str(url or ""))
    return m.group(1) if m else ""


def _format_ch_streaming_md(ch_offers):
    if not ch_offers:
        return "—"
    parts = []
    for p in ch_offers[:3]:
        name = clean_md_link_text(p.get("name") or "")
        if not name:
            continue
        link = clean_md_url(p.get("link") or "")
        parts.append(f"[{name}]({link})" if link else name)
    if not parts:
        return "—"
    extra = f" +{len(ch_offers) - 3}" if len(ch_offers) > 3 else ""
    return " · ".join(parts) + extra


def _format_ch_streaming_html(ch_offers):
    if not ch_offers:
        return '<span class="muted">—</span>'
    parts = []
    for p in ch_offers[:3]:
        name = html.escape(p.get("name") or "")
        if not name:
            continue
        link = html.escape(p.get("link") or "", quote=True)
        parts.append(f'<a class="plat" href="{link}" target="_blank" rel="noopener">{name}</a>' if link else f'<span class="plat">{name}</span>')
    if not parts:
        return '<span class="muted">—</span>'
    extra = f' <span class="muted">+{len(ch_offers) - 3}</span>' if len(ch_offers) > 3 else ""
    return " ".join(parts) + extra


def _parse_md_cell_link(cell):
    c = cell.strip()
    m = re.match(r"^\[([^\]]+)\]\((.+)\)$", c)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return c, ""


def parse_existing_md_rows(md_text):
    rows = []
    for line in md_text.splitlines():
        s = line.strip()
        if not s.startswith("| `20"):
            continue
        parts = [p.strip() for p in s.strip("|").split("|")]
        if len(parts) < 4:
            continue
        date_str = parts[0].strip("` ").strip()
        creator_raw = re.sub(r"^[^\w*]+\s*", "", parts[1]).replace("**", "").strip()
        work_title, work_url = _parse_md_cell_link(parts[2])
        src_col = parts[4] if len(parts) >= 5 else parts[3]
        source_label, source_url = _parse_md_cell_link(src_col)
        rows.append(
            {
                "date": date_str,
                "creator": creator_raw,
                "work_title": work_title,
                "work_url": work_url,
                "source_label": source_label,
                "source_url": source_url,
            }
        )
    return rows


def format_md_row(entry, by_imdb=None):
    creator = entry["creator"]
    creator_cell = CREATOR_BADGES.get(creator, f"**{clean_md_link_text(creator)}**")
    tt = _extract_imdb_id(entry.get("work_url", ""))
    db_item = (by_imdb or {}).get(tt)
    wt_raw = format_work_title(db_item) if db_item else entry["work_title"]
    wt = clean_md_link_text(wt_raw)
    wu = clean_md_url(entry.get("work_url", ""))
    work_cell = f"[{wt}]({wu})" if wu else wt
    ch_cell = _format_ch_streaming_md((db_item or {}).get("ch_flatrate") or [])
    sl = clean_md_link_text(entry["source_label"])
    su = clean_md_url(entry.get("source_url", ""))
    source_cell = f"[{sl}]({su})" if su else sl
    return f"| `{entry['date']}` | {creator_cell} | {work_cell} | {ch_cell} | {source_cell} |"


def render_daily_html(rows, today_str, total_items_fmt, total_watched_fmt, by_imdb=None, trakt_warn=False):
    tr_html = []
    for r in rows:
        creator_disp = CREATOR_BADGES.get(r["creator"], r["creator"]).replace("**", "")
        tt = _extract_imdb_id(r.get("work_url", ""))
        db_item = (by_imdb or {}).get(tt)
        wt = html.escape(format_work_title(db_item) if db_item else r["work_title"])
        wu = html.escape(r.get("work_url", ""), quote=True)
        work_a = f'<a href="{wu}" target="_blank" rel="noopener">{wt}</a>' if wu else wt
        ch_html = _format_ch_streaming_html((db_item or {}).get("ch_flatrate") or [])
        sl = html.escape(r["source_label"])
        su = html.escape(r.get("source_url", ""), quote=True)
        src_a = f'<a href="{su}" target="_blank" rel="noopener">{sl}</a>' if su else sl
        tr_html.append(
            f"<tr>"
            f'<td class="date">{html.escape(r["date"])}</td>'
            f'<td class="creator">{html.escape(creator_disp)}</td>'
            f'<td class="work">{work_a}</td>'
            f'<td class="ch">{ch_html}</td>'
            f'<td class="source">{src_a}</td>'
            f"</tr>"
        )
    rows_joined = "\n".join(tr_html)
    warn_html = ' &nbsp;·&nbsp; <span style="color:#f0883e;">⚠️ Trakt: dati parziali o assenti, storico conservato</span>' if trakt_warn else ""
    return f"""<!DOCTYPE html>
<html lang="it">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Momo Vault — Registro Aggiornamenti</title>
  <style>
    :root {{ color-scheme: dark; }}
    body {{
      margin: 0; padding: 28px 20px;
      background: #0d1117; color: #e6edf3;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 15px; line-height: 1.5;
    }}
    .wrap {{ max-width: 1200px; margin: 0 auto; }}
    h1 {{ font-size: 1.45rem; margin: 0 0 10px; }}
    .meta {{
      color: #8b949e; font-size: 0.92rem; margin-bottom: 20px;
      padding: 10px 14px; background: #161b22; border: 1px solid #30363d; border-radius: 8px;
    }}
    .meta a {{ color: #58a6ff; text-decoration: none; font-weight: 600; }}
    .table-wrap {{ overflow-x: auto; border: 1px solid #30363d; border-radius: 10px; background: #161b22; }}
    table {{ width: 100%; border-collapse: collapse; text-align: left; }}
    th, td {{ padding: 11px 14px; border-bottom: 1px solid #21262d; vertical-align: middle; }}
    th {{ background: #1c2128; color: #8b949e; font-size: 0.8rem; text-transform: uppercase; letter-spacing: 0.04em; white-space: nowrap; }}
    tr:last-child td {{ border-bottom: none; }}
    tr:hover td {{ background: #1f242c; }}
    td.date {{ white-space: nowrap; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.88rem; color: #8b949e; }}
    td.creator {{ white-space: nowrap; font-weight: 600; }}
    td.work a {{ color: #58a6ff; text-decoration: none; font-weight: 600; }}
    td.ch {{ white-space: nowrap; }}
    td.ch .plat {{
      display: inline-block; padding: 2px 8px; border-radius: 999px;
      background: #1f3a2c; color: #56d364; font-size: 0.8rem; font-weight: 600; text-decoration: none;
    }}
    td.ch .plat.mine {{
      background: rgba(245, 197, 24, 0.18); color: #fde047; border: 1px solid #f5c518;
    }}
    td.ch .muted {{ color: #6e7681; }}
    td.source a {{ color: #c9d1d9; text-decoration: none; }}
    td a:hover {{ text-decoration: underline; }}
    .subs-btn {{
      display: inline-flex; align-items: center; gap: 5px; margin-left: 8px;
      padding: 4px 10px; border-radius: 999px; border: 1px solid #30363d;
      background: #21262d; color: #e6edf3; font-size: 0.82rem; font-weight: 600; cursor: pointer;
    }}
    .subs-btn.active {{ border-color: #f5c518; background: rgba(245, 197, 24, 0.16); color: #fde047; }}
  </style>
</head>
<body>
  <div class="wrap">
    <h1>🎬 Momo Vault — Registro Aggiornamenti</h1>
    <div class="meta">
      🔄 Ultimo refresh: <strong>{today_str}</strong> &nbsp;·&nbsp;
      📚 Opere nel Vault: <strong>{total_items_fmt}</strong> &nbsp;·&nbsp;
      👁️ Visti Trakt: <strong>{total_watched_fmt}</strong> &nbsp;·&nbsp;
      ⏱️ Sync: <strong>1x / giorno</strong>{warn_html} &nbsp;·&nbsp;
      <a href="./">← Apri Dashboard</a>
      <button type="button" id="btnMySubsDaily" class="subs-btn" style="display:none;" onclick="toggleDailySubs()"></button>
    </div>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Data</th>
            <th>Autore</th>
            <th>Opera (Trakt)</th>
            <th>Streaming CH</th>
            <th>Video / Recensione</th>
          </tr>
        </thead>
        <tbody id="dailyTbody">
          {rows_joined}
        </tbody>
      </table>
    </div>
  </div>
  <script>
  (function() {{
    const ALIAS = {{ 'Disney Plus': 'Disney+', 'Paramount Plus': 'Paramount+', 'Sky Showtime': 'SkyShowtime', 'Amazon Prime': 'Amazon Prime Video', 'Apple TV': 'Apple TV+', 'Apple TV Plus': 'Apple TV+', 'MGM Plus': 'MGM+' }};
    let subs = [];
    try {{
      const raw = JSON.parse(localStorage.getItem('momo_vault_subs_CH') || '[]');
      if (Array.isArray(raw)) subs = raw.map(s => ALIAS[String(s).trim()] || String(s).trim()).filter(Boolean);
    }} catch (_) {{}}
    if (!subs.length) return;
    const subSet = new Set(subs);
    const btn = document.getElementById('btnMySubsDaily');
    let onlyMine = true;
    document.querySelectorAll('td.ch .plat').forEach(el => {{
      const nm = el.textContent.trim();
      if (subSet.has(nm)) {{
        el.classList.add('mine');
        el.textContent = '⭐ ' + nm;
      }}
    }});
    function apply() {{
      if (btn) {{
        btn.style.display = 'inline-flex';
        btn.classList.toggle('active', onlyMine);
        btn.textContent = '⭐ I Miei (' + subs.slice(0, 3).join(' · ') + (subs.length > 3 ? ' +' + (subs.length - 3) : '') + ')';
      }}
      document.querySelectorAll('#dailyTbody tr').forEach(tr => {{
        if (!onlyMine) {{ tr.style.display = ''; return; }}
        tr.style.display = tr.querySelector('td.ch .plat.mine') ? '' : 'none';
      }});
    }}
    window.toggleDailySubs = function() {{
      onlyMine = !onlyMine;
      try {{ sessionStorage.setItem('momo_vault_daily_paused', onlyMine ? '0' : '1'); }} catch (_) {{}}
      apply();
    }};
    apply();
  }})();
  </script>
</body>
</html>
"""


def update_daily_log_file(daily_log, total_items, total_watched, db_items=None, trakt_live_ok=True):
    md_path = os.path.join(cd.BASE_DIR, "daily_updates.md")
    docs_html_path = os.path.join(cd.BASE_DIR, "docs", "daily_updates.html")

    by_imdb = {}
    valid_rec_urls = set()
    if db_items:
        for it in db_items.values():
            tt = it.get("imdb_id")
            if tt:
                by_imdb[tt] = it
            for r in it.get("recommendations", []):
                if r.get("external_rec_url"):
                    valid_rec_urls.add((tt or "", r["external_rec_url"]))
                elif r.get("video_id"):
                    valid_rec_urls.add((tt or "", r["video_id"]))

    existing_rows = []
    if os.path.exists(md_path):
        try:
            with open(md_path, encoding="utf-8") as f:
                existing_rows = parse_existing_md_rows(f.read())
        except Exception:
            existing_rows = []

    if db_items:
        filtered_existing = []
        for r in existing_rows:
            if "open.spotify.com" in r.get("work_url", ""):
                continue
            tt = _extract_imdb_id(r.get("work_url", ""))
            if tt and tt not in by_imdb:
                continue
            m_yt = re.search(r"youtu\.be/([a-zA-Z0-9_-]{11})", r.get("source_url", ""))
            if m_yt and tt and (tt, m_yt.group(1)) not in valid_rec_urls:
                continue
            filtered_existing.append(r)
        existing_rows = filtered_existing

    seen = {(r.get("work_url", ""), r.get("source_url", "")) for r in existing_rows if r.get("source_url")}
    dedup_new = []
    for entry in daily_log:
        key = (entry.get("work_url", ""), entry.get("source_url", ""))
        if entry.get("source_url") and key in seen:
            continue
        if entry.get("source_url"):
            seen.add(key)
        dedup_new.append(entry)

    all_rows = dedup_new + existing_rows
    today_str = today_ch_str()
    total_items_fmt = f"{total_items:,}".replace(",", ".")
    total_watched_fmt = f"{total_watched:,}".replace(",", ".")
    trakt_warn_md = " · ⚠️ **Trakt:** `dati parziali o assenti, storico conservato`" if not trakt_live_ok else ""

    md_lines = [
        "# 🎬 Momo Vault — Registro Aggiornamenti",
        "",
        f"> 🔄 **Ultimo refresh:** `{today_str}` · 📚 **Opere nel Vault:** `{total_items_fmt}` · 👁️ **Visti Trakt:** `{total_watched_fmt}` · ⏱️ **Sync:** `1x / giorno`{trakt_warn_md}",
        "",
        "| Data | Autore | Opera (Trakt) | Streaming CH | Video / Recensione |",
        "| :--- | :--- | :--- | :--- | :--- |",
    ]
    md_lines.extend(format_md_row(r, by_imdb=by_imdb) for r in all_rows)
    md_content = "\n".join(md_lines) + "\n"

    with open(md_path, "w", encoding="utf-8") as f:
        f.write(md_content)

    if os.path.isdir(os.path.join(cd.BASE_DIR, "docs")):
        html_content = render_daily_html(
            all_rows,
            today_str,
            total_items_fmt,
            total_watched_fmt,
            by_imdb=by_imdb,
            trakt_warn=not trakt_live_ok,
        )
        with open(docs_html_path, "w", encoding="utf-8") as f:
            f.write(html_content)


def build_offline():
    """Rigenera la PWA e la copia locale dal solo archivio, senza interrogare le API."""
    with open(cd.DB_PATH, encoding="utf-8") as f:
        db_data = json.load(f)
    ratings = db_data.get("ratings_imdb", {})
    scores = pr.compute_personal_scores(ratings)
    updated = pr.update_prewatch_forecasts(db_data, scores, ratings)
    if updated:
        cd.write_db(db_data)
    cd.generate_html(db_data, set(db_data.get("watched_imdb", [])), ratings)
    print(f"Build offline: {len(db_data['items'])} titoli, {updated} pronostici aggiornati.")


def main():
    print("🚀 Avvio Daily Autonomous Sync — Momo Vault...")
    headers = cd.get_trakt_headers()
    ch_map = cd.fetch_ch_sources_map(headers)
    movie_events = {}
    watched_imdb, ratings_imdb = cd.fetch_user_trakt_state(headers, movie_events)

    if not os.path.exists(cd.DB_PATH):
        raise RuntimeError(f"Database non trovato: {cd.DB_PATH}")

    with open(cd.DB_PATH, encoding="utf-8") as f:
        db_data = json.load(f)

    watched_imdb, ratings_imdb, trakt_live_ok = cd.merge_trakt_state(db_data, watched_imdb, ratings_imdb, movie_events)

    processed_set = set(db_data.get("processed_videos", []))
    verdicts_map = db_data.setdefault("video_verdicts", {})
    daily_log = []

    new_candidates = []
    for creator, ch_id in ALL_CHANNELS:
        latest = fetch_latest_channel_videos(creator, ch_id, max_vids=15)
        unseen = [x for x in latest if x["video_id"] not in processed_set]
        print(f"  • {creator:20s}: {len(unseen)} nuovi video da analizzare")
        new_candidates.extend(unseen)

    if new_candidates:
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(process_candidate_video, new_candidates))

        to_enrich = []
        for vid, creator, meta, items in results:
            if not meta:
                continue
            if not mcs.record_verdict_outcome(verdicts_map, processed_set, vid, meta):
                continue
            for raw in items:
                raw_cat = raw.get("category") or "movie"
                if raw_cat not in ("movie", "show"):
                    continue
                explicit_yr = raw.get("inferred_year")
                k = mcs.find_matching_movie_key(
                    db_data["items"],
                    raw["raw_title"],
                    target_year=explicit_yr,
                    dir_hint=raw.get("director_hint", ""),
                    category=raw_cat,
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
                    yt_url = f"https://youtu.be/{vid}?t={raw['seconds'] or 0}s"
                    daily_log.append(
                        make_log_entry(
                            creator,
                            format_work_title(db_data["items"][k]),
                            format_work_url(db_data["items"][k]),
                            f"▶️ {meta['title']}",
                            yt_url,
                        )
                    )
                else:
                    raw["inferred_year"] = explicit_yr
                    to_enrich.append((raw, rec))

        if to_enrich:
            print(f"  ✨ Arricchisco {len(to_enrich)} nuove opere su IMDb/Trakt CH+IT...")
            with ThreadPoolExecutor(max_workers=8) as pool:
                enriched_list = list(
                    pool.map(
                        lambda pair: (
                            cd.enrich_any(pair[0], headers, ch_map),
                            pair[1],
                        ),
                        to_enrich,
                    )
                )
            for enriched, rec in enriched_list:
                vid_r = rec["video_id"]
                if not enriched.get("imdb_id") and enriched.get("category") in ("movie", "show"):
                    if vid_r in verdicts_map:
                        verdicts_map[vid_r]["status"] = "not_found"
                    continue
                fid = enriched["id"]
                if fid not in db_data["items"]:
                    enriched["recommendations"] = [rec]
                    db_data["items"][fid] = enriched
                else:
                    db_data["items"][fid]["recommendations"].append(rec)
                if vid_r in verdicts_map:
                    verdicts_map[vid_r]["status"] = "accepted"
                    verdicts_map[vid_r]["imdb_id"] = enriched.get("imdb_id")
                yt_url = f"https://youtu.be/{rec['video_id']}?t={rec.get('seconds') or 0}s"
                daily_log.append(
                    make_log_entry(
                        rec["creator"],
                        format_work_title(enriched),
                        format_work_url(enriched),
                        f"▶️ {rec.get('video_title') or 'Video YouTube'}",
                        yt_url,
                    )
                )

        db_data["processed_videos"] = list(processed_set)

    sync_latest_rogerebert_feed(db_data, headers, ch_map, daily_log)
    sync_latest_scaruffi_cinema(db_data, headers, ch_map, daily_log)

    # Ogni domenica aggiorna anche il pool di cinefili Trakt per catturare le uscite più recenti
    if datetime.now(ZoneInfo("Europe/Zurich")).weekday() == 6:
        pr.refresh_weekly_trakt_pool(db_data, headers, max_new_users=20)

    # Ricalcola ogni giorno i punteggi personali MovieLens (>=3.5★) e Criticker (PSI >=70) sui voti Trakt di Momo
    pr.sync_personal_recommendations_to_db(db_data, ratings_imdb, max_new_jw=120)

    refresh_streaming_catalog(db_data)
    cd.save_db(db_data)
    cd.generate_html(db_data, watched_imdb, ratings_imdb, standalone=False)
    update_daily_log_file(
        daily_log,
        len(db_data["items"]),
        len(watched_imdb),
        db_items=db_data["items"],
        trakt_live_ok=trakt_live_ok,
    )
    print(f"✅ Sync completato! Opere nel Vault: {len(db_data['items'])}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="Rigenera il sito dal database locale")
    if parser.parse_args().offline:
        build_offline()
    else:
        main()
