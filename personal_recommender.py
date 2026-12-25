"""
Momo Vault — Personal Dual Recommender (MovieLens 32M + Criticker TCI/PSI)
1. Distilla 32 milioni di voti MovieLens + profili cinefili attivi 2024-2026 da Trakt
   in una matrice leggera compressa (`taste_matrix.json.gz`, ~3 MB, zero dipendenze esterne).
2. Calcola per ogni film il voto previsto personalizzato sui voti Trakt di Momo:
   - Criticker PSI (scala 1-100 tramite Taste Compatibility Index TCI coi sosia di gusto) -> soglia >= 70
   - MovieLens Personal Stars (scala 0.5-5.0 combinando prior bayesiano MovieLens + delta collaborativo) -> soglia >= 3.5★
3. Ricalcola dinamicamente a ogni sync: se Momo stronca o premia un film su Trakt,
   i punteggi cambiano e i film fuori-critici entrano o escono dal Vault in automatico.
"""

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import csv
import gzip
import json
import math
import os
import re
import time
import urllib.parse
import requests

import cine_dashboard as cd

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MATRIX_PATH = os.path.join(BASE_DIR, "taste_matrix.json.gz")

SEED_RECENT_IMDBS = [
    "tt16311594",  # F1 (2025)
    "tt31193180",  # Sinners (2025)
    "tt28607951",  # Anora (2024)
    "tt17526714",  # The Substance (2024)
    "tt15239678",  # Dune: Part Two (2024)
    "tt5040012",   # Nosferatu (2024)
    "tt20215234",  # Conclave (2024)
    "tt12299608",  # Mickey 17 (2025)
    "tt16426418",  # Challengers (2024)
    "tt14230458",  # Poor Things (2023)
    "tt7160372",   # The Zone of Interest (2023)
    "tt17009710",  # Anatomy of a Fall (2023)
    "tt27503384",  # Perfect Days (2023)
    "tt13622970",  # The Brutalist (2024)
    "tt12037194",  # Furiosa (2024)
    "tt17279496",  # Civil War (2024)
    "tt4772188",   # Flow (2024)
    "tt31711040",  # Look Back (2024)
    "tt26581740",  # Weapons (2025)
    "tt5950044",   # Superman (2025)
    "tt10548174",  # 28 Years Later (2025)
    "tt29623480",  # The Wild Robot (2024)
    "tt21192142",  # Juror #2 (2024)
    "tt27657135",  # Saturday Night (2024)
    "tt30057084",  # Babygirl (2024)
    "tt23468450",  # Longlegs (2024)
    "tt18412256",  # Alien: Romulus (2024)
    "tt11315808",  # Joker: Folie a Deux (2024)
    "tt6263850",   # Deadpool & Wolverine (2024)
    "tt9218128",   # Gladiator II (2024)
]


def _clean_ml_title_and_year(raw_title):
    m = re.match(r"^(.*?)\s*\((\d{4})\)\s*$", raw_title.strip())
    if m:
        t = m.group(1).strip()
        yr = int(m.group(2))
    else:
        t = raw_title.strip()
        yr = None
    # Inverti articoli finali stile MovieLens: "Godfather, The" -> "The Godfather"
    m_art = re.match(r"^(.*),\s*(The|A|An|Il|Lo|La|I|Gli|Le|L'|Les|Le|La|Der|Die|Das|El|Los|Las)$", t, re.I)
    if m_art:
        t = f"{m_art.group(2)} {m_art.group(1)}".strip()
    return t, yr


def harvest_trakt_cinephiles(seed_imdbs, headers, max_users=180, existing_slugs=None):
    """
    Raccoglie profili pubblici reali di cinefili attivi su Trakt (con copertura 2024-2026+)
    restituendo lista di dict {"slug": slug, "ratings": {imdb_id: rating_1_to_10}} + metadati film recenti.
    """
    pub_hdrs = {
        "Content-Type": "application/json",
        "trakt-api-version": "2",
        "trakt-api-key": headers.get("trakt-api-key") or cd.DEFAULT_TRAKT_CLIENT_ID,
    }
    existing_slugs = set(existing_slugs or ())
    candidate_slugs = []
    seen_s = set(existing_slugs) | {cd.DEFAULT_TRAKT_USER}

    def _fetch_commenters(tt):
        found = []
        try:
            r = requests.get(
                f"https://api.trakt.tv/movies/{tt}/comments/likes?limit=25",
                headers=pub_hdrs,
                timeout=10,
            )
            if r.status_code == 200:
                for row in r.json():
                    u = row.get("user") or {}
                    sl = (u.get("ids") or {}).get("slug")
                    if sl and not u.get("private"):
                        found.append(sl)
        except Exception:
            pass
        return found

    with ThreadPoolExecutor(max_workers=8) as pool:
        for sl_list in pool.map(_fetch_commenters, seed_imdbs):
            for sl in sl_list:
                if sl not in seen_s:
                    seen_s.add(sl)
                    candidate_slugs.append(sl)
                    if len(candidate_slugs) >= max_users * 2:
                        break

    recent_movies_meta = {}
    profiles = []

    def _fetch_user_profile(slug):
        u_ratings = {}
        u_meta = []
        for endpoint, key_name in (("movies", "movie"), ("shows", "show")):
            max_pg = 3 if endpoint == "movies" else 2
            for pg in range(1, max_pg + 1):
                try:
                    r = requests.get(
                        f"https://api.trakt.tv/users/{slug}/ratings/{endpoint}",
                        params={"page": pg, "limit": 250},
                        headers=pub_hdrs,
                        timeout=12,
                    )
                    if r.status_code != 200:
                        break
                    rows = r.json()
                    if not rows:
                        break
                    for x in rows:
                        mv = x.get(key_name) or {}
                        tt = (mv.get("ids") or {}).get("imdb")
                        rt = x.get("rating")
                        if tt and isinstance(rt, (int, float)):
                            u_ratings[tt] = float(rt)
                            u_meta.append((tt, mv.get("title") or "", mv.get("year")))
                    if len(rows) < 250:
                        break
                except Exception:
                    break
        if len(u_ratings) < 60:
            return None
        return slug, u_ratings, u_meta

    with ThreadPoolExecutor(max_workers=10) as pool:
        for res in pool.map(_fetch_user_profile, candidate_slugs[: int(max_users * 1.5)]):
            if not res:
                continue
            slug, u_rat, u_meta = res
            profiles.append((slug, u_rat))
            for tt, tit, yr in u_meta:
                if tt not in recent_movies_meta and tit:
                    recent_movies_meta[tt] = (tit, yr)
            if len(profiles) >= max_users:
                break

    return profiles, recent_movies_meta


