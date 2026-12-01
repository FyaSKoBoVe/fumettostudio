# Manuale di Fumetto Studio

Guida passo-passo per creare un fumetto dalle fotografie e portarlo in
tipografia. Ogni sezione corrisponde a un pannello dell'interfaccia.

> **In breve:** *File → Nuovo* → scegli formato e margini → applica un template →
> trascina le foto nelle vignette → scegli gli effetti → aggiungi fumetti e testi →
> *Anteprima/Esporta → Esporta PDF*.

---

## 1. Primo avvio

| Sistema | Avvio |
|---|---|
| Windows | `python main.py` oppure `dist\FumettoStudio\FumettoStudio.exe` |
| macOS | `python main.py` oppure `dist/FumettoStudio.app` |
| Linux | `python main.py` oppure `dist/FumettoStudio/FumettoStudio` |

All'avvio l'app cerca i font in `assets/fonts` e carica anche i font aggiunti
dall'utente. Per installare altri font TTF/OTF usa **Testo → Installa font…**:
seleziona uno o più file e li troverai subito nelle scelte font. L'installazione
rimane disponibile anche ai prossimi avvii. Per i font predefiniti mancanti puoi
eseguire `python tools/download_fonts.py`.

L'interfaccia si apre in italiano. Puoi scegliere **English** o tornare a
**Italiano** dal menu **Visualizza → Lingua**; la scelta è salvata per gli
avvii successivi. La lingua dell'interfaccia non cambia il contenuto o i valori
del progetto. Anche la finestra della documentazione mostra il manuale nella
lingua selezionata.

**La finestra** è divisa in quattro zone:

* **Strumenti** (sinistra, in alto): inserimento elementi, template, guide.
* **Pagine e livelli** (sinistra, in basso): miniature delle pagine e livelli.
* **Canvas** (centro): la tavola in millimetri, con guide di stampa.
* **Proprietà** e **Effetti** (destra): parametri dell'elemento selezionato.

In basso: posizione del cursore in mm, zoom, messaggi.

---

## 2. Creare il fumetto: formato e margini

1. **File → Nuovo** (`Ctrl+N`).
2. Nel pannello **Proprietà** (senza selezioni si vedono le proprietà della pagina) scegli:
   * **Formato**: A4, A5, A3, Comic USA (6,625 × 10,25 in), Manga B6, Quadrato o *Personalizzato* (larghezza/altezza in mm).
   * **Orientamento**: verticale o orizzontale.
   * **Largh. mm / Alt. mm**: mostrano le dimensioni effettive del formato; si
     possono modificare quando è selezionato *Personalizzato*.
   * **Margine**: distanza dal taglio per il contenuto (tipico 10 mm).
   * **Safe area**: quanto stare lontani dal bordo con testi e fumetti (8 mm).
   * **Bleed (abbondanza)**: quanto il disegno esce dal taglio (3 mm).
   * **Gutter**: spazio fra le vignette (4 mm).
3. Nel gruppo **Sfondo** puoi scegliere un'immagine per riempire la pagina; l'immagine viene salvata insieme al progetto. Guide, griglia e margini restano visualizzati sopra lo sfondo.
4. Attiva le guide che ti servono: **Bleed** (`Ctrl+B`), **Safe area** (`Ctrl+M`), **Margini**, **Griglia**. Con **Snap** attivo gli elementi si agganciano a guide, margini e bordi degli oggetti; si agganciano anche alla griglia solo quando è visualizzata.

**Consiglio:** imposta margini e bleed *prima* del layout: i template li usano.

---

## 3. Layout delle vignette

### Template pronti
Nel pannello Strumenti scegli un template e premi **Applica**. Le vignette
inserite dal template sono bloccate per evitare spostamenti accidentali; puoi
sbloccarle dal pannello Proprietà, dal pannello Livelli o con `Ctrl+L`. Sono
disponibili i layout originali e quelli creati nella libreria personale:
Classico 1–9, Layout open, Azione dinamica, Struttura narrativa,
Flusso orizzontale, Griglia sfalsata, Manga style, Manga style 2, Oblique x3 e
Obliquo x4. I template si adattano al formato della pagina e rispettano gutter
e margini.

