"""
Momo Vault — Daily Autonomous Production Sync (GitHub Actions & Local Cron)
Controlla i nuovi video pubblicati dai 5 canali YouTube, sincronizza Trakt (visti + voti)
e rigenera index.html + cine_dashboard.html in ~15 secondi.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import html
import json
import os
import re
from zoneinfo import ZoneInfo
import requests

import cine_dashboard as cd
import multi_creator_scanner as mcs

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
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    return t.replace("|", "·").replace("[", "(").replace("]", ")")


def clean_md_url(url):
    u = str(url or "").strip()
    return u.replace(" ", "%20").replace("(", "%28").replace(")", "%29")


def format_work_title(item):
    cat = item.get("category") or "movie"
    title = item.get("it_title") or item.get("title") or item.get("raw_title") or "Opera"
    year = item.get("year")
    if cat == "music":
        artist = (item.get("orig_title") or "").strip()
        base = f"🎵 {artist} — {title}" if artist and artist.lower() != title.lower() else f"🎵 {title}"
        return f"{base} ({year})" if year else base
    if cat == "book":
        return f"📖 {title} ({year})" if year else f"📖 {title}"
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
                        candidate_links.append((link.strip().rstrip("/"), raw_t.strip(), stars, False))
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
        k = mcs.find_matching_movie_key(db_data["items"], title, target_year=yr)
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


def sync_latest_scaruffi_music(db_data, daily_log=None):
    """
    Controlla https://www.scaruffi.com/ratings/20.html e cdreview/2025-2026-new.html
    per nuovi album musicali con voto >= 7.5/10 aggiunti da Piero Scaruffi.
    """
    if daily_log is None:
        daily_log = []
    processed_set = set(db_data.get("processed_videos", []))
    candidates = []
    seen_keys = set()
    ua_hdrs = {"User-Agent": "Mozilla/5.0"}

    # 1. Lista decennale ufficiale ratings/20.html (sezioni >= 7.5/10, anni >= 2025)
    try:
        r20 = requests.get("https://www.scaruffi.com/ratings/20.html", headers=ua_hdrs, timeout=12)
        if r20.status_code == 200:
            cur_score = 0.0
            for ln in r20.text.splitlines():
                ms = re.search(r"([0-9]+(?:\.[05])?)/10", ln)
                if ms:
                    cur_score = float(ms.group(1))
                if cur_score >= 7.5:
                    ma = re.search(
                        r"<a\s+href=([^>\s\"']+)[^>]*>\s*(.*?)\s*</a>\s*:\s*<b>\s*(.*?)\s*</b>(?:\s*\((\d{4})\))?",
                        ln,
                        re.I,
                    )
                    if ma:
                        yr = int(ma.group(4)) if ma.group(4) else 2026
                        if yr < 2025:
                            continue
                        href = ma.group(1).strip("\"'").lstrip("./")
                        if href.startswith("../"):
                            href = href[3:]
                        artist = re.sub(r"<.*?>", "", ma.group(2)).strip()
                        album = re.sub(r"<.*?>", "", ma.group(3)).strip()
                        slug = re.sub(r"\W+", "", f"{artist}_{album}".lower())
                        if slug and slug not in seen_keys:
                            seen_keys.add(slug)
                            link = href if href.startswith("http") else f"https://www.scaruffi.com/{href}"
                            candidates.append((f"scaruffi_mus_{slug}", artist, album, yr, link, f"{cur_score:g}"))
    except Exception:
        pass

    # 2. Pagine annuali cdreview/2025.html, 2026.html e new.html (tabella con colonna voto X/10)
    for page_slug, def_yr in (("2026.html", 2026), ("2025.html", 2025), ("new.html", None)):
        u = f"https://www.scaruffi.com/cdreview/{page_slug}"
        try:
            rc = requests.get(u, headers=ua_hdrs, timeout=12)
            if rc.status_code != 200:
                continue
            for ln in rc.text.splitlines():
                m = re.search(
                    r"<td[^>]*>\s*<a\s+href=([^>\s\"']+)[^>]*>.*?<font[^>]*>\s*(.*?)\s*</font>.*?<td[^>]*>.*?<b>\s*(.*?)\s*</b>.*?([0-9]+(?:\.[0-9]+)?)/10",
                    ln,
                    re.I,
                )
                if not m:
                    continue
                sc = float(m.group(4))
                if sc < 7.5:
                    continue
                href = m.group(1).strip("\"'")
                if href.startswith("../"):
                    href = href[3:]
                artist = re.sub(r"<.*?>", "", m.group(2)).strip()
                album = re.sub(r"<.*?>", "", m.group(3)).strip()
                slug = re.sub(r"\W+", "", f"{artist}_{album}".lower())
                if slug and slug not in seen_keys:
                    seen_keys.add(slug)
                    link = href if href.startswith("http") else f"https://www.scaruffi.com/{href.lstrip('./')}"
                    candidates.append((f"scaruffi_mus_{slug}", artist, album, def_yr, link, f"{sc:g}"))
        except Exception:
            pass

    new_scar_mus = [c for c in candidates if c[0] not in processed_set]
    print(f"  • {'Scaruffi Musica':20s}: {len(new_scar_mus)} nuovi dischi >=7.5 da verificare")

    for vid, artist, album, yr, link, score_str in new_scar_mus:
        processed_set.add(vid)
        rec = {
            "creator": "Piero Scaruffi",
            "video_id": vid,
            "video_title": f"Piero Scaruffi ({score_str}/10)",
            "timestamp": "",
            "seconds": 0,
            "external_rec_url": link,
            "mentioned_as": f"{artist} - {album}",
        }
        target_key = f"music:{album.lower()}:{artist.lower()}"
        matched_key = target_key if target_key in db_data["items"] else None
        if not matched_key:
            for k, it in db_data["items"].items():
                if (
                    it.get("category") == "music"
                    and (it.get("it_title") or "").lower().strip() == album.lower()
                    and (it.get("orig_title") or "").lower().strip() == artist.lower()
                ):
                    matched_key = k
                    break

        if matched_key:
            if not any(r.get("creator") == "Piero Scaruffi" for r in db_data["items"][matched_key].get("recommendations", [])):
                db_data["items"][matched_key]["recommendations"].append(rec)
                daily_log.append(
                    make_log_entry(
                        "Piero Scaruffi",
                        format_work_title(db_data["items"][matched_key]),
                        format_work_url(db_data["items"][matched_key]),
                        f"🔗 Scheda Scaruffi ({score_str}/10)",
                        link,
                    )
                )
        else:
            enr = cd.enrich_music({"raw_title": f"{artist} - {album}", "category": "music"})
            enr["it_title"] = album
            enr["orig_title"] = artist
            enr["year"] = enr.get("year") or yr
            enr["id"] = target_key
            enr["recommendations"] = [rec]
            db_data["items"][target_key] = enr
            daily_log.append(
                make_log_entry(
                    "Piero Scaruffi",
                    format_work_title(enr),
                    format_work_url(enr),
                    f"🔗 Scheda Scaruffi ({score_str}/10)",
                    link,
                )
            )

    db_data["processed_videos"] = list(processed_set)


def process_candidate_video(v_entry):
    vid = v_entry["video_id"]
    creator = v_entry["creator"]
    if creator == "Federico Frusciante":
        meta = cd.get_video_metadata(vid)
        if not meta:
            return vid, creator, None, []
        items = cd.extract_positive_items_from_video(vid, meta, verify_transcripts=True)
        return vid, creator, meta, items
    return mcs.process_creator_video(v_entry)


def refresh_rolling_streaming_batch(db_data, batch_size=180):
    """
    Aggiorna a rotazione i cataloghi JustWatch (CH / IT / NO) sui film e serie già nel Vault,
    dando priorità alle uscite recenti (2024+) ancora prive di piattaforma streaming CH
    e ai titoli controllati meno di recente.
    """
    jw_checked = db_data.setdefault("jw_checked", {})
    today_str = today_ch_str()

    candidates = []
    for k, it in db_data.get("items", {}).items():
        if it.get("category") not in ("movie", "show"):
            continue
        tt = it.get("imdb_id")
        q_title = it.get("orig_title") or it.get("it_title")
        if not tt or not q_title:
            continue
        last_chk = jw_checked.get(tt, "")
        if last_chk == today_str:
            continue
        yr = it.get("year") if isinstance(it.get("year"), int) else 0
        is_recent_missing = (yr >= 2024 and not it.get("ch_flatrate"))
        # Ordine: prima mai controllati nella rotazione (recenti senza CH in testa), poi data più vecchia
        priority_bucket = 0 if (not last_chk and is_recent_missing) else (1 if not last_chk else (2 if is_recent_missing else 3))
        candidates.append((priority_bucket, last_chk, -(yr or 0), k, tt, q_title))

    candidates.sort(key=lambda x: (x[0], x[1], x[2]))
    batch = candidates[:batch_size]
    if not batch:
        return 0

    def _check_one(row):
        _, _, _, item_key, imdb_id, q_t = row
        ch_f, it_f, no_f, matched = cd.fetch_justwatch_offers(imdb_id, q_t)
        return item_key, imdb_id, ch_f, it_f, no_f, matched

    updated_ch = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        for item_key, imdb_id, ch_f, it_f, no_f, matched in pool.map(_check_one, batch):
            jw_checked[imdb_id] = today_str
            if matched and item_key in db_data["items"]:
                old_ch = [p.get("name") for p in (db_data["items"][item_key].get("ch_flatrate") or [])]
                new_ch = [p.get("name") for p in ch_f]
                if old_ch != new_ch:
                    updated_ch += 1
                db_data["items"][item_key]["ch_flatrate"] = ch_f
                db_data["items"][item_key]["it_flatrate"] = it_f
                db_data["items"][item_key]["no_flatrate"] = no_f

    print(f"  • {'JustWatch CH/IT/NO':20s}: {len(batch)} titoli ricontrollati a rotazione ({updated_ch} variazioni CH)")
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
    warn_html = ' &nbsp;·&nbsp; <span style="color:#f0883e;">⚠️ Trakt in cache (verificare token)</span>' if trakt_warn else ""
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
    td.ch .muted {{ color: #6e7681; }}
    td.source a {{ color: #c9d1d9; text-decoration: none; }}
    td a:hover {{ text-decoration: underline; }}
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
        <tbody>
          {rows_joined}
        </tbody>
      </table>
    </div>
  </div>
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
    trakt_warn_md = " · ⚠️ **Trakt:** `cache (rinnovare token)`" if not trakt_live_ok else ""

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


def main():
    print("🚀 Avvio Daily Autonomous Sync — Momo Vault...")
    headers = cd.get_trakt_headers()
    ch_map = cd.fetch_ch_sources_map(headers)
    watched_imdb, ratings_imdb = cd.fetch_user_trakt_state(headers)

    if not os.path.exists(cd.DB_PATH):
        raise RuntimeError(f"Database non trovato: {cd.DB_PATH}")

    with open(cd.DB_PATH, encoding="utf-8") as f:
        db_data = json.load(f)

    trakt_live_ok = bool(watched_imdb)
    if watched_imdb:
        db_data["watched_imdb"] = list(watched_imdb)
        db_data["ratings_imdb"] = ratings_imdb
    else:
        watched_imdb = set(db_data.get("watched_imdb", []))
        ratings_imdb = db_data.get("ratings_imdb", {})

    processed_set = set(db_data.get("processed_videos", []))
    daily_log = []

    new_candidates = []
    for creator, ch_id in ALL_CHANNELS:
        latest = fetch_latest_channel_videos(creator, ch_id, max_vids=15)
        unseen = [x for x in latest if x["video_id"] not in processed_set]
        print(f"  • {creator:20s}: {len(unseen)} nuovi video da analizzare")
        new_candidates.extend(unseen)

    if new_candidates:
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(process_candidate_video, new_candidates))

        to_enrich = []
        for vid, creator, meta, items in results:
            if not meta:
                continue
            processed_set.add(vid)
            for raw in items:
                raw_cat = raw.get("category") or "movie"
                explicit_yr = raw.get("inferred_year")
                match_yr = explicit_yr or (
                    raw.get("max_video_year") if len(items) == 1 else None
                )
                if raw_cat in ("movie", "show"):
                    k = mcs.find_matching_movie_key(
                        db_data["items"],
                        raw["raw_title"],
                        target_year=match_yr,
                        dir_hint=raw.get("director_hint", ""),
                    )
                else:
                    k = None
                    rt_low = raw["raw_title"].lower().strip()
                    for cand_k, cand_it in db_data["items"].items():
                        if cand_it.get("category") == raw_cat and (cand_it.get("it_title") or "").lower().strip() == rt_low:
                            k = cand_k
                            break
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
                    raw["inferred_year"] = explicit_yr or (
                        raw.get("max_video_year") if len(items) == 1 and not raw.get("is_classic") else None
                    )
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
                if not enriched.get("imdb_id") and enriched.get("category") == "movie":
                    continue
                fid = enriched["id"]
                if fid not in db_data["items"]:
                    enriched["recommendations"] = [rec]
                    db_data["items"][fid] = enriched
                else:
                    db_data["items"][fid]["recommendations"].append(rec)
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
    sync_latest_scaruffi_music(db_data, daily_log)
    refresh_rolling_streaming_batch(db_data, batch_size=180)
    cd.save_db(db_data)
    cd.generate_html(db_data, watched_imdb, ratings_imdb)
    # Rimuovi file HTML duplicati in root eventualmente generati da generate_html (si usa solo docs/index.html)
    for extra_html in ("cine_dashboard.html", "index.html"):
        p_extra = os.path.join(cd.BASE_DIR, extra_html)
        if os.path.exists(p_extra):
            os.remove(p_extra)
    update_daily_log_file(
        daily_log,
        len(db_data["items"]),
        len(watched_imdb),
        db_items=db_data["items"],
        trakt_live_ok=trakt_live_ok,
    )
    print(f"✅ Sync completato! Opere nel Vault: {len(db_data['items'])}")


if __name__ == "__main__":
    main()