def build_distilled_matrix(ml_dir="/tmp/ml-32m", min_ml_votes=150, target_ml_users=1300, target_trakt_users=170):
    """
    Costruisce una sola volta `taste_matrix.json.gz` partendo da MovieLens 32M + cinefili Trakt 2024-2026.
    """
    t0 = time.time()
    print("🧠 [1/4] Leggo links.csv e movies.csv da MovieLens 32M...")
    mid_to_imdb = {}
    with open(os.path.join(ml_dir, "links.csv"), encoding="utf-8") as f:
        for row in csv.DictReader(f):
             raw_imdb = (row.get("imdbId") or "").strip()
             if raw_imdb:
                 mid_to_imdb[int(row["movieId"])] = f"tt{int(raw_imdb):07d}"

    mid_to_meta = {}
    with open(os.path.join(ml_dir, "movies.csv"), encoding="utf-8") as f:
        for row in csv.DictReader(f):
            mid = int(row["movieId"])
            genres = row.get("genres") or ""
            # Escludi documentari corti senza genere o stand-up se necessario, tenendo tutto il cinema vero
            t, yr = _clean_ml_title_and_year(row["title"])
            mid_to_meta[mid] = (t, yr, genres)

    headers = cd.get_trakt_headers()
    _, momo_ratings = cd.fetch_user_trakt_state(headers)
    momo_imdbs = set(momo_ratings.keys())
    if os.path.exists(cd.DB_PATH):
        with open(cd.DB_PATH, encoding="utf-8") as f:
            momo_imdbs.update(json.load(f).get("ratings_imdb", {}))
    print(f"   • Voti Trakt attuali di Momo: {len(momo_imdbs)}")

    print("🧠 [2/4] Scansiono i 32.000.000 di voti in ratings.csv per statistiche film e selezione cinefili...")
    m_count = defaultdict(int)
    m_sum = defaultdict(float)
    u_total = defaultdict(int)
    u_momo_overlap = defaultdict(int)

    with open(os.path.join(ml_dir, "ratings.csv"), encoding="utf-8") as f:
        next(f)  # skip header
        for line in f:
            p1 = line.find(",")
            p2 = line.find(",", p1 + 1)
            p3 = line.find(",", p2 + 1)
            uid = int(line[:p1])
            mid = int(line[p1 + 1 : p2])
            rat = float(line[p2 + 1 : p3])
            m_count[mid] += 1
            m_sum[mid] += rat
            u_total[uid] += 1
            tt = mid_to_imdb.get(mid)
            if tt and tt in momo_imdbs:
                u_momo_overlap[uid] += 1

    # Film qualificati nel pool MovieLens (>= min_ml_votes voti reali e con IMDb ID)
    valid_mids = {
        mid for mid, cnt in m_count.items()
        if cnt >= min_ml_votes and mid in mid_to_imdb and mid in mid_to_meta
    }
    print(f"   • Film MovieLens con >= {min_ml_votes} voti: {len(valid_mids)}")

    # Seleziona 1.300 profili cinefili (tra 180 e 2.400 voti totali, massimo overlap con Momo + varietà)
    eligible_uids = [
        (u_momo_overlap[uid], uid)
        for uid, tot in u_total.items()
        if 180 <= tot <= 2400 and u_momo_overlap[uid] >= 18
    ]
    eligible_uids.sort(reverse=True)
    chosen_uids = {uid for _, uid in eligible_uids[:target_ml_users]}
    print(f"   • Cinefili MovieLens selezionati: {len(chosen_uids)} (overlap medio top: {eligible_uids[0][0] if eligible_uids else 0} film)")

    # Secondo passaggio veloce su ratings.csv solo per estrarre i voti dei chosen_uids sui valid_mids
    ml_user_ratings = defaultdict(list)
    with open(os.path.join(ml_dir, "ratings.csv"), encoding="utf-8") as f:
        next(f)
        for line in f:
            p1 = line.find(",")
            uid = int(line[:p1])
            if uid not in chosen_uids:
                continue
            p2 = line.find(",", p1 + 1)
            mid = int(line[p1 + 1 : p2])
            if mid not in valid_mids:
                continue
            p3 = line.find(",", p2 + 1)
            rat10 = int(round(float(line[p2 + 1 : p3]) * 2))  # 1..10 intero compatto!
            ml_user_ratings[uid].append((mid_to_imdb[mid], rat10))

    print("🧠 [3/4] Raccolgo cinefili attivi 2024-2026 su Trakt per coprire le nuove uscite (es. F1, Sinners, Anora)...")
    trakt_profiles, trakt_meta = harvest_trakt_cinephiles(SEED_RECENT_IMDBS, headers, max_users=target_trakt_users)
    print(f"   • Cinefili Trakt 2024-2026 raccolti: {len(trakt_profiles)}")

    # Costruisci dizionario unificato dei film
    movies_dict = {}
    for mid in valid_mids:
        tt = mid_to_imdb[mid]
        t, yr, genres = mid_to_meta[mid]
        cnt = m_count[mid]
        avg5 = round(m_sum[mid] / cnt, 4)
        movies_dict[tt] = {
            "tt": tt,
            "t": t,
            "y": yr,
            "n": cnt,
            "a": avg5,
        }

    # Conta voti Trakt per film recenti non ancora in MovieLens 32M (2023-2026+)
    trakt_counts = defaultdict(int)
    trakt_sums = defaultdict(float)
    for _, u_rat in trakt_profiles:
        for tt, r10 in u_rat.items():
            trakt_counts[tt] += 1
            trakt_sums[tt] += r10 / 2.0

    added_recent = 0
    for tt, cnt in trakt_counts.items():
        if tt not in movies_dict and cnt >= 8 and tt in trakt_meta:
            tit, yr = trakt_meta[tt]
            if (yr or 0) >= 2023:
                movies_dict[tt] = {
                    "tt": tt,
                    "t": tit,
                    "y": yr,
                    "n": cnt * 15,  # peso equivalente per prior bayesiano
                    "a": round(trakt_sums[tt] / cnt, 4),
                }
                added_recent += 1
    print(f"   • Nuove uscite 2023-2026 aggiunte al pool da Trakt: {added_recent}")

    # Indicizza film 0..N-1 per compattezza estrema
    movie_list = sorted(movies_dict.values(), key=lambda x: x["n"], reverse=True)
    tt_to_idx = {m["tt"]: i for i, m in enumerate(movie_list)}

    users_packed = []
    for uid, pairs in ml_user_ratings.items():
        idxs = []
        vals = []
        for tt, r10 in pairs:
            if tt in tt_to_idx:
                idxs.append(tt_to_idx[tt])
                vals.append(r10)
        if len(idxs) >= 40:
            users_packed.append({"src": "ml", "i": idxs, "v": vals})

    trakt_slugs = []
    for slug, u_rat in trakt_profiles:
        idxs = []
        vals = []
        for tt, r10 in u_rat.items():
            if tt in tt_to_idx:
                idxs.append(tt_to_idx[tt])
                vals.append(int(round(r10)))
        if len(idxs) >= 30:
            users_packed.append({"src": f"trakt:{slug}", "i": idxs, "v": vals})
            trakt_slugs.append(slug)

    payload = {
        "version": 1,
        "updated_at": time.strftime("%Y-%m-%d"),
        "trakt_slugs": trakt_slugs,
        "movies": movie_list,
        "users": users_packed,
    }
    with gzip.open(MATRIX_PATH, "wt", encoding="utf-8") as gz:
        json.dump(payload, gz, ensure_ascii=False, separators=(",", ":"))

    sz_mb = os.path.getsize(MATRIX_PATH) / (1024 * 1024)
    print(f"✅ [4/4] Matrice salvata in {MATRIX_PATH} ({sz_mb:.2f} MB, {len(movie_list)} film, {len(users_packed)} cinefili) in {time.time() - t0:.1f}s!")
    return payload