### Salvare il tuo template con un nome
1. Componi le vignette come vuoi (sposta, ridimensiona, inclina).
2. **Inserisci → Template di pagina → Salva layout come template…** (`Ctrl+Shift+T`).
3. Dai un **nome**, decidi se includere il titolo/banner, conferma.
4. Lo ritrovi con la ★ nel pannello Strumenti, nel menu *Inserisci* e in
   **Gestione template** (`Ctrl+Alt+T`), dove puoi rinominarlo, duplicarlo,
   eliminarlo ed **esportarlo/importarlo** come file `.fumtpl` da passare a un
   collaboratore.
   Il template conserva le posizioni, le dimensioni, le inclinazioni e le forme
   poligonali; quando lo applichi a un altro formato, il layout viene adattato
   proporzionalmente all'area utile della pagina.

### Vignette manuali
* **▭ Vignetta** (Strumenti o `Ctrl+Shift+V`): aggiunge un riquadro.
  Le vignette vuote mostrano il proprio nome come segnaposto; puoi rinominarle
  dal pannello Proprietà. Il segnaposto è solo un aiuto nell'editor e non viene
  incluso nell'esportazione o nella stampa.
* Trascina per spostare, usa le maniglie laterali in **modalità R** per ridimensionare.
* Seleziona più vignette e usa **Raggruppa** per trasformarle insieme: il
  contorno comprende tutto il gruppo e le otto maniglie (angoli e lati)
  ridimensionano gli elementi in modo coerente; l'operazione è annullabile.
  Le stesse otto maniglie sono disponibili anche selezionando un singolo
  elemento. Passando sopra una maniglia compare la mano aperta; durante il
  trascinamento diventa una mano chiusa.
* **Inclinazione alto/basso** (Proprietà) rende la vignetta obliqua.
* **Rendi poligonale (vertici trascinabili)**: con **R** compaiono maniglie
  rosse sui vertici: trascinale per creare forme diagonali, a punta, irregolari.
  Pulsante **Riporta a rettangolo** per tornare indietro.
* **Bordo**: spessore in pt, colore, stile *Netto* o *A mano libera*, angoli arrotondati.

---

## 4. Inserire le foto

* **Trascina** un file immagine dal file manager sul canvas: se cade dentro una
  vignetta la riempie, altrimenti va nelle vignette vuote.
* Oppure **Inserisci → Foto…** (`Ctrl+I`) e scegli la vignetta.
* Formati: JPG, PNG, TIFF, BMP, WEBP (anche con rotazione EXIF).

**Inquadratura** (Proprietà → Foto):
* **Adatta**: *Riempi vignetta* (ritaglia), *Intera* (bande), *Adatta* (deforma).
* **Zoom**, **Offset X/Y** (mm), **Rotazione**, **Specchia**.
* **✂ Ritaglia / ridimensiona** (o tasto **R**): trascina i lati della vignetta e
  la foto dentro di essa; **Invio/Esc** per uscire.
* **Ripristina posizione foto** riporta tutto all'inizio.

> Se la foto è a risoluzione troppo bassa per i DPI di stampa, compare un avviso
> nella barra di stato con i **DPI effettivi**.

---

## 5. Effetti "disegno"

Seleziona l'immagine a cui vuoi applicare un effetto e apri la scheda
**Effetti** (a destra) o **Ctrl+Shift+F**. Puoi usarla con le foto delle
vignette, le immagini dei fumetti e dei banner. Per lo sfondo pagina, deseleziona
gli elementi nel canvas: se è presente un'immagine di sfondo, la scheda mostra i
relativi controlli.

* **Effetto**: nessuno, Cartoon e Cartoon adattivo, Colori piatti, Schizzo a
  matita e Matita colorata, Inchiostro, Acquerello, Pittura a olio,
  Pop art/Retino, Retino colorato CMYK, Retino manga, Mezzatinta,
  Stampa vintage, Cel-shading, Cross-hatching e Noir.
