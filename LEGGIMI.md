# Monitor Steam Market – Origins TCG (GitHub Actions)

Controlla ogni 30 minuti tutte le carte **Prestige** del market Steam di Origins Trading Card Game
e scrive su tre canali Discord. Prezzi in **USD** (Steam senza login mostra solo i dollari).

## I tre canali

| Secret GitHub | Canale | Cosa riceve |
|---|---|---|
| `DISCORD_WEBHOOK` | Avvisi | Solo le **nuove** inserzioni (o quelle **scese di prezzo**) che rientrano nelle soglie qui sotto |
| `DISCORD_WEBHOOK_TOP` | Recap top | Elenco di tutte le **Grade 10 Enhanced** e **Grade 1** in vendita, prezzo crescente |
| `DISCORD_WEBHOOK_LOW` | Recap low | Elenco di tutte le **Grade 1.5 – 2.5** in vendita, prezzo crescente |

Soglie del canale avvisi:
- Grade 1 sotto $100
- Prestige I, Grade 10 Enhanced sotto $20
- Prestige II, Grade 10 Enhanced sotto $60
- Prestige III, Grade 10 Enhanced sotto $100
- ogni nuova Prestige IV (qualsiasi grade e prezzo)
- Grade da 1.5 a 2.5 sotto $3

Nei recap: 🟢 nuova dall'ultimo recap · 🟡 prezzo cambiato (con il prezzo precedente) · ⚪ invariata ·
in fondo 🔴 tolte/vendute. Un recap viene inviato solo se nel suo elenco è cambiato qualcosa
(al primo giro viene inviato comunque, tutto ⚪). Un cambio di prezzo conta solo se supera il 3%:
sotto è l'effetto del cambio valuta (i venditori in euro vengono convertiti in dollari).

Per cambiare soglie o regole: funzione `alert_reasons` all'inizio di `monitor.py`.
Se un secret manca, quel canale semplicemente non riceve nulla.

## Installazione

1. Repository **pubblico** su GitHub (minuti Actions illimitati e gratuiti).
2. Carica `monitor.py`, `state.json`, `LEGGIMI.md` e `.github/workflows/monitor.yml`.
3. Settings → Secrets and variables → Actions → New repository secret: crea i tre secret sopra,
   ognuno con l'URL del webhook del canale Discord corrispondente.
4. Actions → "Steam Origins TCG monitor" → Run workflow per la prima prova.

## Note
- Un giro dura 10–18 minuti. Dopo 18 minuti si chiude comunque e salva; le carte saltate mantengono
  lo stato precedente e vengono ricontrollate al giro successivo.
- Il log del passo "Controlla il market" mostra l'avanzamento carta per carta e gli eventuali
  `429 troppe richieste` di Steam.
- `state.json` è la memoria dell'ultimo giro: non cancellarlo (se lo cancelli, il giro successivo
  riparte da zero senza avvisi e rimanda i recap completi).
- Per fermarlo: Actions → workflow → "..." → Disable workflow.