def load_taste_matrix():
    if not os.path.exists(MATRIX_PATH):
        return None
    with gzip.open(MATRIX_PATH, "rt", encoding="utf-8") as gz:
        return json.load(gz)


def refresh_weekly_trakt_pool(db_data, headers, max_new_users=20):
    """
    Aggiornamento incrementale settimanale (100% autonomo su GitHub Actions):
    pesca nuovi cinefili attivi dai film recenti (2025-2027+) del Vault e aggiorna `taste_matrix.json.gz`
    così anche i film usciti nei prossimi mesi entrano automaticamente nel motore MovieLens/Criticker!
    """
    mat = load_taste_matrix()
    if not mat:
        return False

    recent_vault_imdbs = [
        it["imdb_id"]
        for it in db_data.get("items", {}).values()
        if it.get("imdb_id") and isinstance(it.get("year"), int) and it["year"] >= 2025
    ][:35]
    seed_pool = list(dict.fromkeys(recent_vault_imdbs + SEED_RECENT_IMDBS))[:40]
    existing_slugs = set(mat.get("trakt_slugs") or [])

    new_profiles, new_meta = harvest_trakt_cinephiles(
        seed_pool, headers, max_users=max_new_users, existing_slugs=existing_slugs
    )
    if not new_profiles:
        return False

    movie_list = mat["movies"]
    tt_to_idx = {m["tt"]: i for i, m in enumerate(movie_list)}

    # Eventuali nuovissimi film votati da più cinefili
    counts = defaultdict(int)
    sums = defaultdict(float)
    for _, u_rat in new_profiles:
        for tt, r10 in u_rat.items():
            counts[tt] += 1
            sums[tt] += r10 / 2.0

    for tt, cnt in counts.items():
        if tt not in tt_to_idx and cnt >= 4 and tt in new_meta:
            tit, yr = new_meta[tt]
            if (yr or 0) >= 2025:
                tt_to_idx[tt] = len(movie_list)
                movie_list.append({"tt": tt, "t": tit, "y": yr, "n": cnt * 15, "a": round(sums[tt] / cnt, 4)})

    for slug, u_rat in new_profiles:
        idxs = [tt_to_idx[tt] for tt in u_rat if tt in tt_to_idx]
        vals = [int(round(u_rat[tt])) for tt in u_rat if tt in tt_to_idx]
        if len(idxs) >= 25:
            mat["users"].append({"src": f"trakt:{slug}", "i": idxs, "v": vals})
            mat.setdefault("trakt_slugs", []).append(slug)

    # Mantieni un tetto pulito di ~350 utenti Trakt (rotazione FIFO dei più vecchi oltre 350)
    trakt_u = [u for u in mat["users"] if str(u.get("src", "")).startswith("trakt:")]
    ml_u = [u for u in mat["users"] if not str(u.get("src", "")).startswith("trakt:")]
    if len(trakt_u) > 350:
        trakt_u = trakt_u[-350:]
        mat["trakt_slugs"] = [u["src"].split(":", 1)[1] for u in trakt_u]
    mat["users"] = ml_u + trakt_u
    mat["updated_at"] = time.strftime("%Y-%m-%d")

    with gzip.open(MATRIX_PATH, "wt", encoding="utf-8") as gz:
        json.dump(mat, gz, ensure_ascii=False, separators=(",", ":"))
    print(f"  • {'Pool Cinefili 2026+':20s}: +{len(new_profiles)} nuovi profili Trakt integrati nella matrice")
    return True