* **Modalità colore**: a colori, bianco e nero, seppia.
* **Preset**: oltre ai look classici, Cartoon adattivo, Colori piatti,
  Retino CMYK, Matita colorata, Mezzatinta e Stampa vintage.
* **Le mie configurazioni**: salva i parametri correnti con un nome, poi
  selezionali e premi **Applica** per riutilizzarli su altre immagini.

Puoi regolare intensità, contorni, colori, soglia, retino, tratteggio,
sfocatura, contrasto, luminosità e saturazione. Gli effetti sono non distruttivi
e vengono mantenuti nel progetto. Le configurazioni sono globali per l'utente e
disponibili anche negli altri progetti; possono essere aggiornate salvando di
nuovo lo stesso nome o eliminate.
* **Parametri**: intensità, spessore bordi, numero colori, soglia, contrasto,
  luminosità, saturazione, retino (LPI e angolo), passo tratteggio, raggio sfocature.

L'anteprima si aggiorna in tempo reale su una versione leggera della foto;
**all'esportazione** la foto originale viene rielaborata a 300/600 DPI con gli
stessi parametri scalati: il risultato stampato è identico, solo più definito.

Nella scheda **Linee cinetiche**, gli effetti **Radiali** e **Zoom verso il
centro** assottigliano le linee fino a una punta verso il fuoco e le allargano
verso il bordo. Il controllo **Incremento spessore** regola quanto aumenta lo
spessore all'estremità esterna.

---

## 6. Fumetti (balloon), didascalie e testi

### Fumetti
1. **💬 Fumetto** (o *Inserisci → Fumetto*): nasce un balloon al centro.
2. **Doppio click** per scrivere il testo; **Invio** va a capo.
3. **Tipo** (Proprietà): rettangolare, ovale (dialogo), nuvoletta (pensiero),
   tratteggiato (sussurro), urlo/esplosione, didascalia narrativa, radio/telefono.
4. **Coda**: trascina la maniglia (Shift+click sul balloon) oppure usa i cursori
   *Coda X/Y*, *ampiezza*, *curva*.
5. Stile: riempimento, bordo, trasparenza, padding, angoli, rotazione, font,
   dimensione, grassetto/corsivo/MAIUSCOLO.

### Didascalia "piè di pagina" della vignetta
Nella vignetta, sezione **Didascalia**: attiva, altezza automatica o manuale,
font, colore del testo e dello sfondo, bordo, allineamento.

### Testo libero (onomatopee)
**T Testo** (`Ctrl+Shift+T`): scrivi "BOOM!", scegli font (Bangers è perfetto),
contorno, ombra, curvatura, **spaziatura lettere** (positiva o negativa),
rotazione, interlinea, MAIUSCOLO.

---

## 7. Titolo e testata

Nel pannello Proprietà della pagina, sezione **Titolo della pagina**:
attiva, scegli il **banner** stile copertina, font, colore, contorno, ombra,
larghezza/altezza e rotazione. Il titolo è per pagina: puoi metterlo solo sulla
prima o diverso su ciascuna.
Se aggiungi un'immagine al banner, puoi scegliere come adattarla (**cover**,
**contain** o **stretch**) e regolarne zoom, offset X/Y, rotazione e specchiatura
dal pannello Proprietà; **Ripristina immagine banner** annulla queste trasformazioni.

## 8. Stickers

Nella scheda **Stickers**, accanto a **Linee cinetiche**, scegli uno dei fogli
**ModernComics**, **BronzeAge**, **SilverAge** o **SteamPunk**. Fai doppio clic
sull'anteprima desiderata per inserirla al centro dell'area utile della pagina.
Lo sticker mantiene la trasparenza, si può spostare e ridimensionare sul canvas;
nel pannello Proprietà puoi regolarne larghezza, altezza e rotazione. L'inserimento
è annullabile e lo sticker viene mantenuto nel progetto e nell'esportazione/stampa.
Per cambiare aspetto seleziona lo sticker e scegli **A colori** o
**Bianco e nero** in *Proprietà → Aspetto → Modalità colore*. La scelta viene
salvata nel progetto e applicata anche all'anteprima e alla stampa. Puoi inoltre
regolare **Contrasto** e **Luminosità** con i rispettivi cursori, da -100 a +100.

