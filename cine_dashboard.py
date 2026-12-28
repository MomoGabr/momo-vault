from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import json
import os
import re
import sys
import time
import unicodedata
import urllib.parse
import webbrowser

import requests
from youtube_transcript_api import YouTubeTranscriptApi


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TOKEN_PATH = os.path.join(BASE_DIR, "trakt_token.json")
DB_PATH = os.path.join(BASE_DIR, "cine_db.json")
INDEX_5K_PATH = os.path.join(BASE_DIR, "frusciante_5k_index.json")
META_CACHE_PATH = os.path.join(BASE_DIR, "youtube_meta_cache.json")
HTML_PATH = os.path.join(BASE_DIR, "cine_dashboard.html")

YT_COOKIES = {"SOCS": "CAESEwgDEgk0ODE3Nzk3MjQaAmVuIAEaBgiA_LyaBg"}

# Tutte le playlist ufficiali del canale di Federico Frusciante (UCeiW1AdgyfDyW5wPLjZqH2Q)
FRUSCIANTE_PLAYLISTS = [
    ("PLNcd4wyu88zrAmLcWShUIuISdUlbmOEgq", "Meglio e Peggio"),
    ("PLNcd4wyu88zp7QMS1Q8HJYaXYK7Iw1ggH", "I Consigli Musicali di Frusciante"),
    ("PLNcd4wyu88zpmF7wAvsgy9vzMHQ0AubPR", "I Consigli Letterari di Frusciante"),
    ("PLNcd4wyu88zpOp6CZQf3w_Q16IbLMVFJh", "I Classici"),
    ("PLNcd4wyu88zre_-qEpXl2FlG2Shyzcp-r", "Gli Imperdibili"),
    ("PLNcd4wyu88zp4qWIPnAjX_dn7iE0KBGa3", "Frusciante in Oriente"),
    ("PLNcd4wyu88zps7gHc4vdwun1GcL98bxOK", "Frusciante Underground"),
    ("PLNcd4wyu88zr5VPlgEiz7jkLoRksQm700", "Frusciante Underground 2"),
    ("PLNcd4wyu88zq6xu49b7RlfOepAsnUE8ln", "Underground"),
    ("PLNcd4wyu88zqJeG8iyocNvrSXlZOJkCvX", "I consigli di Frusciante: Invisibili"),
    ("PLNcd4wyu88zp5m4S4MENiyzb9HGSye4p-", "I Consigli di Frusciante"),
    ("PLNcd4wyu88zqRwXKw9bau6pxlxOLFIvfR", "Le Monografie di Frusciante"),
    ("PLNcd4wyu88zrudpmmwGVdNyUbksDarzIH", "Le Monografie di Frusciante 2012-2014"),
    ("PLNcd4wyu88zrJzVf_677dSkhjE-g8ENr6", "Le Saghe Cinematografiche"),
    ("PLNcd4wyu88zpz92n561aC-r4eSO2tNJxi", "I Reboot di Frusciante"),
    ("PLNcd4wyu88zqvFwIsu1ntEa2CFdvtqSQ5", "Musica"),
    ("PLNcd4wyu88zpOzVS8h92EuHWvWgb2wAJr", "Frusciante al Cinema"),
    ("PLNcd4wyu88zqtytGpJcQmsR3rs9by1urD", "Le recensioni di Frusciante 2011-2014"),
    ("PLNcd4wyu88zrA3XOuY5274-X9oEom4BHj", "Le recensioni di Frusciante Golden Age"),
]

# Ricerche extra per catturare tutti i video per anno e rubrica (anche quelli fuori playlist)
FRUSCIANTE_SEARCH_QUERIES = [
    "Federico Frusciante Meglio e Peggio",
    "I Consigli Musicali di Frusciante",
    "I Consigli Letterari di Frusciante",
    "I Classici di Frusciante",
    "I Consigli di Frusciante 2023 2024 2025",
    "I Consigli di Frusciante 2020 2021 2022",
    "I Consigli di Frusciante 2017 2018 2019",
    "Le Monografie di Frusciante",
    "Frusciante in Oriente",
    "Gli Imperdibili di Frusciante",
]

# Nei vecchi "Meglio e Peggio" (2013, 2017, 2018, 2020) Frusciante non aveva scritto la parola "PEGGIO:"
# sopra la seconda metà della scaletta: ecco il primo film del blocco PEGGIO per ciascuno di quei video.
MEGLIO_PEGGIO_CUTOFF_TITLES = {
    "JW6R3772Y6k": "attacco al potere",  # Meglio e Peggio 2013 (da 1:42:33 inizia il Peggio)
    "CNNtFujFlE0": "morgan",             # Meglio e Peggio 2017 (da 02:51:00 inizia il Peggio)
    "rQv9FYGLByY": "the nun",            # Meglio e Peggio 2018 (da 04:31:04 inizia il Peggio)
    "P7sYCDFPezM": "dolittle",           # Meglio e Peggio 2020 (da 4:57:28 inizia il Peggio)
}

# Nei Meglio e Peggio 2012 e 2015 i film belli e brutti erano alternati in ordine alfabetico:
# su questi usiamo l'analisi del sentiment nei sottotitoli segmento per segmento!
MEGLIO_PEGGIO_ALTERNATING_VIDS = {"i512c1ihtXE", "k92rXHKo0Ck"}
POS_PATTERNS = [
    r"acquisto obbligato",
    r"accattatev",
    r"capolavor",
    r"filmon",
    r"discon",
    r"libron",
    r"merita assolutamente",
    r"consigliatissim",
    r"della madonna",
    r"bellissim",
    r"straordinari",
    r"imperdibil",
    r"grande film",
    r"gran film",
    r"grande disco",
    r"gran disco",
    r"grande opera",
    r"da recuperare",
    r"da vedere",
    r"promoss",
    r"mi è piaciuto",
    r"film riuscito",
    r"opera straordinaria",
    r"cult",
    r"pietra miliare",
    r"meraviglios",
    r"grandissim",
    r"stupend",
    r"ottim",
    r"bomba",
]

NEG_PATTERNS = [
    r"cagat",
    r"boiat",
    r"schifezz",
    r"orrend",
    r"inascoltabil",
    r"inguardabil",
    r"insopportabil",
    r"tortura",
    r"veramente brutt",
    r"passo falso",
    r"evitate",
    r"state alla larga",
    r"non ci siamo",
    r"delusione",
    r"spazzatura",
    r"porcheri",
    r"roba da non prendere",
    r"bocciat",
    r"falliment",
    r"bruttissim",
    r"pessim",
    r"non funziona",
    r"brutto film",
    r"stroncat",
    r"demolit",
    r"massacrat",
    r"asfaltat",
    r"sfondat",
    r"scritto col culo",
    r"noia mortale",
    r"esperienza negativa",
    r"da buttare",
    r"film brutt",
    r"merda",
]


DEFAULT_TRAKT_CLIENT_ID = "201dc70c5ec6af530f12f079ea1922733f6e1085ad7b02f36d8e011b75bcea7d"
DEFAULT_TRAKT_USER = "momo-gabr"