def compute_personal_scores(ratings_imdb, mat=None):
    """
    Dato il dizionario `{imdb_id: voto_1_10}` di Momo su Trakt, calcola in ~1s
    per ogni film nella matrice:
      - `psi`: Criticker Probable Score (1..100)
      - `ml`: MovieLens Personalized Stars (0.50..5.00)
      - `meta`: metadati base {"tt", "t", "y", "n", "a"}
    """
    if mat is None:
        mat = load_taste_matrix()
    if not mat or not ratings_imdb:
        return {}

    movies = mat["movies"]
    tt_to_idx = {m["tt"]: i for i, m in enumerate(movies)}

    momo_vec = {tt_to_idx[tt]: float(r) for tt, r in ratings_imdb.items() if tt in tt_to_idx}
    if len(momo_vec) < 5:
        return {}

    m_vals = list(momo_vec.values())
    m_mean = sum(m_vals) / len(m_vals)
    m_std = math.sqrt(sum((v - m_mean) ** 2 for v in m_vals) / len(m_vals))
    m_std = max(m_std, 1.0)
    momo_z = {idx: (val - m_mean) / m_std for idx, val in momo_vec.items()}

    num_movies = len(movies)
    w_z_sum = [0.0] * num_movies
    w_abs_sum = [0.0] * num_movies
    twin_count = [0] * num_movies

    matched_twins = 0
    for u in mat["users"]:
        idxs = u["i"]
        vals = u["v"]
        n_u = len(vals)
        if n_u < 20:
            continue
        # Verifica rapido overlap con Momo
        ov_m = []
        ov_u = []
        for idx, v in zip(idxs, vals):
            if idx in momo_z:
                ov_m.append(momo_z[idx])
                ov_u.append(v)
        k_ov = len(ov_m)
        if k_ov < 8:
            continue

        u_mean = sum(vals) / n_u
        u_var = sum((v - u_mean) ** 2 for v in vals) / n_u
        u_std = max(math.sqrt(u_var), 1.0)

        ov_u_z = [(v - u_mean) / u_std for v in ov_u]
        num = sum(a * b for a, b in zip(ov_m, ov_u_z))
        den_m = math.sqrt(sum(a * a for a in ov_m))
        den_u = math.sqrt(sum(b * b for b in ov_u_z))
        if den_m < 1e-6 or den_u < 1e-6:
            continue
        corr = num / (den_m * den_u)
        tci = corr * (k_ov / (k_ov + 14.0))

        # Sosia positivi (TCI > 0.08) + penalizzazione anti-sosia (TCI < -0.10, es. fan sfegatati di film stroncati da Momo!)
        if tci > 0.08:
            w = (tci ** 2) * 1.5
            matched_twins += 1
            is_pos_twin = True
        elif tci < -0.10:
            w = -((tci ** 2) * 0.65)
            is_pos_twin = False
        else:
            continue

        abs_w = abs(w)
        inv_std = 1.0 / u_std
        for idx, v in zip(idxs, vals):
            uz = (v - u_mean) * inv_std
            w_z_sum[idx] += w * uz
            w_abs_sum[idx] += abs_w
            if is_pos_twin:
                twin_count[idx] += 1

    # Profilo Tag Genome Personale di Momo (64 componenti SVD dai 1.128 tag ufficiali MovieLens!)
    n_dim = 64
    momo_g_vec = [0.0] * n_dim
    momo_g_weight = 0.0
    for idx, zm in momo_z.items():
        g_q = movies[idx].get("g")
        if g_q and len(g_q) == n_dim:
            w_m = abs(zm)
            momo_g_weight += w_m
            for d_i in range(n_dim):
                momo_g_vec[d_i] += zm * (g_q[d_i] / 127.0)

    has_genome_profile = momo_g_weight > 1.5
    genome_z_by_idx = {}
    if has_genome_profile:
        g_norm_momo = math.sqrt(sum(x * x for x in momo_g_vec)) + 1e-6
        momo_g_unit = [x / g_norm_momo for x in momo_g_vec]
        raw_g_scores = {}
        for idx, m in enumerate(movies):
            g_q = m.get("g")
            if g_q and len(g_q) == n_dim:
                dot_g = sum(momo_g_unit[d_i] * (g_q[d_i] / 127.0) for d_i in range(n_dim))
                raw_g_scores[idx] = dot_g
        if len(raw_g_scores) > 50:
            gv = list(raw_g_scores.values())
            g_mu = sum(gv) / len(gv)
            g_sd = max(math.sqrt(sum((x - g_mu) ** 2 for x in gv) / len(gv)), 1e-4)
            genome_z_by_idx = {idx: (val - g_mu) / g_sd for idx, val in raw_g_scores.items()}

    results = {}
    for idx, m in enumerate(movies):
        has_collab = twin_count[idx] >= 10 and w_abs_sum[idx] >= 0.25
        has_g = idx in genome_z_by_idx
        if not has_collab and not has_g:
            continue

        z_collab = (w_z_sum[idx] / (w_abs_sum[idx] + 0.55)) if has_collab else 0.0
        z_genome = genome_z_by_idx.get(idx, z_collab)

        # Prior bayesiano di qualità MovieLens (centrato su 3.25 stelle)
        cnt = m["n"]
        avg5 = m["a"]
        bayes_ml = (cnt * avg5 + 100.0 * 3.20) / (cnt + 100.0)
        z_prior = (bayes_ml - 3.25) / 0.42

        # 1. MovieLens Personal Stars (0.50 .. 5.00): guidato all'85% dal modello TAG GENOME (1.128 tag)!
        z_ml_combined = (0.85 * z_genome + 0.15 * z_collab) if has_g else z_collab
        ml_pred = round(max(0.5, min(5.0, bayes_ml + 0.46 * z_ml_combined)), 2)

        # 2. Criticker Probable Score PSI (1 .. 100): guidato dai Taste Twins umani (TCI)
        if has_collab:
            psi_raw = 61.5 + 13.5 * (0.78 * z_collab + 0.22 * z_prior)
            psi_pred = int(round(max(1.0, min(99.0, psi_raw))))
        else:
            psi_pred = 0

        results[m["tt"]] = {
            "psi": psi_pred,
            "ml": ml_pred,
            "z_personal": round(z_ml_combined, 3),
            "twins": twin_count[idx],
            "meta": m,
        }

    return results


ALGO_CREATORS = {"MovieLens", "Criticker"}
SKIP_IMDB_QIDS = {"tvEpisode", "short", "tvShort", "videoGame", "musicVideo", "podcastSeries", "podcastEpisode"}


def update_prewatch_forecasts(db_data, scores, ratings_imdb, now=None):
    """Salva l'ultima stima indipendente dal voto, anche sotto le soglie dei badge.

    Lo storico unito di Trakt blocca entrambe le stime già alla prima visione,
    anche se il voto arriva in un sync successivo. Nessun backfill sui visti.
    """
    if not scores:
        return 0
    locked = set(db_data.get("watched_imdb", ())) | set(db_data.get("ratings_imdb", {})) | set(ratings_imdb)
    forecasts = db_data.setdefault("prewatch_imdb", {})
    timestamp = int(time.time() if now is None else now)
    updated = 0
    for item in db_data["items"].values():
        tt = item.get("imdb_id")
        if not tt or tt in locked or item.get("category", "movie") != "movie":
            continue
        score = scores.get(tt)
        if not score:
            continue
        ml = score["ml"]
        psi = score["psi"] or None  # 0 indica che mancano abbastanza sosia di gusto.
        old = forecasts.get(tt)
        if old and old["ml"] == ml and old["psi"] == psi:
            continue
        forecasts[tt] = {"at": timestamp, "ml": ml, "psi": psi}
        updated += 1
    return updated


def _fetch_imdb_quick_card(tt, fallback_title, fallback_year):
    """
    Recupera in ~40ms dal CDN ufficiale IMDb tipo opera, titolo, anno, cast e poster HD.
    Restituisce None se e' un corto, episodio singolo o videogioco.
    """
    orig_t = fallback_title
    it_t = fallback_title
    yr = fallback_year
    cast = ""
    poster_url = ""
    cat_out = "movie"

    try:
        r = requests.get(
            f"https://v3.sg.media-imdb.com/suggestion/x/{tt}.json",
            headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "it-IT,it;q=0.9,en;q=0.8"},
            timeout=8,
        )
        if r.status_code == 200:
            d_list = r.json().get("d") or []
            hit = next((x for x in d_list if x.get("id") == tt), None)
            if hit:
                qid = hit.get("qid") or ""
                if qid in SKIP_IMDB_QIDS:
                    return None
                if qid in ("tvSeries", "tvMiniSeries"):
                    cat_out = "show"
                orig_t = (hit.get("l") or fallback_title or "").strip()
                it_t = orig_t
                yr = hit.get("y") or yr
                cast = (hit.get("s") or "").strip()
                img = (hit.get("i") or {}).get("imageUrl") or ""
                if img:
                    poster_url = re.sub(r"\._V1_.*\.jpg$", "._V1_UX400_.jpg", img)
    except Exception:
        pass

    if not it_t:
        return None
    runtime = None
    genres = []
    try:
        r_tk = requests.get(
            f"https://api.trakt.tv/{'shows' if cat_out == 'show' else 'movies'}/{tt}?extended=full",
            headers={"trakt-api-version": "2", "trakt-api-key": cd.DEFAULT_TRAKT_CLIENT_ID},
            timeout=6,
        )
        if r_tk.status_code == 200:
            tkj = r_tk.json()
            if isinstance(tkj.get("runtime"), int) and 15 <= tkj["runtime"] <= 600:
                runtime = tkj["runtime"]
            if tkj.get("genres"):
                genres = [g.title() for g in tkj["genres"][:3]]
    except Exception:
        pass

    slug = "shows" if cat_out == "show" else "movies"
    out_card = {
        "id": f"{cat_out}:{it_t.lower()}:{tt}",
        "imdb_id": tt,
        "category": cat_out,
        "media_type": cat_out,
        "it_title": it_t,
        "orig_title": orig_t,
        "year": yr,
        "cast": cast,
        "poster_url": poster_url,
        "ch_flatrate": [],
        "it_flatrate": [],
        "no_flatrate": [],
        "external_url": f"https://app.trakt.tv/{slug}/{tt}",
        "recommendations": [],
    }
    if runtime:
        out_card["runtime"] = runtime
    if genres:
        out_card["genres"] = genres
    return out_card