---

## 9. Pagine, livelli e annulla

* **Pagine** (in basso a sinistra): `+` aggiunge, `⧉` duplica, `−` elimina;
  trascina le miniature per riordinarle.
* **Livelli**: sfondo → vignette → foto → effetti → elementi fuori vignetta →
  fumetti → testo → titolo. Le caselle attivano/disattivano **visibilità** e
  **blocco**; le frecce spostano il livello della selezione. Dal menu contestuale,
  i comandi di profondità ordinano vignette e fumetti anche l'uno rispetto agli altri.
* **Modifica → Allinea vignette**: allinea a sinistra/destra/alto/basso, centra
  orizzontalmente o verticalmente, oppure distribuisce in orizzontale o verticale.
  Le vignette selezionate sono allineate o distribuite entro i margini dell'area
  utile della pagina; senza selezione si applica il comando a tutte le vignette
  sbloccate. La distribuzione usa i margini come estremi e calcola spazi uguali
  fra i riquadri; richiede almeno tre vignette sbloccate. Le azioni si possono
  annullare con `Ctrl+Z`.
* **Allinea alla prima selezionata**: con almeno due vignette selezionate,
  allinea bordi o centri delle altre alla prima vignetta scelta. **Distanza tra
  vignette** imposta lo spazio libero in millimetri tra i bordi, in orizzontale
  o verticale; mantiene ferma la prima selezionata e rispetta l'ordine spaziale.
  I comandi sono disponibili anche nella seconda riga della barra strumenti.
* **Annulla/Ripeti**: `Ctrl+Z` / `Ctrl+Y`, illimitati.

---

## 10. Salvare il progetto

**File → Salva** (`Ctrl+S`) crea un file `.fum` e la cartella
`nome_progetto.assets/` accanto, con copie delle foto usate. Il progetto si
riapre anche se le immagini originali vengono spostate, purché il `.fum` e la
relativa cartella `.assets` restino insieme. Per spostare o archiviare il
progetto, copia entrambi. *Salva con nome* (`Ctrl+Shift+S`) per una copia.

---

## 11. Esportare per la stampa

**File → Anteprima/Esporta** (`Ctrl+P`) apre la finestra con l'anteprima e le opzioni:

| Opzione | Consiglio |
|---|---|
| **Risoluzione** | 300 DPI per gli albi stampati; 600 DPI solo se richiesto; 150 DPI per bozze |
| **Modalità colore** | RGB o scala di grigi; CMYK è selezionabile come riferimento informativo |
| **Profilo ICC** | profilo di riferimento; anteprima, PDF e stampa mantengono lo stesso rendering RGB/scala di grigi |
| **Qualità JPEG** | 90–95 (o "senza perdita" per il B/N) |
| **Bleed / segni di taglio** | attivi: il PDF è pronto per il rifilo |
| **Solo la pagina corrente** | per correggere una tavola senza riesportare tutto |

Sotto vedi **peso stimato** e **tempo stimato**. Poi:

* **Esporta PDF…** → albo multipagina con dimensioni esatte in mm e la stessa
  composizione della stampa, rasterizzata alla risoluzione scelta.
* **Esporta CBZ…** → archivio per lettori di fumetti con una pagina JPEG (o PNG
  con "Compressione senza perdita") per tavola, numerate nell'ordine del documento.
  Usa la risoluzione, la modalità colore e la qualità selezionate; non include bleed
  né segni di taglio. "Solo la pagina corrente" esporta soltanto la tavola corrente.
* **Esporta pagina PNG…** → immagine singola (PNG/JPG/TIFF) con i **DPI scritti nei metadati**.

**Da consegnare alla tipografia:** il PDF (o i TIFF CMYK) e una nota con formato
chiuso, bleed, tipo di carta, se il file è in RGB o CMYK. Chiedi sempre una prova.

---

## 11. Consigli di stampa

* **Risoluzione**: 300 DPI è lo standard; una vignetta A4 intera richiede
  2480 × 3508 px. Le foto da telefono (12 MP) bastano per un A4 a 300 DPI.