def load_trakt_credentials():
    env_cid = os.environ.get("TRAKT_CLIENT_ID")
    env_tok = os.environ.get("TRAKT_ACCESS_TOKEN")
    if env_cid:
        return env_cid, (env_tok or "")
    if os.path.exists(TOKEN_PATH):
        with open(TOKEN_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return data.get("client_id") or DEFAULT_TRAKT_CLIENT_ID, data.get("access_token") or ""
    return DEFAULT_TRAKT_CLIENT_ID, (env_tok or "")


def get_trakt_headers():
    client_id, access_token = load_trakt_credentials()
    hdrs = {
        "Content-Type": "application/json",
        "trakt-api-version": "2",
        "trakt-api-key": client_id,
    }
    if access_token:
        hdrs["Authorization"] = f"Bearer {access_token}"
    return hdrs


def timestamp_to_seconds(ts_str):
    if not ts_str:
        return 0
    parts = [int(p) for p in ts_str.strip().split(":") if p.isdigit()]
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    if len(parts) == 3:
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    return 0


def score_frusciante_verdict(text):
    low = text.lower()
    # Ignora complimenti dei fan rivolti alla copertina, al video o a Frusciante stesso ("la copertina di questo video è un capolavoro")
    low = re.sub(
        r"\b(?:copertina|miniatura|thumbnail|video|puntata|fede|frusciant\w*)\b(?:\s+\w+){0,4}\s+\b(?:capolavor\w*|bellissim\w*|grandissim\w*|straordinari\w*|stupend\w*|meraviglios\w*)",
        " ",
        low,
    )
    pos_hits = [p for p in POS_PATTERNS if re.search(p, low)]
    neg_hits = [n for n in NEG_PATTERNS if re.search(n, low)]
    score = len(pos_hits) - (len(neg_hits) * 1.5)
    return score, pos_hits, neg_hits


def discover_frusciante_videos():
    """
    Scopre automaticamente centinaia di video da tutte le playlist ufficiali
    del canale di Federico Frusciante + ricerche recenti.
    """
    discovered = []
    seen = set()

    def fetch_playlist(pid_label):
        pid, label = pid_label
        url = f"https://www.youtube.com/playlist?list={pid}"
        try:
            r = requests.get(
                url,
                headers={"User-Agent": "Mozilla/5.0"},
                cookies=YT_COOKIES,
                timeout=15,
            )
            vids = list(
                dict.fromkeys(
                    re.findall(r'"videoId":"([a-zA-Z0-9_-]{11})"', r.text)
                )
            )
            return label, vids
        except Exception:
            return label, []

    with ThreadPoolExecutor(max_workers=6) as pool:
        for label, vids in pool.map(fetch_playlist, FRUSCIANTE_PLAYLISTS):
            for v in vids:
                if v not in seen:
                    seen.add(v)
                    discovered.append((v, "Federico Frusciante", label))

    for q in FRUSCIANTE_SEARCH_QUERIES:
        try:
            url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(q)
            r = requests.get(
                url,
                headers={"User-Agent": "Mozilla/5.0"},
                cookies=YT_COOKIES,
                timeout=15,
            )
            for m in re.finditer(
                r'"videoRenderer":\{"videoId":"([a-zA-Z0-9_-]{11})"', r.text
            ):
                vid = m.group(1)
                if vid not in seen:
                    seen.add(vid)
                    discovered.append((vid, "Federico Frusciante", "Recenti"))
        except Exception:
            pass

    return discovered


def detect_category_and_format(video_title, description, playlist_hint=""):
    t_low = video_title.lower()
    d_low = description.lower()
    p_low = playlist_hint.lower()

    # Formato del video
    if (
        "meglio e peggio" in t_low
        or "meglio e il peggio" in t_low
        or "meglio del peggio" in t_low
        or "\npeggio\n" in d_low
    ):
        v_format = "meglio_peggio"
    elif (
        any(
            k in t_low
            for k in (
                "consigli",
                "i classici",
                "imperdibili",
                "in oriente",
                "underground",
                "invisibili",
            )
        )
        or any(
            k in p_low
            for k in (
                "consigli",
                "classici",
                "imperdibili",
                "oriente",
                "underground",
            )
        )
    ):
        v_format = "consigli"
    elif (
        "monografi" in t_low
        or "monografi" in p_low
        or "le recensioni di frusciante -" in t_low
        or "saghe" in p_low
    ):
        v_format = "monografia"
    else:
        v_format = "single_review"

    # Categoria (movie / music / book)
    if (
        any(k in t_low for k in ("musicali", "dischi", "album", "musica"))
        or "lista dei dischi" in d_low
        or "musica" in p_low
    ):
        cat = "music"
    elif (
        any(k in t_low for k in ("letterari", "libri", "letture"))
        or "lista dei libri" in d_low
        or "letterari" in p_low
    ):
        cat = "book"
    else:
        cat = "movie"

    if v_format == "single_review" and " di " in t_low and "al cinema" in t_low:
        cat = "movie"

    return cat, v_format


def get_video_metadata(video_id, playlist_hint=""):
    """
    Usa l'endpoint JSON leggero YouTube Innertube (/youtubei/v1/next)
    che non soffre dei blocchi rate-limit di /player o delle pagine HTML.
    """
    ctx = {
        "client": {
            "clientName": "WEB",
            "clientVersion": "2.20250101.00.00",
            "hl": "it",
            "gl": "IT",
        }
    }
    title = ""
    desc = ""
    length_sec = 0
    comment_token = ""

    try:
        r_next = requests.post(
            "https://www.youtube.com/youtubei/v1/next?prettyPrint=false",
            json={"videoId": video_id, "context": ctx},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=15,
        )
        if r_next.status_code == 200:
            raw_txt = r_next.text
            m_title = re.search(
                r'"videoPrimaryInfoRenderer":\{"title":\{"runs":\[\{"text":"((?:\\.|[^"\\])*)"',
                raw_txt,
            )
            if m_title:
                title = json.loads(f'"{m_title.group(1)}"')
            m_desc = re.search(
                r'"attributedDescriptionBodyText":\{"content":"((?:\\.|[^"\\])*)"',
                raw_txt,
            )
            if m_desc:
                desc = json.loads(f'"{m_desc.group(1)}"')
            m_tok = re.search(
                r'"continuationCommand":\{"token":"([^"]+)"', raw_txt
            )
            if m_tok:
                comment_token = json.loads(f'"{m_tok.group(1)}"')
    except Exception:
        pass

    if not title:
        resp = requests.post(
            "https://www.youtube.com/youtubei/v1/player?prettyPrint=false",
            json={"videoId": video_id, "context": ctx},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=15,
        )
        if resp.status_code != 200:
            return None
        vd = resp.json().get("videoDetails", {})
        title = vd.get("title") or ""
        desc = vd.get("shortDescription") or ""
        length_sec = int(vd.get("lengthSeconds") or 0)

    if not title:
        return None
    cat, v_format = detect_category_and_format(title, desc, playlist_hint)

    # Estrai l'anno massimo possibile dal titolo del video (es. un video del 2019 non può parlare di un film del 2023!)
    all_years_in_title = [int(y) for y in re.findall(r"\b(20\d{2})\b", title) if int(y) >= 2006]
    max_video_year = max(all_years_in_title) if all_years_in_title else 2026

    inferred_year = None
    is_classic = "classici" in title.lower() or "classici" in playlist_hint.lower()
    is_decade_range = "decennio" in title.lower() or bool(
        re.search(r"\b(?:19|20)\d{2}\s*[-–/]\s*(?:19|20)\d{2}\b", title)
    )
    if not is_classic and not is_decade_range:
        if v_format == "meglio_peggio":
            year_match = re.search(r"\b(19\d{2}|20\d{2})\b", title)
            if year_match:
                inferred_year = int(year_match.group(1))
        elif v_format == "single_review":
            # Nei single_review l'anno del film è tra parentesi, es. "(2023)", per non confonderlo con "Fear Street 1978" o "1917"
            year_match = re.search(r"\((?:[^\)]*\b)?(19\d{2}|20\d{2})\)", title)
            if year_match:
                inferred_year = int(year_match.group(1))

    return {
        "video_id": video_id,
        "title": title,
        "author": "Federico Frusciante",
        "description": desc,
        "comment_token": comment_token,
        "length_seconds": length_sec,
        "inferred_year": inferred_year,
        "max_video_year": max_video_year,
        "is_classic": is_classic,
        "category": cat,
        "format": v_format,
    }


def extract_timestamped_lines(
    description,
    category,
    inferred_year=None,
    video_id="",
    is_classic=False,
    max_video_year=2026,
    director_hint="",
):
    if not description:
        return []
    items = []
    in_negative = False
    current_cat = category
    ts_pattern = re.compile(r"\b(\d{1,2}:\d{2}(?::\d{2})?)\b")
    cutoff_prefix = MEGLIO_PEGGIO_CUTOFF_TITLES.get(video_id)

    for raw_line in description.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        upper = line.upper().strip(": -►•*")
        if upper in {"PEGGIO", "IL PEGGIO", "FLOP", "SCONSIGLIATI", "I PEGGIORI"}:
            in_negative = True
            continue
        if upper in {"MEGLIO", "IL MEGLIO", "TOP", "CONSIGLIATI", "I MIGLIORI"}:
            in_negative = False
            continue
        if not ts_pattern.search(line):
            if re.match(r"^(?:DISCH|DISCO|MUSIC|ALBUM)", upper):
                current_cat = "music"
                continue
            if re.match(r"^(?:LIBR|LETTUR)", upper):
                current_cat = "book"
                continue
            if re.match(r"^(?:LISTA DEI FILM|FILM)", upper):
                current_cat = "movie"
                continue
        if in_negative:
            continue

        ts_match = ts_pattern.search(line)
        if not ts_match:
            continue
        timestamp = ts_match.group(1)

        url_match = re.search(r"(https?://\S+)", line)
        amazon_url = url_match.group(1) if url_match else ""

        cleaned = re.sub(r"https?://\S+", "", line)
        cleaned = cleaned.replace(timestamp, "")
        cleaned = re.sub(r"[►•*]+", " ", cleaned)
        cleaned = re.sub(r"\s*-\s*$", "", cleaned)
        cleaned = re.sub(r"^\s*-\s*", "", cleaned).strip(" -–—:•\t")
        cleaned = re.sub(r"\s*[-–—]?\s*\(\s*\)\s*$", "", cleaned).strip(" -–—:•\t")
        if not cleaned or len(cleaned) < 2 or "(?)" in cleaned:
            continue
        c_low = cleaned.lower()
        if c_low in {
            "intro",
            "introduzione",
            "outro",
            "conclusioni",
            "saluti",
        } or any(
            bad in c_low
            for bad in (
                "seguimi in live",
                "attenzione 2:",
                "prevendita",
                "come nasce il meglio e il peggio",
                "non ci sono più vie di mezzo",
                "non si discute più",
                "il talento di frusciante",
                "filmografia cinema di",
            )
        ):
            continue

        # Nei Meglio e Peggio 2013/2017/2018/2020 senza scritta "PEGGIO", fermati al primo film del Peggio!
        if cutoff_prefix and cleaned.lower().startswith(cutoff_prefix):
            in_negative = True
            continue

        # Se nella riga stessa c'è un anno tra parentesi es. "Brother (2001) Takeshi Kitano", estrai sia l'anno sia il regista!
        item_year = inferred_year
        line_director = director_hint
        ym = re.search(r"\((19\d{2}|20\d{2})\)", cleaned)
        if ym and current_cat != "music":
            item_year = int(ym.group(1))
            before_year = cleaned[: ym.start()].strip(" -–—")
            after_year = cleaned[ym.end() :].strip(" -–—")
            if after_year and len(after_year) >= 3:
                line_director = after_year
            if len(before_year) >= 2:
                cleaned = before_year
            else:
                cleaned = re.sub(
                    r"\(\s*(?:19\d{2}|20\d{2})\s*\)", "", cleaned
                ).strip()

        items.append(
            {
                "raw_title": cleaned,
                "category": current_cat,
                "timestamp": timestamp,
                "seconds": timestamp_to_seconds(timestamp),
                "inferred_year": item_year,
                "max_video_year": item_year or max_video_year,
                "is_classic": is_classic,
                "director_hint": line_director,
                "amazon_url": amazon_url,
            }
        )

    # Fallback per i video storici 2011-2013 ("Le Recensioni di Frusciante - Tarantino/Carpenter...")
    # dove sotto "Lista dei films citati:" c'è "Titolo (1974)" o "Titolo - 1992" senza timestamp MM:SS!
    if not items and "lista dei film" in description.lower():
        after_header = re.split(
            r"lista dei films?\s+citati\s*:", description, flags=re.I
        )[-1]
        for raw_line in after_header.splitlines():
            line = raw_line.strip(" -•*►\t")
            if not line or line.upper().startswith("DISCLAIMER"):
                break
            ym = re.search(r"(?:\(\s*(19\d{2}|20\d{2})\s*\)|-\s*(19\d{2}|20\d{2})\b)", line)
            if ym:
                yr = int(ym.group(1) or ym.group(2))
                t_part = line[: ym.start()].strip(" -–—:")
                if len(t_part) >= 2 and "frusciante" not in t_part.lower():
                    items.append(
                        {
                            "raw_title": t_part,
                            "category": category,
                            "timestamp": "00:00",
                            "seconds": 0,
                            "inferred_year": yr,
                            "max_video_year": yr,
                            "is_classic": yr <= 2000,
                            "director_hint": director_hint,
                            "amazon_url": "",
                        }
                    )
    return items


def filter_segments_by_sentiment(video_id, meta, ts_items):
    try:
        transcript = YouTubeTranscriptApi().fetch(video_id, languages=["it"])
    except Exception:
        with_amz = [it for it in ts_items if it.get("amazon_url")]
        return with_amz if with_amz else ts_items

    approved = []
    total_len = meta["length_seconds"] or (
        int(transcript[-1].start) + 60 if transcript else 0
    )
    for idx, item in enumerate(ts_items):
        start_s = item["seconds"]
        end_s = (
            ts_items[idx + 1]["seconds"]
            if idx + 1 < len(ts_items)
            else total_len
        )
        win_start = max(start_s, end_s - 100)
        seg_text = " ".join(
            s.text for s in transcript if win_start <= s.start <= end_s
        )
        score, _, _ = score_frusciante_verdict(seg_text)
        if score > 0:
            approved.append(item)
    return approved


def extract_positive_items_from_video(video_id, meta, verify_transcripts=True):
    v_format = meta["format"]
    cat = meta["category"]
    desc = meta["description"]
    inferred_year = meta["inferred_year"]
    is_classic = meta.get("is_classic", False)

    # Ignora video puramente di "Peggio" (es. "Il Meglio del Peggio")
    if "meglio del peggio" in meta["title"].lower():
        return []

    ts_items = extract_timestamped_lines(
        desc,
        cat,
        inferred_year,
        video_id=video_id,
        is_classic=is_classic,
        max_video_year=meta.get("max_video_year", 2026),
        director_hint=extract_director_hint_from_video_title(meta["title"]),
    )

    # Nei Meglio e Peggio 2012 e 2015 i film belli e brutti sono alternati -> filtra coi sottotitoli!
    if video_id in MEGLIO_PEGGIO_ALTERNATING_VIDS and ts_items:
        return filter_segments_by_sentiment(video_id, meta, ts_items)

    # Caso 1: Rubriche 100% positive e Meglio & Peggio (già tagliati prima del blocco PEGGIO)
    if v_format in ("consigli", "meglio_peggio") and ts_items:
        t_low_v = meta["title"].lower()
        if (
            "i consigli di frusciante" in t_low_v
            and not any(k in t_low_v for k in ("musicali", "letterari", "invisibili", "speciale", "consigli vari"))
        ):
            mov_items = [x for x in ts_items if x.get("category") == "movie"]
            other_items = [x for x in ts_items if x.get("category") != "movie"]
            if len(mov_items) >= 8:
                mov_items = mov_items[:-3]
            return mov_items + other_items
        return ts_items

    # Caso 2: Monografia con scaletta in descrizione
    if v_format == "monografia" and ts_items:
        if not verify_transcripts:
            return ts_items
        return filter_segments_by_sentiment(video_id, meta, ts_items)

    # Caso 3: Recensione singola (Frusciante al Cinema / Patreon Minirece)
    if ts_items and len(ts_items) >= 2:
        return ts_items

    if not verify_transcripts:
        return []

    # Usa i top 20 commenti via /youtubei/v1/next (non soffre MAI del blocco IP 429 dei sottotitoli!)
    verdict_text = ""
    comment_tok = meta.get("comment_token", "")
    if comment_tok:
        try:
            ctx = {
                "client": {
                    "clientName": "WEB",
                    "clientVersion": "2.20250101.00.00",
                    "hl": "it",
                    "gl": "IT",
                }
            }
            rc = requests.post(
                "https://www.youtube.com/youtubei/v1/next?prettyPrint=false",
                json={"continuation": comment_tok, "context": ctx},
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=12,
            )
            if rc.status_code == 200:
                comments = [
                    json.loads(f'"{c}"')
                    for c in re.findall(
                        r'"content":\{"content":"((?:\\.|[^"\\])*)"', rc.text
                    )
                ]
                verdict_text = " ".join(comments)
        except Exception:
            pass

    if not verdict_text:
        return []

    score, _, _ = score_frusciante_verdict(verdict_text)
    if score <= 0:
        return []

    # Rileva dai commenti (e dal titolo) se la minirece Patreon è un Film o un Disco Musicale!
    v_low = verdict_text.lower()
    music_hits = len(
        re.findall(
            r"\b(disco|album|brani|canzoni|band|ascolt|musica|pezzi|chitarra|voce|riff)\b",
            v_low,
        )
    )
    movie_hits = len(
        re.findall(
            r"\b(film|regista|regia|cinema|pellicola|attor|scen|serie|stagione|anime|episod)\b",
            v_low,
        )
    )
    if re.search(r"\(\d{4}\)\s+di\s+", meta["title"], re.I) or movie_hits > music_hits:
        cat = "movie"
    elif music_hits > movie_hits and music_hits >= 2:
        cat = "music"
    else:
        cat = "movie"

    subject_title = ""
    amazon_url = ""
    director_from_title = ""

    # Estrai eventuale regista/artista dal titolo del video es. "Patreon: Titolo (1989) di Nanni Moretti - Minirece..."
    m_dir = re.search(
        r"\(\d{4}\)\s*(?:di|-)\s*([^-(\n]+?)(?:\s*-\s*(?:minirece|richiest|febbraio|marzo|aprile|maggio|giugno|luglio|agosto|settembre|ottobre|novembre|dicembre|gennaio)|$)",
        meta["title"],
        re.I,
    )
    if m_dir:
        director_from_title = m_dir.group(1).strip()

    m_desc = re.search(
        r"Lista dei (?:film|dischi|libri) citati:\s*\n\s*([^\n►]+)(?:►\s*(https?://\S+))?",
        desc,
        re.I,
    )
    if m_desc:
        subject_title = m_desc.group(1).strip(" -•*")
        # Rimuovi eventuale "(2013) di Bong Joon-ho" scritto anche dentro la descrizione
        subject_title = re.sub(r"\(\s*(?:19\d{2}|20\d{2})\s*\).*$", "", subject_title).strip(" -–—")
        amazon_url = m_desc.group(2) or ""
    if not subject_title:
        # Accetta dal titolo del video SOLO se è una vera recensione singola (con "Patreon:", "Frusciante al Cinema:", "Minirece" e un anno "(YYYY)")
        if not re.search(r"\((?:19\d{2}|20\d{2})\)", meta["title"]):
            return []
        t_clean = re.sub(
            r"^(?:patreon|frusciante al cinema|minirece[^\:]*)\s*:\s*",
            "",
            meta["title"],
            flags=re.I,
        )
        t_clean = re.sub(r"\(\d{4}\).*$", "", t_clean).strip(" -")
        subject_title = t_clean

    bad_titles = {"le recensioni", "frusciante", "best of", "il meglio"}
    if (
        not subject_title
        or len(subject_title) < 2
        or any(b in subject_title.lower() for b in bad_titles)
    ):
        return []

    # Se è musica e abbiamo l'artista dal titolo, formattalo come "Album - Artista"
    if cat == "music" and director_from_title and director_from_title.lower() not in subject_title.lower():
        subject_title = f"{subject_title} - {director_from_title}"

    return [
        {
            "raw_title": subject_title,
            "category": cat,
            "timestamp": "00:00",
            "seconds": 0,
            "inferred_year": inferred_year,
            "max_video_year": inferred_year or meta.get("max_video_year", 2026),
            "is_classic": bool(inferred_year and inferred_year <= 2000),
            "director_hint": director_from_title if cat == "movie" else "",
            "amazon_url": amazon_url,
        }
    ]


def resolve_amazon_asin_cover(amazon_url):
    if not amazon_url:
        return "", ""
    try:
        r = requests.head(
            amazon_url,
            allow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=8,
        )
        m = re.search(r"/(?:dp|gp/product)/([A-Z0-9]{10})", r.url)
        if m:
            asin = m.group(1)
            img = f"https://images-na.ssl-images-amazon.com/images/P/{asin}.01._SCLZZZZZZZ_.jpg"
            return img, r.url
    except Exception:
        pass
    return "", amazon_url


DIRECTOR_ALIASES = {
    "fulci": "Lucio Fulci",
    "lucio fulci": "Lucio Fulci",
    "argento": "Dario Argento",
    "dario argento": "Dario Argento",
    "cronenberg": "David Cronenberg",
    "david cronenberg": "David Cronenberg",
    "burton": "Tim Burton",
    "tim burton": "Tim Burton",
    "raimi": "Sam Raimi",
    "sam raimi": "Sam Raimi",
    "carpenter": "John Carpenter",
    "john carpenter": "John Carpenter",
    "tarantino": "Quentin Tarantino",
    "quentin tarantino": "Quentin Tarantino",
    "leone": "Sergio Leone",
    "sergio leone": "Sergio Leone",
    "nolan": "Christopher Nolan",
    "christopher nolan": "Christopher Nolan",
    "zombie": "Rob Zombie",
    "rob zombie": "Rob Zombie",
    "kim jee": "Kim Jee-woon",
    "kim jee-woon": "Kim Jee-woon",
    "m. l. lester": "Mark L. Lester",
    "mark l. lester": "Mark L. Lester",
    "j. carpenter": "John Carpenter",
    "s. kubrick": "Stanley Kubrick",
    "stanley kubrick": "Stanley Kubrick",
    "m. scorsese": "Martin Scorsese",
    "martin scorsese": "Martin Scorsese",
    "b. de palma": "Brian De Palma",
    "brian de palma": "Brian De Palma",
    "w. hill": "Walter Hill",
    "walter hill": "Walter Hill",
    "s. peckinpah": "Sam Peckinpah",
    "sam peckinpah": "Sam Peckinpah",
    "g. a. romero": "George A. Romero",
    "george a. romero": "George A. Romero",
    "d. lynch": "David Lynch",
    "david lynch": "David Lynch",
    "a. hitchcock": "Alfred Hitchcock",
    "alfred hitchcock": "Alfred Hitchcock",
    "r. polanski": "Roman Polanski",
    "roman polanski": "Roman Polanski",
    "w. friedkin": "William Friedkin",
    "william friedkin": "William Friedkin",
    "m. bava": "Mario Bava",
    "mario bava": "Mario Bava",
}

NON_DIRECTOR_PHRASES = (
    "meglio e peggio",
    "meglio del peggio",
    "morte al cinema",
    "scifi",
    "sci-fi",
    "san valentino",
    "8 marzo",
    "frusciante",
    "canale nuovo",
    "golden age",
    "licaoni",
    "action",
    "porno",
    "nerd",
    "critica",
    "classici",
    "consigli",
    "imperdibili",
    "oriente",
    "underground",
    "saghe",
    "invisibili",
    "interviste",
    "reboot",
    "cinematograf",
)


def normalize_director_name(raw_dir):
    if not raw_dir:
        return ""
    cleaned = re.sub(r"\b(?:pt|parte|part)\.?\s*[0-9ivx]+\b", "", raw_dir, flags=re.I)
    cleaned = re.sub(r"\(\s*\d+\s*di\s*\d+\s*\)", "", cleaned, flags=re.I)
    cleaned = cleaned.strip(" -–—:.,/()")
    low = cleaned.lower()
    if not cleaned or len(cleaned) < 3 or len(cleaned) > 32:
        return ""
    if any(bad in low for bad in NON_DIRECTOR_PHRASES):
        return ""
    if re.search(r"\d", cleaned):
        return ""
    if low in DIRECTOR_ALIASES:
        return DIRECTOR_ALIASES[low]
    return cleaned


def extract_director_hint_from_video_title(video_title):
    """
    Se il video è una Monografia (es. 'Le Monografie di Frusciante: Takeshi Kitano (Luglio 2019)'
    o 'Le Recensioni di Frusciante - Mario Bava'), estrae il nome pulito del regista!
    """
    m = re.search(
        r"(?:monografie|recensioni)\s+di\s+frusciante\s*[:\-]+\s*([^\(\-\n]+)",
        video_title,
        re.I,
    )
    if m:
        return normalize_director_name(m.group(1))
    return ""


WIKI_HEADERS = {
    "User-Agent": "MomoCineVault/1.0 (https://github.com/mohamedgabr; thedream.cairo@gmail.com)"
}


def resolve_imdb_via_wikipedia_wikidata(
    it_title,
    director_hint="",
    is_classic=False,
    max_video_year=2026,
    ref_year=None,
    category="movie",
):
    """
    Usa Wikipedia Italia + English Wikipedia + Wikidata (proprietà P345 = IMDb ID) per trovare
    l'IMDb ID esatto dell'opera, verificando titolo, eventuale sottotitolo, regista e anno!
    """
    clean_title = re.sub(r"\s*\(\d{4}\)\s*", "", it_title).strip()
    clean_title = re.sub(r"\s*[-–—]?\s*\(\s*\)\s*$", "", clean_title).strip()
    first_part = re.split(r"\s*[-–—:]\s*", clean_title)[0].strip()
    ct_alnum = re.sub(r"\W+", "", clean_title.lower())
    fp_alnum = re.sub(r"\W+", "", first_part.lower())
    has_subtitle = bool(fp_alnum and fp_alnum != ct_alnum and len(first_part) >= 2)
    ct_words = {w for w in re.findall(r"[a-zà-ú0-9]{3,}", clean_title.lower())}

    media_it = "serie televisiva" if category == "show" else "film"
    media_en = "television series" if category == "show" else "film"
    year_str = str(ref_year) if ref_year else ""
    queries = [
        ("it", f'intitle:"{clean_title}" {director_hint} {year_str} {media_it}'.strip()),
        ("it", f'intitle:"{clean_title}" {director_hint} {media_it}'.strip()),
    ]
    if has_subtitle:
        queries.append(("it", f"{clean_title} {director_hint} {year_str} {media_it}".strip()))
        queries.append(("en", f'intitle:"{clean_title}" {director_hint} {media_en}'.strip()))
    else:
        queries.append(("en", f'intitle:"{clean_title}" {director_hint} {media_en}'.strip()))

    seen_q = set()
    for lang, q in queries:
        if (lang, q) in seen_q:
            continue
        seen_q.add((lang, q))
        try:
            r = None
            for attempt in range(2):
                r = requests.get(
                    f"https://{lang}.wikipedia.org/w/api.php",
                    params={
                        "action": "query",
                        "generator": "search",
                        "gsrsearch": q,
                        "gsrlimit": 10,
                        "prop": "pageprops",
                        "ppprop": "wikibase_item",
                        "format": "json",
                    },
                    headers=WIKI_HEADERS,
                    timeout=8,
                )
                if r.status_code == 429:
                    time.sleep(0.6 * (attempt + 1))
                    continue
                break
            if not r or r.status_code != 200:
                continue
            pages = sorted(
                r.json().get("query", {}).get("pages", {}).values(),
                key=lambda x: x.get("index", 99),
            )
            qids = []
            for p in pages:
                pt = p.get("title", "").lower()
                if "disambigua" in pt or "disambiguation" in pt:
                    continue
                m_py = re.search(r"\((?:[^\)]*\s+)?(19\d{2}|20\d{2})(?:\s+film)?\)", pt)
                if m_py and ref_year and abs(int(m_py.group(1)) - ref_year) > 2:
                    continue
                if m_py and int(m_py.group(1)) > max_video_year:
                    continue
                pt_base = re.sub(r"\s*\(.*?\)", "", pt).strip()
                pt_alnum = re.sub(r"\W+", "", pt_base)
                matched = False
                if pt_alnum == ct_alnum:
                    matched = True
                elif has_subtitle:
                    # Non accettare mai il solo capostipite senza sottotitolo (es. "Shrek" per "Shrek: E vissero...")
                    pt_words = {w for w in re.findall(r"[a-zà-ú0-9]{3,}", pt_base)}
                    common = ct_words & pt_words
                    if (
                        pt_alnum != fp_alnum
                        and pt_base.startswith(first_part.lower())
                        and len(common) >= 2
                        and len(common) / max(1, len(ct_words)) >= 0.75
                    ):
                        matched = True
                else:
                    if pt_base.startswith(clean_title.lower() + " di "):
                        matched = True
                    elif (
                        ref_year
                        and m_py
                        and abs(int(m_py.group(1)) - ref_year) <= 1
                        and (
                            pt_base.startswith(clean_title.lower() + " -")
                            or pt_base.startswith(clean_title.lower() + ":")
                        )
                    ):
                        matched = True
                if not matched:
                    continue
                q_item = p.get("pageprops", {}).get("wikibase_item")
                if q_item:
                    qids.append(q_item)

            if not qids:
                continue

            wd = requests.get(
                "https://www.wikidata.org/w/api.php",
                params={
                    "action": "wbgetentities",
                    "ids": "|".join(qids[:4]),
                    "props": "claims",
                    "format": "json",
                },
                headers=WIKI_HEADERS,
                timeout=8,
            ).json()

            for qid in qids[:4]:
                claims = wd.get("entities", {}).get(qid, {}).get("claims", {})
                if "P345" in claims:
                    imdb_val = (
                        claims["P345"][0]
                        .get("mainsnak", {})
                        .get("datavalue", {})
                        .get("value", "")
                    )
                    if imdb_val.startswith("tt"):
                        return imdb_val
        except Exception:
            pass
    return None


def enrich_movie(item, headers, ch_sources_map, check_ch=True):
    title = item["raw_title"]
    orig_hint = (item.get("orig_title") or "").strip()
    want_cat = item.get("category") or "movie"
    strict_cat = bool(item.get("strict_category")) or want_cat == "show"
    is_classic = item.get("is_classic", False)
    ref_year = item.get("inferred_year")
    max_video_year = item.get("max_video_year") or ref_year or 2026
    director_hint = item.get("director_hint", "")
    min_allowed_year = 1895 if (is_classic or (ref_year and ref_year < 1930)) else 1930

    imdb_id = None
    orig_title = orig_hint or title
    year = ref_year
    poster_url = ""
    media_type = "shows" if want_cat == "show" else "movies"
    cast = ""

    def _qid_matches_category(qid_val):
        is_tv_qid = qid_val in ("tvMiniSeries", "tvSeries")
        if want_cat == "show":
            return is_tv_qid
        if strict_cat or is_classic:
            return not is_tv_qid
        return True

    # 1. Prova prima risoluzione esatta tramite Wikipedia -> Wikidata P345 (IMDb ID)
    wiki_imdb = resolve_imdb_via_wikipedia_wikidata(
        title,
        director_hint=director_hint,
        is_classic=is_classic,
        max_video_year=max_video_year,
        ref_year=ref_year,
        category=want_cat,
    )
    if not wiki_imdb and orig_hint and orig_hint.lower() != title.lower():
        wiki_imdb = resolve_imdb_via_wikipedia_wikidata(
            orig_hint,
            director_hint=director_hint,
            is_classic=is_classic,
            max_video_year=max_video_year,
            ref_year=ref_year,
            category=want_cat,
        )
    if wiki_imdb:
        try:
            r_tt = requests.get(
                f"https://v3.sg.media-imdb.com/suggestion/x/{wiki_imdb}.json",
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=8,
            )
            if r_tt.status_code == 200:
                d_list = r_tt.json().get("d", [])
                best = next((d for d in d_list if d.get("id") == wiki_imdb), None) or next(
                    (d for d in d_list if str(d.get("id", "")).startswith("tt")), None
                )
                if best:
                    cand_y = best.get("y")
                    year_ok = (not isinstance(cand_y, int)) or (
                        min_allowed_year <= cand_y <= max_video_year
                        and (not ref_year or abs(cand_y - ref_year) <= 2)
                    )
                    if year_ok and _qid_matches_category(best.get("qid")):
                        imdb_id = wiki_imdb
                        orig_title = best.get("l") or orig_title
                        year = cand_y or year
                        cast = best.get("s") or ""
                        img = best.get("i", {}).get("imageUrl", "")
                        if img:
                            poster_url = re.sub(
                                r"\._V1_.*\.jpg$", "._V1_UX400_.jpg", img
                            )
                        media_type = (
                            "shows"
                            if best.get("qid") in ("tvMiniSeries", "tvSeries")
                            else "movies"
                        )
        except Exception:
            pass

    # 2. Se Wikidata non ha trovato l'ID (o il film è recentissimo e non su Wiki IT), usa IMDb Suggestion
    if not imdb_id:
        search_term = re.sub(r"\bpt\.?\s*(\d+)", r"parte \1", title, flags=re.I)
        search_term = re.sub(r"\s*[-–—]?\s*\(\s*\)\s*$", "", search_term).strip()
        first_part = re.split(r"\s*[-–—:]\s*", search_term)[0].strip()
        has_sub = bool(first_part and first_part.lower() != search_term.lower() and len(first_part) >= 2)

        terms_to_try = []
        if orig_hint:
            terms_to_try.append(orig_hint[:45])
            if ref_year:
                terms_to_try.append(f"{orig_hint[:32]} {ref_year}")
        terms_to_try.append(search_term[:45])
        if len(search_term) > 22 and re.search(r"\s*[-–—:]\s*", search_term):
            parts = [
                p.strip()
                for p in re.split(r"\s*[-–—:]\s*", search_term)
                if len(p.strip()) >= 3
            ]
            if parts:
                if ref_year:
                    terms_to_try.append(f"{parts[0][:24]} {ref_year}")
                if len(parts[-1]) >= 5:
                    terms_to_try.append(parts[-1][:32])
        if ref_year:
            terms_to_try.append(f"{search_term[:24]} {ref_year}")
            terms_to_try.append(f"{search_term[:24]} {ref_year - 1}")
            terms_to_try.append(f"{search_term[:24]} {ref_year - 2}")
        if director_hint:
            terms_to_try.append(f"{(orig_hint or search_term)[:24]} {director_hint.split()[-1]}")

        if want_cat == "show":
            valid_qids = ("tvMiniSeries", "tvSeries")
        elif is_classic or (strict_cat and want_cat == "movie"):
            valid_qids = ("movie", "tvMovie", "short")
        else:
            valid_qids = ("movie", "tvMovie", "short", "tvMiniSeries", "tvSeries")

        target_alnums = {
            re.sub(r"\W+", "", x.lower())
            for x in (title, orig_hint, search_term)
            if x and re.sub(r"\W+", "", x.lower())
        }

        for st in dict.fromkeys(terms_to_try):
            query = urllib.parse.quote(st.lower().strip())
            imdb_url = f"https://v3.sg.media-imdb.com/suggestion/x/{query}.json"
            try:
                r = requests.get(
                    imdb_url,
                    headers={
                        "User-Agent": "Mozilla/5.0",
                        "Accept-Language": "it-IT,it;q=0.9",
                    },
                    timeout=10,
                )
                if r.status_code == 200:
                    candidates = [
                        d
                        for d in r.json().get("d", [])
                        if d.get("qid") in valid_qids
                        and str(d.get("id", "")).startswith("tt")
                    ]
                    # Scarta i corti/programmi amatoriali privi di locandina su IMDb (che danno 404 su Trakt!)
                    with_poster = [
                        c for c in candidates if c.get("i", {}).get("imageUrl")
                    ]
                    if with_poster:
                        candidates = with_poster

                    time_valid = [
                        c
                        for c in candidates
                        if isinstance(c.get("y"), int) and min_allowed_year <= c["y"] <= max_video_year
                    ]
                    if time_valid:
                        candidates = time_valid

                    if is_classic:
                        candidates = [
                            c
                            for c in candidates
                            if isinstance(c.get("y"), int) and c["y"] <= 2005
                        ] or candidates

                    if candidates:
                        st_alnum = re.sub(r"\W+", "", st.lower())
                        exact_matches = [
                            c
                            for c in candidates
                            if re.sub(r"\W+", "", (c.get("l") or "").lower())
                            in (target_alnums | ({st_alnum} if st_alnum else set()))
                        ]
                        if not exact_matches and has_sub:
                            # Per sequel tipo "Shrek: E vissero...", preferisci titoli che iniziano col franchise ("Shrek Forever After")
                            fp_low = first_part.lower()
                            prefix_matches = [
                                c
                                for c in candidates
                                if (c.get("l") or "").strip().lower().startswith(fp_low)
                                and re.sub(r"\W+", "", (c.get("l") or "").lower()) != re.sub(r"\W+", "", fp_low)
                            ]
                            if prefix_matches:
                                exact_matches = prefix_matches

                        pool = exact_matches if exact_matches else candidates

                        if ref_year:
                            near = [
                                c
                                for c in pool
                                if isinstance(c.get("y"), int)
                                and (ref_year - 2) <= c["y"] <= (ref_year + 1)
                            ]
                            if not near:
                                near = [
                                    c
                                    for c in candidates
                                    if isinstance(c.get("y"), int)
                                    and (ref_year - 2) <= c["y"] <= (ref_year + 1)
                                ]
                            best = near[0] if near else None
                        else:
                            best = pool[0]

                        if best:
                            imdb_id = best["id"]
                            orig_title = best.get("l") or orig_title
                            year = best.get("y") or year
                            cast = best.get("s") or ""
                            img = best.get("i", {}).get("imageUrl", "")
                            if img:
                                poster_url = re.sub(
                                    r"\._V1_.*\.jpg$", "._V1_UX400_.jpg", img
                                )
                            media_type = (
                                "shows"
                                if best.get("qid") in ("tvMiniSeries", "tvSeries")
                                else "movies"
                            )
                            break
            except Exception:
                pass

    # 3. Se ancora non trovato e abbiamo le credenziali Trakt, cerca sul motore TMDB/Trakt
    if not imdb_id and headers:
        try:
            q_trakt = re.sub(r"\s*[-–—]?\s*\(\s*\)\s*$", "", orig_hint or title).strip()
            tk_kind = "show" if want_cat == "show" else "movie"
            r_tk = requests.get(
                f"https://api.trakt.tv/search/{tk_kind}",
                params={"query": q_trakt},
                headers=headers,
                timeout=10,
            )
            if r_tk.status_code == 200:
                tk_cands = []
                q_alnum = re.sub(r"\W+", "", q_trakt.lower())
                for row in r_tk.json():
                    mv = row.get(tk_kind) or {}
                    tt = (mv.get("ids") or {}).get("imdb")
                    my = mv.get("year")
                    mt = mv.get("title") or ""
                    if not tt or not str(tt).startswith("tt"):
                        continue
                    if isinstance(my, int) and not (min_allowed_year <= my <= max_video_year):
                        continue
                    if ref_year and isinstance(my, int) and abs(my - ref_year) > 2:
                        continue
                    if not ref_year and re.sub(r"\W+", "", mt.lower()) not in (q_alnum, re.sub(r"\W+", "", title.lower())):
                        continue
                    tk_cands.append((tt, mt or title, my))
                if tk_cands:
                    imdb_id, orig_title, year = tk_cands[0][0], tk_cands[0][1], tk_cands[0][2] or year
                    if want_cat == "show":
                        media_type = "shows"
                    try:
                        r_tt = requests.get(
                            f"https://v3.sg.media-imdb.com/suggestion/x/{imdb_id}.json",
                            headers={"User-Agent": "Mozilla/5.0"},
                            timeout=8,
                        )
                        if r_tt.status_code == 200:
                            d_tt = r_tt.json().get("d") or []
                            b0 = next((d for d in d_tt if d.get("id") == imdb_id), None) or next(
                                (d for d in d_tt if str(d.get("id", "")).startswith("tt")), None
                            )
                            if b0:
                                cast = b0.get("s") or ""
                                img = b0.get("i", {}).get("imageUrl", "")
                                if img:
                                    poster_url = re.sub(r"\._V1_.*\.jpg$", "._V1_UX400_.jpg", img)
                    except Exception:
                        pass
        except Exception:
            pass

    if not poster_url and item.get("amazon_url"):
        poster_url, _ = resolve_amazon_asin_cover(item["amazon_url"])

    cat_out = "show" if media_type == "shows" else "movie"
    ch_flatrate = []
    it_flatrate = []
    no_flatrate = []
    jw_id = ""
    if imdb_id and check_ch:
        ch_flatrate, it_flatrate, no_flatrate, _, jw_id = fetch_justwatch_offers(
            imdb_id,
            orig_title or title,
            return_id=True,
            year=year if isinstance(year, int) else None,
            category=cat_out,
            alt_title=title or "",
        )
    runtime = item.get("runtime")
    genres = item.get("genres") or []
    if imdb_id and (not runtime or not genres):
        try:
            r_ext = requests.get(
                f"https://api.trakt.tv/{'shows' if cat_out == 'show' else 'movies'}/{imdb_id}?extended=full",
                headers={"trakt-api-version": "2", "trakt-api-key": DEFAULT_TRAKT_CLIENT_ID},
                timeout=7,
            )
            if r_ext.status_code == 200:
                ej = r_ext.json()
                if not runtime and isinstance(ej.get("runtime"), int) and 15 <= ej["runtime"] <= 600:
                    runtime = ej["runtime"]
                if not genres and ej.get("genres"):
                    genres = [g.title() for g in ej["genres"][:3]]
        except Exception:
            pass

    final_id = (
        f"{cat_out}:{title.lower()}:{imdb_id}"
        if imdb_id
        else f"{cat_out}:{title.lower()}:{'classic' if is_classic else (year or 'any')}"
    )
    res_obj = {
        "id": final_id,
        "imdb_id": imdb_id,
        "category": cat_out,
        "it_title": title,
        "orig_title": orig_title,
        "year": year,
        "cast": cast,
        "poster_url": poster_url,
        "media_type": cat_out,
        "ch_flatrate": ch_flatrate,
        "it_flatrate": it_flatrate,
        "no_flatrate": no_flatrate,
        "external_url": f"https://app.trakt.tv/{'shows' if media_type == 'shows' else 'movies'}/{imdb_id}"
        if imdb_id
        else "",
    }
    if runtime:
        res_obj["runtime"] = runtime
    if genres:
        res_obj["genres"] = genres
    if jw_id:
        res_obj["jw_id"] = jw_id
    return res_obj


def enrich_music(item):
    raw = item["raw_title"]
    year = None
    ym = re.search(r"\((19\d{2}|20\d{2})\)", raw)
    if ym:
        year = int(ym.group(1))
        raw_no_year = re.sub(r"\(\s*(?:19\d{2}|20\d{2})\s*\)", "", raw).strip()
    else:
        raw_no_year = raw

    parts = [p.strip() for p in raw_no_year.split(" - ") if p.strip()]
    album_title = parts[0] if parts else raw_no_year
    artist = parts[1] if len(parts) > 1 else ""

    poster_url = ""
    genre = ""
    apple_url = ""
    try:
        term = f"{album_title} {artist}".strip()
        r = requests.get(
            "https://itunes.apple.com/search",
            params={"term": term, "entity": "album", "limit": 1},
            timeout=10,
        )
        if r.status_code == 200:
            results = r.json().get("results", [])
            if results:
                top = results[0]
                art = top.get("artworkUrl100", "")
                if art:
                    poster_url = art.replace("100x100bb.jpg", "600x600bb.jpg")
                artist = artist or top.get("artistName", "")
                genre = top.get("primaryGenreName", "")
                apple_url = top.get("collectionViewUrl", "")
                if not year and top.get("releaseDate"):
                    year = int(top["releaseDate"][:4])
    except Exception:
        pass

    if not poster_url and item.get("amazon_url"):
        poster_url, _ = resolve_amazon_asin_cover(item["amazon_url"])

    spotify_q = urllib.parse.quote(f"{album_title} {artist}".strip())
    return {
        "id": f"music:{album_title.lower()}:{artist.lower()}",
        "category": "music",
        "it_title": album_title,
        "orig_title": artist,
        "year": year,
        "cast": genre,
        "poster_url": poster_url,
        "ch_flatrate": [],
        "external_url": f"https://open.spotify.com/search/{spotify_q}",
        "apple_url": apple_url,
    }


def enrich_book(item):
    raw = item["raw_title"]
    poster_url, full_amz = resolve_amazon_asin_cover(item.get("amazon_url", ""))
    author = ""
    year = item.get("inferred_year")

    try:
        r = requests.get(
            "https://www.googleapis.com/books/v1/volumes",
            params={"q": raw, "maxResults": 1},
            timeout=10,
        )
        if r.status_code == 200:
            items = r.json().get("items") or []
            if items:
                vi = items[0].get("volumeInfo", {})
                authors = vi.get("authors") or []
                if authors:
                    author = ", ".join(authors)
                pub = vi.get("publishedDate", "")
                if pub[:4].isdigit():
                    year = int(pub[:4])
                if not poster_url:
                    thumb = vi.get("imageLinks", {}).get("thumbnail", "")
                    if thumb:
                        poster_url = thumb.replace("http://", "https://")
    except Exception:
        pass

    return {
        "id": f"book:{raw.lower()}",
        "category": "book",
        "it_title": raw,
        "orig_title": author,
        "year": year,
        "cast": "",
        "poster_url": poster_url,
        "ch_flatrate": [],
        "external_url": full_amz
        or f"https://www.goodreads.com/search?q={urllib.parse.quote(raw)}",
    }


def enrich_any(item, headers, ch_sources_map):
    cat = item.get("category", "movie")
    if cat == "music":
        return enrich_music(item)
    if cat == "book":
        return enrich_book(item)
    return enrich_movie(item, headers, ch_sources_map)


def fetch_ch_sources_map(headers):
    sources_map = {}
    for c_code in ("ch", "it"):
        try:
            r = requests.get(
                f"https://api.trakt.tv/watchnow/sources/{c_code}",
                headers=headers,
                timeout=15,
            )
            if r.status_code == 200:
                for group in r.json():
                    for src in group.get(c_code, []):
                        key = src.get("source")
                        logo = src.get("images", {}).get("logo", "")
                        sources_map[key] = {
                            "name": (src.get("name") or key).strip(),
                            "logo": f"https://{logo}" if logo else "",
                        }
        except Exception:
            pass
    return sources_map


JW_PROVIDER_ALIASES = {
    "Disney Plus": "Disney+",
    "Paramount Plus": "Paramount+",
    "Sky Showtime": "SkyShowtime",
    "Amazon Prime": "Amazon Prime Video",
    "Apple TV": "Apple TV+",
    "Apple TV Plus": "Apple TV+",
    "MGM Plus": "MGM+",
}


def classify_jw_offer(raw_name, tech_name="", link=""):
    """
    Classifica un'offerta JustWatch distinguendo le app standalone dai canali extra a pagamento
    (Amazon Prime Channels / Apple TV Channels), così un canale extra non finge mai di essere
    l'abbonamento standalone (es. Paramount+ / MUBI / HBO Max).
    Restituisce (display_name, base_brand, is_addon).
    """
    cp = (raw_name or "").strip()
    if not cp or "store" in cp.lower():
        return "", "", False
    lk = (link or "").strip()
    if "watchnow.trakt.tv" in lk:
        return "", "", False
    tech = (tech_name or "").strip().lower()

    is_amazon_ch = (
        bool(re.search(r"\bAmazon\s+Channel\b|\((?:Prime\s+Channel|on\s+Amazon)\)", cp, flags=re.I))
        or (tech.startswith("amazon") and not tech.startswith("amazonprime"))
        or (("primevideo.com" in lk or "amazon." in lk) and "amazon" not in cp.lower() and "prime" not in cp.lower())
    )
    is_apple_ch = (
        bool(re.search(r"\bApple\s*TV\s+Channel\b|\((?:Apple\s+Channel|on\s+Apple\s*TV)\)", cp, flags=re.I))
        or (tech.startswith("appletv") and tech not in ("appletvplus", "appletv"))
        or ("tv.apple.com" in lk and "apple" not in cp.lower())
    )
    is_roku_ch = bool(re.search(r"\bRoku\s+Premium\s+Channel\b|\(Roku\s+Channel\)", cp, flags=re.I))

    cp = re.sub(r"\s*\((?:Prime|Apple|Roku)\s+Channel\)\s*$", "", cp, flags=re.I)
    cp = re.sub(r"\s*\(on\s+(?:Amazon|Apple\s*TV)\)\s*$", "", cp, flags=re.I)
    cp = re.sub(r"\s+(Amazon|Apple\s*TV|Roku\s+Premium)\s+Channel.*$", "", cp, flags=re.I)
    cp = re.sub(r"\s+(Standard\s+)?with\s+Ads.*$", "", cp, flags=re.I)
    cp = re.sub(r"\s+(Premium|Essential|Basic).*$", "", cp, flags=re.I)
    cp = re.sub(r"\s*\(free\)\s*$", "", cp, flags=re.I).strip()
    base = JW_PROVIDER_ALIASES.get(cp, cp)
    if not base:
        return "", "", False

    if is_amazon_ch:
        return f"{base} (Prime Channel)", base, True
    if is_apple_ch:
        return f"{base} (Apple Channel)", base, True
    if is_roku_ch:
        return f"{base} (Roku Channel)", base, True
    return base, base, False


def normalize_jw_provider(raw_name, tech_name="", link=""):
    """Uniforma i nomi piattaforma JustWatch mantenendo separati i canali extra a pagamento."""
    disp, _, _ = classify_jw_offer(raw_name, tech_name=tech_name, link=link)
    return disp


def clean_offer_list(raw_offers):
    """
    Pulisce e deduplica una lista di offerte (sia raw GraphQL sia già salvata nel DB):
    - scarta vecchi link watchnow.trakt.tv
    - se un servizio è presente sia come app standalone sia come Prime/Apple Channel, tiene solo l'app standalone
    """
    parsed = []
    for off in raw_offers or []:
        if "package" in off:
            pkg = off.get("package") or {}
            raw_nm = pkg.get("clearName") or ""
            tech_nm = pkg.get("technicalName") or ""
            lk = off.get("standardWebURL") or ""
        else:
            raw_nm = off.get("name") or ""
            tech_nm = ""
            lk = off.get("link") or ""
        disp, base, is_addon = classify_jw_offer(raw_nm, tech_name=tech_nm, link=lk)
        if disp:
            parsed.append((disp, base, is_addon, lk))

    standalone_brands = {base for _, base, is_addon, _ in parsed if not is_addon}
    # Ordina mettendo prima le app standalone e poi eventuali canali extra
    parsed.sort(key=lambda x: x[2])
    out, seen = [], set()
    for disp, base, is_addon, lk in parsed:
        if is_addon and base in standalone_brands:
            continue
        if disp not in seen:
            seen.add(disp)
            out.append({"name": disp, "link": lk})
    return out


def _parse_jw_offers(node):
    return (
        clean_offer_list(node.get("ch") or []),
        clean_offer_list(node.get("it") or []),
        clean_offer_list(node.get("no") or []),
    )


_JW_STATE = {"blocked": False}

_JW_OFFERS_FIELDS = """
            ch: offers(country: CH, platform: WEB, filter: {monetizationTypes: [FLATRATE, FREE, ADS]}) { package { clearName technicalName } standardWebURL }
            it: offers(country: IT, platform: WEB, filter: {monetizationTypes: [FLATRATE, FREE, ADS]}) { package { clearName technicalName } standardWebURL }
            no: offers(country: NO, platform: WEB, filter: {monetizationTypes: [FLATRATE, FREE, ADS]}) { package { clearName technicalName } standardWebURL }
"""


def _norm_jw_title(text):
    s = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "", s)