def _make_algo_recs(tt, title, psi, ml):
    recs = []
    if psi >= 70:
        recs.append(
            {
                "creator": "Criticker",
                "video_id": f"criticker_{tt}",
                "video_title": f"Criticker PSI {psi}/100",
                "timestamp": f"PSI {psi}",
                "seconds": 0,
                "external_rec_url": f"https://www.criticker.com/?st=movies&h={tt}",
            }
        )
    if ml >= 3.50:
        recs.append(
            {
                "creator": "MovieLens",
                "video_id": f"movielens_{tt}",
                "video_title": f"MovieLens {ml:.1f}★",
                "timestamp": f"{ml:.1f}★",
                "seconds": 0,
                "external_rec_url": f"https://movielens.org/movies?q={urllib.parse.quote(title)}",
            }
        )
    return recs


def add_missing_watched_cards(items, watched):
    """Lo storico include anche titoli che nessuna fonte ha consigliato."""
    missing = sorted(watched - {it.get("imdb_id") for it in items.values()})
    if not missing:
        return
    with ThreadPoolExecutor(max_workers=4) as pool:
        for card in pool.map(lambda tt: _fetch_imdb_quick_card(tt, "", None), missing):
            if card:
                items[card["id"]] = card


def sync_personal_recommendations_to_db(db_data, ratings_imdb, max_new_jw=220):
    """
    Ricalcola i punteggi personali MovieLens (>= 3.5★) e Criticker (PSI >= 70) sui voti Trakt di Momo:
    - Aggiorna i badge su tutti i film gia' nel Vault
    - Rimuove i film solo-algoritmo scesi sotto soglia, tranne quelli già visti
    - Arricchisce e inserisce nel Vault tutti i nuovi film sopra soglia (con IMDb + Wikidata registi + JustWatch CH)
    """
    items = db_data["items"]
    watched = set(db_data.get("watched_imdb", []))
    add_missing_watched_cards(items, watched)
    scores = compute_personal_scores(ratings_imdb)
    if not scores:
        return 0, 0

    non_feature = set(db_data.get("non_feature_imdbs") or [])

    # 1. Rimuovi vecchie raccomandazioni algoritmiche per ricalcolarle da zero sui voti aggiornati
    ejected = 0
    by_imdb = {}
    for k in list(items.keys()):
        it = items[k]
        human_recs = [r for r in it.get("recommendations", []) if r.get("creator") not in ALGO_CREATORS]
        tt = it.get("imdb_id")
        sc = scores.get(tt) if tt else None
        algo_recs = _make_algo_recs(tt, it.get("orig_title") or it.get("it_title") or "", sc["psi"], sc["ml"]) if sc else []

        if not human_recs and not algo_recs and tt not in watched:
            del items[k]
            ejected += 1
            continue

        it["recommendations"] = human_recs + algo_recs
        if sc:
            it["personal_score"] = round(sc["psi"] + sc["ml"] * 10.0, 1)
        else:
            it.pop("personal_score", None)
        if tt:
            by_imdb[tt] = k

    # 2. Trova tutti i nuovi film fuori-critici sopra soglia (ML >= 3.50 o Criticker PSI >= 70)
    to_add = []
    for tt, sc in scores.items():
        if tt in by_imdb or tt in non_feature:
            continue
        if sc["ml"] >= 3.50 or sc["psi"] >= 70:
            to_add.append((sc["psi"] + sc["ml"] * 15.0, tt, sc))

    to_add.sort(reverse=True)
    added_count = 0

    if to_add:
        print(f"  • {'ML + Criticker':20s}: arricchisco {len(to_add)} nuove scoperte personali (>=3.5★ / >=70 PSI)...")

        def _enrich_cand(tup):
            _, tt, sc = tup
            m = sc["meta"]
            card = _fetch_imdb_quick_card(tt, m["t"], m["y"])
            return tt, sc, card

        new_cards = []
        with ThreadPoolExecutor(max_workers=16) as pool:
            for tt, sc, card in pool.map(_enrich_cand, to_add):
                if card is None:
                    non_feature.add(tt)
                    continue
                card["recommendations"] = _make_algo_recs(tt, card["orig_title"] or card["it_title"], sc["psi"], sc["ml"])
                card["personal_score"] = round(sc["psi"] + sc["ml"] * 10.0, 1)
                items[card["id"]] = card
                new_cards.append(card)
                added_count += 1

        # Controlla subito JustWatch CH per i top max_new_jw nuovi film (gli altri entrano nella rotazione giornaliera)
        jw_checked = db_data.setdefault("jw_checked", {})
        today_s = time.strftime("%Y-%m-%d")
        jw_targets = new_cards[:max_new_jw]
        if jw_targets:
            def _jw_one(c):
                time.sleep(0.2)
                ch_f, it_f, no_f, ok, jw_id = cd.fetch_justwatch_offers(
                    c["imdb_id"],
                    c["orig_title"] or c["it_title"],
                    return_id=True,
                    year=c.get("year") if isinstance(c.get("year"), int) else None,
                    category=c.get("category") or "movie",
                    alt_title=c.get("it_title") or "",
                )
                return c["id"], c["imdb_id"], ch_f, it_f, no_f, ok, jw_id

            with ThreadPoolExecutor(max_workers=2) as pool:
                for cid, ctt, ch_f, it_f, no_f, ok, jw_id in pool.map(_jw_one, jw_targets):
                    jw_checked[ctt] = today_s
                    if ok and cid in items:
                        items[cid]["ch_flatrate"] = ch_f
                        items[cid]["it_flatrate"] = it_f
                        items[cid]["no_flatrate"] = no_f
                        if jw_id:
                            items[cid]["jw_id"] = jw_id

        # Arricchisci i registi via Wikidata SPARQL per il filtro registi (nascosti in home!)
        try:
            cd.enrich_directors_via_wikidata_sparql(items)
        except Exception:
            pass

    db_data["non_feature_imdbs"] = sorted(non_feature)
    update_prewatch_forecasts(db_data, scores, ratings_imdb)
    populate_similar_items_in_db(db_data, mat=None, force_all=False, top_k=10)
    print(f"  • {'Bilancio Personale':20s}: +{added_count} nuovi titoli entrati, -{ejected} usciti sotto soglia")
    return added_count, ejected


