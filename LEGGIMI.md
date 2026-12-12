# Monitor Steam Market – Origins TCG (GitHub Actions)

Controlla ogni 15 minuti il market Steam di Origins Trading Card Game e scrive su Discord quando:
- esce una nuova inserzione **Grade 10 Enhanced** o **Grade 1**
- una di queste cambia prezzo (stessa carta rimessa in vendita a un altro prezzo)
- esce una nuova **Obliterate** (qualsiasi grade)
- (in fondo) una di queste viene venduta o ritirata

Non usa Claude né token: gira gratis su GitHub.

## Installazione (5 minuti)

1. Accedi a GitHub con il tuo account **personale** e crea un nuovo repository
   (https://github.com/new), ad esempio `origins-monitor`.
   - Mettilo **Public**: su repository pubblici i minuti di GitHub Actions sono illimitati e gratis.
     Su un privato i 2.000 minuti gratuiti al mese finirebbero in pochi giorni.
     Nel repo non c'è niente di riservato: il webhook va nei Secrets (punto 3), che non sono visibili.
2. Carica i file di questa cartella mantenendo la struttura:
   `monitor.py`, `state.json`, `LEGGIMI.md` e `.github/workflows/monitor.yml`.
   (Dal sito: "Add file" → "Upload files" e trascina tutto. Se la cartella `.github` non viene caricata
   perché nascosta, crea il file a mano: "Add file" → "Create new file", nome
   `.github/workflows/monitor.yml`, e incolla il contenuto.)
3. Vai in **Settings → Secrets and variables → Actions → New repository secret**:
   - Name: `DISCORD_WEBHOOK`
   - Secret: l'URL del webhook Discord
4. Vai in **Actions**, abilita i workflow se richiesto, apri "Steam Origins TCG monitor"
   e premi **Run workflow** per una prima prova. Dopo circa 10 minuti deve risultare verde.
   Da lì parte da solo ogni 15 minuti.

## Note
- Un giro dura circa 10 minuti: lo script va piano apposta per non farsi bloccare da Steam.
- I prezzi sono in USD, perché Steam senza login mostra i dollari.
- `state.json` è la memoria dell'ultimo giro e viene aggiornato a ogni giro. Non cancellarlo, altrimenti
  il giro successivo riparte da zero (riparte senza avvisi, come base).
- Se Steam blocca gli IP di GitHub, nella pagina Actions vedrai errori 429 o carte saltate. In quel caso
  si può alzare `DELAY` in `monitor.py`, oppure far girare lo script su un PC tuo con cron:
  `DISCORD_WEBHOOK=... python3 monitor.py`.
- Per fermarlo: Actions → workflow → "..." → Disable workflow.