def fetch_justwatch_offers_by_ids(jw_ids):
    """
    Aggiorna in blocco le offerte CH/IT/NO tramite ID JustWatch (tm.../ts...) già noti,
    usando `nodes(ids: ...)` fino a 300 ID per singola chiamata GraphQL (~35 richieste per
    10.500 opere, zero blocchi Cloudflare/rate-limit).
    Restituisce {jw_id: (ch, it, no)}.
    """
    if not jw_ids:
        return {}
    sub_groups = [jw_ids[i:i + 100] for i in range(0, len(jw_ids), 100)]
    var_defs = ", ".join(f"$g{idx}: [ID!]!" for idx in range(len(sub_groups)))
    body_parts = [
        f"g{idx}: nodes(ids: $g{idx}) {{ __typename ... on MovieOrShow {{ id {_JW_OFFERS_FIELDS} }} }}"
        for idx in range(len(sub_groups))
    ]
    query_str = f"query({var_defs}) {{ {' '.join(body_parts)} }}"
    variables = {f"g{idx}": grp for idx, grp in enumerate(sub_groups)}

    resp = None
    for attempt in range(4):
        try:
            resp = requests.post(
                "https://apis.justwatch.com/graphql",
                json={"query": query_str, "variables": variables},
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=35,
            )
            if resp.status_code == 200 and "errors" not in (resp.json() or {}):
                break
            if resp.status_code in (429, 403, 502, 503, 504):
                time.sleep(3 * (attempt + 1))
                continue
        except requests.RequestException:
            resp = None
        time.sleep(2 * (attempt + 1))
    if resp is None:
        raise requests.ConnectionError("JustWatch non raggiungibile")
    resp.raise_for_status()
    payload = resp.json() or {}
    if payload.get("errors"):
        raise requests.RequestException(f"JustWatch GraphQL error: {payload['errors']}")
    data = payload.get("data") or {}
    result = {}
    for idx in range(len(sub_groups)):
        for node in data.get(f"g{idx}") or []:
            if node and node.get("__typename") in ("Movie", "Show") and node.get("id"):
                result[node["id"]] = _parse_jw_offers(node)
    return result


def fetch_justwatch_offers(imdb_id, query_title, return_id=False, year=None, category="movie", alt_title=""):
    """
    Interroga JustWatch GraphQL per CH, IT e NO filtrando per tipo (MOVIE/SHOW),
    con match primario su IMDb ID e fallback sicuro su titolo esatto + anno (per i film
    europei/recenti dove JustWatch non ha valorizzato imdbId o ha un ID secondario).
    """
    ch_flatrate, it_flatrate, no_flatrate = [], [], []

    def _ret(ch_f, it_f, no_f, ok, jw_id=""):
        return (ch_f, it_f, no_f, ok, jw_id) if return_id else (ch_f, it_f, no_f, ok)

    if not imdb_id or not query_title:
        return _ret(ch_flatrate, it_flatrate, no_flatrate, False)

    obj_types = ["SHOW"] if category == "show" else ["MOVIE"]
    expected_prefix = "ts" if category == "show" else "tm"
    q_jw = f"""
    query($q: String!, $types: [ObjectType!]!) {{
      popularTitles(country: CH, first: 10, filter: {{searchQuery: $q, objectTypes: $types}}) {{
        edges {{
          node {{
            id
            __typename
            content(country: CH, language: "en") {{ title originalReleaseYear externalIds {{ imdbId }} }}
            it_c: content(country: IT, language: "it") {{ title }}
            {_JW_OFFERS_FIELDS}
          }}
        }}
      }}
    }}
    """
    queries = []
    for cand in (query_title, alt_title):
        c_str = (cand or "").strip()
        if c_str and c_str not in queries:
            queries.append(c_str)
        plain = re.sub(r"\s+", " ", re.sub(r"[^\w\s']", " ", c_str)).strip()
        if plain and plain not in queries:
            queries.append(plain)

    target_norms = {_norm_jw_title(t) for t in (query_title, alt_title) if _norm_jw_title(t)}

    for q_text in queries:
        edges = None
        for attempt in range(3):
            if _JW_STATE["blocked"]:
                break
            try:
                jw_resp = requests.post(
                    "https://apis.justwatch.com/graphql",
                    json={"query": q_jw, "variables": {"q": q_text, "types": obj_types}},
                    headers={"User-Agent": "Mozilla/5.0"},
                    timeout=12,
                )
                if jw_resp.status_code == 200:
                    edges = ((jw_resp.json().get("data") or {}).get("popularTitles") or {}).get("edges") or []
                    break
                if jw_resp.status_code == 429:
                    time.sleep(3 * (attempt + 1))
                    continue
                if jw_resp.status_code == 403:
                    _JW_STATE["blocked"] = True
                    break
            except Exception:
                pass
            time.sleep(1.5 * (attempt + 1))
        if edges is None:
            return _ret(ch_flatrate, it_flatrate, no_flatrate, False)

        # 1) Match esatto su IMDb ID + prefisso tipo (tm/ts)
        for edge in edges:
            node = edge.get("node") or {}
            nid = node.get("id") or ""
            ext_tt = ((node.get("content") or {}).get("externalIds") or {}).get("imdbId")
            if ext_tt == imdb_id and nid.startswith(expected_prefix):
                ch_flatrate, it_flatrate, no_flatrate = _parse_jw_offers(node)
                return _ret(ch_flatrate, it_flatrate, no_flatrate, True, nid)

        # 2) Fallback sicuro su titolo normalizzato identico + anno coincidente
        if isinstance(year, int) and year > 1890 and target_norms:
            for edge in edges:
                node = edge.get("node") or {}
                nid = node.get("id") or ""
                if not nid.startswith(expected_prefix):
                    continue
                c_en = node.get("content") or {}
                ext_tt = (c_en.get("externalIds") or {}).get("imdbId")
                jw_yr = c_en.get("originalReleaseYear")
                if not isinstance(jw_yr, int):
                    continue
                cand_norms = {
                    _norm_jw_title(c_en.get("title")),
                    _norm_jw_title((node.get("it_c") or {}).get("title")),
                } - {""}
                if cand_norms & target_norms:
                    if (ext_tt is None and abs(jw_yr - year) <= 1) or (jw_yr == year and any(len(x) >= 4 for x in (cand_norms & target_norms))):
                        ch_flatrate, it_flatrate, no_flatrate = _parse_jw_offers(node)
                        return _ret(ch_flatrate, it_flatrate, no_flatrate, True, nid)

    return _ret(ch_flatrate, it_flatrate, no_flatrate, False)


def _record_movie_event(events, imdb_id, stamp):
    if events is None or not stamp:
        return
    try:
        at = datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
    except (AttributeError, TypeError, ValueError):
        return
    events[imdb_id] = min(at, events.get(imdb_id, at))


def _fetch_trakt_user_lists(user_slug, req_headers, movie_events=None):
    watched_imdb = set()
    ratings_imdb = {}
    auth_error = False
    for endpoint, key_name in (("movies", "movie"), ("shows", "show")):
        page = 1
        while True:
            q_params = {"page": page, "limit": 250}
            if endpoint == "shows":
                q_params["extended"] = "full"
            w_resp = requests.get(
                f"https://api.trakt.tv/users/{user_slug}/watched/{endpoint}",
                params=q_params,
                headers=req_headers,
                timeout=15,
            )
            if w_resp.status_code in (401, 403):
                auth_error = True
                break
            if w_resp.status_code != 200:
                break
            rows = w_resp.json()
            if not rows:
                break
            for row in rows:
                imdb_id = row.get(key_name, {}).get("ids", {}).get("imdb")
                if not imdb_id:
                    continue
                if endpoint == "shows":
                    aired = int(row.get("show", {}).get("aired_episodes") or 0)
                    plays = int(row.get("plays") or 0)
                    if aired <= 0 or plays < aired:
                        continue
                else:
                    _record_movie_event(movie_events, imdb_id, row.get("last_watched_at"))
                watched_imdb.add(imdb_id)
            if len(rows) < 250:
                break
            page += 1

        page = 1
        while True:
            r_resp = requests.get(
                f"https://api.trakt.tv/users/{user_slug}/ratings/{endpoint}",
                params={"page": page, "limit": 250},
                headers=req_headers,
                timeout=15,
            )
            if r_resp.status_code in (401, 403):
                auth_error = True
                break
            if r_resp.status_code != 200:
                break
            rows = r_resp.json()
            if not rows:
                break
            for row in rows:
                imdb_id = row.get(key_name, {}).get("ids", {}).get("imdb")
                if imdb_id:
                    ratings_imdb[imdb_id] = row.get("rating")
                    if endpoint == "movies":
                        _record_movie_event(movie_events, imdb_id, row.get("rated_at"))
                        watched_imdb.add(imdb_id)
            if len(rows) < 250:
                break
            page += 1
    return watched_imdb, ratings_imdb, auth_error


def fetch_user_trakt_state(headers, movie_events=None):
    """
    Sincronizza visti e voti Trakt provando prima /users/me (se presente OAuth token valido)
    con fallback automatico a prova di scadenza su /users/<slug> tramite sola trakt-api-key.
    """
    try:
        if headers.get("Authorization"):
            watched_imdb, ratings_imdb, auth_err = _fetch_trakt_user_lists("me", headers, movie_events)
            if watched_imdb:
                return watched_imdb, ratings_imdb
            if auth_err:
                print("  ⚠️ Token OAuth Trakt scaduto/non valido (401): attivo fallback pubblico su profilo utente...")

        pub_headers = {
            "Content-Type": "application/json",
            "trakt-api-version": "2",
            "trakt-api-key": headers.get("trakt-api-key") or DEFAULT_TRAKT_CLIENT_ID,
        }
        pub_user = os.environ.get("TRAKT_USERNAME") or DEFAULT_TRAKT_USER
        watched_imdb, ratings_imdb, _ = _fetch_trakt_user_lists(pub_user, pub_headers, movie_events)
        return watched_imdb, ratings_imdb
    except Exception as e:
        print(f"Avviso sync Trakt utente: {e}")
        return set(), {}


def merge_trakt_state(db_data, watched_imdb, ratings_imdb, movie_events=None):
    """Trakt può restituire solo i titoli recenti, anche con HTTP 200 e una sola pagina.
    Un ID assente non è una cancellazione. Un nuovo voto esplicito sostituisce il precedente.
    """
    incoming = set(watched_imdb)
    votes = {tt: v for tt, v in ratings_imdb.items() if type(v) is int and 1 <= v <= 10}
    saved = set(db_data.get("watched_imdb", []))
    ratings = db_data.get("ratings_imdb", {})
    missing_watched = len(saved - incoming)
    missing_votes = len(ratings.keys() - votes.keys())
    complete = bool(incoming) and not (missing_watched or missing_votes)
    if not complete:
        print(f"  ⚠️ Trakt parziale o non disponibile: conservati {missing_watched} visti e {missing_votes} voti assenti dalla risposta")
    watched = saved | incoming
    ratings = {**ratings, **votes}
    # Una visione importata in ritardo può precedere la stima: non è un pronostico.
    forecasts = db_data.get("prewatch_imdb", {})
    for tt, event_at in (movie_events or {}).items():
        if tt in forecasts and event_at <= forecasts[tt]["at"]:
            del forecasts[tt]
    db_data["watched_imdb"] = sorted(watched)
    db_data["ratings_imdb"] = ratings
    return watched, ratings, complete


def infer_item_metadata_for_ui(item):
    recs = item.get("recommendations", [])
    directors = set()
    if item.get("director"):
        for part in item["director"].split(","):
            nd = normalize_director_name(part.strip())
            if nd:
                directors.add(nd)
    rubriche = set()
    for r in recs:
        vt = r.get("video_title", "")
        vt_low = vt.lower()
        if not directors:
            dh = extract_director_hint_from_video_title(vt)
            if dh:
                directors.add(dh)
            else:
                m_dir = re.search(
                    r"\(\d{4}\)\s*(?:di|-)\s*([^-(\n]+?)(?:\s*-\s*(?:minirece|mini|richiest|febbraio|marzo|aprile|maggio|giugno|luglio|agosto|settembre|ottobre|novembre|dicembre|gennaio)|$)",
                    vt,
                    re.I,
                )
                if m_dir:
                    nd = normalize_director_name(m_dir.group(1))
                    if nd:
                        directors.add(nd)

        if r.get("external_rec_url") or not vt:
            continue
        if "meglio e peggio" in vt_low or "meglio e il peggio" in vt_low or "migliori film" in vt_low:
            rubriche.add("🏆 Meglio dell'Anno")
        elif "classici" in vt_low:
            rubriche.add("🏛️ I Classici")
        elif "imperdibili" in vt_low or "perdibili" in vt_low:
            rubriche.add("💎 Gli Imperdibili")
        elif "oriente" in vt_low:
            rubriche.add("🏮 In Oriente")
        elif "underground" in vt_low:
            rubriche.add("🕳️ Underground")
        elif "monografi" in vt_low or "le recensioni di frusciante -" in vt_low:
            rubriche.add("🎥 Monografie")
        elif "saghe" in vt_low:
            rubriche.add("🎞️ Le Saghe")
        elif "cult" in vt_low:
            rubriche.add("🔥 CULT Live")
        elif "patreon" in vt_low or "minirece" in vt_low:
            rubriche.add("💌 Patreon Minirece")
        elif "consigli" in vt_low:
            rubriche.add("👍 I Consigli del Mese")

    return sorted(directors), sorted(rubriche)