def augment_matrix_with_tv_shows():
    """
    Integra i voti sulle Serie TV (/ratings/shows) per tutti i cinefili Trakt già presenti
    in `taste_matrix.json.gz`, abilitando Criticker PSI >= 70 e MovieLens >= 3.5★ su tutte le Serie TV.
    """
    mat = load_taste_matrix()
    if not mat:
        return
    pub_hdrs = {
        "Content-Type": "application/json",
        "trakt-api-version": "2",
        "trakt-api-key": cd.DEFAULT_TRAKT_CLIENT_ID,
    }
    trakt_users = [u for u in mat["users"] if str(u.get("src", "")).startswith("trakt:")]
    slugs = [u["src"].split(":", 1)[1] for u in trakt_users]

    def _fetch_shows(slug):
        s_rat = {}
        s_meta = []
        for pg in (1, 2):
            try:
                r = requests.get(
                    f"https://api.trakt.tv/users/{slug}/ratings/shows",
                    params={"page": pg, "limit": 250},
                    headers=pub_hdrs,
                    timeout=12,
                )
                if r.status_code != 200:
                    break
                rows = r.json()
                if not rows:
                    break
                for x in rows:
                    sh = x.get("show") or {}
                    tt = (sh.get("ids") or {}).get("imdb")
                    rt = x.get("rating")
                    if tt and isinstance(rt, (int, float)):
                        s_rat[tt] = int(round(float(rt)))
                        s_meta.append((tt, sh.get("title") or "", sh.get("year")))
                if len(rows) < 250:
                    break
            except Exception:
                break
        return slug, s_rat, s_meta

    show_counts = defaultdict(int)
    show_sums = defaultdict(float)
    show_meta = {}
    by_slug = {}

    with ThreadPoolExecutor(max_workers=10) as pool:
        for slug, s_rat, s_m in pool.map(_fetch_shows, slugs):
            if not s_rat:
                continue
            by_slug[slug] = s_rat
            for tt, r10 in s_rat.items():
                show_counts[tt] += 1
                show_sums[tt] += r10 / 2.0
            for tt, tit, yr in s_m:
                if tt not in show_meta and tit:
                    show_meta[tt] = (tit, yr)

    movie_list = mat["movies"]
    tt_to_idx = {m["tt"]: i for i, m in enumerate(movie_list)}
    added_shows = 0
    for tt, cnt in show_counts.items():
        if tt not in tt_to_idx and cnt >= 6 and tt in show_meta:
            tit, yr = show_meta[tt]
            tt_to_idx[tt] = len(movie_list)
            movie_list.append({"tt": tt, "t": tit, "y": yr, "n": cnt * 15, "a": round(show_sums[tt] / cnt, 4)})
            added_shows += 1

    for u in trakt_users:
        slug = u["src"].split(":", 1)[1]
        s_rat = by_slug.get(slug)
        if not s_rat:
            continue
        existing_i = set(u["i"])
        for tt, r10 in s_rat.items():
            if tt in tt_to_idx and tt_to_idx[tt] not in existing_i:
                u["i"].append(tt_to_idx[tt])
                u["v"].append(r10)

    with gzip.open(MATRIX_PATH, "wt", encoding="utf-8") as gz:
        json.dump(mat, gz, ensure_ascii=False, separators=(",", ":"))
    print(f"✅ Serie TV integrate in taste_matrix.json.gz: +{added_shows} serie qualificate da {len(by_slug)} profili!")