* **Bleed**: 3 mm; il contenuto che deve arrivare al bordo (foto, vignette) va
  oltre il taglio, testi e fumetti stanno nella **safe area**.
* **Testi**: mai sotto i 6 pt; con i fumetti in bianco e nero usa il retino a 45°.
* **Colore**: per il B/N esporta in grigi a 600 DPI senza perdita; per il colore
  chiedi al tipografo il profilo ICC giusto per la carta.
* **PDF**: riproduce la composizione di stampa alla risoluzione selezionata;
  per la consegna CMYK separata esporta le pagine in TIFF CMYK.

---

## 12. Scorciatoie

Dal menu **File** puoi usare **Chiudi progetto** (`Ctrl+W`) per chiudere il
fumetto corrente lasciando aperta l'applicazione. La finestra **Apri progetto**
parte dalla cartella Home al primo utilizzo e ricorda la cartella dell'ultimo
progetto aperto. Se il progetto contiene modifiche non salvate, prima di crearne
uno nuovo, aprirne un altro o chiuderlo puoi scegliere se salvarle, scartarle o
annullare l'operazione.

| Tasto | Azione |
|---|---|
| `Ctrl+N` / `Ctrl+O` / `Ctrl+S` / `Ctrl+Shift+S` | nuovo / apri / salva / salva con nome |
| `Ctrl+W` | chiudi progetto |
| `Ctrl+Z` / `Ctrl+Y` | annulla / ripeti |
| `Ctrl+D` / `Del` | duplica / elimina elemento |
| `Ctrl+A` / `Ctrl+Shift+A` | seleziona tutto / deseleziona |
| **`← ↑ → ↓`** / `Maiusc` + freccia | sposta gli elementi selezionati di 1 mm / 10 mm |
| **`R`** | ritaglio e ridimensionamento (lati, vertici poligonali, foto) |
| **`G`** / `Ctrl+Shift+G` | aggiungi guida / elimina tutte le guide |
| `Ctrl+B` / `Ctrl+M` / `Ctrl+Shift+U` | guide bleed / safe area / guide personalizzate |
| `Ctrl+Shift+T` / `Ctrl+Alt+T` | salva layout come template / gestione template |
| `Ctrl+Shift+F` | pannello Effetti |
| `Ctrl+0` / `Ctrl+1` / rotella | adatta / 1:1 / zoom |
| `Ctrl+P` / `Ctrl+Shift+E` | anteprima/esportazione / esporta pagina |

---

## 13. Problemi frequenti

| Problema | Soluzione |
|---|---|
| I font "da fumetto" non compaiono | `python tools/download_fonts.py`; per aggiungerne altri usa **Testo → Installa font…** |
| La foto è sfocata in stampa | è a risoluzione troppo bassa: l'avviso indica i DPI effettivi; usa una foto più grande o una vignetta più piccola |
| Il PDF pesa troppo | abbassa la qualità JPEG (80–88) o passa a 300 DPI |
| I colori stampati sono diversi | scegli il profilo ICC giusto per la carta; chiedi una prova al tipografo |
| Il PDF mostra dettagli poco definiti | aumenta i DPI di esportazione; il PDF riproduce la stampa come immagine raster |
| L'app non parte su Linux | installa le librerie Qt: `libxcb-cursor0 libxkbcommon0 libegl1` |

---

## 14. Dove sono i miei file

| Cosa | Percorso |
|---|---|
| Progetto | dove lo hai salvato, estensione `.fum` (con cartella `.assets` accanto) |
| Template personalizzati | `~/.config/FumettoStudio/templates.json` (Windows: `%APPDATA%\FumettoStudio`) |
| Font predefiniti | `assets/fonts` (accanto all'app o nel bundle) |
| Font aggiunti dall'utente | Cartella dati utente di Fumetto Studio (tramite **Testo → Installa font…**) |
| Profili ICC | `assets/icc` oppure le cartelle di sistema |
| Esempi e prove | `examples/` (progetto, PNG, PDF generati da `tools/rendering_test.py`) |