def generate_html(db_data, watched_imdb, ratings_imdb, standalone=True):
    items_out = []
    forecasts = db_data.get("prewatch_imdb", {})
    for item_id, item in db_data["items"].items():
        if item.get("category", "movie") not in ("movie", "show"):
            continue
        copy_it = dict(item)
        imdb_key = item.get("imdb_id") or item_id
        if not item.get("imdb_id"):
            copy_it["detail_key"] = item_id
        copy_it["watched"] = imdb_key in watched_imdb
        copy_it["my_rating"] = ratings_imdb.get(imdb_key)
        dirs, rubs = infer_item_metadata_for_ui(copy_it)
        copy_it["directors"] = dirs
        if rubs:
            copy_it["rubriche"] = rubs
        creators_list = sorted(
            {
                r.get("creator", "Federico Frusciante")
                for r in copy_it.get("recommendations", [])
            }
        )
        copy_it["creators"] = creators_list
        copy_it["creator_count"] = len(creators_list)
        # Il catalogo iniziale contiene solo i dati necessari per filtri e schede.
        copy_it.pop("id", None)
        copy_it.pop("director", None)
        copy_it.pop("watchnow_checked", None)
        copy_it.pop("jw_id", None)
        if copy_it.get("orig_title") == copy_it.get("it_title"):
            copy_it.pop("orig_title", None)
        if copy_it.get("category") == "movie" and copy_it.get("media_type") == "movie":
            copy_it.pop("media_type", None)
        if not copy_it.get("cast"):
            copy_it.pop("cast", None)
        if not copy_it.get("directors"):
            copy_it.pop("directors", None)
        if not copy_it.get("ch_flatrate"):
            copy_it.pop("ch_flatrate", None)
        else:
            copy_it["ch_flatrate"] = [{"name": p.get("name", ""), "link": p.get("link", "")} for p in copy_it["ch_flatrate"]]
        if not copy_it.get("it_flatrate"):
            copy_it.pop("it_flatrate", None)
        else:
            copy_it["it_flatrate"] = [{"name": p.get("name", ""), "link": p.get("link", "")} for p in copy_it["it_flatrate"]]
        if not copy_it.get("no_flatrate"):
            copy_it.pop("no_flatrate", None)
        else:
            copy_it["no_flatrate"] = [{"name": p.get("name", ""), "link": p.get("link", "")} for p in copy_it["no_flatrate"]]
        if not copy_it.get("my_rating"):
            copy_it.pop("my_rating", None)
        if not copy_it.get("watched"):
            copy_it.pop("watched", None)
        if not copy_it.get("runtime"):
            copy_it.pop("runtime", None)
        if not copy_it.get("genres"):
            copy_it.pop("genres", None)
        if copy_it.get("imdb_id") and copy_it.get("category") in ("movie", "show"):
            copy_it.pop("external_url", None)
        slim_recs = []
        for r in copy_it.get("recommendations", []):
            rc = {"creator": r.get("creator", "Federico Frusciante")}
            if r.get("external_rec_url"):
                rc["external_rec_url"] = r["external_rec_url"]
                if r.get("timestamp") and rc["creator"] in ("Criticker", "MovieLens"):
                    rc["timestamp"] = r["timestamp"]
            else:
                if r.get("video_id"):
                    rc["video_id"] = r["video_id"]
                if r.get("video_title"):
                    rc["video_title"] = r["video_title"]
                if r.get("timestamp") and r["timestamp"] != "00:00":
                    rc["timestamp"] = r["timestamp"]
                if r.get("seconds"):
                    rc["seconds"] = r["seconds"]
            slim_recs.append(rc)
        copy_it["recommendations"] = slim_recs
        items_out.append(copy_it)

    items_out.sort(
        key=lambda x: (
            x.get("creator_count", 1),
            x.get("year") or 0,
        ),
        reverse=True,
    )
    tt_to_out_idx = {
        it_o.get("imdb_id"): idx
        for idx, it_o in enumerate(items_out)
        if it_o.get("imdb_id")
    }
    for it_o in items_out:
        raw_sims = it_o.pop("sim_imdbs", None) or []
        sim_idxs = [tt_to_out_idx[t] for t in raw_sims if t in tt_to_out_idx][:10]
        if sim_idxs:
            it_o["sim"] = sim_idxs
        it_o.pop("creator_count", None)
        if it_o.get("category") == "movie":
            it_o.pop("category", None)

    jw_ref = db_data.get("jw_refreshed_at") or ""
    jw_refreshed_label = f"{jw_ref[8:10]}/{jw_ref[5:7]}/{jw_ref[:4]}" if len(jw_ref) == 10 else ""

    url_pfx = [
        ("a", "https://m.media-amazon.com/images/M/"),
        ("e", "https://www.rogerebert.com/reviews/"),
        ("s", "https://www.scaruffi.com/"),
        ("w", "https://watchnow.trakt.tv/watchnow/"),
        ("c", "https://www.criticker.com/?st=movies&h="),
        ("l", "https://movielens.org/movies?q="),
        ("n", "https://www.netflix.com/title/"),
        ("v", "https://www.primevideo.com/"),
        ("d", "https://www.disneyplus.com/"),
    ]
    cr_list = [
        "Federico Frusciante",
        "Roger Ebert",
        "Piero Scaruffi",
        "Victorlaszlo88",
        "Francesco Alò",
        "I Criticoni",
        "Mr. Marra",
        "Criticker",
        "MovieLens",
    ]
    cr_idx = {c: idx for idx, c in enumerate(cr_list)}
    rubric_list = sorted({r for m in items_out for r in m.get("rubriche", [])})
    rubric_idx = {name: i for i, name in enumerate(rubric_list)}
    genre_list = [
        "Drama", "Comedy", "Thriller", "Crime", "Action", "Romance",
        "Adventure", "Horror", "Mystery", "Sci-Fi", "Biography", "Documentary",
        "Animation", "Fantasy", "History", "War", "Music", "Family",
        "Western", "Film-Noir", "Sport", "Musical",
    ]
    genre_idx = {g: i for i, g in enumerate(genre_list)}
    key_map = {
        "it_title": "t",
        "orig_title": "o",
        "imdb_id": "i",
        "year": "y",
        "category": "g",
        "media_type": "m",
        "cast": "c",
        "poster_url": "p",
        "directors": "d",
        "runtime": "rt",
        "genres": "gn",
        "ch_flatrate": "ch",
        "it_flatrate": "it",
        "no_flatrate": "no",
        "external_url": "u",
        "watched": "w",
        "my_rating": "mr",
        "personal_score": "ps",
        "sim": "sm",
        "creators": "cr",
        "rubriche": "ru",
    }

    def _shorten_url(u):
        if not isinstance(u, str) or not u or u.startswith("^"):
            return u
        for code, pfx in url_pfx:
            if u.startswith(pfx):
                return f"^{code}{u[len(pfx):]}"
        return u

    def _pack_offers(offs):
        packed_o = []
        for o in offs:
            nm = o.get("name", "")
            lk = _shorten_url(o.get("link", ""))
            packed_o.append([nm, lk] if lk else [nm])
        return packed_o

    def _pack_recs(recs):
        packed_r = []
        for r in recs:
            c_val = cr_idx.get(r.get("creator", ""), r.get("creator", ""))
            if r.get("external_rec_url"):
                ext_e = [c_val, 1, _shorten_url(r["external_rec_url"])]
                if r.get("timestamp"):
                    ext_e.append(r["timestamp"])
                packed_r.append(ext_e)
            else:
                entry = [
                    c_val,
                    0,
                    r.get("video_id", ""),
                    r.get("video_title", ""),
                    r.get("timestamp", ""),
                    r.get("seconds", 0) or 0,
                ]
                while len(entry) > 3 and entry[-1] in ("", 0):
                    entry.pop()
                packed_r.append(entry)
        return packed_r

    compact_items = []
    reviews = {}
    for it_o in items_out:
        c_it = {}
        key = it_o.get("imdb_id") or it_o["detail_key"]
        details = {"r": _pack_recs(it_o.pop("recommendations"))}
        if key in forecasts:
            details["forecast"] = forecasts[key]
        reviews[key] = details
        for k, v in it_o.items():
            sk = key_map.get(k, k)
            if k in ("poster_url", "external_url", "apple_url"):
                c_it[sk] = _shorten_url(v)
            elif k in ("ch_flatrate", "it_flatrate", "no_flatrate"):
                c_it[sk] = _pack_offers(v)
            elif k == "creators":
                c_it[sk] = [cr_idx.get(name, name) for name in v]
            elif k == "rubriche":
                c_it[sk] = [rubric_idx[name] for name in v]
            elif k == "genres" and isinstance(v, list):
                c_it[sk] = [genre_idx.get(x, x) for x in v]
            elif k == "watched" and v is True:
                c_it[sk] = 1
            else:
                c_it[sk] = v
        compact_items.append(c_it)

    def data_script(name, value):
        payload = json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
        return f"window.{name}={payload};\n"

    catalog_js = data_script("VAULT_CATALOG", {
        "updated": jw_refreshed_label, "prefixes": dict(url_pfx),
        "keys": {short: key for key, short in key_map.items()},
        "sources": cr_list, "genres": genre_list, "rubrics": rubric_list,
        "items": compact_items,
    })
    reviews_js = data_script("VAULT_REVIEWS", reviews)

    html = f"""<!DOCTYPE html>
<html lang="it">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover">
<meta name="theme-color" content="#0f1014">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="Momo Vault">
<link rel="apple-touch-icon" sizes="180x180" href="icon-180.png">
<link rel="icon" type="image/png" sizes="180x180" href="icon-180.png">
<link rel="manifest" href="manifest.json">
<title>Momo Vault 🇨🇭 — Cinema & Serie TV</title>
<style>
  :root {{
    --bg: #0f1014;
    --card: #181a20;
    --card-alt: #1e2129;
    --accent: #ed1c24;
    --accent-purple: #9b51e0;
    --green: #1db954;
    --gold: #f5c518;
    --text: #f1f3f5;
    --muted: #8b929a;
    --border: #2a2e39;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    background: var(--bg);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    min-height: 100vh;
  }}
  header {{
    position: sticky;
    top: 0;
    z-index: 50;
    background: rgba(15, 16, 20, 0.95);
    backdrop-filter: blur(12px);
    border-bottom: 1px solid var(--border);
    padding: 14px 28px;
  }}
  .top-row {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 14px;
    max-width: 1480px;
    margin: 0 auto;
  }}
  .brand {{
    display: flex;
    align-items: center;
    gap: 12px;
    flex-wrap: wrap;
  }}
  .brand-badge {{
    background: linear-gradient(135deg, #ed1c24, #9b51e0);
    color: #fff;
    font-weight: 800;
    padding: 6px 11px;
    border-radius: 8px;
    font-size: 13px;
    letter-spacing: 0.5px;
  }}
  .brand h1 {{ font-size: 19px; font-weight: 700; }}
  .tabs {{
    display: flex;
    gap: 6px;
    background: #13151a;
    padding: 4px;
    border-radius: 10px;
    border: 1px solid var(--border);
  }}
  .tab-btn {{
    background: transparent;
    color: var(--muted);
    border: none;
    padding: 8px 15px;
    border-radius: 7px;
    font-size: 13px;
    font-weight: 700;
    cursor: pointer;
    transition: all 0.15s;
  }}
  .tab-btn.active {{
    background: var(--card);
    color: var(--text);
    box-shadow: 0 2px 8px rgba(0,0,0,0.4);
  }}
  .stats-pills {{
    display: flex;
    gap: 8px;
    flex-wrap: wrap;
    align-items: center;
  }}
  .stat-pill {{
    background: var(--card);
    border: 1px solid var(--border);
    padding: 6px 12px;
    border-radius: 999px;
    font-size: 12px;
    color: var(--muted);
  }}
  .stat-pill strong {{ color: var(--text); }}
  .filters-bar {{
    display: flex;
    gap: 10px;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    max-width: 1480px;
    margin: 10px auto 0;
    padding-top: 10px;
    border-top: 1px solid rgba(255,255,255,0.06);
  }}
  .filter-group {{
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
    background: #12141a;
    padding: 4px 6px;
    border-radius: 10px;
    border: 1px solid var(--border);
  }}
  .filter-group-label {{
    font-size: 10px;
    font-weight: 800;
    text-transform: uppercase;
    letter-spacing: 0.6px;
    color: var(--muted);
    padding: 0 6px;
  }}
  .cine-chip {{
    background: transparent;
    color: var(--muted);
    border: 1px solid transparent;
    padding: 5px 10px;
    border-radius: 7px;
    font-size: 12px;
    font-weight: 700;
    cursor: pointer;
    transition: all 0.15s;
    display: inline-flex;
    align-items: center;
    gap: 5px;
  }}
  .cine-chip:hover {{ color: var(--text); background: rgba(255,255,255,0.05); }}
  .cine-chip.active {{
    background: rgba(255,255,255,0.12);
    color: #fff;
    border-color: rgba(255,255,255,0.28);
  }}
  .cine-chip[data-cr="Federico Frusciante"].active {{ background: rgba(237, 28, 36, 0.22); border-color: #ed1c24; color: #ff9ea2; }}
  .cine-chip[data-cr="Piero Scaruffi"].active {{ background: rgba(155, 81, 224, 0.24); border-color: #9b51e0; color: #debaff; }}
  .cine-chip[data-cr="Victorlaszlo88"].active {{ background: rgba(56, 189, 248, 0.22); border-color: #38bdf8; color: #bae6fd; }}
  .cine-chip[data-cr="Mr. Marra"].active {{ background: rgba(249, 115, 22, 0.22); border-color: #f97316; color: #fed7aa; }}
  .cine-chip[data-cr="I Criticoni"].active {{ background: rgba(16, 185, 129, 0.22); border-color: #10b981; color: #a7f3d0; }}
  .cine-chip[data-cr="Francesco Alò"].active {{ background: rgba(6, 182, 212, 0.22); border-color: #06b6d4; color: #a5f3fc; }}
  .cine-chip[data-cr="Roger Ebert"].active {{ background: rgba(245, 197, 24, 0.22); border-color: #f5c518; color: #fde68a; }}
  .cine-chip[data-cr="Criticker"].active {{ background: rgba(236, 72, 153, 0.22); border-color: #ec4899; color: #fbcfe8; }}
  .cine-chip[data-cr="MovieLens"].active {{ background: rgba(99, 102, 241, 0.24); border-color: #6366f1; color: #c7d2fe; }}
  .adv-drawer {{
    display: none;
    flex-wrap: wrap;
    gap: 10px;
    align-items: center;
    max-width: 1480px;
    margin: 8px auto 0;
    padding: 10px 12px;
    background: #12141a;
    border: 1px solid var(--border);
    border-radius: 12px;
  }}
  .adv-drawer.open {{
    display: flex;
  }}
  .seg-ctrl {{
    display: inline-flex;
    background: #0d0f14;
    border-radius: 7px;
    padding: 2px;
    border: 1px solid rgba(255,255,255,0.07);
  }}
  .seg-btn {{
    background: transparent;
    color: var(--muted);
    border: none;
    padding: 5px 10px;
    border-radius: 5px;
    font-size: 12px;
    font-weight: 700;
    cursor: pointer;
    transition: all 0.15s;
  }}
  .seg-btn.active {{
    background: var(--card-alt);
    color: #fff;
    box-shadow: 0 1px 4px rgba(0,0,0,0.4);
  }}
  input[type="search"], select {{
    background: #12141a;
    color: var(--text);
    border: 1px solid var(--border);
    padding: 6px 11px;
    border-radius: 7px;
    font-size: 12px;
    font-weight: 600;
    outline: none;
  }}
  input[type="search"] {{ width: 250px; padding: 7px 12px; font-size: 13px; }}
  input[type="search"]:focus, select:focus {{ border-color: #525b70; }}
  .toggle-btn, .action-btn {{
    background: #12141a;
    color: var(--text);
    border: 1px solid var(--border);
    padding: 6px 11px;
    border-radius: 7px;
    font-size: 12px;
    cursor: pointer;
    font-weight: 700;
    transition: all 0.15s;
  }}
  .toggle-btn.active {{
    background: rgba(29, 185, 84, 0.18);
    border-color: var(--green);
    color: #5ff28d;
  }}
  .action-btn.purple {{
    background: rgba(155, 81, 224, 0.16);
    border-color: rgba(155, 81, 224, 0.5);
    color: #d2a8ff;
  }}
  .action-btn.purple:hover {{ background: var(--accent-purple); color: #fff; }}
  .action-btn.gold {{
    background: rgba(245, 197, 24, 0.14);
    border-color: rgba(245, 197, 24, 0.5);
    color: var(--gold);
  }}
  .action-btn.gold:hover {{ background: var(--gold); color: #000; }}

  .active-filters {{
    display: none;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
    max-width: 1480px;
    margin: 10px auto 0;
    padding-top: 8px;
    border-top: 1px dashed var(--border);
  }}
  .active-filters.show {{ display: flex; }}
  .active-tag {{
    background: rgba(237, 28, 36, 0.2);
    border: 1px solid var(--accent);
    color: #ffb3b6;
    font-size: 12px;
    font-weight: 600;
    padding: 4px 10px;
    border-radius: 999px;
    cursor: pointer;
  }}
  .reset-all-btn {{
    background: #2b303c;
    border: 1px solid #454d5e;
    color: #fff;
    font-size: 12px;
    font-weight: 700;
    padding: 4px 12px;
    border-radius: 999px;
    cursor: pointer;
  }}
  .reset-all-btn:hover {{ background: var(--accent); border-color: var(--accent); }}
  main {{
    max-width: 1480px;
    margin: 20px auto 60px;
    padding: 0 28px;
  }}

  .grid {{
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(215px, 1fr));
    gap: 20px;
  }}
  .card {{
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 12px;
    display: flex;
    flex-direction: column;
    transition: transform 0.18s ease, border-color 0.18s ease;
    position: relative;
  }}
  .card:hover {{
    transform: translateY(-4px);
    border-color: #444b5e;
    z-index: 20;
  }}
  .poster-wrap {{
    position: relative;
    aspect-ratio: 2 / 3;
    background: #121318;
    overflow: hidden;
    border-radius: 11px 11px 0 0;
  }}
  .poster-wrap.square {{ aspect-ratio: 1 / 1; }}
  .poster-wrap img {{
    width: 100%;
    height: 100%;
    object-fit: cover;
    display: block;
  }}
  .watched-ribbon {{
    position: absolute;
    top: 10px;
    right: 10px;
    background: rgba(29, 185, 84, 0.92);
    color: #fff;
    font-size: 11px;
    font-weight: 700;
    padding: 4px 8px;
    border-radius: 6px;
  }}
  .rating-ribbon {{
    position: absolute;
    top: 10px;
    left: 10px;
    background: rgba(0, 0, 0, 0.85);
    border: 1px solid var(--gold);
    color: var(--gold);
    font-size: 12px;
    font-weight: 800;
    padding: 4px 8px;
    border-radius: 6px;
  }}
  .mentions-ribbon {{
    position: absolute;
    top: 10px;
    left: 10px;
    background: rgba(237, 28, 36, 0.9);
    color: #fff;
    font-size: 11px;
    font-weight: 800;
    padding: 4px 8px;
    border-radius: 6px;
  }}
  .ch-strip {{
    position: absolute;
    bottom: 8px;
    left: 8px;
    right: 8px;
    display: flex;
    gap: 6px;
    flex-wrap: wrap;
  }}
  .ch-pill {{
    background: rgba(15, 16, 20, 0.92);
    border: 1px solid var(--green);
    color: #6df799;
    font-size: 11px;
    font-weight: 700;
    padding: 4px 8px;
    border-radius: 6px;
    text-decoration: none;
  }}
  .ch-pill:hover {{ background: var(--green); color: #000; }}
  .ch-pill.mine {{
    border-color: var(--gold);
    background: rgba(245, 197, 24, 0.16);
    color: #fde047;
    box-shadow: 0 2px 10px rgba(0, 0, 0, 0.55);
  }}
  .ch-pill.mine:hover {{ background: var(--gold); color: #000; }}
  .card-body {{
    padding: 12px 14px 14px;
    display: flex;
    flex-direction: column;
    gap: 6px;
    flex: 1;
  }}
  .movie-title {{
    font-size: 15px;
    font-weight: 700;
    line-height: 1.25;
  }}
  .movie-sub {{
    font-size: 12px;
    color: var(--muted);
  }}
  .dir-badge {{
    display: inline-block;
    background: rgba(155, 81, 224, 0.16);
    color: #d2a8ff;
    font-size: 11px;
    font-weight: 600;
    padding: 2px 7px;
    border-radius: 5px;
    cursor: pointer;
    width: fit-content;
  }}
  .dir-badge:hover {{ background: var(--accent-purple); color: #fff; }}
  .rec-list {{
    margin-top: auto;
    display: flex;
    flex-wrap: wrap;
    gap: 5px;
    padding-top: 6px;
  }}
  .cr-pill {{
    background: rgba(237, 28, 36, 0.14);
    border: 1px solid rgba(237, 28, 36, 0.45);
    color: #ff8085;
    padding: 4px 8px;
    border-radius: 999px;
    font-size: 11px;
    font-weight: 700;
    text-decoration: none;
    display: inline-flex;
    align-items: center;
    gap: 4px;
    cursor: pointer;
    transition: all 0.15s;
    white-space: nowrap;
  }}
  .cr-pill:hover {{ background: var(--accent); color: #fff; }}
  .cr-pill.scaruffi {{
    background: rgba(245, 197, 24, 0.14);
    border-color: rgba(245, 197, 24, 0.55);
    color: #ffe066;
  }}
  .cr-pill.scaruffi:hover {{ background: var(--gold); color: #000; }}
  .cr-pill.victor {{
    background: rgba(45, 156, 219, 0.16);
    border-color: rgba(45, 156, 219, 0.55);
    color: #7fd1ff;
  }}
  .cr-pill.victor:hover {{ background: #2d9cdb; color: #fff; }}
  .cr-pill.marra {{
    background: rgba(155, 81, 224, 0.18);
    border-color: rgba(155, 81, 224, 0.55);
    color: #d8aaff;
  }}
  .cr-pill.marra:hover {{ background: var(--accent-purple); color: #fff; }}
  .cr-pill.criticoni {{
    background: rgba(29, 185, 84, 0.16);
    border-color: rgba(29, 185, 84, 0.55);
    color: #6df799;
  }}
  .cr-pill.criticoni:hover {{ background: var(--green); color: #000; }}
  .cr-pill.alo {{
    background: rgba(0, 210, 211, 0.15);
    border-color: rgba(0, 210, 211, 0.55);
    color: #66f2f2;
  }}
  .cr-pill.alo:hover {{ background: #00d2d3; color: #000; }}
  .cr-pill.ebert {{
    background: rgba(245, 158, 11, 0.16);
    border-color: rgba(245, 158, 11, 0.55);
    color: #fcd34d;
  }}
  .cr-pill.ebert:hover {{ background: #f59e0b; color: #000; }}
  .cr-pill.criticker {{
    background: rgba(236, 72, 153, 0.16);
    border-color: rgba(236, 72, 153, 0.55);
    color: #f9a8d4;
  }}
  .cr-pill.criticker:hover {{ background: #ec4899; color: #fff; }}
  .cr-pill.movielens {{
    background: rgba(99, 102, 241, 0.18);
    border-color: rgba(99, 102, 241, 0.55);
    color: #a5b4fc;
  }}
  .cr-pill.movielens:hover {{ background: #6366f1; color: #fff; }}
  .sim-modal-card {{
    background: #16181f;
    border: 1px solid rgba(255,255,255,0.12);
    border-radius: 16px;
    width: 100%;
    max-width: 900px;
    max-height: 86vh;
    display: flex;
    flex-direction: column;
    overflow: hidden;
    box-shadow: 0 24px 60px rgba(0,0,0,0.75);
  }}
  .sim-grid {{
    padding: 14px;
    overflow-y: auto;
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(175px, 1fr));
    gap: 12px;
  }}
  .watched-clickable {{ cursor: pointer; }}
  .watched-clickable:hover .movie-title {{ color: #a5b4fc; }}
  .sim-link-btn {{
    background: rgba(99, 102, 241, 0.16);
    border: 1px solid rgba(99, 102, 241, 0.45);
    color: #c7d2fe !important;
    padding: 3px 8px;
    border-radius: 6px;
    font-weight: 700;
    cursor: pointer;
  }}
  .sim-link-btn:hover {{ background: #6366f1; color: #fff !important; }}
  @media (max-width: 680px) {{
    .sim-modal-card {{ max-width: 100%; max-height: 88vh; border-bottom-left-radius: 0; border-bottom-right-radius: 0; }}
    .sim-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; padding: 10px; }}
  }}
  .blind-modal-card {{
    background: #16181f;
    border: 1px solid rgba(255,255,255,0.13);
    border-radius: 16px;
    width: 100%;
    max-width: 640px;
    max-height: 88vh;
    display: flex;
    flex-direction: column;
    overflow: hidden;
    box-shadow: 0 24px 60px rgba(0,0,0,0.8);
  }}
  .blind-body {{
    padding: 18px;
    overflow-y: auto;
    display: flex;
    gap: 18px;
    align-items: flex-start;
  }}
  .blind-poster {{
    width: 135px;
    flex-shrink: 0;
    border-radius: 10px;
    overflow: hidden;
    background: #101217;
    aspect-ratio: 2 / 3;
  }}
  .blind-poster img {{ width: 100%; height: 100%; object-fit: cover; display: block; }}
  .blind-info {{ flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 9px; }}
  .blind-meta-pills {{ display: flex; flex-wrap: wrap; gap: 6px; }}
  .blind-pill {{
    background: rgba(255,255,255,0.07);
    border: 1px solid rgba(255,255,255,0.12);
    color: #e5e7eb;
    font-size: 12px;
    font-weight: 600;
    padding: 3px 9px;
    border-radius: 999px;
  }}
  .blind-plot {{
    font-size: 14.5px;
    line-height: 1.58;
    color: #d1d5db;
    background: rgba(255,255,255,0.03);
    border: 1px solid rgba(255,255,255,0.06);
    border-radius: 10px;
    padding: 12px 14px;
  }}
  .prov-check {{
    width: 20px;
    height: 20px;
    border-radius: 6px;
    border: 1.5px solid rgba(255,255,255,0.25);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    font-size: 12px;
    font-weight: 800;
    color: transparent;
  }}
  .prov-modal-item.active .prov-check {{
    background: var(--gold);
    border-color: var(--gold);
    color: #000;
  }}
  @media (max-width: 580px) {{
    .blind-modal-card {{ max-width: 100%; border-bottom-left-radius: 0; border-bottom-right-radius: 0; }}
    .blind-body {{ flex-direction: column; padding: 14px; gap: 12px; }}
    .blind-poster {{ width: 105px; }}
  }}

  .cr-dropdown {{
    position: relative;
    display: inline-block;
  }}
  .cr-menu {{
    display: none;
    position: absolute;
    bottom: calc(100% + 6px);
    left: 0;
    min-width: 230px;
    background: #14161c;
    border: 1px solid #3a4050;
    border-radius: 10px;
    padding: 6px;
    box-shadow: 0 10px 28px rgba(0,0,0,0.75);
    z-index: 100;
    flex-direction: column;
    gap: 4px;
  }}
  .cr-dropdown.open .cr-menu {{
    display: flex;
  }}
  .cr-menu-item {{
    color: var(--text);
    text-decoration: none;
    font-size: 11.5px;
    padding: 6px 8px;
    border-radius: 6px;
    display: flex;
    justify-content: space-between;
    gap: 8px;
  }}
  .cr-menu-item:hover {{
    background: #252934;
    color: #ff8085;
  }}
  .card-links {{
    display: flex;
    gap: 10px;
    font-size: 11px;
    margin-top: 4px;
  }}
  .card-links a {{
    color: var(--muted);
    text-decoration: none;
  }}
  .card-links a:hover {{ color: var(--text); text-decoration: underline; }}
  .prov-trigger-btn {{
    background: #12141a;
    color: var(--text);
    border: 1px solid var(--border);
    padding: 6px 11px;
    border-radius: 7px;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    transition: all 0.15s;
  }}
  .prov-trigger-btn:hover {{
    border-color: #525b70;
    color: #fff;
  }}
  .prov-trigger-btn.active-filter {{
    background: rgba(245, 197, 24, 0.16);
    border-color: var(--gold);
    color: var(--gold);
  }}
  .prov-modal-backdrop {{
    display: none;
    position: fixed;
    inset: 0;
    background: rgba(0, 0, 0, 0.82);
    backdrop-filter: blur(5px);
    -webkit-backdrop-filter: blur(5px);
    z-index: 99999;
    align-items: center;
    justify-content: center;
    padding: 16px;
    box-sizing: border-box;
  }}
  .prov-modal-backdrop.open {{
    display: flex;
  }}
  .prov-modal-card {{
    background: #141720;
    border: 1px solid #363d50;
    border-radius: 14px;
    width: 100%;
    max-width: 440px;
    max-height: 85vh;
    display: flex;
    flex-direction: column;
    box-shadow: 0 25px 60px rgba(0, 0, 0, 0.95);
    overflow: hidden;
    animation: provFadeIn 0.18s ease-out;
  }}
  @keyframes provFadeIn {{
    from {{ opacity: 0; transform: scale(0.96) translateY(8px); }}
    to {{ opacity: 1; transform: scale(1) translateY(0); }}
  }}
  .prov-modal-header {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 14px 18px;
    border-bottom: 1px solid rgba(255, 255, 255, 0.08);
  }}
  .prov-modal-title {{
    font-size: 15px;
    font-weight: 800;
    color: #fff;
    display: flex;
    align-items: center;
    gap: 8px;
  }}
  .prov-modal-close {{
    background: transparent;
    border: none;
    color: var(--muted);
    font-size: 22px;
    font-weight: 400;
    cursor: pointer;
    line-height: 1;
    padding: 4px 8px;
    border-radius: 6px;
    transition: color 0.15s;
  }}
  .prov-modal-close:hover {{ color: #fff; }}
  .prov-search-wrap {{
    padding: 12px 16px 8px;
  }}
  .prov-search-input {{
    width: 100%;
    box-sizing: border-box;
    background: #0b0d12;
    border: 1px solid #2d3444;
    color: #fff;
    border-radius: 9px;
    padding: 11px 14px;
    font-size: 16px;
    font-weight: 500;
    outline: none;
    transition: border-color 0.15s;
  }}
  .prov-search-input:focus {{
    border-color: var(--gold);
  }}
  .prov-modal-list {{
    overflow-y: auto;
    padding: 6px 16px 16px;
    display: flex;
    flex-direction: column;
    gap: 6px;
    max-height: 55vh;
  }}
  .prov-modal-item {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 12px 15px;
    border-radius: 9px;
    background: rgba(255, 255, 255, 0.03);
    border: 1px solid rgba(255, 255, 255, 0.05);
    cursor: pointer;
    transition: all 0.15s;
    user-select: none;
    -webkit-tap-highlight-color: transparent;
  }}
  .prov-modal-item:hover, .prov-modal-item.active {{
    background: rgba(245, 197, 24, 0.16);
    border-color: rgba(245, 197, 24, 0.5);
  }}
  .prov-modal-name {{
    font-size: 15px;
    font-weight: 700;
    color: #fff;
    display: flex;
    align-items: center;
    gap: 8px;
  }}
  .prov-modal-item.active .prov-modal-name {{
    color: var(--gold);
  }}
  .prov-modal-count {{
    background: rgba(255, 255, 255, 0.08);
    color: var(--muted);
    font-size: 12.5px;
    font-weight: 700;
    padding: 3px 10px;
    border-radius: 12px;
    white-space: nowrap;
  }}
  .prov-modal-item.active .prov-modal-count {{
    background: rgba(245, 197, 24, 0.25);
    color: var(--gold);
  }}
  html, body {{
    overflow-x: clip;
    max-width: 100vw;
  }}
  @media (max-width: 768px) {{
    header {{
      position: relative;
      padding: max(8px, env(safe-area-inset-top)) 10px 8px;
      width: 100%;
      max-width: 100vw;
    }}
    main {{
      padding: 8px 10px max(24px, env(safe-area-inset-bottom));
      width: 100%;
      max-width: 100vw;
    }}
    .top-row {{
      width: 100%;
      gap: 6px;
    }}
    .brand {{
      width: 100%;
      justify-content: space-between;
      gap: 6px;
      flex-wrap: nowrap;
    }}
    .brand-badge {{
      padding: 5px 8px;
      font-size: 11.5px;
      white-space: nowrap;
    }}
    .tabs {{
      flex: 1;
      display: grid;
      grid-template-columns: repeat(2, 1fr);
      gap: 3px;
      padding: 3px;
    }}
    .tab-btn {{
      padding: 6px 6px;
      font-size: 12px;
      white-space: nowrap;
      text-align: center;
      overflow: hidden;
      text-overflow: ellipsis;
    }}
    .stats-pills {{
      display: none;
    }}
    input[type="search"] {{
      min-width: 0;
      width: 100%;
      flex: 1 1 100%;
      padding: 6px 10px;
      font-size: 13px;
    }}
    .filters-bar {{
      margin-top: 6px;
      padding-top: 6px;
      gap: 6px;
    }}
    .prov-trigger-btn {{
      flex: 1 1 auto;
      justify-content: space-between;
      padding: 6px 10px;
      font-size: 12px;
    }}
    .prov-modal-backdrop {{
      padding: 0;
      align-items: flex-end;
    }}
    .prov-modal-card {{
      max-width: 100%;
      max-height: 85vh;
      border-bottom-left-radius: 0;
      border-bottom-right-radius: 0;
    }}
    .filter-group {{
      width: 100%;
      max-width: 100%;
      flex-wrap: wrap;
      padding: 5px 6px;
      gap: 5px;
    }}
    .prov-picker {{
      width: 100%;
      flex: 1 1 100%;
    }}
    .prov-picker-menu {{
      left: 0;
      right: 0;
      width: 100%;
      max-width: 100%;
    }}
    .filter-group-label {{
      width: 100%;
      margin-bottom: 2px;
    }}
    .cine-chip {{
      padding: 6px 8px;
      font-size: 11.5px;
      flex: 1 1 calc(33.33% - 6px);
      text-align: center;
      justify-content: center;
    }}
    .seg-ctrl {{
      flex: 1 1 auto;
      display: flex;
    }}
    .seg-btn {{
      flex: 1;
      text-align: center;
      padding: 6px 8px;
      font-size: 11.5px;
    }}
    .toggle-btn, .action-btn {{
      padding: 6px 9px;
      font-size: 11.5px;
      flex: 1 1 auto;
      text-align: center;
      justify-content: center;
    }}
    select {{
      max-width: 100%;
      min-width: 0;
      width: 100%;
      flex: 1 1 calc(50% - 6px);
      font-size: 12px;
      padding: 7px 8px;
      overflow: hidden;
      text-overflow: ellipsis;
    }}
    .grid {{
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 10px;
    }}
    .card-body {{
      padding: 9px;
      gap: 5px;
    }}
    .movie-title {{
      font-size: 13.5px;
    }}
  }}
</style>
<link rel="stylesheet" href="./cinema.css">
</head>
<body>

<header>
  <div class="top-row">
    <div class="brand">
      <span class="brand-badge" onclick="cycleStreamCountry()" title="Tocca per cambiare paese catalogo (CH / IT / NO)" style="cursor:pointer;">MOMO VAULT 🇨🇭</span>
      <div class="tabs">
        <button class="tab-btn active" data-cat="movie" id="tabMovie">🎬 Film</button>
        <button class="tab-btn" data-cat="show" id="tabShow">📺 Serie TV</button>
      </div>
    </div>

    <div class="title-search">
      <input type="search" id="searchInput" placeholder="🔍 Cerca titolo, attore, anno...">
    </div>

    <div class="stats-pills" id="statsPills"></div>
  </div>

  <!-- Barra principale essenziale e pulita -->
  <div class="filters-bar">
    <div class="filter-group" id="streamingGroup">
      <div class="seg-ctrl" id="countrySeg" title="Paese del catalogo streaming">
        <button type="button" class="seg-btn active" data-c="CH" onclick="setStreamCountry('CH')">🇨🇭 CH</button>
        <button type="button" class="seg-btn" data-c="IT" onclick="setStreamCountry('IT')">🇮🇹 IT</button>
        <button type="button" class="seg-btn" data-c="NO" onclick="setStreamCountry('NO')">🇳🇴 NO</button>
      </div>
      <button class="action-btn gold" id="btnCountry" style="display:none">🇨🇭</button>
      <button type="button" class="toggle-btn" id="btnMySubs" onclick="toggleMySubsFilter()" title="Filtra con 1 clic sui tuoi abbonamenti salvati">⭐ I Miei</button>
      <button class="toggle-btn" id="btnOnlyCh" title="Tutti i film inclusi in almeno un abbonamento del paese">⚡ Tutti Streaming</button>
      <button type="button" class="prov-trigger-btn" id="provTriggerBtn" onclick="openProvModal()">
        <span id="provTriggerLabel">📺 Scegli Abbonamenti</span>
        <span style="opacity:0.6;font-size:11px;">▾</span>
      </button>
      <select id="providerFilter" style="display:none">
        <option value="ALL">📺 Piattaforme (Tutte)</option>
      </select>
    </div>

    <div class="filter-group" id="watchGroup">
      <div class="seg-ctrl" id="watchedSeg">
        <button class="seg-btn active" data-w="UNWATCHED" onclick="setWatchedMode('UNWATCHED')">Da Vedere</button>
        <button class="seg-btn" data-w="WATCHED" onclick="setWatchedMode('WATCHED')">✓ Visti</button>
        <button class="seg-btn" data-w="ALL" onclick="setWatchedMode('ALL')">Tutti</button>
      </div>
      <select id="watchedFilter" style="display:none">
        <option value="UNWATCHED" selected>Solo Da Vedere</option>
        <option value="WATCHED">Già Visti su Trakt</option>
        <option value="ALL">Tutti</option>
      </select>
      <button type="button" class="toggle-btn" id="btnShortRuntime" onclick="toggleShortRuntime()" title="Solo film sotto le 2 ore (&lt; 120 min)">⏱️ &lt; 2h</button>
      <button class="action-btn purple" id="btnRoulette" aria-controls="tonight" aria-expanded="false">🎲 Stasera</button>
      <button type="button" class="toggle-btn" id="btnAdvFilters" onclick="toggleAdvDrawer()">⚙️ Filtri</button>
    </div>
  </div>

  <!-- Cassetto Filtri Avanzati a comparsa (chiuso di default per massima pulizia) -->
  <div class="adv-drawer" id="advDrawer">
    <div class="filter-group" id="cinefiliBar" style="border:none;padding:0;background:transparent;">
      <span class="filter-group-label">🎙️ Fonti</span>
      <button class="cine-chip active" data-cr="ALL" onclick="selectCreatorChip('ALL')">Tutti</button>
      <button class="cine-chip" data-cr="Criticker" onclick="selectCreatorChip('Criticker')">🎯 Criticker</button>
      <button class="cine-chip" data-cr="MovieLens" onclick="selectCreatorChip('MovieLens')">🧠 MovieLens</button>
      <button class="cine-chip" data-cr="Federico Frusciante" onclick="selectCreatorChip('Federico Frusciante')">🔴 Frusciante</button>
      <button class="cine-chip" data-cr="Victorlaszlo88" onclick="selectCreatorChip('Victorlaszlo88')">🔵 Laszlo</button>
      <button class="cine-chip" data-cr="Francesco Alò" onclick="selectCreatorChip('Francesco Alò')">🩵 Alò</button>
      <button class="cine-chip" data-cr="Piero Scaruffi" onclick="selectCreatorChip('Piero Scaruffi')">🟣 Scaruffi</button>
      <button class="cine-chip" data-cr="Roger Ebert" onclick="selectCreatorChip('Roger Ebert')">🟡 Ebert</button>
      <button class="cine-chip" data-cr="Mr. Marra" onclick="selectCreatorChip('Mr. Marra')">🟠 Marra</button>
      <button class="cine-chip" data-cr="I Criticoni" onclick="selectCreatorChip('I Criticoni')">🟢 Criticoni</button>
      <button class="action-btn gold" id="btnCreatorMode" style="display:none" onclick="toggleCreatorMatchMode()" title="In Comune (AND) o Unione (OR)">🔗 In Comune (AND)</button>
      <button class="toggle-btn" id="btnMultiCreator" title="Conta solo critici distinti, esclusi i due modelli">🤝 2+ Critici</button>
      <select id="creatorFilter" style="display:none"><option value="ALL">Tutti</option></select>
    </div>

    <div class="filter-group" style="border:none;padding:0;background:transparent;">
      <select id="genreFilter">
        <option value="ALL">🎭 Tutti i Generi</option>
      </select>
      <select id="directorFilter">
        <option value="ALL">🎬 Tutti i Registi</option>
      </select>
      <select id="rubricaFilter">
        <option value="ALL">🎞️ Tutte le Rubriche</option>
      </select>
      <select id="decadeFilter">
        <option value="ALL">🕰️ Tutte le Epoche</option>
      </select>
      <select id="sortFilter">
        <option value="PERSONAL">🎯 Ordina: Per te</option>
        <option value="CONSENSUS">🤝 Ordina: Consenso critici</option>
        <option value="MY_RATING">⭐ Ordina: Il Mio Voto Trakt</option>
        <option value="YEAR_DESC">📅 Anno (Recenti → Storici)</option>
        <option value="YEAR_ASC">🏛️ Anno (Storici → Recenti)</option>
        <option value="TITLE_ASC">🔤 Titolo (A → Z)</option>
      </select>
    </div>
  </div>
  <div class="active-filters" id="activeFiltersBar"></div>
  <div id="geoBanner" style="display:none;margin-top:8px;padding:8px 12px;border-radius:10px;background:rgba(240,136,62,0.14);border:1px solid rgba(240,136,62,0.45);color:#f0c674;font-size:12.5px;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;"></div>
</header>

<main>
  <section class="tonight" id="tonight" aria-labelledby="nightTitle" hidden>
    <div class="night-head">
      <div>
        <p class="night-eyebrow" id="nightCountry"></p>
        <h1 id="nightTitle">Stasera al Vault</h1>
      </div>
      <button class="night-back" id="nightBack" type="button">← Catalogo</button>
    </div>
    <div class="night-settings">
      <fieldset>
        <legend>Durata massima</legend>
        <div class="night-options">
          <label><input type="radio" name="minutes" value="90"><span>90 min</span></label>
          <label><input type="radio" name="minutes" value="120"><span>120 min</span></label>
          <label><input type="radio" name="minutes" value="150"><span>150 min</span></label>
          <label><input type="radio" name="minutes" value="0" checked><span>Libera</span></label>
        </div>
      </fieldset>
      <fieldset>
        <legend>Atmosfera <small>in base ai generi</small></legend>
        <div class="night-options">
          <label><input type="radio" name="mood" value="light"><span>Leggera</span></label>
          <label><input type="radio" name="mood" value="thoughtful"><span>Riflessiva</span></label>
          <label><input type="radio" name="mood" value="strange"><span>Insolita</span></label>
          <label><input type="radio" name="mood" value="any" checked><span>Sorprendimi</span></label>
        </div>
      </fieldset>
    </div>
    <div class="night-toolbar">
      <label class="night-switch"><input id="nightBlind" type="checkbox"> Sala al buio <small>Nascondi titoli e locandine</small></label>
      <button class="night-roll" type="button" id="nightRoll">Altre tre ↻</button>
    </div>
    <div class="night-grid" id="nightGrid"></div>
    <div class="night-footer">
      <span id="nightStatus" role="status"></span>
      <button class="night-back" id="nightRestore" type="button" hidden></button>
    </div>
  </section>
  <section class="forecast-report" id="forecastReport" aria-label="Precisione dei pronostici" hidden></section>
  <div class="grid" id="moviesGrid"></div>
  <div id="scrollSentinel" style="height:40px;margin-top:20px;"></div>
</main>

<div class="prov-modal-backdrop" id="provModal" onclick="closeProvModal(event)">
  <div class="prov-modal-card" onclick="event.stopPropagation()">
    <div class="prov-modal-header">
      <div class="prov-modal-title" id="provModalTitle">⭐ Scegli i Tuoi Abbonamenti</div>
      <button type="button" class="prov-modal-close" onclick="closeProvModal()">✕</button>
    </div>
    <div class="prov-search-wrap" style="display:flex;gap:8px;align-items:center;">
      <input type="search" id="provSearchInput" class="prov-search-input" placeholder="🔍 Cerca (Netflix, MUBI, Sky, Prime)..." oninput="filterProvModalOptions()" autocomplete="off" style="flex:1;">
      <button type="button" class="action-btn gold" onclick="closeProvModal()" style="padding:11px 14px;white-space:nowrap;">✓ Fatto</button>
    </div>
    <div class="prov-modal-list" id="provModalList"></div>
  </div>
</div>

<div class="prov-modal-backdrop" id="blindModal" onclick="closeBlindModal(event)" style="z-index:100050;">
  <div class="blind-modal-card" onclick="event.stopPropagation()">
    <div class="prov-modal-header">
      <div class="prov-modal-title" id="blindModalTitle">🎬 Scheda Blind (Zero-Bias)</div>
      <button type="button" class="prov-modal-close" onclick="closeBlindModal()">✕</button>
    </div>
    <div class="blind-body" id="blindModalBody"></div>
  </div>
</div>

<div class="prov-modal-backdrop" id="simModal" onclick="closeSimModal(event)">
  <div class="sim-modal-card" onclick="event.stopPropagation()">
    <div class="prov-modal-header" style="gap:10px;flex-wrap:wrap;">
      <div class="prov-modal-title" id="simModalTitle" style="flex:1;min-width:180px;">🧬 Opere Simili</div>
      <button type="button" class="toggle-btn" id="btnSimOnlyStream" onclick="toggleSimOnlyStream()">⚡ Solo Streaming</button>
      <button type="button" class="prov-modal-close" onclick="closeSimModal()">✕</button>
    </div>
    <div class="sim-grid" id="simModalGrid"></div>
  </div>
</div>

<script src="./catalog.js"></script>
<script src="./vault.js"></script>
<script src="./discovery.js"></script>
<script src="./cinema.js"></script>
<script>
const ITEMS = VaultData.items;
const JW_REFRESHED = VaultData.updated;
const TRAKT_HEADERS = {{ 'trakt-api-version': '2', 'trakt-api-key': {json.dumps(DEFAULT_TRAKT_CLIENT_ID)} }};
let activeCategory = 'movie';
let onlyChStreaming = false;
let shortRuntimeOnly = false;
let minConsensus = 1; // 1 = Tutti, altrimenti minimo di critici distinti
let selectedCreators = new Set();
let creatorMatchMode = 'AND';
let streamCountry = 'CH';
try {{ streamCountry = localStorage.getItem('momo_vault_country') || 'CH'; }} catch (_) {{}}
let mySubsActive = false;
let savedSubs = new Set();

const PROV_ALIASES = {{ 'Disney Plus': 'Disney+', 'Paramount Plus': 'Paramount+', 'Sky Showtime': 'SkyShowtime', 'Amazon Prime': 'Amazon Prime Video', 'Apple TV': 'Apple TV+', 'Apple TV Plus': 'Apple TV+', 'MGM Plus': 'MGM+' }};
function canonProv(n) {{
  const s = String(n || '').replace(/\s*\(free\)\s*$/i, '').trim();
  return PROV_ALIASES[s] || s;
}}
function normSearchStr(s) {{
  return String(s || '')
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, ' ')
    .trim();
}}
const SHORT_PROV = {{ 'Amazon Prime Video': 'Prime Video', 'Apple TV+': 'Apple TV+' }};
function shortProvName(n) {{
  return SHORT_PROV[n] || String(n || '').replace(/\s+\((?:Prime|Apple|Roku)\s+Channel\)$/i, ' (Ch)');
}}
function loadSavedSubs() {{
  try {{
    const raw = JSON.parse(localStorage.getItem('momo_vault_subs_' + streamCountry) || '[]');
    savedSubs = new Set(Array.isArray(raw) ? raw.map(canonProv).filter(Boolean) : []);
  }} catch (_) {{
    savedSubs = new Set();
  }}
  // Appena entri o ricarichi la pagina, se hai piattaforme selezionate il filtro è SEMPRE attivo!
  mySubsActive = savedSubs.size > 0;
}}
function setMySubsActiveState(val) {{
  mySubsActive = Boolean(val) && savedSubs.size > 0;
}}
function persistSavedSubs() {{
  try {{
    localStorage.setItem('momo_vault_subs_' + streamCountry, JSON.stringify(Array.from(savedSubs)));
  }} catch (_) {{}}
}}
loadSavedSubs();

const GENRE_IT = {{
  'Drama': 'Drammatico', 'Comedy': 'Commedia', 'Thriller': 'Thriller', 'Crime': 'Crime',
  'Action': 'Azione', 'Romance': 'Romantico', 'Adventure': 'Avventura', 'Horror': 'Horror',
  'Mystery': 'Mistero', 'Sci-Fi': 'Fantascienza', 'Biography': 'Biografico', 'Documentary': 'Documentario',
  'Animation': 'Animazione', 'Fantasy': 'Fantasy', 'History': 'Storico', 'War': 'Guerra',
  'Music': 'Musica', 'Family': 'Famiglia', 'Western': 'Western', 'Film-Noir': 'Noir', 'Sport': 'Sport', 'Musical': 'Musical'
}};
function formatRuntime(mins) {{
  if (!mins || mins < 15) return '';
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return h > 0 ? (m > 0 ? `${{h}}h ${{m}}m` : `${{h}}h`) : `${{m}}m`;
}}
function formatGenresIt(gArr) {{
  if (!Array.isArray(gArr) || gArr.length === 0) return '';
  return gArr.slice(0, 2).map(g => GENRE_IT[g] || g).join(' · ');
}}

const searchInput = document.getElementById('searchInput');
const btnRoulette = document.getElementById('btnRoulette');
const btnMultiCreator = document.getElementById('btnMultiCreator');
const btnCreatorMode = document.getElementById('btnCreatorMode');
const btnCountry = document.getElementById('btnCountry');
const btnOnlyCh = document.getElementById('btnOnlyCh');
const creatorFilter = document.getElementById('creatorFilter');
const providerFilter = document.getElementById('providerFilter');
const rubricheFilter = document.getElementById('rubricaFilter');
const rubricaFilter = rubricheFilter;
const genreFilter = document.getElementById('genreFilter');
const directorFilter = document.getElementById('directorFilter');
const decadeFilter = document.getElementById('decadeFilter');
const watchedFilter = document.getElementById('watchedFilter');
const sortFilter = document.getElementById('sortFilter');
const moviesGrid = document.getElementById('moviesGrid');
const statsPills = document.getElementById('statsPills');

function getActiveFlatrate(m) {{
  if (streamCountry === 'IT') return m.it_flatrate || [];
  if (streamCountry === 'NO') return m.no_flatrate || [];
  return m.ch_flatrate || [];
}}
function getSortedFlatrate(m) {{
  const arr = getActiveFlatrate(m);
  if (savedSubs.size === 0 || arr.length <= 1) return arr;
  return arr.slice().sort((a, b) => Number(savedSubs.has(b.name)) - Number(savedSubs.has(a.name)));
}}
function getCountryFlag() {{
  if (streamCountry === 'IT') return '🇮🇹';
  if (streamCountry === 'NO') return '🇳🇴';
  return '🇨🇭';
}}

const counts = {{ movie: 0, show: 0, music: 0, book: 0 }};
const creatorsMap = {{}};
const rubricheMap = {{}};
const directorsMap = {{}};
const decadesMap = {{}};
const genresMap = {{}};

function indexSearch(m) {{
  const translated = (m.genres || []).map(g => GENRE_IT[g] || g).join(' ');
  m._q = normSearchStr(Discovery.searchText(m, translated));
}}

ITEMS.forEach((m, idx) => {{
  m._idx = idx;
  const cat = m.category || 'movie';
  m.category = cat;
  m.rubriche = m.rubriche || [];
  if (typeof m.year === 'number' && m.year >= 1910 && m.year <= 2030) {{
    m.decade = `${{Math.floor(m.year / 10) * 10}}s`;
  }} else {{
    m.decade = '';
  }}
  counts[cat] = (counts[cat] || 0) + 1;
  (m.creators || []).forEach(c => {{ creatorsMap[c] = (creatorsMap[c] || 0) + 1; }});
  (m.rubriche || []).forEach(r => {{ rubricheMap[r] = (rubricheMap[r] || 0) + 1; }});
  if (cat === 'movie' || cat === 'show') {{
    (m.directors || []).forEach(d => {{ directorsMap[d] = (directorsMap[d] || 0) + 1; }});
    (m.genres || []).forEach(g => {{ genresMap[g] = (genresMap[g] || 0) + 1; }});
    if (m.decade) decadesMap[m.decade] = (decadesMap[m.decade] || 0) + 1;
  }}
  indexSearch(m);
}});
Discovery.prepare(ITEMS);

document.getElementById('tabMovie').innerHTML = `🎬 Film <span>(${{counts.movie}})</span>`;
document.getElementById('tabShow').innerHTML = `📺 Serie TV <span>(${{counts.show}})</span>`;

window.toggleAdvDrawer = function() {{
  const dr = document.getElementById('advDrawer');
  const btn = document.getElementById('btnAdvFilters');
  if (!dr) return;
  const open = dr.classList.toggle('open');
  if (btn) btn.classList.toggle('active', open || countAdvActive() > 0);
}};
function countAdvActive() {{
  let n = 0;
  if (selectedCreators.size > 0) n += selectedCreators.size;
  if (minConsensus >= 2) n++;
  if (genreFilter && genreFilter.value !== 'ALL') n++;
  if (directorFilter.value !== 'ALL') n++;
  if (rubricaFilter.value !== 'ALL') n++;
  if (decadeFilter.value !== 'ALL') n++;
  return n;
}}

Object.entries(creatorsMap).sort((a,b) => b[1] - a[1]).forEach(([c, cnt]) => {{
  const opt = document.createElement('option');
  opt.value = c;
  opt.textContent = `🎙️ ${{c}} (${{cnt}})`;
  creatorFilter.appendChild(opt);
}});

let currentProvCounts = [];

function updateProvTriggerLabel() {{
  const flag = getCountryFlag();
  const btn = document.getElementById('provTriggerBtn');
  const lbl = document.getElementById('provTriggerLabel');
  const myBtn = document.getElementById('btnMySubs');
  const arr = Array.from(savedSubs);
  if (myBtn) {{
    const n = arr.length;
    myBtn.textContent = n > 0 ? `⭐ I Miei (${{n}})` : '⭐ I Miei';
    myBtn.classList.toggle('active', mySubsActive && n > 0);
  }}
  if (!lbl) return;
  if (arr.length === 0) {{
    lbl.textContent = `📺 Scegli Abbonamenti ${{streamCountry}}`;
    if (btn) btn.classList.remove('active-filter');
  }} else {{
    const names = arr.slice(0, 3).map(shortProvName).join(' · ');
    const extra = arr.length > 3 ? ` +${{arr.length - 3}}` : '';
    lbl.textContent = `${{flag}} ${{names}}${{extra}}`;
    if (btn) btn.classList.toggle('active-filter', mySubsActive);
  }}
}}

window.toggleMySubsFilter = function() {{
  if (savedSubs.size === 0) {{
    openProvModal();
    return;
  }}
  setMySubsActiveState(!mySubsActive);
  if (mySubsActive) {{
    onlyChStreaming = false;
    btnOnlyCh.classList.remove('active');
  }}
  updateProvTriggerLabel();
  render();
}};

window.toggleShortRuntime = function() {{
  shortRuntimeOnly = !shortRuntimeOnly;
  const b = document.getElementById('btnShortRuntime');
  if (b) b.classList.toggle('active', shortRuntimeOnly);
  render();
}};

window.openProvModal = function() {{
  const modal = document.getElementById('provModal');
  const inp = document.getElementById('provSearchInput');
  const titleEl = document.getElementById('provModalTitle');
  if (titleEl) titleEl.textContent = `⭐ Spunta i tuoi Abbonamenti (${{streamCountry}})`;
  if (inp) {{
    inp.value = '';
    filterProvModalOptions();
  }}
  if (modal) {{
    modal.classList.add('open');
  }}
}};

window.closeProvModal = function(e) {{
  if (e && e.target && e.target !== e.currentTarget && !e.target.classList.contains('prov-modal-close')) return;
  const modal = document.getElementById('provModal');
  if (modal) modal.classList.remove('open');
}};

window.selectProvFromModal = function(val) {{
  if (val === 'ALL') {{
    savedSubs.clear();
    setMySubsActiveState(false);
  }} else {{
    if (savedSubs.has(val)) savedSubs.delete(val);
    else savedSubs.add(val);
    setMySubsActiveState(savedSubs.size > 0);
    if (mySubsActive) {{
      onlyChStreaming = false;
      btnOnlyCh.classList.remove('active');
    }}
  }}
  persistSavedSubs();
  updateProvTriggerLabel();
  filterProvModalOptions();
  render();
}};

window.filterProvModalOptions = function() {{
  const flag = getCountryFlag();
  const q = (document.getElementById('provSearchInput')?.value || '').trim().toLowerCase();
  const listEl = document.getElementById('provModalList');
  if (!listEl) return;
  const rows = [];
  if (!q) {{
    rows.push(`
      <div class="prov-modal-item ${{savedSubs.size === 0 ? 'active' : ''}}" onclick="selectProvFromModal('ALL')">
        <span class="prov-modal-name"><span class="prov-check">✓</span> Svuota selezione (mostra tutte)</span>
        <span class="prov-modal-count">${{currentProvCounts.length}} servizi</span>
      </div>
    `);
  }}
  let matched = 0;
  currentProvCounts.forEach(([pName, cnt]) => {{
    if (q && !pName.toLowerCase().includes(q)) return;
    matched++;
    const isSel = savedSubs.has(pName);
    const esc = pName.replace(/'/g, "\\\\'");
    rows.push(`
      <div class="prov-modal-item ${{isSel ? 'active' : ''}}" onclick="selectProvFromModal('${{esc}}')">
        <span class="prov-modal-name"><span class="prov-check">✓</span> <span>${{flag}}</span> ${{pName}}</span>
        <span class="prov-modal-count">${{cnt}} film</span>
      </div>
    `);
  }});
  if (q && matched === 0) {{
    rows.push(`<div style="padding:28px 12px;text-align:center;color:var(--muted);font-size:14.5px;">Nessuna piattaforma trovata per "<b>${{q}}</b>"</div>`);
  }}
  listEl.innerHTML = rows.join('');
}};

function rebuildCountryUI() {{
  loadSavedSubs();
  if (mySubsActive) {{
    onlyChStreaming = false;
    btnOnlyCh.classList.remove('active');
  }}
  const flag = getCountryFlag();
  btnOnlyCh.textContent = `⚡ Tutti ${{streamCountry}}`;
  const badge = document.querySelector('.brand-badge');
  if (badge) badge.textContent = `MOMO VAULT ${{flag}}`;
  document.querySelectorAll('#countrySeg .seg-btn').forEach(b => {{
    b.classList.toggle('active', b.dataset.c === streamCountry);
  }});

  const pMap = {{}};
  ITEMS.forEach(m => {{
    getActiveFlatrate(m).forEach(p => {{
      pMap[p.name] = (pMap[p.name] || 0) + 1;
    }});
  }});
  currentProvCounts = Object.entries(pMap).sort((a, b) => b[1] - a[1]);
  updateProvTriggerLabel();
  filterProvModalOptions();
}}
window.setStreamCountry = function(c) {{
  streamCountry = c;
  try {{ localStorage.setItem('momo_vault_country', streamCountry); }} catch (_) {{}}
  rebuildCountryUI();
  updateGeoBanner();
  render();
}};
window.cycleStreamCountry = function() {{
  const order = ['CH', 'IT', 'NO'];
  const next = order[(order.indexOf(streamCountry) + 1) % order.length];
  window.setStreamCountry(next);
}};
let detectedIpCountry = null;
let geoDismissed = false;
function updateGeoBanner() {{
  const el = document.getElementById('geoBanner');
  if (!el) return;
  if (!detectedIpCountry || detectedIpCountry === streamCountry || geoDismissed) {{
    el.style.display = 'none';
    el.innerHTML = '';
    return;
  }}
  const cMeta = {{ CH: ['🇨🇭', 'Svizzera'], IT: ['🇮🇹', 'Italia'], NO: ['🇳🇴', 'Norvegia'] }};
  const curFlag = getCountryFlag();
  if (cMeta[detectedIpCountry]) {{
    const [ipFlag, ipName] = cMeta[detectedIpCountry];
    el.innerHTML = `
      <span>📍 Sei collegato da rete <strong>${{ipFlag}} ${{ipName}}</strong>, ma stai guardando i cataloghi <strong>${{curFlag}} ${{streamCountry}}</strong> (Netflix/Prime aprono il catalogo della tua rete!).</span>
      <span style="display:flex;gap:6px;align-items:center;">
        <button type="button" class="action-btn gold" style="padding:5px 10px;font-size:12px;" onclick="setStreamCountry('${{detectedIpCountry}}')">Passa a ${{ipFlag}} ${{detectedIpCountry}}</button>
        <button type="button" class="toggle-btn" style="padding:4px 8px;font-size:12px;" onclick="geoDismissed=true;updateGeoBanner();">✕</button>
      </span>
    `;
  }} else {{
    el.innerHTML = `
      <span>📍 Rete rilevata in <strong>${{detectedIpCountry}}</strong> (estero/VPN): Netflix, Prime e Disney+ mostreranno il catalogo <strong>${{detectedIpCountry}}</strong> invece di <strong>${{curFlag}} ${{streamCountry}}</strong>.</span>
      <button type="button" class="toggle-btn" style="padding:4px 8px;font-size:12px;" onclick="geoDismissed=true;updateGeoBanner();">✕</button>
    `;
  }}
  el.style.display = 'flex';
}}
function syncCreatorChipsUI() {{
  document.querySelectorAll('#cinefiliBar .cine-chip').forEach(btn => {{
    if (btn.dataset.cr === 'ALL') {{
      btn.classList.toggle('active', selectedCreators.size === 0);
    }} else {{
      btn.classList.toggle('active', selectedCreators.has(btn.dataset.cr));
    }}
  }});
  if (btnCreatorMode) {{
    btnCreatorMode.style.display = selectedCreators.size >= 2 ? '' : 'none';
    btnCreatorMode.textContent = creatorMatchMode === 'AND' ? '🔗 In Comune (AND)' : '➕ Unione (OR)';
  }}
}}
window.selectCreatorChip = function(cr) {{
  if (cr === 'ALL') {{
    selectedCreators.clear();
  }} else {{
    if (selectedCreators.has(cr)) {{
      selectedCreators.delete(cr);
    }} else {{
      selectedCreators.add(cr);
    }}
  }}
  syncCreatorChipsUI();
  render();
}};
window.removeCreatorChip = function(cr) {{
  selectedCreators.delete(cr);
  syncCreatorChipsUI();
  render();
}};
window.toggleCreatorMatchMode = function() {{
  creatorMatchMode = (creatorMatchMode === 'AND') ? 'OR' : 'AND';
  syncCreatorChipsUI();
  render();
}};
window.setWatchedMode = function(w) {{
  if (w !== 'UNWATCHED') Tonight.setOpen(false);
  watchedFilter.value = w;
  document.querySelectorAll('#watchedSeg .seg-btn').forEach(btn => {{
    btn.classList.toggle('active', btn.dataset.w === w);
  }});
  render();
}};
rebuildCountryUI();

Object.entries(rubricheMap).sort((a,b) => b[1] - a[1]).forEach(([r, cnt]) => {{
  const opt = document.createElement('option');
  opt.value = r;
  opt.textContent = `${{r}} (${{cnt}})`;
  rubricaFilter.appendChild(opt);
}});

Object.entries(genresMap).sort((a,b) => b[1] - a[1]).forEach(([g, cnt]) => {{
  if (!genreFilter) return;
  const opt = document.createElement('option');
  opt.value = g;
  opt.textContent = `🎭 ${{GENRE_IT[g] || g}} (${{cnt}})`;
  genreFilter.appendChild(opt);
}});

Object.entries(directorsMap).sort((a,b) => b[1] - a[1]).slice(0, 250).forEach(([d, cnt]) => {{
  const opt = document.createElement('option');
  opt.value = d;
  opt.textContent = `🎬 ${{d}} (${{cnt}})`;
  directorFilter.appendChild(opt);
}});

Object.keys(decadesMap).sort().forEach(dec => {{
  const opt = document.createElement('option');
  opt.value = dec;
  opt.textContent = `🕰️ ${{dec}} (${{decadesMap[dec]}})`;
  decadeFilter.appendChild(opt);
}});

function syncConsensusBtnUI() {{
  btnMultiCreator.classList.toggle('active', minConsensus >= 2);
  btnMultiCreator.textContent = `🤝 ${{Math.max(2, minConsensus)}}+ Critici`;
}}
window.resetConsensus = function() {{
  minConsensus = 1;
  syncConsensusBtnUI();
  render();
}};

window.resetAllFilters = function() {{
  searchInput.value = '';
  onlyChStreaming = false;
  setMySubsActiveState(savedSubs.size > 0);
  shortRuntimeOnly = false;
  minConsensus = 1;
  btnOnlyCh.classList.remove('active');
  document.getElementById('btnShortRuntime')?.classList.remove('active');
  syncConsensusBtnUI();
  selectedCreators.clear();
  creatorFilter.value = 'ALL';
  syncCreatorChipsUI();
  updateProvTriggerLabel();
  if (genreFilter) genreFilter.value = 'ALL';
  rubricaFilter.value = 'ALL';
  directorFilter.value = 'ALL';
  decadeFilter.value = 'ALL';
  sortFilter.value = 'PERSONAL';
  Tonight.resetFilters();
  setWatchedMode('UNWATCHED');
}};

let roulettePick = null;
window.clearRoulettePick = function() {{
  roulettePick = null;
  btnRoulette.textContent = '🎲 Stasera';
  render();
}};

function renderActiveFiltersBar() {{
  const advBtn = document.getElementById('btnAdvFilters');
  if (advBtn) {{
    const advN = countAdvActive();
    advBtn.textContent = advN > 0 ? `⚙️ Filtri (${{advN}})` : '⚙️ Filtri';
    const drOpen = document.getElementById('advDrawer')?.classList.contains('open');
    advBtn.classList.toggle('active', Boolean(drOpen || advN > 0));
  }}
  const bar = document.getElementById('activeFiltersBar');
  bar.classList.toggle('quick-only', !roulettePick && !searchInput.value.trim() && !shortRuntimeOnly && !countAdvActive());
  const tags = [];
  if (roulettePick) {{
    tags.push(`<span class="active-tag" onclick="clearRoulettePick()">🎲 Pescato a sorte: "${{roulettePick.it_title}}" ✕</span>`);
  }}
  if (searchInput.value.trim()) {{
    tags.push(`<span class="active-tag" onclick="searchInput.value=''; render();">🔍 "${{escapeHtmlStr(searchInput.value.trim())}}" ✕</span>`);
  }}
  if (minConsensus >= 2) {{
    tags.push(`<span class="active-tag" onclick="resetConsensus()">🤝 ${{minConsensus}}+ Critici ✕</span>`);
  }}
  selectedCreators.forEach(c => {{
    tags.push(`<span class="active-tag" onclick="removeCreatorChip('${{c.replace(/'/g, "\\'")}}')">🎙️ ${{c}} ✕</span>`);
  }});
  if (onlyChStreaming) {{
    tags.push(`<span class="active-tag" onclick="onlyChStreaming=false; btnOnlyCh.classList.remove('active'); render();">${{getCountryFlag()}} Tutti Streaming ${{streamCountry}} ✕</span>`);
  }}
  if (mySubsActive && savedSubs.size > 0) {{
    tags.push(`<span class="active-tag" onclick="setMySubsActiveState(false); updateProvTriggerLabel(); render();">⭐ Miei Abbonamenti (${{Array.from(savedSubs).map(shortProvName).join(', ')}}) ✕</span>`);
  }}
  if (shortRuntimeOnly) {{
    tags.push(`<span class="active-tag" onclick="toggleShortRuntime()">⏱️ Sotto le 2h ✕</span>`);
  }}
  if (genreFilter && genreFilter.value !== 'ALL') {{
    tags.push(`<span class="active-tag" onclick="genreFilter.value='ALL'; render();">🎭 ${{GENRE_IT[genreFilter.value] || genreFilter.value}} ✕</span>`);
  }}
  if (rubricaFilter.value !== 'ALL') {{
    tags.push(`<span class="active-tag" onclick="rubricaFilter.value='ALL'; render();">${{rubricaFilter.value}} ✕</span>`);
  }}
  if (directorFilter.value !== 'ALL') {{
    tags.push(`<span class="active-tag" onclick="selectDirector('${{directorFilter.value.replace(/'/g, "\\'")}}')">🎬 ${{directorFilter.value}} ✕</span>`);
  }}
  if (decadeFilter.value !== 'ALL') {{
    tags.push(`<span class="active-tag" onclick="selectDecade('${{decadeFilter.value}}')">🕰️ ${{decadeFilter.value}} ✕</span>`);
  }}
  if (watchedFilter.value === 'WATCHED') {{
    tags.push(`<span class="active-tag" onclick="setWatchedMode('UNWATCHED')">✓ Solo Visti ✕</span>`);
  }}

  if (tags.length > 0) {{
    bar.classList.add('show');
    bar.innerHTML = `<span style="font-size:12px;color:var(--muted);">Filtri attivi:</span> ` + tags.join('') + ` <button class="reset-all-btn" onclick="resetAllFilters()">🔄 Azzera tutti i filtri</button>`;
  }} else {{
    bar.classList.remove('show');
    bar.innerHTML = '';
  }}
}}
window.selectDirector = function(dir) {{
  directorFilter.value = (directorFilter.value === dir) ? 'ALL' : dir;
  render();
}};
window.selectDecade = function(dec) {{
  decadeFilter.value = (decadeFilter.value === dec) ? 'ALL' : dec;
  render();
}};

btnRoulette.addEventListener('click', () => {{
  if (activeCategory === 'movie') {{
    Tonight.setOpen(!Tonight.active);
    setWatchedMode('UNWATCHED');
    if (Tonight.active) document.getElementById('nightBack').focus({{preventScroll: true}});
    window.scrollTo(0, 0);
    return;
  }}
  const prevPick = roulettePick;
  roulettePick = null;
  let pool = getFilteredItems().filter(m => !m.watched);
  if (pool.length === 0) pool = getFilteredItems();
  if (pool.length === 0) return;
  if (pool.length > 1 && prevPick) {{
    pool = pool.filter(m => m !== prevPick);
  }}
  roulettePick = pool[Math.floor(Math.random() * pool.length)];
  btnRoulette.textContent = '🎲 Gira ancora!';
  render(true);
}});

document.querySelectorAll('.tab-btn').forEach(btn => {{
  btn.addEventListener('click', () => {{
    document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    activeCategory = btn.dataset.cat;
    Tonight.setOpen(false);
    const isVideo = activeCategory === 'movie' || activeCategory === 'show';
    document.getElementById('streamingGroup').style.display = isVideo ? '' : 'none';
    document.getElementById('watchedSeg').style.display = isVideo ? '' : 'none';
    const srBtn = document.getElementById('btnShortRuntime');
    if (srBtn) srBtn.hidden = activeCategory !== 'movie';
    if (genreFilter) genreFilter.style.display = isVideo ? '' : 'none';
    directorFilter.style.display = isVideo ? '' : 'none';
    rubricaFilter.style.display = isVideo ? '' : 'none';
    decadeFilter.style.display = isVideo ? '' : 'none';
    render();
  }});
}});

btnMultiCreator.addEventListener('click', () => {{
  minConsensus = (minConsensus >= 4) ? 1 : (minConsensus + 1);
  syncConsensusBtnUI();
  render();
}});
btnCountry.addEventListener('click', () => {{
  cycleStreamCountry();
}});
btnOnlyCh.addEventListener('click', () => {{
  onlyChStreaming = !onlyChStreaming;
  if (onlyChStreaming) {{
    setMySubsActiveState(false);
    updateProvTriggerLabel();
  }}
  btnOnlyCh.classList.toggle('active', onlyChStreaming);
  render();
}});
searchInput.addEventListener('input', render);
creatorFilter.addEventListener('change', render);
providerFilter.addEventListener('change', render);
if (genreFilter) genreFilter.addEventListener('change', render);
rubricaFilter.addEventListener('change', render);
directorFilter.addEventListener('change', render);
decadeFilter.addEventListener('change', render);
watchedFilter.addEventListener('change', render);
sortFilter.addEventListener('change', render);

function getFilteredItems() {{
  const qNorm = normSearchStr(searchInput.value);
  const qTokens = qNorm ? qNorm.split(' ') : [];
  const gen = genreFilter ? genreFilter.value : 'ALL';
  const rub = rubricaFilter.value;
  const dir = directorFilter.value;
  const dec = decadeFilter.value;
  const wMode = watchedFilter.value;
  const sortMode = sortFilter.value;
  const isVideo = activeCategory === 'movie' || activeCategory === 'show';

  const catItems = ITEMS.filter(m => (m.category || 'movie') === activeCategory);
  const selArr = Array.from(selectedCreators);
  const filtered = catItems.filter(m => {{
    if (minConsensus >= 2 && m.critic_count < minConsensus) return false;
    if (selArr.length > 0) {{
      const mCrs = m.creators || [];
      if (creatorMatchMode === 'AND') {{
        if (!selArr.every(c => mCrs.includes(c))) return false;
      }} else {{
        if (!selArr.some(c => mCrs.includes(c))) return false;
      }}
    }}
    if (isVideo) {{
      const flat = getActiveFlatrate(m);
      if (onlyChStreaming && flat.length === 0) return false;
      if (mySubsActive && savedSubs.size > 0 && !flat.some(p => savedSubs.has(p.name))) return false;
      if (shortRuntimeOnly && activeCategory === 'movie' && (!m.runtime || m.runtime >= 120)) return false;
      if (wMode === 'UNWATCHED' && m.watched) return false;
      if (wMode === 'WATCHED' && !m.watched) return false;
      if (gen !== 'ALL' && !(m.genres || []).includes(gen)) return false;
      if (dir !== 'ALL' && !(m.directors || []).includes(dir)) return false;
      if (dec !== 'ALL' && m.decade !== dec) return false;
    }}
    if (rub !== 'ALL' && !(m.rubriche || []).includes(rub)) return false;
    if (qTokens.length > 0) {{
      const hay = m._q || '';
      if (!qTokens.every(tok => hay.includes(tok))) return false;
    }}
    return true;
  }});

  if (Tonight.active) return filtered;
  if (sortMode === 'PERSONAL' && activeCategory === 'movie' && wMode === 'UNWATCHED') {{
    return Discovery.rank(filtered);
  }}
  filtered.sort((a, b) => {{
    if (sortMode === 'PERSONAL') {{
      const measured = wMode === 'WATCHED' ? Number(!!b.hasForecast) - Number(!!a.hasForecast) : 0;
      return measured || (b.personal_score || 0) - (a.personal_score || 0) || b.critic_count - a.critic_count;
    }}
    if (sortMode === 'CONSENSUS') return b.critic_count - a.critic_count || (b.year || 0) - (a.year || 0);
    if (sortMode === 'YEAR_DESC') return (b.year || 0) - (a.year || 0);
    if (sortMode === 'YEAR_ASC') return (a.year || 9999) - (b.year || 9999);
    if (sortMode === 'MY_RATING') return (b.my_rating || 0) - (a.my_rating || 0) || (b.personal_score || 0) - (a.personal_score || 0);
    if (sortMode === 'TITLE_ASC') return (a.it_title || '').localeCompare(b.it_title || '');
    return 0;
  }});

  return filtered;
}}

let currentFiltered = [];
let renderedCount = 0;
const PAGE_SIZE = 120;

function renderCardHtml(m) {{
    const isWatched = Boolean(m.watched);
    const sameTitle = m.it_title.toLowerCase() === (m.orig_title || '').toLowerCase();
    const rtStr = formatRuntime(m.runtime);
    const gnStr = formatGenresIt(m.genres);
    const subLine = [m.year, rtStr, gnStr || ((!sameTitle && m.orig_title) ? m.orig_title : '')].filter(Boolean).join(' • ');
    const flag = getCountryFlag();
    const chBadges = getSortedFlatrate(m).map(p => {{
      const isMine = savedSubs.has(p.name);
      return `<a class="ch-pill${{isMine ? ' mine' : ''}}" href="${{p.link || '#'}}" target="_blank" rel="noopener">${{isMine ? '⭐' : flag}} ${{p.name}}</a>`;
    }}).join('');

    // Zero-Bias: mostra regista e chi ha consigliato il film (critici + MovieLens + Criticker) SOLO dopo che è stato visto!
    const dirBadges = isWatched
      ? (m.directors || []).map(d =>
          `<span class="dir-badge" onclick="selectDirector('${{d.replace(/'/g, "\\'")}}')">🎬 ${{d}}</span>`
        ).join(' ')
      : '';

    let recButtons = '';
    if (isWatched) {{
      const byCreator = {{}};
      (m.recommendations || []).forEach(r => {{
        const cr = r.creator || 'Federico Frusciante';
        if (!byCreator[cr]) byCreator[cr] = [];
        byCreator[cr].push(r);
      }});

      recButtons = Object.entries(byCreator).map(([cr, rList]) => {{
        let pillClass = 'cr-pill';
        let shortCr = 'Frusciante';
        let icon = '▶';
        if (cr === 'Piero Scaruffi') {{ pillClass += ' scaruffi'; shortCr = 'Scaruffi'; icon = '📖'; }}
        else if (cr === 'Victorlaszlo88') {{ pillClass += ' victor'; shortCr = 'Laszlo'; }}
        else if (cr === 'Mr. Marra') {{ pillClass += ' marra'; shortCr = 'Marra'; }}
        else if (cr === 'I Criticoni') {{ pillClass += ' criticoni'; shortCr = 'Criticoni'; }}
        else if (cr === 'Francesco Alò') {{ pillClass += ' alo'; shortCr = 'Alò'; }}
        else if (cr === 'Roger Ebert') {{ pillClass += ' ebert'; shortCr = 'Ebert'; icon = '👍'; }}
        else if (cr === 'Criticker') {{ pillClass += ' criticker'; shortCr = 'Criticker'; icon = '🎯'; }}
        else if (cr === 'MovieLens') {{ pillClass += ' movielens'; shortCr = 'MovieLens'; icon = '🧠'; }}

        if (rList.length === 1) {{
          const r = rList[0];
          const href = r.external_rec_url
            ? r.external_rec_url
            : `https://youtu.be/${{r.video_id}}?t=${{r.seconds || 0}}s`;
          const isAlgo = (cr === 'Criticker' || cr === 'MovieLens');
          const showTs = r.timestamp && r.timestamp !== '00:00' && (isAlgo ? !m.forecast : (cr !== 'Piero Scaruffi' && cr !== 'Roger Ebert' && !String(r.timestamp).startsWith('★')));
          const tsBadge = showTs ? ` <span style="opacity:0.9">${{isAlgo ? 'oggi ' : ''}}${{r.timestamp}}</span>` : '';
          const tipTitle = isAlgo ? `Stima attuale di ${{cr}}, ricalcolata con i tuoi voti` : ((cr === 'Piero Scaruffi' || cr === 'Roger Ebert') ? `Consigliato da ${{cr}}` : (r.video_title || ''));
          return `<a class="${{pillClass}}" href="${{href}}" target="_blank" rel="noopener" title="${{escapeHtmlStr(tipTitle)}}">
            ${{icon}} ${{shortCr}}${{tsBadge}}
          </a>`;
        }}

        const menuItems = rList.map(r => {{
          const href = r.external_rec_url
            ? r.external_rec_url
            : `https://youtu.be/${{r.video_id}}?t=${{r.seconds || 0}}s`;
          const cleanVT = (r.video_title || '')
            .replace(/^Federico Frusciante\s*[:\-]\s*/i, '')
            .replace(/^Le Monografie di Frusciante\s*[:\-]\s*/i, 'Monografia: ')
            .replace(/^I Consigli (?:Musicali|Letterari|di) (?:Frusciante)?\s*[:\-]?\s*/i, 'Consigli: ')
            .replace(/^Patreon\s*:\s*/i, 'Patreon: ');
          return `<a class="cr-menu-item" href="${{href}}" target="_blank" rel="noopener" title="${{r.video_title}}">
            <span>▶ ${{cleanVT.slice(0, 26)}}</span>
            <span style="color:var(--muted)">${{r.timestamp || ''}}</span>
          </a>`;
        }}).join('');

        return `<div class="cr-dropdown">
          <span class="${{pillClass}}" onclick="toggleCrMenu(event, this)">
            ${{icon}} ${{shortCr}} ▾
          </span>
          <div class="cr-menu">${{menuItems}}</div>
        </div>`;
      }}).join('');
    }}

    const extLabel = isWatched && !m.my_rating ? 'Vota su Trakt ↗' : 'Apri su Trakt ↗';
    const extUrl = m.external_url || (m.imdb_id ? `https://app.trakt.tv/${{(m.category === 'show' || m.media_type === 'show') ? 'shows' : 'movies'}}/${{m.imdb_id}}` : '');
    const hasSims = isWatched && Array.isArray(m.sim) && m.sim.length > 0;
    const clickCardAttr = hasSims
      ? `onclick="openSimModal(${{m._idx}})" title="Clicca per scoprire film simili da vedere"`
      : (!isWatched ? `onclick="openBlindModal(${{m._idx}})" title="Apri trama No-Spoiler senza regista"` : '');

    return `
      <div class="card watched-clickable">
        <div class="poster-wrap" ${{clickCardAttr}}>
          ${{m.poster_url ? `<img src="${{m.poster_url}}" alt="${{m.it_title}}" loading="lazy">` : ''}}
          ${{isWatched && m.my_rating ? `<span class="rating-ribbon">★ ${{m.my_rating}}/10</span>` : ''}}
          ${{isWatched ? `<span class="watched-ribbon">✓ VISTO</span>` : ''}}
          <div class="ch-strip" onclick="event.stopPropagation()">${{chBadges}}</div>
        </div>
        <div class="card-body">
          <div class="movie-title" ${{clickCardAttr}}>${{m.it_title}}</div>
          <div class="movie-sub">${{subLine}}</div>
          ${{dirBadges ? `<div>${{dirBadges}}</div>` : ''}}
          ${{m.cast ? `<div class="movie-sub">${{m.cast}}</div>` : ''}}
          ${{isWatched ? Forecasts.card(m) : ''}}
          ${{recButtons ? `<div class="rec-list">${{recButtons}}</div>` : ''}}
          <div class="card-links" style="${{!recButtons ? 'margin-top:auto;' : ''}}">
            ${{!isWatched ? `<span class="sim-link-btn" onclick="openBlindModal(${{m._idx}})">📖 Trama</span>` : ''}}
            ${{hasSims ? `<span class="sim-link-btn" onclick="openSimModal(${{m._idx}})">🧬 Simili</span>` : ''}}
            ${{extUrl ? `<a href="${{extUrl}}" target="_blank" rel="noopener">${{extLabel}}</a>` : ''}}
            ${{m.imdb_id && isWatched ? `<a href="https://www.imdb.com/title/${{m.imdb_id}}/" target="_blank" rel="noopener">IMDb ↗</a>` : ''}}
          </div>
        </div>
      </div>
    `;
}}

function appendNextBatch() {{
  if (renderedCount >= currentFiltered.length) return;
  const slice = currentFiltered.slice(renderedCount, renderedCount + PAGE_SIZE);
  moviesGrid.insertAdjacentHTML('beforeend', slice.map(renderCardHtml).join(''));
  renderedCount += slice.length;
}}

function render(keepRoulette = false) {{
  if (keepRoulette !== true && roulettePick) {{
    roulettePick = null;
    btnRoulette.textContent = '🎲 Stasera';
  }}
  renderActiveFiltersBar();
  const mode = watchedFilter.value;
  const details = mode !== 'UNWATCHED' ? VaultData.loadWatched(indexSearch, render) : null;
  const isVideo = activeCategory === 'movie' || activeCategory === 'show';
  const catItems = ITEMS.filter(m => (m.category || 'movie') === activeCategory);
  const fullFiltered = getFilteredItems();
  currentFiltered = Tonight.active ? [] : roulettePick ? [roulettePick] : fullFiltered;
  renderedCount = 0;
  moviesGrid.hidden = Tonight.active;
  document.getElementById('scrollSentinel').hidden = Tonight.active;
  statsPills.hidden = Tonight.active;
  Forecasts.report(activeCategory === 'movie' && mode === 'WATCHED' ? fullFiltered : null, details);
  if (Tonight.active) {{
    moviesGrid.replaceChildren();
    Tonight.update(fullFiltered, streamCountry, mySubsActive ? savedSubs : new Set());
    return;
  }}

  if (isVideo) {{
    const flag = getCountryFlag();
    const totalFlat = catItems.filter(m => getActiveFlatrate(m).length > 0).length;
    const totalWatched = catItems.filter(m => m.watched).length;
    statsPills.innerHTML = `
      <span class="stat-pill">Mostrati: <strong>${{currentFiltered.length}}</strong> / ${{catItems.length}}</span>
      <span class="stat-pill">${{flag}} In Abbonamento ${{streamCountry}}: <strong>${{totalFlat}}</strong></span>
      <span class="stat-pill">👁️ Visti su Trakt: <strong>${{totalWatched}}</strong></span>
    `;
  }} else {{
    statsPills.innerHTML = `
      <span class="stat-pill">Mostrati: <strong>${{currentFiltered.length}}</strong> / ${{catItems.length}}</span>
    `;
  }}

  moviesGrid.innerHTML = '';
  appendNextBatch();
}}

const sentinel = document.getElementById('scrollSentinel');
if (sentinel && 'IntersectionObserver' in window) {{
  const io = new IntersectionObserver((entries) => {{
    if (entries[0].isIntersecting) appendNextBatch();
  }}, {{ rootMargin: '600px' }});
  io.observe(sentinel);
}}

window.toggleCrMenu = function(e, el) {{
  e.stopPropagation();
  const parent = el.parentElement;
  const wasOpen = parent.classList.contains('open');
  document.querySelectorAll('.cr-dropdown.open').forEach(d => d.classList.remove('open'));
  if (!wasOpen) parent.classList.add('open');
}};
document.addEventListener('click', () => {{
  document.querySelectorAll('.cr-dropdown.open').forEach(d => d.classList.remove('open'));
}});
let activeSimIdx = null;
let simOnlyStream = false;

window.openSimModal = function(idx) {{
  const src = ITEMS[idx];
  if (!src) return;
  activeSimIdx = idx;
  simOnlyStream = savedSubs.size > 0;
  const modal = document.getElementById('simModal');
  renderSimModalContent();
  if (modal) modal.classList.add('open');
}};

window.closeSimModal = function(e) {{
  if (e && e.target && e.target !== e.currentTarget && !e.target.classList.contains('prov-modal-close')) return;
  const modal = document.getElementById('simModal');
  if (modal) modal.classList.remove('open');
}};

window.toggleSimOnlyStream = function() {{
  simOnlyStream = !simOnlyStream;
  renderSimModalContent();
}};

function renderSimModalContent() {{
  if (activeSimIdx === null || !ITEMS[activeSimIdx]) return;
  const src = ITEMS[activeSimIdx];
  const flag = getCountryFlag();
  const titleEl = document.getElementById('simModalTitle');
  const btnSt = document.getElementById('btnSimOnlyStream');
  const gridEl = document.getElementById('simModalGrid');
  if (titleEl) titleEl.textContent = `🧬 Simili a "${{src.it_title}}" (Da Vedere)`;
  if (btnSt) {{
    btnSt.textContent = savedSubs.size > 0 ? `⭐ Nei Miei (${{savedSubs.size}})` : `⚡ Solo Streaming ${{streamCountry}}`;
    btnSt.classList.toggle('active', simOnlyStream);
  }}
  if (!gridEl) return;

  const rawList = (src.sim || []).map(i => ITEMS[i]).filter(Boolean);
  let cands = rawList.filter(c => !c.watched);
  if (simOnlyStream) {{
    cands = cands.filter(c => {{
      const fl = getActiveFlatrate(c);
      return savedSubs.size > 0 ? fl.some(p => savedSubs.has(p.name)) : fl.length > 0;
    }});
  }}
  cands = cands.slice(0, 8);

  if (cands.length === 0 && simOnlyStream) {{
    const allUnwatched = rawList.filter(c => !c.watched).slice(0, 8);
    if (allUnwatched.length > 0) {{
      gridEl.innerHTML = `<div style="grid-column:1/-1;padding:8px 12px;border-radius:10px;background:rgba(245,197,24,0.1);border:1px solid rgba(245,197,24,0.35);color:#fde047;font-size:12.5px;">Nessuno dei simili è attualmente su <strong>${{Array.from(savedSubs).map(shortProvName).join(', ')}}</strong>: ecco tutti i ${{allUnwatched.length}} simili non visti.</div>` + allUnwatched.map(renderCardHtml).join('');
      return;
    }}
  }}
  if (cands.length === 0) {{
    gridEl.innerHTML = `<div style="grid-column:1/-1;padding:32px 14px;text-align:center;color:var(--muted);">Nessun titolo simile non visto trovato coi filtri attuali.</div>`;
    return;
  }}
  // Usa renderCardHtml(c): essendo c.watched === false, mantiene 100% Zero-Bias (niente registi né critici)!
  gridEl.innerHTML = cands.map(renderCardHtml).join('');
}}

const plotCache = {{}};
function escapeHtmlStr(s) {{
  return String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}}
function escapeRegExpStr(s) {{
  return String(s || '').replace(/[.*+?^${{}}()|[\\]\\\\]/g, '\\\\$&');
}}
function scrubDirectorNames(text, dirs) {{
  if (!text) return '';
  let out = text;
  (dirs || []).forEach(d => {{
    if (!d) return;
    const escFull = escapeRegExpStr(d.trim());
    if (escFull) out = out.replace(new RegExp(escFull, 'gi'), 'il regista');
    const parts = d.trim().split(/\\s+/);
    const surname = parts[parts.length - 1];
    if (surname && surname.length >= 5) {{
      const escSur = escapeRegExpStr(surname);
      out = out.replace(new RegExp('\\\\b' + escSur + '\\\\b', 'g'), 'il regista');
    }}
  }});
  return out;
}}

window.openBlindModal = async function(idx) {{
  const m = ITEMS[idx];
  if (!m) return;
  const modal = document.getElementById('blindModal');
  const titleEl = document.getElementById('blindModalTitle');
  const bodyEl = document.getElementById('blindModalBody');
  if (titleEl) titleEl.textContent = `🎬 ${{m.it_title}}`;
  const flag = getCountryFlag();
  const rtStr = formatRuntime(m.runtime);
  const gnStr = (m.genres || []).map(g => GENRE_IT[g] || g).join(' · ');
  const pills = [
    m.year ? `<span class="blind-pill">📅 ${{m.year}}</span>` : '',
    rtStr ? `<span class="blind-pill">⏱️ ${{rtStr}}</span>` : '',
    gnStr ? `<span class="blind-pill">🎞️ ${{gnStr}}</span>` : '',
  ].filter(Boolean).join('');

  const streamBtns = getSortedFlatrate(m).map(p => {{
    const isMine = savedSubs.has(p.name);
    return `<a class="ch-pill${{isMine ? ' mine' : ''}}" href="${{p.link || '#'}}" target="_blank" rel="noopener" style="padding:7px 12px;font-size:13px;">${{isMine ? '⭐' : flag}} Guarda su ${{p.name}} ↗</a>`;
  }}).join('');
  const traktUrl = m.external_url || (m.imdb_id ? `https://app.trakt.tv/${{(m.category === 'show' || m.media_type === 'show') ? 'shows' : 'movies'}}/${{m.imdb_id}}` : '');

  const renderBlindInner = (plotHtml) => {{
    if (!bodyEl) return;
    bodyEl.innerHTML = `
      ${{m.poster_url ? `<div class="blind-poster"><img src="${{m.poster_url}}" alt="${{escapeHtmlStr(m.it_title)}}"></div>` : ''}}
      <div class="blind-info">
        <div class="blind-meta-pills">${{pills}}</div>
        ${{m.cast ? `<div style="font-size:13px;color:var(--muted);">👥 <strong>Cast:</strong> ${{escapeHtmlStr(m.cast)}}</div>` : ''}}
        <div class="blind-plot">${{plotHtml}}</div>
        ${{streamBtns ? `<div style="display:flex;flex-wrap:wrap;gap:8px;margin-top:4px;">${{streamBtns}}</div>` : `<div style="font-size:12.5px;color:var(--muted);">Nessun abbonamento flatrate attivo in ${{streamCountry}} al momento.</div>`}}
        ${{JW_REFRESHED ? `<div style="font-size:11.5px;color:var(--muted);">📡 Piattaforme verificate su JustWatch il ${{JW_REFRESHED}}</div>` : ''}}
        <div style="margin-top:4px;font-size:12.5px;">
          ${{traktUrl ? `<a href="${{traktUrl}}" target="_blank" rel="noopener" style="color:#8b949e;text-decoration:none;">Segna come visto su Trakt ↗</a>` : ''}}
        </div>
      </div>
    `;
  }};

  renderBlindInner('<span style="color:var(--muted);">Caricamento sinossi Zero-Bias...</span>');
  if (modal) modal.classList.add('open');

  if (!m.imdb_id) {{
    renderBlindInner('Sinossi non disponibile.');
    return;
  }}
  if (plotCache[m.imdb_id]) {{
    renderBlindInner(plotCache[m.imdb_id]);
    return;
  }}

  const endpoint = (m.category === 'show' || m.media_type === 'show') ? 'shows' : 'movies';
  const hdrs = {{ 'trakt-api-version': '2', 'trakt-api-key': '201dc70c5ec6af530f12f079ea1922733f6e1085ad7b02f36d8e011b75bcea7d' }};
  const needPeople = !Array.isArray(m.directors) || m.directors.length === 0;
  try {{
    const [rIt, rEn, rPpl] = await Promise.all([
      fetch(`https://api.trakt.tv/${{endpoint}}/${{m.imdb_id}}/translations/it`, {{ headers: hdrs }}),
      fetch(`https://api.trakt.tv/${{endpoint}}/${{m.imdb_id}}?extended=full`, {{ headers: hdrs }}),
      needPeople ? fetch(`https://api.trakt.tv/${{endpoint}}/${{m.imdb_id}}/people`, {{ headers: hdrs }}) : Promise.resolve(null),
    ]);
    let plot = '';
    if (rIt.ok) {{
      const itArr = await rIt.json();
      if (Array.isArray(itArr) && itArr.length > 0 && itArr[0].overview) {{
        plot = itArr[0].overview.trim();
      }}
    }}
    if (!plot && rEn.ok) {{
      const enObj = await rEn.json();
      if (enObj && enObj.overview) plot = enObj.overview.trim();
    }}
    let dirsToScrub = Array.isArray(m.directors) ? m.directors.slice() : [];
    if (rPpl && rPpl.ok) {{
      const pplObj = await rPpl.json();
      const directing = (pplObj && pplObj.crew && pplObj.crew.directing) || [];
      directing.forEach(entry => {{
        const jobs = entry.jobs || (entry.job ? [entry.job] : []);
        if (jobs.some(j => /director/i.test(j || '')) && entry.person && entry.person.name) {{
          dirsToScrub.push(entry.person.name);
        }}
      }});
    }}
    const cleanPlot = escapeHtmlStr(scrubDirectorNames(plot, dirsToScrub) || 'Sinossi non disponibile per questo titolo.');
    plotCache[m.imdb_id] = cleanPlot;
    renderBlindInner(cleanPlot);
  }} catch (_) {{
    renderBlindInner('Impossibile caricare la sinossi offline.');
  }}
}};

window.closeBlindModal = function(e) {{
  if (e && e.target && e.target !== e.currentTarget && !e.target.classList.contains('prov-modal-close')) return;
  const modal = document.getElementById('blindModal');
  if (modal) modal.classList.remove('open');
}};

document.addEventListener('keydown', (e) => {{
  if (e.key === 'Escape') {{
    const bm = document.getElementById('blindModal');
    if (bm && bm.classList.contains('open')) {{ closeBlindModal(); return; }}
    closeProvModal();
    closeSimModal();
  }}
}});

render();

// Live Client-Side Trakt Sync (0 secondi di attesa: legge tutte le pagine del profilo pubblico momo-gabr all'apertura della pagina!)
async function fetchAllTraktPages(baseUrl, hdrs) {{
  const all = [];
  for (let page = 1; page <= 20; page++) {{
    const sep = baseUrl.includes('?') ? '&' : '?';
    const r = await fetch(`${{baseUrl}}${{sep}}page=${{page}}&limit=250`, {{ headers: hdrs, cache: 'no-store' }});
    if (!r.ok) break;
    const rows = await r.json();
    if (!Array.isArray(rows) || rows.length === 0) break;
    all.push(...rows);
    const totalPages = parseInt(r.headers.get('X-Pagination-Page-Count') || '1', 10);
    if (page >= totalPages || rows.length < 250) break;
  }}
  return all;
}}

async function syncLiveTraktFromBrowser() {{
  const TRAKT_PUB_KEY = '201dc70c5ec6af530f12f079ea1922733f6e1085ad7b02f36d8e011b75bcea7d';
  const hdrs = {{ 'trakt-api-version': '2', 'trakt-api-key': TRAKT_PUB_KEY }};
  try {{
    const [wMov, wShow, rMov, rShow] = await Promise.all([
      fetchAllTraktPages('https://api.trakt.tv/users/momo-gabr/watched/movies', hdrs),
      fetchAllTraktPages('https://api.trakt.tv/users/momo-gabr/watched/shows?extended=full', hdrs),
      fetchAllTraktPages('https://api.trakt.tv/users/momo-gabr/ratings/movies', hdrs),
      fetchAllTraktPages('https://api.trakt.tv/users/momo-gabr/ratings/shows', hdrs),
    ]);
    const liveWatched = new Set();
    const liveRatings = {{}};
    const firstEvents = new Map();
    function recordMovie(id, stamp) {{
      if (!id) return;
      liveWatched.add(id);
      const at = Date.parse(stamp);
      if (Number.isFinite(at)) firstEvents.set(id, Math.min(firstEvents.get(id) ?? Infinity, at));
    }}
    wMov.forEach(x => recordMovie(x.movie?.ids?.imdb, x.last_watched_at));
    wShow.forEach(x => {{
      const id = x.show?.ids?.imdb;
      const aired = x.show?.aired_episodes || 0;
      const plays = x.plays || 0;
      if (id && aired > 0 && plays >= aired) liveWatched.add(id);
    }});
    rMov.forEach(x => {{ const id = x.movie?.ids?.imdb; if (id) {{ recordMovie(id, x.rated_at); liveRatings[id] = x.rating; }} }});
    rShow.forEach(x => {{ const id = x.show?.ids?.imdb; if (id) {{ liveRatings[id] = x.rating; }} }});
    // Il profilo pubblico può mostrare solo gli ultimi 25 film: integra lo storico della pagina.
    let changed = false;
    ITEMS.forEach(m => {{
      if (!m.imdb_id) return;
      const at = firstEvents.get(m.imdb_id);
      if (at < (m.firstEvent ?? Infinity)) {{
        m.firstEvent = at;
        if (m.forecast && at <= m.forecast.at * 1000) changed = true;
      }}
      if (liveWatched.has(m.imdb_id) && !m.watched) {{
        m.watched = true;
        indexSearch(m);
        changed = true;
      }}
      const rt = liveRatings[m.imdb_id];
      if (Number.isInteger(rt) && rt >= 1 && rt <= 10 && rt !== m.my_rating) {{
        m.my_rating = rt;
        changed = true;
      }}
    }});
    if (changed) {{ Discovery.prepare(ITEMS); render(); }}
  }} catch (err) {{
    console.warn('Live Trakt sync skip:', err);
  }}
}}
syncLiveTraktFromBrowser();
let lastLiveCheck = Date.now();
document.addEventListener('visibilitychange', () => {{
  if (!document.hidden && Date.now() - lastLiveCheck > 60000) {{
    lastLiveCheck = Date.now();
    syncLiveTraktFromBrowser();
  }}
}});
if (location.protocol !== 'file:' && 'serviceWorker' in navigator) {{
  const alreadyControlled = Boolean(navigator.serviceWorker.controller);
  let swRefreshing = false;
  navigator.serviceWorker.addEventListener('controllerchange', () => {{
    if (alreadyControlled && !swRefreshing) {{
      swRefreshing = true;
      window.location.reload();
    }}
  }});
  window.addEventListener('load', () => {{
    navigator.serviceWorker.register('./sw.js').then((reg) => {{
      try {{ reg.update(); }} catch (_) {{}}
    }}).catch(() => {{}});
  }});
}}
fetch('https://get.geojs.io/v1/ip/country.json', {{ cache: 'no-store' }})
  .then(r => r.ok ? r.json() : null)
  .then(d => {{
    if (d && d.country) {{
      detectedIpCountry = String(d.country).trim().toUpperCase();
      updateGeoBanner();
    }}
  }})
  .catch(() => {{}});
</script>
</body>
</html>
"""
    docs_dir = os.path.join(BASE_DIR, "docs")
    for name, content in (("catalog.js", catalog_js), ("reviews.js", reviews_js), ("index.html", html)):
        with open(os.path.join(docs_dir, name), "w", encoding="utf-8") as f:
            f.write(content)

    if standalone:
        # Una sola copia HTML trasportabile, apribile anche con file://.
        with open(os.path.join(docs_dir, "cinema.css"), encoding="utf-8") as f:
            html = html.replace('<link rel="stylesheet" href="./cinema.css">', f"<style>{f.read()}</style>")
        for name in ("vault.js", "discovery.js", "cinema.js"):
            with open(os.path.join(docs_dir, name), encoding="utf-8") as f:
                html = html.replace(f'<script src="./{name}"></script>', f"<script>{f.read()}</script>")
        html = html.replace('<script src="./catalog.js"></script>', f"<script>{catalog_js}{reviews_js}</script>")
        with open(HTML_PATH, "w", encoding="utf-8") as f:
            f.write(html)


