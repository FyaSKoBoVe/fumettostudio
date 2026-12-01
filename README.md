# Fumetto Studio — crea fumetti dalle fotografie, pronti per la stampa

Applicazione desktop **Python + PySide6** per trasformare fotografie in tavole a
fumetto e portarle in tipografia: 300/600 DPI, PDF multipagina con bleed, segni
di taglio, testo e forme **vettoriali** con font incorporati.

L'interfaccia è disponibile in **italiano** (lingua predefinita) e **inglese**.
Per cambiare lingua usa **Visualizza → Lingua**; la scelta viene ricordata tra
gli avvii. La lingua dell'interfaccia non modifica testi, nomi o altri dati
contenuti nei fumetti e nei progetti. Anche la finestra della documentazione
mostra il manuale italiano o inglese in base alla lingua selezionata.

> **Stato del progetto: tutte e 5 le fasi implementate.**
> Editor desktop completo: canvas in millimetri con guide bleed/safe area,
> vignette e foto (con ritaglio interattivo), 10 effetti "disegno" con anteprima
> live e preset, fumetti, didascalie, testo libero, titolo, multipagina, livelli,
> undo/redo illimitato, salvataggio progetto `.fum`, export PNG/JPG/TIFF a
> 150/300/600 DPI e **PDF multipagina per la stampa** (bleed, segni di taglio,
> grigi, font TTF incorporati nelle didascalie, bordi/testi vettoriali).
> **47 test automatici** (`python -m unittest discover -s tests`).
> Vedi [ROADMAP](#roadmap) per i limiti noti.

---

## Manuale utente

**→ [docs/MANUALE.md](docs/MANUALE.md)** — guida passo-passo: primo fumetto,
template, foto ed effetti, fumetti e testi, stampa e PDF, consigli di tipografia,
scorciatoie e problemi frequenti.

## 1. Installazione rapida

### Prerequisiti
* Python **3.10–3.13** (testato su 3.12)
* Su Linux servono le librerie Qt di sistema (sotto) e un server grafico.

### Windows (PowerShell)
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### macOS (zsh)
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### Linux (Ubuntu/Debian)
```bash
sudo apt install python3-venv libgl1 libegl1 libxkbcommon0 \
     libxcb-cursor0 libxcb-icccm4 libxcb-keysyms1 libxcb-shape0 \
     libfontconfig1 libdbus-1-3
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### Font dei fumetti (Google Fonts, licenza OFL)
```bash
python tools/download_fonts.py        # scarica Bangers, Comic Neue, Patrick Hand, Permanent Marker
python tools/download_fonts.py --list # elenco URL previsti
```
Senza font scaricati l'app parte comunque: usa il ripiego di sistema per
l'anteprima e per il PDF (i font base PDF Helvetica/Times non richiedono
incorporamento). **Komika** e **Anime Ace** (Blambot) vanno copiati a mano in
`assets/fonts/` se se ne possiedono i diritti d'uso.

Puoi aggiungere altri font TTF/OTF dall'app: apri **Testo → Installa font…** e
seleziona uno o più file. I font vengono copiati nella cartella dati utente di
Fumetto Studio, sono disponibili subito nei menu e restano installati per gli
avvii successivi. Verifica di avere i diritti necessari per usarli e incorporarli
nei PDF.

### Verifica dell'installazione
```bash
python -m unittest discover -s tests        # 41 test (unità, rendering, funzionalità)
ruff check . && mypy                         # lint e type-check (nucleo)
```

### Installazione come pacchetto (opzionale)
```bash
pip install -e ".[dev]"      # include pytest, ruff, mypy, pyinstaller
fumetto-studio               # avvia l'app (comando installato)
```

### Creare l'eseguibile (Windows / macOS / Linux)
```bash
python tools/make_icon.py            # icona PNG + ICO (una volta sola)
python tools/build_exe.py --clean    # dist/FumettoStudio/ (onedir)
python tools/build_exe.py --onefile  # singolo eseguibile
```
Su Windows l'eseguibile è `dist\FumettoStudio\FumettoStudio.exe`, su macOS
`dist/FumettoStudio.app`, su Linux `dist/FumettoStudio/FumettoStudio`.
La cartella `assets` (font, ICC, icona) viene inclusa nel bundle.
Menu, pulsanti e altri controlli usano **Noto Sans**, incluso con la licenza OFL,
così la famiglia tipografica dell'interfaccia resta coerente tra Windows, macOS
e Linux.
La build macOS mira a **macOS 12 Monterey o successivo**. Per mantenere questo
requisito, PySide6 è limitato alla serie 6.9 e OpenCV alla serie 4.10: le serie
più recenti richiedono macOS più recente. La workflow compila sul runner GitHub
`macos-26-intel` (macOS 26) e produce un eseguibile per Intel (x86_64); Apple
Silicon può eseguirlo tramite Rosetta.
Su Windows la build è compatibile con **Windows 10 versione 1809 o successiva**
(incluso Windows 10 22H2) e Windows 11; Qt 6.9 non supporta versioni di Windows
10 precedenti alla 1809.

---

## 2. Struttura del progetto

```
fumetto/
├── main.py                  # avvio (fase successiva: finestra principale)
├── requirements.txt
├── core/
│   ├── units.py             # mm ⇄ px ⇄ pt ⇄ pollice, LPI, DPI effettivi, scala parametri
│   ├── page_formats.py      # A4/A5/A3, comic USA 6.625×10.25 in, manga B6, quadrato, custom
│   ├── geometry.py          # rect/poligoni in mm, inclinazione, nuvola, punte, punto-in-poligono
│   ├── fonts.py             # registro font, fallback sistema, percorsi TTF per il PDF
│   ├── imageio.py           # lettura proxy/full-res, salvataggio PNG/JPG/TIFF con DPI
│   └── render.py            # pittura vettoriale (vignette, fumetti, testo, titolo, carta, crop marks)
├── models/
│   └── document.py          # Project/Page/Panel/Balloon/TextBox/TitleStyle/Layer/EffectParams + JSON
├── assets/fonts/            # font .ttf/.otf (OFL) — vedi tools/download_fonts.py
├── tools/download_fonts.py  # downloader dei font
├── tests/test_units.py      # test delle conversioni e della geometria
└── docs/proof/              # immagini di verifica del motore di rendering
```

### Architettura: anteprima leggera, export nitido
Il principio di base è **separare quello che si vede da quello che si stampa**:

| | Anteprima (schermo) | Esportazione (stampa) |
|---|---|---|
| Foto | proxy ~110 DPI (lato max ridotto) | originale a 300/600 DPI |
| Effetti | parametri in px riferiti a `EffectParams.ref_dpi` | stessi parametri × `scale_for_dpi(110, 300/600)` |
| Misure | **millimetri** in `QGraphicsScene` | millimetri → pixel solo al rendering |
| Testo/bordi | `QPainterPath` vettoriale | `QPainterPath` → PDF vettoriale |
| Memoria | diminuita | elaborazione a tasselli / limite megapixel |

Conseguenza pratica: il PDF ha la geometria identica all'anteprima, con bordi e
testi a qualità tipografica (non pixel) e le foto alla risoluzione richiesta.

---

## 3. Il motore di rendering (`core/render.py`)

Tutto disegna con un `QPainter` in cui **1 unità = 1 mm**:

```python
from PySide6.QtGui import QImage, QPainter
import core.render as R
from core.geometry import RectMM
from models.document import Panel, Balloon, TextBox

img = QImage(2480, 3508, QImage.Format_RGB32)  # A4 a 300 DPI
p = QPainter(img)
p.scale(2480 / 210.0, 3508 / 297.0)  # mm → pixel
R.draw_page_background(p, RectMM(0, 0, 210, 297), "aged", "#ffffff")
panel = Panel(x=15, y=60, w=80, h=100, border_pt=2.0, border_style="rough")
R.draw_panel_border(p, panel)
R.draw_balloon(p, Balloon(x=25, y=70, w=50, h=28, tail_x=45, tail_y=125, text="Ciao!"))
R.draw_text_block(
    p, "BOOM!", R.make_font("Bangers", 40), RectMM(15, 180, 100, 30), "#000000", outline_mm=0.5, shadow=True
)
p.end()
```

### Note tecniche sulle metriche del testo (importante per chi modifica il codice)
Qt compone i testi in **pixel** (`1 pt = 3,5277 px`), mentre il painter è in mm:

* `make_font(family, size_pt)` imposta `pixelSize = 3,5277 × size_pt` (metriche
  stabili a ogni DPI e nitide a 600 DPI);
* `layout_to_units(font)` restituisce **0,1** (mm per pixel di metrica):
  un testo da 10 pt è alto ≈ 3,5 mm e 100 px di larghezza valgono 10 mm;
* `draw_layout` disegna **riga per riga** il testo come `QPainterPath` con la
  trasformazione del painter: è il motivo per cui testo e contorni restano
  vettoriali nel PDF.

Se si passa a un painter in pixel (`R.set_units_per_mm(300/25.4)`) il fattore si
aggiorna da solo: le stesse funzioni servono a rasterizzare i tile in export.

---

## 4. Consigli di stampa

* **150 DPI** — bozze, fanzine, prova in casa. File leggeri, testi già nitidi.
* **300 DPI** — lo standard per gli albi stampati in offset o digitale.
  Una vignetta A4 intera richiede 2480 × 3508 px.
* **600 DPI** — solo se la tipografia lo chiede esplicitamente (line art molto
  fine, retini da 45+ LPI). I PDF diventano 3–4 volte più pesanti.
* Foto da telefono (12 MP, lato lungo 4000 px) coprono a 300 DPI una vignetta
  fino a ~340 mm: sufficiente per un A4 intero. Se una foto è sotto i 300 DPI
  effettivi l'app lo segnala con i DPI reali (`units.effective_dpi`).
* **Bleed 3 mm**: disegna foto e vignette che escono dal taglio; l'area di
  sicurezza (safe area) tiene testi e fumetti lontani dal bordo.
* **Scala di grigi** per gli albi in B/N: la conversione CMYK è approssimativa,
  per una resa certa chiedi i profili al tipografo.
* Inviando il PDF alla tipografia chiedi sempre una **prova digitale** e
  specifica: formato chiuso, bleed, tipo di carta, se il PDF va in RGB o CMYK.

---

## Avvio

```bash
python main.py                 # nuovo fumetto
python main.py mio.fum         # apre un progetto
python tools/rendering_test.py # demo headless: crea examples/esempio.fum + PNG + PDF
```

### Scorciatoie principali

| Tasto | Azione |
|---|---|
| Ctrl+N / Ctrl+O / Ctrl+S | nuovo, apri, salva progetto `.fum` |
| Ctrl+Z / Ctrl+Y | annulla / ripeti (illimitato) |
| Ctrl+D / Del | duplica / elimina elemento |
| **← ↑ → ↓** / **Maiusc + freccia** | sposta la selezione di 1 mm / 10 mm |
| **R** | **modalità ritaglio** (maniglie sui lati, vertici delle vignette poligonali, trascina la foto) — Invio/Esc per uscire |
| **G** / Ctrl+Shift+G | modalità guida: clic sul foglio per aggiungere una guida trascinabile / elimina tutte le guide |
| Ctrl+Shift+T / Ctrl+Alt+T | salva layout come template con nome / gestione template (rinomina, duplica, elimina, import/export) |
| Ctrl+0 / Ctrl+1 / rotella | adatta pagina / 1:1 / zoom |
| Ctrl+Shift+F | pannello Effetti e preset |
| Ctrl+B / Ctrl+M | guide bleed / safe area |
| Ctrl+P / Ctrl+Shift+P / Ctrl+E | anteprima / stampa / export PDF |
| Ctrl+Shift+E | export pagina PNG/JPG/TIFF |

## Roadmap

| Fase | Contenuto | Stato |
|---|---|---|
| 1 | Unità/formati/mm, modelli, rendering vettoriale, test | ✅ |
| 2 | Editor: finestra, canvas zoom/pan, guide, vignette + foto drag&drop, undo/redo | ✅ |
| 3 | 10 effetti, colore/B-N/seppia, preset, anteprima QThreadPool, cache, tiling | ✅ |
| 4 | Fumetti, didascalie, testo, font, multipagina, titolo, livelli | ✅ |
| 5 | Progetto `.fum`, PNG/JPG/TIFF 150/300/600 DPI, PDF multipagina (bleed, crop marks, grigi, font TTF) | ✅ |

### Limiti noti / prossimi passi

* I fumetti e i titoli sono vettoriali nel PDF come **contorni dei glifi**
  (fedeltà assoluta); le didascalie incorporano i font TTF supportati (ad es.
  Comic Neue) e usano Helvetica come ripiego. Bubble Sans è il font predefinito
  per fumetti e didascalie; il suo OTF con contorni PostScript non è incorporabile
  da ReportLab e le didascalie PDF usano quindi il ripiego.
* La conversione CMYK è approssimativa (solo immagini); manca un profilo ICC.
* Mancano la selezione multipla e le guide personalizzate trascinabili.

Autore: FyaSKoBoVe
Anno: 2026