def populate_similar_items_in_db(db_data, mat=None, force_all=False, top_k=10):
    """
    Calcola per ogni film/serie nel Vault i `top_k` titoli più simili già presenti nel Vault:
    1. DNA Collaborativo MovieLens + Criticker (coseno centrato sui voti dei cinefili con shrinkage)
    2. Fallback metadati (stesso regista, rubrica tematica, consenso critici, epoca) per rarità underground.
    """
    items = db_data["items"]
    by_tt = {it.get("imdb_id"): it for it in items.values() if it.get("imdb_id")}
    missing_targets = [
        tt for tt, it in by_tt.items() if force_all or not it.get("sim_imdbs")
    ]
    if not missing_targets:
        return

    if mat is None:
        mat = load_taste_matrix()

    # 1. Calcolo collaborativo sui film presenti in taste_matrix
    if mat:
        movies = mat["movies"]
        vault_mat_pairs = [
            (m_idx, m["tt"], by_tt[m["tt"]].get("category") or "movie")
            for m_idx, m in enumerate(movies)
            if m["tt"] in by_tt
        ]
        global_to_local = {m_idx: loc for loc, (m_idx, _, _) in enumerate(vault_mat_pairs)}
        local_tt = [tt for _, tt, _ in vault_mat_pairs]
        local_cat = [cat for _, _, cat in vault_mat_pairs]
        n_loc = len(vault_mat_pairs)

        target_local_set = {
            global_to_local[m_idx]
            for m_idx, tt, _ in vault_mat_pairs
            if tt in set(missing_targets)
        }

        if target_local_set and n_loc > 10:
            try:
                import numpy as np

                n_users = len(mat["users"])
                # Matrice sparsificata densa (n_loc x n_users) in float32 (~50 MB RAM, calcolo in < 1.5s!)
                Z = np.zeros((n_loc, n_users), dtype=np.float32)
                C = np.zeros((n_loc, n_users), dtype=np.float32)
                for u_idx, u in enumerate(mat["users"]):
                    vals = u["v"]
                    if len(vals) < 15:
                        continue
                    mu = sum(vals) / len(vals)
                    sd = max(math.sqrt(sum((v - mu) ** 2 for v in vals) / len(vals)), 1.0)
                    inv_sd = 1.0 / sd
                    for g_i, v in zip(u["i"], vals):
                        loc_i = global_to_local.get(g_i)
                        if loc_i is not None:
                            Z[loc_i, u_idx] = (v - mu) * inv_sd
                            C[loc_i, u_idx] = 1.0

                P = np.maximum(Z, 0.0)
                C_pos = (P > 0.05).astype(np.float32)
                norms = np.sqrt(np.sum(P * P, axis=1)) + 2.8
                P_norm = P / norms[:, None]

                # Matrice Tag Genome 64D normalizzata (modello MovieLens Tag Genome!)
                G64 = np.zeros((n_loc, 64), dtype=np.float32)
                has_g64 = np.zeros(n_loc, dtype=bool)
                for loc_i, (m_idx, _, _) in enumerate(vault_mat_pairs):
                    gq = movies[m_idx].get("g")
                    if gq and len(gq) == 64:
                        vec = np.array(gq, dtype=np.float32) / 127.0
                        nrm = np.linalg.norm(vec)
                        if nrm > 1e-5:
                            G64[loc_i] = vec / nrm
                            has_g64[loc_i] = True

                dir_sets = [set(cd.infer_item_metadata_for_ui(by_tt[tt])[0]) for tt in local_tt]

                target_indices = sorted(target_local_set)
                for b_start in range(0, len(target_indices), 1000):
                    b_idxs = target_indices[b_start : b_start + 1000]
                    collab_sims = P_norm[b_idxs] @ P_norm.T
                    co_counts = C_pos[b_idxs] @ C_pos.T
                    collab_sims[co_counts < 4] = 0.0

                    genome_sims = G64[b_idxs] @ G64.T

                    for row_pos, loc_i in enumerate(b_idxs):
                        if has_g64[loc_i]:
                            # 80% Tag Genome DNA + 20% cinefili positivi!
                            row_sim = np.where(
                                has_g64,
                                0.80 * genome_sims[row_pos] + 0.20 * collab_sims[row_pos],
                                collab_sims[row_pos] * 0.75,
                            )
                        else:
                            row_sim = collab_sims[row_pos]
                            row_sim[co_counts[row_pos] < 4] = -1.0

                        my_dirs = dir_sets[loc_i]
                        if my_dirs:
                            for cj, c_dirs in enumerate(dir_sets):
                                if my_dirs & c_dirs and row_sim[cj] > 0.05:
                                    row_sim[cj] += 0.08
                        row_sim[loc_i] = -2.0
                        my_cat = local_cat[loc_i]
                        top_cand = np.argpartition(row_sim, -40)[-40:]
                        top_cand = top_cand[np.argsort(row_sim[top_cand])[::-1]]
                        picked = []
                        for cj in top_cand:
                            if row_sim[cj] <= 0.04:
                                break
                            if local_cat[cj] == my_cat:
                                picked.append(local_tt[cj])
                                if len(picked) >= top_k:
                                    break
                        if picked:
                            by_tt[local_tt[loc_i]]["sim_imdbs"] = picked
            except ImportError:
                # Fallback puro Python per i pochi nuovi film giornalieri su GitHub Actions (zero numpy!)
                item_vecs = defaultdict(dict)
                for u_idx, u in enumerate(mat["users"]):
                    vals = u["v"]
                    if len(vals) < 15:
                        continue
                    mu = sum(vals) / len(vals)
                    sd = max(math.sqrt(sum((v - mu) ** 2 for v in vals) / len(vals)), 1.0)
                    inv_sd = 1.0 / sd
                    for g_i, v in zip(u["i"], vals):
                        loc_i = global_to_local.get(g_i)
                        if loc_i is not None:
                            pz = (v - mu) * inv_sd
                            if pz > 0.05:
                                item_vecs[loc_i][u_idx] = pz

                item_norms = {
                    loc_i: math.sqrt(sum(z * z for z in vec.values())) + 2.8
                    for loc_i, vec in item_vecs.items()
                }
                for loc_i in target_local_set:
                    v_i = item_vecs.get(loc_i)
                    if not v_i:
                        continue
                    n_i = item_norms[loc_i]
                    my_cat = local_cat[loc_i]
                    scored = []
                    for loc_j, v_j in item_vecs.items():
                        if loc_j == loc_i or local_cat[loc_j] != my_cat:
                            continue
                        common_u = set(v_i.keys()) & set(v_j.keys())
                        if len(common_u) < 4:
                            continue
                        dot = sum(v_i[u] * v_j[u] for u in common_u)
                        sim = dot / (n_i * item_norms[loc_j])
                        if sim > 0.02:
                            scored.append((sim, local_tt[loc_j]))
                    scored.sort(reverse=True)
                    if scored:
                        by_tt[local_tt[loc_i]]["sim_imdbs"] = [tt for _, tt in scored[:top_k]]

    # 2. Fallback metadati (regista + critici + epoca) per opere di nicchia fuori da taste_matrix
    still_missing = [tt for tt in missing_targets if not by_tt[tt].get("sim_imdbs")]
    if still_missing:
        by_dir = defaultdict(list)
        by_cr = defaultdict(list)
        meta_cache = {}
        for tt, it in by_tt.items():
            dirs, rubs = cd.infer_item_metadata_for_ui(it)
            crs = {r.get("creator") for r in it.get("recommendations", []) if r.get("creator")}
            yr = it.get("year") if isinstance(it.get("year"), int) else 0
            cat = it.get("category") or "movie"
            meta_cache[tt] = (cat, set(dirs), set(rubs), crs, yr)
            for d in dirs:
                by_dir[(cat, d)].append(tt)
            for c in crs:
                by_cr[(cat, c)].append(tt)

        for tt in still_missing:
            cat, dirs, rubs, crs, yr = meta_cache[tt]
            cand_pool = set()
            for d in dirs:
                cand_pool.update(by_dir[(cat, d)])
            if len(cand_pool) < 30:
                for c in crs:
                    cand_pool.update(by_cr[(cat, c)][:150])
            cand_pool.discard(tt)

            scored_fb = []
            for c_tt in cand_pool:
                c_cat, c_dirs, c_rubs, c_crs, c_yr = meta_cache[c_tt]
                if c_cat != cat:
                    continue
                sc = 0.0
                if dirs & c_dirs:
                    sc += 6.0
                sc += len(rubs & c_rubs) * 2.5
                sc += len(crs & c_crs) * 1.5
                if yr and c_yr and abs(yr - c_yr) <= 8:
                    sc += 1.0
                if sc > 0:
                    scored_fb.append((sc, len(c_crs), c_tt))
            scored_fb.sort(reverse=True)
            by_tt[tt]["sim_imdbs"] = [x[2] for x in scored_fb[:top_k]]


GENERIC_META_TAGS = {
    "good",
    "great",
    "great movie",
    "good movie",
    "classic",
    "entertaining",
    "boring",
    "bad",
    "overrated",
    "underrated",
    "imdb top 250",
    "oscar (best picture)",
    "oscar (best directing)",
    "oscar winner",
    "criterion",
    "dvd",
    "70mm",
    "watched",
    "to see",
    "own",
}