def build_or_load_full_5k_index():
    """
    Scarica (una sola volta) l'elenco completo di TUTTI i ~5.337 video del canale
    di Federico Frusciante paginando la playlist master VLUUeiW1AdgyfDyW5wPLjZqH2Q
    tramite YouTube Innertube API e lo salva in frusciante_5k_index.json.
    """
    if os.path.exists(INDEX_5K_PATH):
        try:
            with open(INDEX_5K_PATH, encoding="utf-8") as f:
                data = json.load(f)
            if len(data) > 4000:
                return data
        except Exception:
            pass

    print("📥 Costruisco l'indice completo di tutti i ~5.337 video del canale di Frusciante...")
    videos = []
    seen = set()

    # 1. Prima metti in testa i video delle playlist principali (così i listoni vengono processati per primi)
    for vid, creator, label in discover_frusciante_videos():
        if vid not in seen:
            seen.add(vid)
            videos.append({"video_id": vid, "creator": creator, "hint": label})

    # 2. Poi pagina l'intera playlist Uploads (VLUUeiW1AdgyfDyW5wPLjZqH2Q) fino all'ultimo video del 2006!
    ctx = {
        "client": {
            "clientName": "WEB",
            "clientVersion": "2.20250101.00.00",
            "hl": "it",
            "gl": "IT",
        }
    }
    payload = {"browseId": "VLUUeiW1AdgyfDyW5wPLjZqH2Q", "context": ctx}
    page = 0
    while True:
        page += 1
        try:
            r = requests.post(
                "https://www.youtube.com/youtubei/v1/browse?prettyPrint=false",
                json=payload,
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=20,
            )
            if r.status_code != 200:
                break
            text = r.text
            for vid in re.findall(r'"videoId":"([a-zA-Z0-9_-]{11})"', text):
                if vid not in seen:
                    seen.add(vid)
                    videos.append(
                        {
                            "video_id": vid,
                            "creator": "Federico Frusciante",
                            "hint": "Uploads",
                        }
                    )
            cont_matches = re.findall(
                r'"continuationCommand":\{"token":"([^"]+)"', text
            )
            if not cont_matches:
                break
            payload = {"continuation": cont_matches[-1], "context": ctx}
            if page % 10 == 0:
                print(f"   ... paginazione canale: {len(videos)} video indicizzati finora")
        except Exception as e:
            print(f"   Avviso fine paginazione a pagina {page}: {e}")
            break

    with open(INDEX_5K_PATH, "w", encoding="utf-8") as f:
        json.dump(videos, f, ensure_ascii=False, indent=2)
    print(f"✅ Indice completo salvato in {INDEX_5K_PATH}: {len(videos)} video totali!")
    return videos


