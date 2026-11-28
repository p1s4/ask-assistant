# Chiedi all'assistente

Azione di Home Assistant che **fa una domanda a un assistente vocale già configurato** (una
pipeline Assist, quindi anche un agente LLM) e **pronuncia la risposta** sul dispositivo che ha
ricevuto il comando o su una cassa a scelta. Nessun template da scrivere.

Serve quando una routine deve *dire* qualcosa che va chiesto a un assistente — il meteo, uno stato
di casa — e i blocchi successivi devono partire **dopo** che la risposta è stata pronunciata.

## Installazione

### HACS (consigliata)

1. HACS → ⋮ → *Repository personalizzati*
2. URL: `https://github.com/p1s4/ask-assistant` — categoria **Integrazione**
3. Installa, poi riavvia Home Assistant

### Manuale

Copia la cartella `custom_components/ask_assistant` in `config/custom_components/` e riavvia.

## Attivazione

Impostazioni → Dispositivi e servizi → **Aggiungi integrazione** → *Chiedi all'assistente*.
Non ci sono opzioni da configurare: serve solo a registrare l'azione.

## Uso

L'azione è `ask_assistant.ask`, disponibile nell'editor visuale come **Chiedi all'assistente**,
sia nelle automazioni sia negli script.

| Campo | Obbligatorio | Cosa |
|---|---|---|
| **Assistente** | no | La pipeline Assist da interrogare. Vuoto = quella preferita. |
| **Domanda** | sì | Cosa chiedere, es. `previsioni meteo oggi`. |
| **Dove rispondere** | no | Vuoto = il satellite che ha ricevuto il comando. Altrimenti una `media_player` o un `assist_satellite`. |

Esempio in un'automazione con trigger *conversation*:

```yaml
- action: ask_assistant.ask
  data:
    assistant: <pipeline_id>
    question: previsioni meteo oggi
```

L'azione **blocca** finché la frase non è stata pronunciata (max 120 s), così le azioni successive
partono a risposta finita. Restituisce `speech` (il testo pronunciato) e `spoken_on` (dove), quindi
si può usare anche con `response_variable`.

## Come parla

- Se il destinatario è un `assist_satellite`, usa `assist_satellite.announce` (senza suono di
  preannuncio): voce e lingua sono quelle della pipeline del satellite.
- Se il destinatario è una `media_player`, usa il motore TTS e la voce della pipeline scelta.
- Se l'annuncio sul satellite fallisce, ripiega sulla `media_player` dello stesso dispositivo.

## Limiti noti

- Se la cassa non passa mai allo stato `playing` (Cast lento, player in gruppo), l'azione aspetta
  al massimo 3 s e prosegue: la risposta potrebbe sovrapporsi al blocco successivo.
- La risposta è quella che l'assistente restituisce: con un agente LLM il testo è generato, non
  deterministico. Per una frase fissa serve un template.

## Manutenzione

Progetto personale, mantenuto insieme alla mia installazione: aggiorno quando aggiorno la mia
copia, senza supporto attivo.

## Licenza

MIT — vedi `LICENSE`.
