# 🎬 Momo Vault — Cinema & Serie TV (`🇨🇭 CH` · `🇮🇹 IT` · `🇳🇴 NO`)

[![Daily Auto-Sync](https://github.com/MomoGabr/momo-vault/actions/workflows/auto_sync.yml/badge.svg)](https://github.com/MomoGabr/momo-vault/actions/workflows/auto_sync.yml)

### 🌐 👉 [**APRI LA WEB APP / PWA LIVE: https://momogabr.github.io/momo-vault/**](https://momogabr.github.io/momo-vault/) 👈
### 📄 👉 [**REGISTRO GIORNALIERO NUOVI VIDEO & RECENSIONI (`daily_updates.md`)**](daily_updates.md) 👈

---

## 🏛️ Fonti & Motori Personalizzati del Vault (Zero-Bias sui Non Visti)

> **Scelta Zero-Bias**: finché un film/serie **non è segnato come visto su Trakt**, la scheda mostra solo locandina, titolo, anno, cast e piattaforme streaming (`CH`/`IT`/`NO`) — nascondendo sia il regista sia chi l'ha consigliato. Appena lo segni **Visto**, si sbloccano sotto la scheda tutti i video-recensione e i punteggi previsti!

| Fonte / Motore | Tipo | Regola di Selezione |
| :--- | :--- | :--- |
| 🎯 **Criticker (TCI / PSI)** | Motore Personalizzato | **Probable Score `>= 70/100`** ricalcolato sui tuoi voti Trakt tramite *Taste Compatibility Index* coi tuoi sosia di gusto |
| 🧠 **MovieLens 32M** | Motore Personalizzato | **Predizione personale `>= 3.5 ★ / 5`** ricalcolata sui tuoi voti Trakt (32 milioni di voti + cinefili attivi 2024–2026+) |
| 🔴 **Federico Frusciante** | Critico | Rubriche cult (*Classici*, *Imperdibili*, *In Oriente*, *Underground*, *Monografie*, *Meglio dell'Anno*, *Consigli del Mese* esclusi gli ultimi 3 sconsigli) + recensioni positive |
| 🔵 **Victorlaszlo88** | Critico | Classifiche *Top*, *ViConsiglio*, *CULT* + recensioni singole (*MovieBlog*, *FlashVic*) positive |
| 🩵 **Francesco Alò** | Critico | Classifiche e recensioni singole verificate da parlato finale e sentiment |
| 🟣 **Piero Scaruffi** | Critico | Solo film con voto **`>= 7.0/10`** (`scaruffi.com`) |
| 🟡 **Roger Ebert** | Critico | Solo film e serie con **`>= 3.0 ★ su 4`** (*1967–2026+*) + collezione *Great Movies* (`4/4 ★`) |
| 🟠 **Mr. Marra** | Critico | Rubriche *CULT* e recensioni positive |
| 🟢 **I Criticoni** | Critico | Rubriche *CULT*, *Criticoni Talk* e recensioni corali positive |

---

## ⚡ Struttura del Repository

```text
momo-vault/
├── .github/workflows/
│   └── auto_sync.yml          # GitHub Action automatica (1x/giorno: 19:23 UTC + refresh settimanale pool cinefili)
├── docs/                      # Sito web / PWA servito da GitHub Pages (offline-ready con Service Worker)
│   ├── index.html             # App completa (installabile su iPhone/Android/Mac)
│   ├── sw.js                  # Service Worker per apertura istantanea e uso offline
│   ├── daily_updates.html     # Tabella web del registro aggiornamenti giornalieri
│   ├── manifest.json          # Configurazione PWA
│   ├── icon-180.png           # Icona Apple Touch
│   └── icon-512.png           # Icona PWA HD
├── cine_db.json               # Database master (Film & Serie TV arricchiti con IMDb, Wikidata e JustWatch CH/IT/NO)
├── taste_matrix.json.gz       # Matrice distillata MovieLens 32M + profili cinefili recenti per ricalcolo voti
├── personal_recommender.py    # Motore personalizzato MovieLens (>=3.5★) & Criticker (PSI >=70) sui voti Trakt
├── daily_updates.md           # Registro tabellare dei nuovi video/recensioni con link sul testo e Streaming CH
├── daily_sync.py              # Sincronizzazione giornaliera (Critici + Ricalcolo Personale + Trakt + JustWatch)
├── cine_dashboard.py          # Motore di arricchimento e generatore UI/PWA zero-bias
├── multi_creator_scanner.py   # Analizzatore YouTube (trascrizioni parlate, capitoli, filtro anti-news)
└── requirements.txt           # Dipendenze Python per GitHub Actions
```
