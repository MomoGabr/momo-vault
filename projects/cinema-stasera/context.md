# Contesto

Base `699f852` (25 dicembre 2026): 10.114 film, 409 serie, 352 titoli visti, 185 voti. Fra i 9.779 film non visti, 3.729 non hanno una stima personale; 403 di questi hanno almeno due fonti umane. Il primo film senza punteggio era in posizione 5.446 nell'ordine iniziale senza filtri aggiuntivi.

La matrice e i voti salvati consentono di riprodurre esattamente i punteggi dei 6.050 film ancora da vedere con stima. Sono la base iniziale, senza sincronizzare account esterni. Conservare le regole di `projects/trakt-history` e i filtri volontari per fonte/regista.

## Prima build locale

- `prewatch_imdb` è l'unica aggiunta al database: 6.050 stime MovieLens e 5.512 PSI disponibili. Le date `at` sono secondi UTC. I confronti partono vuoti: nessuna stima retroattiva sui 185 voti esistenti.
- Modificare il generatore Python o i moduli `docs/vault.js`, `docs/discovery.js`, `docs/cinema.js`, `docs/cinema.css`. Rigenerare `docs/index.html`, `docs/catalog.js`, `docs/reviews.js` e la copia locale con `python3 daily_sync.py --offline`.
- Verificati il percorso «Stasera» con abbonamento e filtri, la modalità al buio, scarto e ripristino, la transizione visto → votato con Trakt simulato e la riapertura offline dopo il primo accesso ai visti. Test ripetibili e comandi nel README.
