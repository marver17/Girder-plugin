# Perimetro della pubblicazione (deciso il 2026-12-30)

Criterio: entra solo ciò che regge una frase del paper o serve a installare e usare la versione pubblicata.
Tutto il resto è congelato fino all'invio.

## Versione

Si pubblica il codice di alfa-3 (app nuova, suite da manifest, scelta delle immagini). Le misure di alfa-2 restano nel
paper, confermate da un giro breve sul cluster con la versione pubblicata (sotto). Tag e digest si fissano dopo il giro.

## Codice: sviluppo chiuso

Entrano così come sono: bids_import, bids_hive, nifti_viewer, oauth2, client `girder-bids`, app `web/`, deploy Compose e
Kubernetes, guida. Si correggono solo i bug che toccano una frase del paper o rompono l'installazione; gli altri vanno
fra i limiti noti.

Fuori: funzioni dell'app per spegnere la UI classica (spostare/copiare, ricerca, assetstore, plugin, gruppi: la UI
classica resta), lotto 2 FreeSurfer, ANTs e altre suite, federazione, trame-app.

## Prove

| Prova | Decisione |
|---|---|
| C1, C3, C4, C5, C6-C9, B1-B4, V1, P1, #91 (alfa-2) | fatte, si usano |
| Giro breve su alfa-3: C1, C4, B3, batch MRIQC sui 10 soggetti di C11 | da fare |
| C11: accordo con la riga di comando | soglie approvate (sotto); confronto con il batch del giro breve |
| Un comando `fs-*` (SynthSeg) su un soggetto | da fare: prova che un comando nuovo è solo manifest e immagine |
| LST-AI su CPU, 5 soggetti | da fare (nessun nodo GPU) |
| S1-S6 sul cluster | tolte: la sezione sicurezza cita i test automatici del plugin |
| Q2, L6, P2, D1 ripetuta, D2, L7 | tolte |
| V2 orientamento del viewer | facoltativa (utente), altrimenti si toglie la frase |

## C11: soglie (approvate dall'utente il 2026-12-30)

Riferimento: le due corse da riga di comando già fatte sui primi 10 soggetti di ds004199 (registro, 2026-12-26), stessa
versione di MRIQC e stesso comando. Per ogni coppia soggetto × IQM si calcola la differenza relativa. La piattaforma è
**equivalente** se valgono entrambe:

1. la mediana delle differenze relative piattaforma/CLI non supera il doppio della mediana CLI-1/CLI-2;
2. la quota di coppie con differenza oltre l'1% non supera quella fra CLI-1 e CLI-2 di più di 5 punti percentuali.

Gli IQM costanti nelle tre corse si riportano a parte. Se una condizione non vale, il paper riporta il risultato com'è.

## Paper

Testo v0.8 con i risultati pronti; 3-4 figure con schermate dall'app nuova (flusso, lancio con conferma, derivati e
provenienza, viewer); Table 4 dalla letteratura, senza installare altre piattaforme. Restano all'utente e al PI:
scenario DIADEMA, autori, verifica delle citazioni, dichiarazioni finali.

## Rilascio

Tag, repository pubblico, Zenodo, URL della guida, testo della licenza FreeSurfer (#31), conteggio dei test.