def raw_lookup_key(
    cat, raw_title, is_classic=False, inferred_year=None, director_hint=""
):
    if cat != "movie":
        return (cat, raw_title.lower().strip(), "any")
    if director_hint:
        era = f"dir:{director_hint.lower()}"
    elif is_classic:
        era = "classic"
    elif inferred_year:
        era = f"y:{(inferred_year // 4) * 4}"
    else:
        era = "general"
    return (cat, raw_title.lower().strip(), era)
def clean_movie_display_title(raw_t):
    if not raw_t:
        return ""
    # Rimuove code tipo "(2013) di Bong Joon-ho" o "- ()" dai titoli
    cleaned = re.sub(r"\s*\(\s*(?:19\d{2}|20\d{2})\s*\)\s*(?:di\s+.*)?$", "", raw_t, flags=re.I)
    cleaned = re.sub(r"\s*[-–—]?\s*\(\s*\)\s*$", "", cleaned)
    return cleaned.strip(" -–—")


def titles_are_compatible_for_same_imdb(t1, t2, orig_title=""):
    """
    Due voci con lo stesso IMDb ID sono lo stesso film SOLO SE:
    - sono identiche (dopo aver tolto '(ANNO) di Regista'), OPPURE
    - una è prefisso/suffisso completo dell'altra col separatore ':' o ' -'
      (es. 'Furiosa' e 'Furiosa: A Mad Max Saga', 'Il castello nel cielo' e 'Laputa - Il castello nel cielo').
    NON fonde mai due film con titoli diversi (es. 'Shin Godzilla' vs 'Godzilla II King of the Monsters')!
    """
    a = clean_movie_display_title(t1).lower()
    b = clean_movie_display_title(t2).lower()
    if a == b:
        return True
    if (
        a.startswith(b + ":")
        or a.startswith(b + " -")
        or b.startswith(a + ":")
        or b.startswith(a + " -")
    ):
        return True
    if a.endswith("- " + b) or b.endswith("- " + a):
        return True
    return False


