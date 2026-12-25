# 🎬 Momo Vault — Cinema & Serie TV (`🇨🇭 CH` · `🇮🇹 IT` · `🇳🇴 NO`)

[![Daily Auto-Sync](https://github.com/MomoGabr/momo-vault/actions/workflows/auto_sync.yml/badge.svg)](https://github.com/MomoGabr/momo-vault/actions/workflows/auto_sync.yml)

### 🌐 👉 [**APRI LA WEB APP / PWA LIVE: https://momogabr.github.io/momo-vault/**](https://momogabr.github.io/momo-vault/) 👈
### 📄 👉 [**REGISTRO GIORNALIERO NUOVI VIDEO & RECENSIONI (`daily_updates.md`)**](daily_updates.md) 👈

---

## 🎟️ Scegliere un film

1. Scegli il paese e salva gli abbonamenti. **Stasera** propone fino a tre film non visti, con un link streaming nel paese e sui servizi selezionati. Alterna affinità, critica e scoperta, preferendo cast e registi diversi. Senza il filtro «I miei» considera tutte le piattaforme di quel paese.
2. Imposta una durata massima e l'atmosfera (stimata dai generi). L'orario di fine presuppone che inizi adesso. **Non stasera** esclude il film per 24 ore su questo dispositivo, solo da Stasera. Puoi ripristinarlo in qualsiasi momento.
3. Con **Sala al buio** scegli senza titolo né locandina. Rimangono durata, genere e piattaforma, più il paese di produzione quando disponibile su Trakt. Disattivala per rivelare gli stessi film.

**Per te** alterna, ogni 20 film da vedere, 12 posti per l'affinità personale, 5 per la critica e 3 per generi poco rappresentati nello storico. Se una lista si esaurisce, le altre riempiono i posti. La critica dà precedenza ai titoli consigliati da più persone ma senza una stima personale. Il filtro «2+ Critici» conta solo fonti umane distinte.

**Zero-bias**: sui non visti le schede e la ricerca libera nascondono regista e recensioni. I filtri avanzati per fonte e regista rimangono consultabili su scelta esplicita. Le recensioni si sbloccano dopo la visione su Trakt.

## 🎯 Dopo la visione

In **Film → Visti**, i film con un pronostico salvato compaiono per primi nell'ordine «Per te». Il confronto si sblocca quando arriva anche il voto Trakt. Le due stime personali sono riportate su 10: MovieLens × 2, Criticker PSI ÷ 10. Lo scarto sulla scheda è *voto − stima*: se è positivo il film è piaciuto più del previsto.

Il riepilogo calcola la media degli scarti **in valore assoluto** sui film filtrati, con un conteggio separato per ciascun modello. Sono valide anche le stime sotto le soglie dei consigli. Un PSI assente non vale zero. Il sync conserva l'ultima stima precedente alla prima visione o al voto rilevati; scarta le stime successive a eventi Trakt retrodatati. Non ricostruisce risultati per il vecchio storico. I badge «oggi» indicano ricalcoli, esclusi dal confronto.

## 🏛️ Fonti & motori personalizzati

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

## 🛠️ Prova locale

Con Python 3.11 e Node 22 (Node serve solo per i test):

```sh
python3 -m pip install -r requirements.txt
python3 daily_sync.py --offline
python3 -m unittest discover -s tests
node --test tests/*.test.js
```

`--offline` rigenera il sito e la copia trasportabile `cine_dashboard.html` dai dati locali. Salva in `cine_db.json` solo i pronostici nuovi o cambiati. Apri la copia HTML nel browser. Locandine, sinossi, paese di produzione e aggiornamenti live richiedono la rete. La PWA conserva le recensioni offline dopo la prima apertura dei visti.

## ⚡ Struttura del Repository

```text
momo-vault/
├── .github/workflows/
│   └── auto_sync.yml          # GitHub Action automatica (1x/giorno: 19:23 UTC + refresh settimanale pool cinefili)
├── docs/                      # Sito web / PWA servito da GitHub Pages (offline-ready con Service Worker)
│   ├── index.html             # Pagina generata da cine_dashboard.py
│   ├── catalog.js             # Catalogo generato per le schede e i filtri
│   ├── reviews.js             # Recensioni e pronostici generati, caricati su richiesta
│   ├── vault.js               # Lettura dei dati e caricamento dei dettagli
│   ├── discovery.js           # Ordinamento, selezione e confronto dei pronostici
│   ├── cinema.js              # Stasera, Sala al buio, riepilogo dei visti
│   ├── cinema.css             # Stili dei nuovi percorsi e layout mobile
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