def inject_tag_genome_into_matrix(ml_latest_dir="/tmp/ml-latest", n_dim=64):
    """
    Legge i 18.472.128 punteggi ufficiali del MovieLens Tag Genome (1.128 tag su 16.376 film),
    applica la pesatura di specificità IDF (Vig, Sen & Riedl), comprime via SVD a 64 dimensioni
    dentro `taste_matrix.json.gz` e proietta per affinità positiva anche i film 2024-2026!
    Restituisce anche la matrice esatta 1128-D per calcolare i `🧬 Simili` con precisione assoluta.
    """
    import numpy as np

    t0 = time.time()
    mat = load_taste_matrix()
    if not mat:
        raise RuntimeError("taste_matrix.json.gz non trovata")

    tags = {}
    with open(os.path.join(ml_latest_dir, "genome-tags.csv"), encoding="utf-8") as f:
        for r in csv.DictReader(f):
            tags[int(r["tagId"])] = (r["tag"] or "").strip().lower()
    n_tags = max(tags.keys())

    mid_to_imdb = {}
    with open(os.path.join(ml_latest_dir, "links.csv"), encoding="utf-8") as f:
        for r in csv.DictReader(f):
            raw_tt = (r.get("imdbId") or "").strip()
            if raw_tt:
                mid_to_imdb[int(r["movieId"])] = f"tt{int(raw_tt):07d}"

    # Scansiona i movieId presenti in genome-scores.csv
    mids_order = []
    mid_to_row = {}
    with open(os.path.join(ml_latest_dir, "genome-scores.csv"), encoding="utf-8") as f:
        next(f)
        last_mid = -1
        for ln in f:
            p1 = ln.find(",")
            mid = int(ln[:p1])
            if mid != last_mid:
                if mid not in mid_to_row:
                    mid_to_row[mid] = len(mids_order)
                    mids_order.append(mid)
                last_mid = mid

    n_mov = len(mids_order)
    G = np.zeros((n_mov, n_tags), dtype=np.float32)
    with open(os.path.join(ml_latest_dir, "genome-scores.csv"), encoding="utf-8") as f:
        next(f)
        for ln in f:
            p1 = ln.find(",")
            p2 = ln.find(",", p1 + 1)
            mid = int(ln[:p1])
            tid = int(ln[p1 + 1 : p2]) - 1
            rel = float(ln[p2 + 1 :])
            G[mid_to_row[mid], tid] = rel

    print(f"🧬 Caricata matrice Tag Genome: {n_mov} film × {n_tags} tag in {time.time() - t0:.1f}s")

    # Pesatura specificità IDF (Vig, Sen & Riedl - GroupLens) + attenuazione tag generici/premi
    doc_freq = np.sum(G > 0.45, axis=0)
    idf = np.log((n_mov + 10.0) / (doc_freq + 10.0)).astype(np.float32)
    idf = np.clip(idf, 0.25, 4.0)
    for tid_1, t_name in tags.items():
        if t_name in GENERIC_META_TAGS:
            idf[tid_1 - 1] *= 0.25

    G_mean = np.mean(G, axis=0, keepdims=True)
    X = (G - G_mean) * idf[None, :]
    row_norms = np.linalg.norm(X, axis=1, keepdims=True) + 1e-6
    X_norm = X / row_norms

    # Decomposizione spettrale esatta su 1128x1128 per estrarre le top 64 componenti del Tag Genome
    cov = X_norm.T @ X_norm
    eigvals, eigvecs = np.linalg.eigh(cov)
    V_k = eigvecs[:, -n_dim:][:, ::-1]  # (1128, 64)
    E_k = X_norm @ V_k
    e_norms = np.linalg.norm(E_k, axis=1, keepdims=True) + 1e-6
    E_unit = E_k / e_norms

    tt_to_g64 = {}
    tt_to_row1128 = {}
    for row_i, mid in enumerate(mids_order):
        tt = mid_to_imdb.get(mid)
        if not tt:
            continue
        tt_to_row1128[tt] = row_i
        q_vec = [int(round(float(v) * 127.0)) for v in E_unit[row_i]]
        tt_to_g64[tt] = q_vec

    # Inietta `g` nei film di taste_matrix
    movies = mat["movies"]
    direct_hits = 0
    for m in movies:
        if m["tt"] in tt_to_g64:
            m["g"] = tt_to_g64[m["tt"]]
            direct_hits += 1

    # Proietta per affinità positiva anche i film 2024-2026 / serie senza Tag Genome diretto!
    n_m = len(movies)
    n_u = len(mat["users"])
    P = np.zeros((n_m, n_u), dtype=np.float32)
    for u_i, u in enumerate(mat["users"]):
        vals = u["v"]
        if len(vals) < 15:
            continue
        mu = sum(vals) / len(vals)
        sd = max(math.sqrt(sum((v - mu) ** 2 for v in vals) / len(vals)), 1.0)
        inv_sd = 1.0 / sd
        for g_i, v in zip(u["i"], vals):
            if g_i < n_m:
                pz = (v - mu) * inv_sd
                if pz > 0.10:
                    P[g_i, u_i] = pz
    P_norms = np.linalg.norm(P, axis=1, keepdims=True) + 2.5
    P_unit = P / P_norms

    known_mask = np.array([bool(m.get("g")) for m in movies], dtype=bool)
    known_idxs = np.where(known_mask)[0]
    missing_idxs = np.where(~known_mask)[0]

    K_G = np.array([movies[i]["g"] for i in known_idxs], dtype=np.float32) / 127.0
    P_known = P_unit[known_idxs]

    imputed_hits = 0
    for b_s in range(0, len(missing_idxs), 500):
        b_m = missing_idxs[b_s : b_s + 500]
        aff = P_unit[b_m] @ P_known.T  # (batch, n_known)
        # Tieni solo i top 15 vicini positivi per non diluire il segnale
        for r_pos, m_idx in enumerate(b_m):
            row_a = aff[r_pos]
            top15 = np.argpartition(row_a, -15)[-15:]
            pos15 = [j for j in top15 if row_a[j] > 0.06]
            if len(pos15) >= 4:
                w = row_a[pos15][:, None]
                imp_v = np.sum(w * K_G[pos15], axis=0)
                nrm = float(np.linalg.norm(imp_v))
                if nrm > 1e-5:
                    imp_unit = imp_v / nrm
                    movies[m_idx]["g"] = [int(round(float(x) * 127.0)) for x in imp_unit]
                    imputed_hits += 1

    with gzip.open(MATRIX_PATH, "wt", encoding="utf-8") as gz:
        json.dump(mat, gz, ensure_ascii=False, separators=(",", ":"))
    sz_mb = os.path.getsize(MATRIX_PATH) / (1024 * 1024)
    print(f"✅ Tag Genome iniettato in taste_matrix.json.gz ({sz_mb:.2f} MB): {direct_hits} diretti + {imputed_hits} proiettati 2024-2026!")
    return X_norm, tt_to_row1128