def dedup_recs_list(recs):
    unique = []
    seen = set()
    for r in recs:
        cr = r.get("creator", "Federico Frusciante")
        # Piero Scaruffi e Roger Ebert contano al massimo 1 volta per opera
        if cr in ("Piero Scaruffi", "Roger Ebert"):
            key = (cr,)
        else:
            key = (cr, r.get("video_id"))
        if key not in seen:
            seen.add(key)
            unique.append(r)
    return unique


def normalize_and_deduplicate_items(items_dict, watched_imdb=()):
    """
    Unifica automaticamente i doppioni (es. 'Furiosa' e 'Furiosa: A Mad Max Saga',
    o schede rimaste senza IMDb ID con la corrispondente scheda dotata di IMDb ID)
    e rimuove le schede prive di raccomandazioni, salvo quelle nello storico.
    """
    merged = {}
    by_imdb = {}
    by_alnum_title = {}

    # Ordina in modo da processare PRIMA le schede che hanno già un imdb_id valido
    sorted_items = sorted(
        items_dict.values(),
        key=lambda x: (0 if x.get("imdb_id") else 1, -len(x.get("recommendations", []))),
    )

    for item in sorted_items:
        cat = item.get("category", "movie")
        if cat in ("movie", "show"):
            item["it_title"] = clean_movie_display_title(item.get("it_title", ""))
        item["recommendations"] = dedup_recs_list(item.get("recommendations", []))
        if not item["recommendations"] and item.get("imdb_id") not in watched_imdb:
            continue
        t_low = (item.get("it_title") or "").strip().lower()
        t_alnum = re.sub(r"\W+", "", t_low)
        imdb_id = item.get("imdb_id")
        if cat in ("movie", "show") and imdb_id and not item.get("external_url"):
            m_slug = "shows" if (cat == "show" or item.get("media_type") == "show") else "movies"
            item["external_url"] = f"https://app.trakt.tv/{m_slug}/{imdb_id}"

        if cat in ("movie", "show") and imdb_id and imdb_id in by_imdb:
            canon_key = by_imdb[imdb_id]
        elif cat in ("movie", "show") and not imdb_id and t_alnum in by_alnum_title:
            cand_keys = by_alnum_title[t_alnum]
            it_yr = item.get("year")
            matched_key = None
            for ck in cand_keys:
                c_item = merged[ck]
                c_yr = c_item.get("year")
                if not it_yr or not c_yr or abs(int(c_yr) - int(it_yr)) <= 2:
                    matched_key = ck
                    break
            canon_key = (
                matched_key
                if matched_key
                else f"{cat}:{t_low}:{item.get('year') or 'any'}"
            )
        elif cat in ("movie", "show"):
            canon_key = (
                f"{cat}:{t_low}:{imdb_id}"
                if imdb_id
                else f"{cat}:{t_low}:{item.get('year') or 'any'}"
            )
            if imdb_id:
                by_imdb[imdb_id] = canon_key
        else:
            canon_key = item.get("id") or f"{cat}:{t_low}"

        if canon_key in merged:
            merged[canon_key]["recommendations"] = dedup_recs_list(
                merged[canon_key].get("recommendations", [])
                + item.get("recommendations", [])
            )
            if not merged[canon_key].get("ch_flatrate") and item.get("ch_flatrate"):
                merged[canon_key]["ch_flatrate"] = item["ch_flatrate"]
            if not merged[canon_key].get("it_flatrate") and item.get("it_flatrate"):
                merged[canon_key]["it_flatrate"] = item["it_flatrate"]
            if not merged[canon_key].get("no_flatrate") and item.get("no_flatrate"):
                merged[canon_key]["no_flatrate"] = item["no_flatrate"]
            if not merged[canon_key].get("director") and item.get("director"):
                merged[canon_key]["director"] = item["director"]
        else:
            item["id"] = canon_key
            merged[canon_key] = item
            if cat == "movie" and imdb_id and t_alnum:
                by_alnum_title.setdefault(t_alnum, []).append(canon_key)
    return merged


def canonicalize_all_directors(items_dict):
    """
    Unifica varianti ortografiche / accenti dello stesso regista nell'intero DB
    (es. 'Roman Polański' + 'Roman Polanski', 'Kim Ji-Woon' + 'Kim Ji-woon', 'Anurag Kasyap' + 'Anurag Kashyap')
    scegliendo la grafia più frequente nel catalogo ed eliminando duplicati sulla stessa scheda.
    """
    MANUAL_FIXES = {
        "anurag kasyap": "Anurag Kashyap",
    }
    counts = {}
    for it in items_dict.values():
        raw_d = it.get("director") or ""
        for p in raw_d.split(","):
            nd = normalize_director_name(p.strip())
            if nd:
                counts[nd] = counts.get(nd, 0) + 1

    def _dkey(name):
        low = name.lower().strip()
        if low in MANUAL_FIXES:
            low = MANUAL_FIXES[low].lower()
        folded = unicodedata.normalize("NFKD", low).encode("ascii", "ignore").decode("ascii")
        return re.sub(r"[^a-z0-9]+", "", folded)

    best_by_key = {}
    for name, cnt in counts.items():
        k = _dkey(name)
        if not k:
            continue
        if name.lower() in MANUAL_FIXES:
            cand = MANUAL_FIXES[name.lower()]
            cand_cnt = counts.get(cand, cnt) + 1000
        else:
            cand, cand_cnt = name, cnt
        prev = best_by_key.get(k)
        if prev is None or cand_cnt > prev[1]:
            best_by_key[k] = (cand, cand_cnt)

    for it in items_dict.values():
        raw_d = it.get("director") or ""
        if not raw_d:
            continue
        clean_parts, seen_k = [], set()
        for p in raw_d.split(","):
            nd = normalize_director_name(p.strip())
            k = _dkey(nd)
            if k and k not in seen_k:
                seen_k.add(k)
                clean_parts.append(best_by_key.get(k, (nd, 1))[0])
        it["director"] = ", ".join(clean_parts)


def enrich_directors_via_wikidata_sparql(items_dict, trakt_fallback_limit=60):
    """
    Recupera in blocco il vero Regista ufficiale (proprietà Wikidata P57 con rdfs:label esplicito,
    più fallback Trakt /people) per tutti i film dotati di IMDb ID.
    """
    missing_tt = []
    for it in items_dict.values():
        if it.get("category", "movie") == "movie" and not it.get("director"):
            tt = it.get("imdb_id")
            if tt and tt.startswith("tt"):
                missing_tt.append(tt)

    unique_tt = list(dict.fromkeys(missing_tt))
    if not unique_tt:
        return

    tt_to_dirs = {}
    chunk_size = 100
    for i in range(0, len(unique_tt), chunk_size):
        chunk = unique_tt[i : i + chunk_size]
        values_str = " ".join(f'"{tt}"' for tt in chunk)
        sparql = f"""
        SELECT ?imdb (COALESCE(?enL, ?itL) AS ?dirLabel) WHERE {{
          VALUES ?imdb {{ {values_str} }}
          ?item wdt:P345 ?imdb ;
                wdt:P57 ?dir .
          OPTIONAL {{ ?dir rdfs:label ?enL . FILTER(LANG(?enL) = "en") }}
          OPTIONAL {{ ?dir rdfs:label ?itL . FILTER(LANG(?itL) = "it") }}
        }}
        """
        try:
            r = requests.post(
                "https://query.wikidata.org/sparql",
                data={"query": sparql, "format": "json"},
                headers={"User-Agent": "MomoVaultCineSync/1.1 (https://github.com/MomoGabr/momo-vault)"},
                timeout=20,
            )
            if r.status_code == 200:
                for row in r.json().get("results", {}).get("bindings", []):
                    imdb_val = row.get("imdb", {}).get("value")
                    d_label = row.get("dirLabel", {}).get("value", "")
                    if imdb_val and d_label and not re.match(r"^Q\d+$", d_label):
                        tt_to_dirs.setdefault(imdb_val, [])
                        if d_label not in tt_to_dirs[imdb_val]:
                            tt_to_dirs[imdb_val].append(d_label)
            time.sleep(0.35)
        except Exception:
            pass

    still_missing = [tt for tt in unique_tt if tt not in tt_to_dirs][:trakt_fallback_limit]
    if still_missing:
        hdrs = {"trakt-api-version": "2", "trakt-api-key": DEFAULT_TRAKT_CLIENT_ID}
        for tt in still_missing:
            try:
                rp = requests.get(f"https://api.trakt.tv/movies/{tt}/people", headers=hdrs, timeout=6)
                if rp.status_code == 200:
                    directing = ((rp.json() or {}).get("crew") or {}).get("directing") or []
                    d_names = []
                    for entry in directing:
                        jobs = entry.get("jobs") or ([entry["job"]] if entry.get("job") else [])
                        nm = ((entry.get("person") or {}).get("name") or "").strip()
                        if nm and any("director" in str(j).lower() and "assistant" not in str(j).lower() for j in jobs):
                            if nm not in d_names:
                                d_names.append(nm)
                    if d_names:
                        tt_to_dirs[tt] = d_names[:2]
                time.sleep(0.12)
            except Exception:
                pass

    for it in items_dict.values():
        tt = it.get("imdb_id")
        if tt and tt in tt_to_dirs and not it.get("director"):
            it["director"] = ", ".join(tt_to_dirs[tt][:2])


def save_db(db_data):
    if "items" in db_data:
        db_data["items"] = normalize_and_deduplicate_items(db_data["items"], set(db_data.get("watched_imdb", [])))
        enrich_directors_via_wikidata_sparql(db_data["items"])
        canonicalize_all_directors(db_data["items"])
    write_db(db_data)


def write_db(db_data):
    """Scrittura atomica, utilizzabile anche per la build offline senza arricchimenti."""
    tmp = DB_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(db_data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, DB_PATH)


def main():
    max_videos = (
        int(sys.argv[1])
        if len(sys.argv) > 1 and sys.argv[1].isdigit()
        else 5500
    )
    headers = get_trakt_headers()
    print("1/4 Recupero catalogo piattaforme streaming Svizzera (CH) e tuo profilo Trakt...")
    ch_sources_map = fetch_ch_sources_map(headers)
    movie_events = {}
    watched_imdb, ratings_imdb = fetch_user_trakt_state(headers, movie_events)

    db_data = {"items": {}, "processed_videos": [], "last_checkpoint": {}}
    if os.path.exists(DB_PATH):
        try:
            with open(DB_PATH, encoding="utf-8") as f:
                loaded = json.load(f)
                if "items" in loaded:
                    db_data = loaded
        except Exception:
            pass

    watched_imdb, ratings_imdb, _ = merge_trakt_state(db_data, watched_imdb, ratings_imdb, movie_events)

    processed_set = set(db_data.get("processed_videos", []))
    existing_by_raw = {}
    for item_id, it in db_data["items"].items():
        cat = it.get("category", "movie")
        t_low = it.get("it_title", "").lower().strip()
        yr = it.get("year")
        is_cl = isinstance(yr, int) and yr <= 2000
        existing_by_raw[raw_lookup_key(cat, t_low, is_cl, yr)] = item_id
        existing_by_raw[(cat, t_low, "general")] = item_id

    print("2/4 Carico l'indice completo dei ~5.337 video del canale di Frusciante...")
    all_indexed = build_or_load_full_5k_index()
    total_channel = len(all_indexed)

    pending_videos = [
        (idx + 1, entry["video_id"], entry["creator"], entry.get("hint", ""))
        for idx, entry in enumerate(all_indexed)
        if entry["video_id"] not in processed_set
    ][:max_videos]

    last_cp = db_data.get("last_checkpoint", {})
    if last_cp:
        print(
            f"🔄 RIPRENDO DAL CHECKPOINT: ultimo video completato #{last_cp.get('global_index')} / {total_channel} "
            f"({last_cp.get('video_id')} - {last_cp.get('title')})"
        )
    print(
        f"📊 Stato avanzamento: {len(processed_set)} / {total_channel} video già completati. "
        f"In coda adesso: {len(pending_videos)} video."
    )

    def process_one_video(v_tuple):
        g_idx, vid, creator, pl_hint = v_tuple
        try:
            meta = get_video_metadata(vid, pl_hint)
            if not meta:
                return g_idx, vid, creator, None, []
            items = extract_positive_items_from_video(
                vid,
                meta,
                verify_transcripts=(meta["format"] in ("monografia", "single_review")),
            )
            return g_idx, vid, creator, meta, items
        except Exception:
            return g_idx, vid, creator, None, []

    batch_size = 20
    for b_start in range(0, len(pending_videos), batch_size):
        batch = pending_videos[b_start : b_start + batch_size]
        first_idx = batch[0][0]
        last_idx = batch[-1][0]
        print(
            f"\n--- Processo video #{first_idx}..#{last_idx} su {total_channel} "
            f"(Completati: {len(processed_set)}/{total_channel}) ---"
        )
        with ThreadPoolExecutor(max_workers=2) as pool:
            video_results = list(pool.map(process_one_video, batch))

        new_raw_to_enrich = []
        seen_in_batch = set()
        for g_idx, vid, creator, meta, raw_items in video_results:
            if not meta:
                continue
            cat = meta["category"]
            for raw in raw_items:
                key = raw_lookup_key(
                    cat,
                    raw["raw_title"],
                    raw.get("is_classic", False),
                    raw.get("inferred_year"),
                    raw.get("director_hint", ""),
                )
                if key not in existing_by_raw and key not in seen_in_batch:
                    seen_in_batch.add(key)
                    new_raw_to_enrich.append(raw)

        if new_raw_to_enrich:
            print(
                f"    + Arricchisco {len(new_raw_to_enrich)} nuove opere promosse..."
            )
            with ThreadPoolExecutor(max_workers=8) as pool:
                enriched_list = list(
                    pool.map(
                        lambda it: enrich_any(it, headers, ch_sources_map),
                        new_raw_to_enrich,
                    )
                )
            for raw, info in zip(new_raw_to_enrich, enriched_list):
                item_id = info["id"]
                if item_id in db_data["items"]:
                    info["recommendations"] = db_data["items"][item_id].get(
                        "recommendations", []
                    )
                db_data["items"][item_id] = info
                r_key = raw_lookup_key(
                    raw["category"],
                    raw["raw_title"],
                    raw.get("is_classic", False),
                    raw.get("inferred_year"),
                    raw.get("director_hint", ""),
                )
                existing_by_raw[r_key] = item_id

        for g_idx, vid, creator, meta, raw_items in video_results:
            if not meta:
                continue
            processed_set.add(vid)
            db_data["last_checkpoint"] = {
                "global_index": g_idx,
                "total_channel_videos": total_channel,
                "video_id": vid,
                "title": meta["title"],
                "timestamp_saved": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            cat = meta["category"]
            for raw in raw_items:
                r_key = raw_lookup_key(
                    cat,
                    raw["raw_title"],
                    raw.get("is_classic", False),
                    raw.get("inferred_year"),
                    raw.get("director_hint", ""),
                )
                item_id = existing_by_raw.get(r_key)
                if not item_id or item_id not in db_data["items"]:
                    continue
                info = db_data["items"][item_id]
                recs = info.get("recommendations", [])
                rec_entry = {
                    "creator": creator,
                    "video_id": vid,
                    "video_title": meta["title"],
                    "timestamp": raw["timestamp"],
                    "seconds": raw["seconds"],
                    "mentioned_as": raw["raw_title"],
                }
                if not any(
                    r["video_id"] == vid and r["timestamp"] == raw["timestamp"]
                    for r in recs
                ):
                    recs.append(rec_entry)
                info["recommendations"] = recs

        db_data["processed_videos"] = list(processed_set)
        save_db(db_data)
        generate_html(db_data, watched_imdb, ratings_imdb)
        cp = db_data.get("last_checkpoint", {})
        print(
            f"    💾 Checkpoint salvato al video #{cp.get('global_index')}/{total_channel} "
            f"[{cp.get('video_id')}] — Totale opere nel Vault: {len(db_data['items'])}"
        )
    counts = {"movie": 0, "series": 0, "show": 0, "music": 0, "book": 0}
    for it in db_data["items"].values():
        c = it.get("category", "movie")
        counts[c] = counts.get(c, 0) + 1
    ch_movies = sum(
        1
        for it in db_data["items"].values()
        if it.get("category") == "movie" and it.get("ch_flatrate")
    )
    watched_movies = sum(
        1
        for k, it in db_data["items"].items()
        if it.get("category") == "movie"
        and (it.get("imdb_id") or k) in watched_imdb
    )

    print(
        f"\n✅ Momo Vault Completo generato in: {HTML_PATH}\n"
        f"   • Video del canale processati: {len(processed_set)}\n"
        f"   • 🎬 Film & Serie promossi: {counts['movie']} ({ch_movies} in Streaming CH, {watched_movies} già visti da te su Trakt)\n"
        f"   • 🎵 Dischi Musicali promossi: {counts['music']}\n"
        f"   • 📚 Libri promossi: {counts['book']}"
    )
    if "--no-open" not in sys.argv:
        webbrowser.open(f"file://{HTML_PATH}")


if __name__ == "__main__":
    main()
