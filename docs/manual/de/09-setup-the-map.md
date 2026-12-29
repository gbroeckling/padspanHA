# 9. Einrichtung: dein Haus auf einer Karte

[Inhalt](README.md)

Die **Einrichtung** bringt dein Haus Schritt für Schritt von einer Liste der Räume auf eine Karte:
der Grundriss, sein Maßstab, die Räume, die Höhen der Etagen, die Empfänger, dein Handy und die
Kalibrierung. Dieses Kapitel geht jeden Schritt durch, dann die Wege zu einem Grundriss, wenn du
keinen hast, und das Ausrichten von zwei oder mehr Etagen.

Für Räume brauchst du keine Karte: **Wer ist wo** funktioniert ohne ([Kapitel 4](04-first-room.md)).
Eine Karte bringt die Zeichnung deines Hauses, die Kalibrierung und, mit drei oder mehr darauf
platzierten Empfängern, Positionen zwischen den Empfängern.

## Bevor du anfängst

- **Räume und Etagen kommen aus Home Assistant.** Jeder Raum ist ein Bereich und jede Etage eine
  Etage, unter **Einstellungen → Bereiche, Labels & Zonen**. Leg sie zuerst dort an: PadSpan kann
  sie nicht umbenennen. Ein Haus mit einer Etage braucht in Home Assistant keine Etagen.
- **Du musst Administrator sein**, um einen Grundriss hochzuladen oder zu ändern. Die Einrichtung
  sagt es, wenn du keiner bist.
- **Arbeite an deinem eigenen Haus.** Solange das Beispielhaus angezeigt wird, lassen sich die
  Knöpfe der Einrichtung nicht benutzen: Wähle zuerst **Zu meinem Haus**.
- **Einfach oder Erweitert.** Die Einrichtung ist in beiden gleich. Im Modus Einfach zeigt jeder
  Schritt nur das Werkzeug, das er braucht. Im Modus Erweitert öffnen sich dieselben Schritte mit den
  anderen Werkzeugen von Karten daneben.

## Die Einrichtung öffnen

- **Einrichtung** im Menü, direkt über Karten, bis jeder Schritt erledigt ist oder du die
  Einrichtung überspringst.
- **Eine Karte daraus machen** auf der Karte **Wer ist wo** der Übersicht.
- **Einrichten** auf der Karte **Erste Schritte** der Übersicht.
- Der Knopf **Einrichtung** oben in Karten, oder **Start Setup Wizard** in einer leeren Bibliothek
  von Karten.

## Die Seite Einrichtung

Die Einrichtung listet die Schritte der Reihe nach, mit einem Zähler („2 von 6 erledigt“) und einer
Leiste aus Punkten. Jeder Schritt ist als **Fertig**, **Nächster**, **Offen** oder **Übersprungen**
markiert. Ob er fertig ist, liest PadSpan an deinem Haus selbst ab, also zählt auch ein Schritt, den
du woanders erledigt hast.

| Knopf | Was er tut |
|---|---|
| **Start →** | Öffnet das Werkzeug des Schritts. |
| **Weiter →** | Dasselbe, beim Schritt, an dem du zuletzt gearbeitet hast. |
| **Öffnen** | Öffnet einen Schritt, der nicht der nächste ist. |
| **Ändern** | Öffnet einen erledigten Schritt (**Etage hinzufügen** beim Schritt zum Grundriss). |
| **Vorerst überspringen** | Markiert den Schritt als Übersprungen und geht weiter. Du kannst ihn jederzeit wieder öffnen. |

Den Schritt zum Grundriss kannst du nicht überspringen: Jeder spätere Schritt braucht einen
Grundriss.

Während du im Werkzeug eines Schritts arbeitest, sagt eine Leiste oben, welcher Schritt es ist
(„Einrichtung · Schritt 3 von 6: Räume zeichnen“), mit **← Zurück zur Einrichtung**. Die
Einrichtung merkt sich, wo du warst.

Die Schritte zum Grundriss (Hochladen, Maßstab, Räume, Etagenhöhen, Empfänger) laufen im **Setup
Wizard** von Karten, ein Grundriss nach dem anderen. Seine Chips oben tragen die Nummern und Namen
der Einrichtung; sobald der Grundriss existiert, klick einen Chip an, um dorthin zu springen.
**Beenden** verlässt ihn und behält, was du gezeichnet hast. Der Wizard endet mit **Abschluss**, und
dort ist der eine Knopf, den du nicht übersehen darfst: **Auf die Karte setzen**.

## Schritt 1. Grundriss hochladen

Ein Bild einer Etage oder ein PDF davon. Es muss nicht perfekt sein: Ein Foto eines Papierplans oder
deiner eigenen Skizze reicht.

1. **Etage (aus HA)**: die Home-Assistant-Etage, zu der dieser Grundriss gehört. **Außen
   (experimentell)** ist für einen Garten oder Hof; ein Haus kann einen Außen-Grundriss haben.
2. **Kartenname**: freiwillig. Bleibt er leer, nimmt er den Namen der Datei.
3. **Maximale Größe**: die längste Seite in Pixeln nach der Umwandlung, 1600, solange du es nicht
   änderst.
4. Wähle das Bild: PNG, JPG, GIF, BMP, WebP oder SVG, oder ein PDF, etwa die Zeichnung des
   Architekten. Hat das PDF mehrere Seiten, fragt PadSpan, welche Seite der Grundriss ist; diese
   Seite wird in deinem Browser als Bild gezeichnet und geht weiter wie jedes andere. Ein
   passwortgeschütztes PDF lässt sich nicht lesen: Speichere es vorher ohne Passwort oder als Bild.
   Zieh auf der Vorschau, um es zuzuschneiden, wenn du willst; **Zuschnitt zurücksetzen** fängt von
   vorn an.
5. Ist das Bild deine eigene Zeichnung, hak **Das ist meine eigene Skizze, nicht maßstabsgetreu**
   an. PadSpan fragt dann nach einer Länge in jeder Richtung.
6. Wähle **Hochladen und umwandeln**. PadSpan bewahrt den Grundriss in Home Assistant auf, wo ihn nur
   angemeldete Personen sehen können.

Lade deinen genauesten, maßstabsgetreuen Grundriss zuerst hoch. Die anderen werden später an ihm
ausgerichtet.

Eine Etage kann mehr als einen Grundriss haben, etwa einen Flügel, der für sich gezeichnet ist. Für
die nächste Etage nimmst du **+ Weitere Etage einrichten** am Ende des Wizards oder **Etage
hinzufügen** beim ersten Schritt der Einrichtung.

Gar kein Bild der Etage? Siehe [Kein Grundriss?](#kein-grundriss) unten.

## Schritt 2. Maßstab festlegen

PadSpan braucht die echte Größe des Grundrisses, bevor Räume, Empfänger oder irgendetwas in Metern
daraufkommen können. Ohne Maßstab kommt nichts auf die Karte, und die Kalibrierung kann nicht
beginnen.

Direkt nach dem Hochladen öffnet sich **Den Maßstab dieses Grundrisses jetzt festlegen**:

1. Klick (oder tipp) beide Enden von etwas an, dessen Länge du kennst. Je länger, desto besser: die
   längste Wand, die du findest, oder das ganze Haus. Eine Türöffnung geht, aber ein kleiner
   Ausrutscher auf einer kurzen Länge macht den ganzen Grundriss ungenauer.
2. Gib die Länge unter **Seine Länge:** ein. Längen sind in Metern. Mit
   **Einstellungen → Darstellung → Einheiten: Längen in Fuß und Zoll zeigen** an erscheinen sie in
   Fuß und Zoll, und du kannst sie auch so eingeben.
3. Freiwillig: **Eine Länge in der anderen Richtung hinzufügen**. Eine zweite Länge, quer zur
   ersten, prüft, dass das Bild nicht verzerrt ist. Passen die beiden nicht zusammen, sagt der
   Bildschirm das. Prüf zuerst beide Enden; ist das Bild wirklich verzerrt (deine eigene Skizze oder
   ein gestauchter Scan), wähle **Dieses Bild ist nicht maßstabsgetreu**, und jede Richtung bekommt
   ihren eigenen Maßstab.
4. Wähle **Maßstab speichern**. Der Wizard geht weiter zu den Räumen.

Ein Grundriss, den du übersprungen hast, zeigt **Noch kein Maßstab** mit einem Knopf **Messen**, in
der Einrichtung und in der Bibliothek von Karten. Um einen Grundriss später noch einmal zu vermessen,
nimm im Modus Erweitert **Karten → Bearbeiten → 📏 Messen** oder im Modus Einfach den Schritt
Maßstab festlegen der Einrichtung.

## Schritt 3. Räume zeichnen

Zeichne jeden Home-Assistant-Raum auf dem Grundriss seiner Etage nach.

1. Über dem Grundriss zählt ein Kasten die gezeichneten Räume („2 von 7 Räumen gezeichnet“) und
   listet die, die noch fehlen. Drück auf den Namen eines Raums.
2. Klick jede Ecke des Raums auf dem Grundriss an.
3. Doppelklicke die letzte Ecke oder wähle **Umriss abschließen** (ab drei Ecken).

Im Setup Wizard wird jeder Raum gespeichert, sobald du ihn fertig hast. Eine Ecke nahe an der Ecke
oder Kante eines anderen Raums rastet dort ein; halte Alt gedrückt, um sie genau dahin zu setzen, wo
du willst.

- **Ein Raum fehlt in der Liste?** Prüf unter **Einstellungen → Bereiche, Labels & Zonen**, dass
  sein Bereich auf dieser Etage ist.
- **Zeichne jeden Raum, den deine Empfänger abdecken.** Sobald Räume auf der Karte sind, wird ein
  Gerät in einem Raum, den du nicht gezeichnet hast, vielleicht nicht angezeigt.
- **Ein Raum, der schon auf einem anderen Grundriss gezeichnet ist**, ist mit ⚠ und dem Namen dieses
  Grundrisses markiert: Zeichnest du ihn noch einmal, entsteht eine zweite Kopie.

**Lass Claude deine Räume zeichnen (experimentell).** Wo ein Grundriss noch keine Räume hat, bieten
die Einrichtung und der Wizard **Oder lass Claude die Räume aus deinem Grundriss zeichnen
(experimentell) →** an. Claude liest den Grundriss zweimal, findet seine Räume und ihre Namen und
zeichnet sie, damit du sie prüfst. Nichts wird gespeichert, bis du **Speichern** wählst, und es
lässt sich rückgängig machen. Dafür braucht es die Anthropic-Integration von Home Assistant mit einem
AI Task, der Claude nutzt, und Anthropic berechnet deinem Konto jedes Lesen; sein erster Bildschirm
sagt, was gesendet wird und wie viele Lesevorgänge es braucht.
[Claude mit Home Assistant verbinden, für PadSpans Raum-Helfer](https://padspan.traks.ca/guides/claude-ai-task/)
zeigt die Einrichtung.

## Schritt 4. Etagen und ihre Höhen

Nur in einem Haus mit zwei oder mehr Etagen innen (Außen zählt nicht). Der Schritt sagt PadSpan, wie
hoch jede Etage ist, damit es die Etagen auseinanderhalten kann. Bis du sie festlegst, nimmt es eine
übliche Geschosshöhe, 2,8 m.

Der Schritt öffnet die Karte **Etagenhöhen** (im Modus Erweitert unter **Karten → Etagen ausrichten**):

- **Etage↕ (m)**: von einem fertigen Fußboden bis zum nächsten, Raumhöhe und Geschossdecke
  zusammen. Leer heißt 2,8 m.
- **Grundhöhe (m)**: wie hoch die Etage beginnt. Lass sie leer, außer die Stapelung stimmt nicht,
  etwa bei einem Split-Level oder einem Zwischengeschoss.

Wähle **Etagenhöhen speichern**. Ein einzelner hoher Raum, etwa ein Wohnzimmer über zwei Etagen,
behält hier die normale Höhe der Etage: Gib diesem Raum seine eigene Höhe auf der Seite **Räume**
(**Ceiling height**).

## Schritt 5. Empfänger platzieren und ihre Höhen festlegen

Setz jeden Bluetooth-Empfänger dahin, wo er wirklich hängt.

**Von Hand.** Neben dem Grundriss listet **Live-BLE-Empfänger** die Empfänger, die Home Assistant
hört:

1. Wähle **Hinzufügen** neben einem Empfänger. Er landet in der Mitte des Grundrisses, schon in
   seinem Home-Assistant-Raum.
2. Zieh ihn dahin, wo er hängt.
3. Mach dasselbe für jeden Empfänger auf dieser Etage. Ein platzierter zeigt **✓ platziert**, mit
   **Bearbeiten**.

Nimm **Hinzufügen** in dieser Liste. Der Text des Schritts selbst sagt, du kannst auf die Karte
doppelklicken, und **Empfänger hinzufügen** tut dasselbe, aber beides macht einen leeren
„Receiver N“, der an keinen echten Empfänger gebunden ist, und **Auf die Karte setzen** lässt ihn
weg.

**Oder lass PadSpan es machen.** **Meine Empfänger in ihre Räume setzen** setzt jeden Empfänger,
dessen Raum einen Umriss hat, in die Mitte dieses Raums, auf der Karte deines Hauses. Es sagt, was
es platziert hat, was nicht und warum. **Die zuletzt platzierten … rückgängig machen** nimmt sie
zurück. Zieh jeden später dahin, wo er hängt, im ersten Schritt der Kalibrierung, **Positionen der
Empfänger prüfen**.

**Ein Empfänger ohne Raum.** Hat ein Empfänger keinen Home-Assistant-Bereich, listet dieser Schritt
ihn mit einer Liste der Räume und **Raum festlegen**; der Raum, auf den sein Name deutet, ist schon
gewählt. Damit bekommt das Gerät des Empfängers den Bereich in Home Assistant, genau wie mit
**Empfängerliste ansehen → Zuweisen** in der Übersicht.

**Ein Empfänger im falschen Raum.** Sobald du Kalibrierpunkte hast, kann dieser Schritt sagen:
**Die Signale sagen: Küchen-Proxy gehört zu Esszimmer, nicht zu Küche. 4 der 5 Kalibrierpunkte, die
er am besten hört, liegen dort.** Wähle **Esszimmer übernehmen**, um seinen Bereich zu ändern, oder
**Küche behalten**, um ihn zu lassen. Siehe
[Kapitel 11](11-calibration.md#die-signale-sagen-dieser-empfänger-ist-in-einem-anderen-raum).

**Höhen.** Die Höhe eines Empfängers zählt, sobald er auf der Karte deines Hauses ist (nach **Auf
die Karte setzen** oder **Meine Empfänger in ihre Räume setzen**). Leg sie in **Positionen der
Empfänger prüfen** der Kalibrierung fest (die Markierung anklicken, **Höhe über dem Boden (m)**,
**Höhe speichern**), auf der Seite **Empfänger** oder im Modus Erweitert unter **Karten →
Bearbeiten**. Es ist überall derselbe Wert. Er beginnt bei 2,4 m. In einem Haus mit zwei oder mehr
Etagen ist der Schritt nicht erledigt, solange alle Empfänger auf derselben Höhe sind: Gib an, wie
hoch jeder wirklich hängt.

## Abschluss: Auf die Karte setzen

Der letzte Bildschirm des Wizards fasst den Grundriss zusammen („4 Räume gezeichnet, 3 Empfänger
platziert“) und sagt, was als Nächstes kommt.

**Bis du Auf die Karte setzen wählst, sind deine Räume und Empfänger nur auf dem Bild.** Die
Übersicht, der Atlas und die Ortung arbeiten alle mit der Karte deines Hauses, nicht mit dem Bild.
Wähle **Auf die Karte setzen**: Es fügt die Räume und Empfänger hinzu, die die Karte noch nicht hat.
Was schon darauf ist, ändert sich nicht. **Fertig** allein tut das nicht.

Sobald der erste Raum auf der Karte ist, nimmt dein Haus in der Übersicht den Platz von **Wer ist
wo** ein.

Danach:

- geht der Knopf zum nächsten Schritt (**Handy oder Uhr verfolgen →**, **Zur Kalibrierung →** und so
  weiter) weiter;
- startet **+ Weitere Etage einrichten** den Wizard noch einmal für den nächsten Grundriss;
- geht **Fertig** zurück zur Bibliothek von Karten.

**Schon fertig, und die Übersicht sagt „Raum- und Empfänger-Layout noch nicht erstellt“?** Du musst
nicht von vorn anfangen. Öffne den Setup Wizard für diesen Grundriss, geh zu Abschluss und wähle
**Auf die Karte setzen**. Auf der Seite **Räume** hat ein Raum, der auf einem Grundriss, aber nicht
auf der Karte gezeichnet ist, sein eigenes **Auf die Karte setzen**. Im Modus Erweitert hat
**Karten → Aufteilung**, mit **Anordnung** auf **Kartenlagen** gestellt, **Diese Anordnung
übernehmen**.

## Schritt 6. Dein Handy oder deine Uhr verfolgen

PadSpan lernt das Handy oder die Uhr kennen, die du bei dir trägst, damit es dir folgen und damit
kalibrieren kann. Der Schritt ist erledigt, sobald PadSpan einem Handy oder einer Uhr als Gerät einer
Person folgt: einem mit registriertem Schlüssel (IRK) oder einem Handy mit Companion App, für das du
Verfolgen gedrückt hast.

Der Schritt öffnet den Handy-Assistenten, **Dein Handy verfolgen** (im Modus Erweitert unter
**Bluetooth → IRK-Verwaltung**), mit drei Wegen hinein:

- **Ich habe ein Android-Handy**: Öffne in der Companion App
  **Einstellungen → Companion App → Sensoren verwalten → BLE Transmitter**, schalte ihn ein, stell **Transmit power** auf **High** und **Advertise mode** auf
  **Low latency**. Dann öffnet **In „Übersicht“ verfolgen →** die Karte **Dein Handy verfolgen**:
  Wähle **Dieses Handy verfolgen** (im Modus Einfach **Verfolgen**).
- **Ich habe ein iPhone**: die Schritte, um seinen IRK zu bekommen, ihn in Home Assistants Private
  BLE Device einzutragen und ihn zu prüfen: Füg ihn ein und wähle **Prüfen**, und PadSpan sagt, wie
  viele der wechselnden Adressen, die es gerade hört, dieses iPhone sind.
- **Ich habe einen IRK-Capture-ESP32**: Gib den Namen des Geräts ein und wem es gehört, kopple das
  iPhone oder die Apple Watch mit dem ESP32 und speichere den Schlüssel, den PadSpan findet. Entferne
  dann die Kopplung vor dem nächsten Gerät. Stell vorher **BLE Profile** des ESP32 in Home Assistant
  auf **Heart Sensor**. Dieselben Schritte öffnet, egal wie die Schalter stehen, **Einrichtung** in der
  Zeile des iPhones auf der Karte **Dein Handy verfolgen** in der Übersicht.

Bei einer älteren Installation, bei der beide Handy-Schalter aus sind (**Phone Setup Wizard** und
**iPhone-Einrichtungsweg**, unter **Einstellungen → Funktionen**), öffnet der Schritt stattdessen die
Karte **Dein Handy verfolgen** der Übersicht.
[In welchem Raum ist mein Handy?](https://padspan.traks.ca/guides/phone-room-presence/) hat jeden
Schritt, mit Bildern.

## Schritt 7. Kalibrieren

Geh mit deinem Handy durchs Haus, damit PadSpan lernt, wie jede Stelle klingt. Der Schritt ist ab
fünf Kalibrierpunkten oder einem berechneten Modell erledigt.

- Wo **Raum abgehen** an ist, startet **Start →** das Abgehen, 90 Sekunden pro Raum, und **Punkt für
  Punkt** daneben öffnet die Geführte Kalibrierung.
- Wo es aus ist, öffnet **Start →** die Geführte Kalibrierung, und eine Zeile sagt, wie du Raum
  abgehen einschaltest, mit **Diese Einstellung öffnen**.

[Kapitel 11](11-calibration.md) erklärt beides.

Wenn jeder Schritt erledigt ist, sagt die Einrichtung **Dein Haus ist eingerichtet.** und
verschwindet aus dem Menü. Über den Knopf Einrichtung in Karten und über die Übersicht ist sie
weiter da, wenn du einen Schritt ändern willst.

## Mit einem groben Haus beginnen

Kein Grundriss und keine Zeichnung? Die Einrichtung, und Karten, solange es keinen Grundriss hat,
bieten **Mit einem groben Haus aus deinen Home-Assistant-Räumen beginnen** an, solange noch kein Raum
gezeichnet ist. Es läuft nur, wenn du es drückst.

1. Wähle **Zeigen, was angelegt wird**. Es listet jede Etage mit ihren Räumen und alles, was es
   auslässt, mit dem Grund: ein Raum, der schon gezeichnet ist, eine Etage, die schon einen Plan oder
   Räume hat, ein Bereich draußen.
2. Ein Bereich, der in Home Assistant keine Etage hat, kommt auf die Etage, die du dort wählst (die
   erste, wenn du keine wählst).
3. Wähle **Grobes Haus anlegen**.

Für jede Etage ohne Plan legt PadSpan eine leere Etage an, als „grober Anfang“ markiert, mit einem
quadratischen Kasten für jeden Home-Assistant-Bereich darauf, benannt wie der Bereich. Ein Kasten ist
3,5 m breit, etwas größer, wo der Bereich mehr als vier Geräte hat, höchstens 6 m. Deine Geräte
erscheinen sofort in ihren Räumen, wie bei jedem Raum. Sonst ändert sich nichts: kein
Kalibrierpunkt, kein Empfänger und keine Wand wird angefasst, und ein zweiter Druck legt nichts an.

Die Kästen sind Platzhalter fürs Zeichnen der Räume: Bis du sie umformst oder ersetzt, bleibt der Schritt
**Räume zeichnen** der Einrichtung offen, ein echter Plan dieser Etage öffnet mit seinem Räume-Werkzeug, und
**Let Claude draw your rooms** wird dafür weiter angeboten. Für alles andere (wo Menschen und Geräte sind)
sind sie Räume.

Die Kästen sind ein Anfang. Der Hinweis auf dem groben Plan sagt, wie viele noch Kästen sind, mit zwei
Wegen weiter:

- **Räume umformen.** Im Modus Erweitert öffnet das **Karten → Aufteilung** auf dieser Etage:
  verschiebe jeden Kasten, ändere seine Größe, dann **Korrekturen speichern**. Im Modus Einfach öffnet
  es den Räume-Schritt des Einrichtungsassistenten auf dem groben Plan, wo die Kästen gestrichelt
  gezeichnet sind: zeichne den Raum über seinen Kasten.
- **Einen Plan dieses Stockwerks hochladen.** Hochladen, Maßstab festlegen und die Räume zeichnen
  wie in den Schritten 1 bis 3. Der grobe Plan steht dabei nie im Weg.

So oder so setzt **Auf die Karte setzen** (der Abschluss des Assistenten oder der eigene Knopf des
Raums auf der Seite **Räume**) jeden gezeichneten Raum an die Stelle seines Kastens. Der Raum behält
seinen Namen und bleibt so mit seinem Home-Assistant-Bereich verbunden. Einen Kasten, den du unter
Aufteilung umgeformt hast, ersetzt nichts mehr: er gehört dir. Hat eine Etage ihren echten Plan,
kannst du den groben Plan in der Bibliothek löschen. Seine Räume bleiben auf der Karte,
ebenso die Kalibrierpunkte, die auf ihm aufgenommen wurden.

## Kein Grundriss?

Beim Schritt zum Hochladen listet **Kein Grundriss? So bekommst du einen** sechs Wege, den besten
zuerst. Je weiter unten in der Liste, desto grober der Grundriss.

1. **Nach einer vorhandenen Zeichnung suchen.** Die Zeichnungen des Bauträgers oder Architekten, das
   Verkaufsexposé, die Bauakte der Gemeinde, ein Versicherungsgutachten, der Fluchtwegplan an einer
   Wand. Ein PDF geht so hoch, wie es ist; bei Papier reicht ein Foto, gerade über die Seite
   gehalten.
2. **Einen Plan aus einer anderen App importieren.** Ein Haus, das schon anderswo gezeichnet ist,
   kommt maßstabsgetreu herein:
   - **Easy Floorplan** (die Home-Assistant-Karte): Bearbeite die Karte, öffne ihren Code-Editor und
     kopiere alles in eine Textdatei mit der Endung `.yaml`. Ihre Wände, Türen, Fenster und Räume
     kommen herein; ein Raum, der mit einem Bereich in Home Assistant verknüpft ist, heißt wie dieser.
     Die Karte hat keine Einheit, also gib die Breite der Zeichnung (Außenwand bis Außenwand) in das
     Feld über der Datei ein; bleibt es leer, wird der Maßstab aus ihren Türen genommen (jede als
     85 cm), und du misst eine Länge, um ihn genau zu machen.
   - **DXF** aus einem CAD-Programm, als Text gespeichert (nicht binär, nicht DWG). Jede geschlossene
     Polylinie wird ein Raum, benannt nach dem Text darin; Linien und offene Polylinien sind Wände.
     Die Einheit kommt aus der Einstellung der Zeichnung (`$INSUNITS`); eine Zeichnung ohne braucht
     ihre Breite. Liegen die Wände einer Zeichnung auf einem Layer, der nach ihnen benannt ist
     (`WALLS`, `Poly-Walls`, `A-WALL` in den Namen eines CAD-Standards), und trägt dieser Layer die
     meisten ihrer Linien, wie in der DXF einer Raumscan-App, liest PadSpan sie nach ihren Layern: Nur
     der Wand-Layer zeichnet Wände (seine Mittellinien, wo er welche hat), die Türen und Fenster auf
     ihren Layern werden Öffnungen in diesen Wänden, Möbel werden blass gezeichnet, und Bemaßungen
     bleiben weg. Eine geschlossene Polylinie auf dem Wand-Layer in der Größe eines Raums bleibt ein
     Raum. Ist kein Raum darin gezeichnet, wird der Raum genommen, um den die Mittellinien der Wände
     laufen. Ist der Wand-Layer nur ein kleiner Teil der Zeichnung (das Blatt eines Architekten mit
     einem Wand-Layer unter vielen), wird sie wie jede andere gelesen.
   - **Floorplanner**: Exportiere das Projekt (Quick Export, wo dein Projekt es anbietet) und wähle
     die `.fml`-Datei aus dem ZIP oder das ZIP selbst. Ihre Wände, Türen, Fenster und Räume kommen
     herein.
   - **Spatial Context** (die Home-Assistant-Integration, in der du Grundrisse nachzeichnest): Wo Home
     Assistant sie hat, wähle die Etage und drück **Aus Spatial Context lesen**, statt eine Datei zu
     wählen. Die Etage kommt herein, wie du sie dort nachgezeichnet hast: ihre Räume (ein Raum, der mit
     einem Bereich in Home Assistant verknüpft ist, heißt wie dieser), Wände, Türen und Fenster, im
     Maßstab, den du dort mit **Set scale** festgelegt hast (ohne ihn die Breite, die du eingibst, sonst
     ihre Türen). Spatial Context selbst wird nicht geändert, und die Geräte, die du dort platziert hast,
     bleiben weg. Hat Spatial Context für die gewählte Etage nichts nachgezeichnet, fragt PadSpan, welche
     seiner Etagen es ist.

   Wähle die Etage und die Datei (höchstens 2,8 MB). Hat die Datei mehrere Etagen, fragt PadSpan, welche
   es ist; eine Easy-Floorplan-Etage, die mit der gewählten Etage in Home Assistant verknüpft ist, wird
   von selbst genommen. Was PadSpan nicht nutzt (Geräte und ihre Entitäten, Möbel, Texte, gerade
   gezeichnete Kurven), steht in der Meldung und neben den Räumen auf dem Plan. Die Räume der Datei
   sind Umrisse, keine neuen Räume: Wähle jeden Home-Assistant-Raum in der Liste und drück **Den Umriss
   nehmen, den die Datei** ihm **gibt** (oder **Stattdessen einen gescannten Umriss nehmen** und klick
   in einen hinein), so bleiben deine Räume deine Bereiche in Home Assistant.
3. **Die Etage mit einem iPhone oder iPad scannen.** Dafür brauchst du ein Pro-Modell mit LiDAR
   (iPhone 12 Pro oder ein neueres Pro, iPad Pro 2020 oder neuer). Installiere OpenPlan3D, eine
   kostenlose Raumscan-App (**OpenPlan3D im App Store** führt dorthin). Tippe darin auf „Start
   Scanning“ und geh langsam durch den Raum, das Handy auf jede Wand gerichtet, Türen offen und Licht
   an. Du scannst einen Raum nach dem anderen; wenn die App dich in den nächsten Raum weitergehen
   lässt, mach weiter. Tippe beim fertigen Scan auf die Taste ↑ (unten rechts), dann auf „Export CAD
   Drawing (DXF)“ und auf „Save to Files“. Wähle ihre Etage, wähle die Datei, und PadSpan zeichnet den
   Grundriss maßstabsgetreu, ohne dass du etwas messen musst: die Wände, die Türen und Fenster als
   Öffnungen, die Möbel blass. Wo jeder Raum ist, sagst du trotzdem selbst. Eine andere RoomPlan-App
   geht auch, wenn sie USDZ oder RoomPlan JSON exportiert; ein DXF geht, wenn seine Ebenen die Wände
   benennen, wie die von OpenPlan3D und Polycam. Ein DXF ohne Einheit lässt sich hier nicht lesen
   (es gibt keine Breite einzutippen): Exportiere es noch einmal mit einer Einheit, oder gib es unter
   **Einen Plan aus einer anderen App importieren** ein, wo du seine Breite eintippen kannst.
   **Welcher Raum ist es?** ist freiwillig. Wählst du den gezeichneten Raum, von dem der Scan ist,
   kommt er in diesen Raum, nach seinen Wänden gedreht und mittig, auch wenn der Maßstab des Grundrisses
   nicht stimmt; lässt du **PadSpan soll es herausfinden**, wird er wie bisher platziert. Nur ein Scan
   von einem Raum kommt in einen einzelnen gewählten Raum. Bei einem Scan über mehrere nebeneinander
   liegende Räume (Küche und Wohnzimmer offen ineinander) wählst du einen und hakst die anderen unter
   **Er umfasst auch:** an: Er kommt über alle zusammen, und die Prüfung der Plangröße passt ihn an
   sie zusammen an. Lassen die Wände des Scans zwischen zwei Räumen einen offenen Durchgang ohne Wand
   oder Tür, bis 1,5 m breit, schließt PadSpan den Umriss darüber und behält die Lücke als Öffnung;
   die Meldung nach dem Scan bittet dich zu prüfen, ob es ein Durchgang ist und kein Glas. Eine Tasche
   hinter einer Lücke, die nur fehlende Wandstücke schließen (eine Nische, ein Erker oder ein durch eine
   Türöffnung gesehener Flur: ein Scan kann sie nicht unterscheiden), bleibt im Raum, und die Meldung
   nach dem Scan bittet dich zu prüfen, ob sie zum Raum gehört; um einen Kaminvorsprung mit fehlenden
   Seiten geht der Umriss herum.
   Ein Scan eines ganzen Stockwerks, dessen Räume auf mehreren Grundrissen nachgezeichnet sind,
   korrigiert jeden Grundriss nach seinen eigenen Räumen, in einem Zug mit einem Rückgängig; hat der
   Scan einen Umriss um sie alle, werden die Grundrisse zusammen korrigiert, als ein Stockwerk, und
   die Prüfung sagt es. Hak dort einen Grundriss ab, um ihn zu lassen, wie er ist.
   Nennt der Scan selbst die Art seines Raums (ein USDZ
   oder RoomPlan JSON ab iOS 17), oder passen zwei Räume etwa gleich gut, fragt PadSpan vor dem
   Zeichnen, welcher Raum es ist, die passenden Räume zuerst. Ein DXF, das in Fuß oder Zoll gezeichnet
   scheint, während sein Kopf Meter sagt (oder umgekehrt), wird vor dem Zeichnen so benannt: **In Fuß
   lesen** (oder die genannte Einheit) liest es so, **So lassen, wie es ist** zeichnet es, wie es ist.
   Mit **Möbel aus Scans** (in der ⋯-Liste der 3D-Ansicht) erscheinen die Möbel eines DXF-Scans als
   schlichte Kästen, Art und Höhe jedes Stücks aus seiner Grundfläche geschätzt.
   **Schritt für Schritt führen** zeigt dieselben Schritte einen Bildschirm nach dem anderen, fürs
   Handy gemacht, und gibt dir eine Adresse, die du dem schicken kannst, der den Scan macht.

   Auf einem iPhone oder iPad kommt das Scannen zuerst, wenn du eines mit LiDAR hast: **Diesen Raum
   mit deinem iPhone scannen** (es nennt dein Gerät) steht über den Wegen zu einem Grundriss, und
   **Karten → Hochladen** bietet es für eine Etage ohne Grundriss an. Gehört das Gerät mit LiDAR
   jemand anderem, gibt **Scannt jemand anderes? Schick ihm die Anleitung** unter den Schritten des
   Scans die Adresse der Anleitung. Während du im App Store oder in der Scan-App bist, merkt sich das Handy den Schritt, bei
   dem du warst: Öffnest du PadSpan innerhalb von zwei Stunden, nachdem du es verlassen hast, wieder,
   macht die Anleitung nach dem Bildschirm der App weiter, oder bei der Datei, wenn du schon gescannt
   hast. Ein Grundriss aus einem Scan braucht PadSpan Pro oder das Add-on Erweiterte Kartenerstellung.
4. **Die Karte deines Saugroboters nutzen.** Ein Valetudo-, Dreame- oder Xiaomi-Saugroboter, den Home
   Assistant sieht. Schalte **Einstellungen → Funktionen → Experimentelle Funktionen →
   Saugroboter-Import** ein, nimm dann **Karten → Aufteilung → 🤖 Import from a robovac** und
   **Add as a new map**. Daraus wird ein Grundriss mit seinen Räumen; Räume, die du schon hast, bleiben
   erhalten. Auf einer Etage, die schon einen Grundriss und Räume hat, wird sie stattdessen an ihnen
   ausgerichtet ([unten](#die-karte-des-saugroboters-auf-einer-etage-mit-räumen)). Das braucht PadSpan
   Pro oder das Add-on Saugroboter.
5. **Selbst zeichnen und fotografieren.** Auf weißem Papier, zuerst die Außenwände, dann die Wände
   zwischen den Räumen, mit einer Lücke für jede Tür. Schreib die Länge einer langen Wand quer und
   einer längs dazu. Fotografier es von direkt oben. **Ich habe meine Skizze: hochladen** hakt im
   Formular „meine eigene Skizze“ für dich an, und der Schritt zum Maßstab nimmt eine Länge in jede
   Richtung.
6. **Mit einer leeren Etage beginnen.** Gib Breite und Tiefe der Etage ein (grob reicht), wähle ihre
   Etage und **Leere Etage anlegen**. PadSpan legt eine leere Etage dieser Größe an, mit einer Linie
   pro Meter; zeichne jeden Raum an seinen Ecken darauf und zähl dabei die Linien.

Zwei weitere Wege, im Modus Erweitert, unter **Karten → Aufteilung**:

- **Räume in Metern, ohne Bild.** Gib den genauen Namen des Bereichs in **Name des neuen Raums** ein,
  wähle **+ Raum hinzufügen**, zieh ihn in Form und wähle **Korrekturen speichern**. Die Kalibrierung
  braucht trotzdem einen Grundriss mit Maßstab.
- **Sweet Home 3D.** **📐 Grundriss importieren (.sh3d)** liest die Räume aus einer
  Sweet-Home-3D-Datei, als Vorschlag für diese Etage, den du prüfst und bearbeitest, bevor du ihn
  übernimmst. Mit **RoomPlan Import** an, unter Einstellungen → Funktionen, liest derselbe Knopf
  einen Raumscan (mit PadSpan Pro oder dem Add-on Erweiterte Kartenerstellung).

[Welcher Grundriss für Home Assistant?](https://padspan.traks.ca/guides/floor-plans/) und
[Dein Saugroboter hat deinen Grundriss schon gezeichnet](https://padspan.traks.ca/guides/robot-vacuum-floor-plan/)
gehen weiter. [Mehr aus deinem Saugroboter herausholen, mit PadSpan](https://padspan.traks.ca/guides/robot-vacuum/)
geht alles, was unten über den Saugroboter steht, in der Reihenfolge durch, in der du darauf triffst.

### Galerien in einem Raumscan

Eine Galerie (ein Loft, eine Empore) über einem offenen Raum zeigt sich in einem Scan, der seine
Höhen behält. Exportiere den Scan in OpenPlan3D als **Full Dataset ZIP** und gib PadSpan diese ZIP:
Es liest den Scan darin (`room.json`) mit allen Höhen. Wie groß die ZIP mit ihren Fotos auch ist, gesendet
wird nur der Scan darin. (USDZ, RoomPlan-JSON und DXF werden gelesen wie bisher.) Scanne den Raum langsam von seinem Boden aus und richte das Handy auch auf Geländer und
Kante der Galerie; wer auch oben auf der Galerie ihren Boden scannt, macht PadSpan sicherer.

Wo die Höhen eine Galerie zeigen (ein Geländer weit oben, Wände, die auf ihr stehen, ihr eigener
Boden, Wände, die darunter niedriger sind als daneben), sagt es die Zeile des Scans in **Karten →
Bibliothek**: **Dieser Scan zeigt 2 Galerien**. **Galerien ansehen** zeichnet jede über den Scan,
ihre offenen Kanten durchgezogen, wo ein Geländer gesehen wurde, gestrichelt, wo keines, und sagt,
wie hoch ihr Boden über dem Boden darunter liegt. Miss das mit einem Maßband nach: Es ist das Maß
des Scans.

- **Behalten** setzt die Galerie ins Haus, nach einer Sicherung. Sie kommt auf die Etage des Hauses
  in ihrer Höhe (eine Etage, deren Grundhöhe höchstens 0,35 m davon abweicht, wie es unter
  **Etagenhöhen** steht), als Raum mit einem Namen deiner Wahl, dort, wo der Scan liegt. Ein dort
  schon gezeichneter Raum gilt als die Galerie. Ihre offenen Kanten werden Signalwände **Offen
  (Galerie)**, mit Geländer, wo der Scan eines gesehen hat, und der Raum darunter bekommt seine volle
  Höhe (**Ceiling height**, **Reicht bis**), damit das 3D-Haus den offenen Teil hoch zeichnet.
- **Keine Galerie** legt sie beiseite; im Haus ändert sich nichts.
- **Rückgängig** nimmt zurück, was „Behalten“ geschrieben hat, jedes nur, solange es so ist, wie
  „Behalten“ es hinterlassen hat (ein Raum, in den du seitdem einen Empfänger gesetzt oder den du
  umgeformt hast, bleibt). Die Sicherung liegt unter **Verwalten → Daten → Sichern und
  Wiederherstellen**.

„Behalten“ wartet, bis der Scan an seinem Grundriss ausgerichtet ist (beim Hinzufügen ohne Zweifel,
wie herum, auf seinen Raum gelegt, oder von Hand ausgerichtet, über **Größe des Grundrisses prüfen**), damit die Galerie
dort landet, wo sie wirklich ist. Es braucht auch eine Etage in der Höhe der Galerie: PadSpan legt
nie eine Etage an. Ist die Galerie eine eigene Ebene, lege sie in Home Assistant als Etage an
(Einstellungen → Bereiche, Labels & Zonen), gib ihr ihre Höhe als **Grundhöhe** unter
**Etagenhöhen**, und „Behalten“ setzt die Galerie dorthin.

### Ein Scan mehrerer Geschosse, gebogene Wände und Raumnamen

Ein RoomPlan-Scan, der eine Treppe hinauf aufgenommen wurde, hält mehr als ein Geschoss. Jedes
Geschoss ist jetzt eine eigene Etage: Fügst du so einen Scan hinzu, fragt der Scan-Schritt **Dieser
Scan hat mehrere Geschosse. Welches ist die oben gewählte Etage?** und nennt jedes mit dem Namen,
den die Scan-App ihm gibt, wo die Datei einen hat (sonst **Geschoss 1**, **Geschoss 2**, mit seiner
Höhe über dem untersten), und zeichnet nur dieses Geschoss. Die Meldung danach sagt, auf welche
Etage jedes andere Geschoss gehört, nach der Reihenfolge deiner Etagen (das Geschoss darüber auf die
Etage darüber); wähle diese Etage und nimm dieselbe Datei noch einmal, dann wird ihr Geschoss ohne
Frage gezeichnet. Weichen die Höhen der Geschosse in der Datei um mehr als 0,6 m von deinen
**Etagenhöhen** ab, sagt sie das. Ein Scan mit einem Geschoss wird gelesen wie immer.

Eine Wand, die der Scan als gebogen gesehen hat, wird als kurze gerade Stücke entlang ihrer Biegung
gezeichnet, wo beide Enden an die Wände daneben stoßen; sonst bleibt sie eine gerade Linie zwischen
ihren Enden, wie bisher. Wände werden nie rechtwinklig gemacht: Eine schräge Wand behält ihren
Winkel.

Eine Wand, deren Oberkante entlang der Wand schräg verläuft oder springt (eine Decke, die über dem
offenen Teil eines Raums höher springt), bleibt mit ihrer Oberkante beim Scan. Das 3D-Haus hält eine
Höhe je Raum, also wird sie dort noch nicht gezeichnet.

RoomPlan benennt die Räume, die es erkennt (Küche, Schlafzimmer, Wohnzimmer, Esszimmer, Bad).
Zeichnest du einen Raum auf einem gescannten Grundriss, wird ein gescannter Umriss, dessen Name
diesen Raum meint, dafür angeboten: **Den Umriss verwenden, den der Scan Küche nennt, für …**.
Umbenannt wird nichts.

### Treppen in einem Raumscan

Wo ein RoomPlan-Scan eine Treppe nennt, sagt es seine Zeile in **Karten → Bibliothek**: **Dieser
Scan zeigt eine Treppe**. **Treppe ansehen** zeichnet jeden Lauf über den Scan, seine Steighöhe
(miss sie mit einem Maßband nach) und wohin er gehört: Eine Treppe gehört zu der Etage, von der sie
nach oben führt, also kommt ein Lauf, der auf dem Boden des Scans steht, dorthin und führt zur Etage
darüber, und einer, dessen oberes Ende auf dem Boden des Scans liegt, auf die Etage darunter.

- **Behalten** setzt den Lauf als gerade Treppe in Live Aboard, nach einer Sicherung, dort, wo der
  Scan liegt. Ein Scan weiß nicht, welches Ende unten ist: Prüf das in **Einrichten** (Furnish) von Live Aboard
  und dreh die Treppe, wenn nötig. Ein Lauf, der dort schon steht, wird nicht doppelt angelegt.
- **Keine Treppe** legt ihn beiseite; nichts ändert sich.
- **Rückgängig** nimmt das Stück wieder weg, solange es so ist, wie „Behalten“ es hinterlassen hat.

„Behalten“ wartet, bis der Scan an seinem Grundriss ausgerichtet ist, Live Aboard an ist
(**Einstellungen → Funktionen**) und du PadSpan Pro oder das Add-on Erweiterte Kartenerstellung hast,
und sagt, was fehlt.

### Scan-Verlauf: Jeder Scan eines Ortes baut auf den früheren auf

Jeder Scan, den du hinzufügst, behält einen Eintrag: wann, welche Art Datei, was ihn gemacht hat, wo
die Datei es sagt, die Etage und die Räume, die er abdeckt, wo er hingelegt wurde, alles, was er
gesehen hat (Wände mit ihren Höhen und Oberkanten, Türen, Fenster und Öffnungen mit ihren Höhen,
Treppen, Möbel, Bodenflächen, Raumnamen) und die Grundrisse, die nach ihm korrigiert wurden
(**Größe des Grundrisses prüfen**). Die Zeile des Scans zeigt wann und woher in einer Zeile. Der
Eintrag bleibt, wenn der Grundriss des Scans gelöscht wird. Scans aus früheren Versionen werden aus
ihren Grundrissen gelesen, wie sie sind.

Ein Raum, ein offener Bereich oder eine Etage, die mehr als einmal gescannt wurde, ist ein Ort
(dieselben Räume, oder Umrisse, die sich größtenteils decken), und seine Scans bauen aufeinander auf,
der älteste zuerst:

- Jeder Scan wird an den schon bekannten Wänden und ihren Türen ausgerichtet, im Rahmen des Hauses;
  der erste liegt, wo er hingelegt wurde, und das Haus bewegt sich nie. Der erste ist der Scan, den du
  zuletzt selbst platziert hast, solange er dort liegt (im Ausrichten-Editor unter Karten oder auf der
  Ausrichten-Seite der iPhone-App ausgerichtet, was PadSpan beim Scan vermerkt, wo er bewegt wurde, und
  vergisst, wenn ein Rückgängig ihn zurücklegt; oder der Scan, von dem aus die Korrektur eines Raumscans
  gemacht wurde); sonst einer, der auf andere Weise von Hand platziert wurde (ein Ausrichten vor dieser
  Version, ein Übernehmen), der neueste; sonst der älteste, den keine Korrektur nur verschoben hat. Ein
  Scan, den eine Korrektur nur verschoben hat, als sie die Räume eines anderen Scans auf ihre legte, ist
  deiner zum Verschieben, aber nie der erste (wo eine Korrektur jeden Scan eines Ortes verschoben hat, ist
  es sein ältester, und nichts wird auf ihn gelegt außer auf deinen Knopfdruck); er wird weiter gesucht,
  und wo er sich am Ort ausrichten lässt, bietet seine Karte an, ihn dorthin zurückzulegen. Zwei Scans werden nur dort
  aufeinandergelegt, wo die Wände keines von beiden den Boden durchschneiden, den der andere frei gesehen
  hat: mehr als ein Meter Wand, zusammengerechnet, quer über diesen Boden von einer Seite zur anderen
  (durch eine Türöffnung, eine Lücke bis 0,9 m zwischen zwei Wänden auf einer Linie, eine T-Kreuzung oder
  eine Ecke, an der sich Wände kreuzen) oder rund um etwa einen Quadratmeter davon (innerhalb seines Umrisses,
  mehr als 0,6 m von seinen Wänden und den Rändern seines Umrisses entfernt), verhindert das Ausrichten, wie
  nah die übrigen Wände auch liegen. Eine Wand, die nur von einer Seite in diesen Boden hineinreicht oder frei
  darin steht, auch mit ihren eigenen Rücksprüngen, Ecken oder T-Kreuzungen (Glas, eine halbhohe Wand oder ein
  Geländer, das mehr als 0,6 m vor den anderen Wänden endet), eine Wand 0,5 m oder mehr über dem Boden (das Geländer einer Galerie) und eine Linie, an
  der der Umriss eines älteren Scans nur über eine Öffnung geschlossen wurde, zählen nicht; und ein Scan,
  den du selbst platziert hast, wird genommen, wo du ihn hingelegt hast (ein wenig nachgerückt), nie
  dadurch abgelehnt. Ein Scan, den sein Hochladen platziert hat und der sich nahe seiner Stelle nicht
  ausrichten lässt, wird weiter gesucht (auch gedreht), ebenso ein älterer, von Hand platzierter.
- Jedes Detail wird nach seiner Lage zugeordnet (nie nach den IDs der Scan-App, die sich von Scan zu
  Scan ändern): eine Wand innerhalb des eigenen Fehlers eines Scans (5 cm) von einer bekannten Wand,
  eine Tür oder ein Fenster innerhalb 0,5 m, ein Möbel oder eine Treppe derselben Art innerhalb 0,6 m
  (das nächste zuerst, jedes einmal), eine Bodenfläche in derselben Höhe, ein Raumname innerhalb 1,5 m.
- Was ein späterer Scan hinzufügt, bleibt, und nichts, was ein früherer Scan gesehen hat, geht
  verloren, weil ein späterer es nicht gesehen hat. Was zwei oder mehr Scans gesehen haben, wird eins,
  besser als jeder allein: Wo sie innerhalb von 10 cm übereinstimmen (etwa dem doppelten eigenen Fehler
  eines Handyscans; 15 cm bei einem Möbel, dessen Umriss ein Scan weniger genau trifft), liegen eine Wand, eine Tür oder ein Fenster und ein Möbel dort, wo sie
  übereinstimmen, jeder Scan danach gewichtet, wie sicher er sich war (RoomPlan sagt hoch, mittel oder
  niedrig für jede Wand, Tür, jedes Fenster und Möbel). Eine Wand behält das Meiste, was ein Scan von
  ihr gesehen hat, ihr längstes Stück; eine gemessene Höhe schlägt immer eine, die ein DXF nur geraten
  hat.
- Zwei Dateien aus einer Aufnahme (ein DXF und das RoomPlan-JSON desselben Scans) sind ein Scan: Sie
  zwei Dateiarten (oder dieselbe Datei zweimal), innerhalb einer halben Stunde hinzugefügt, deren Wände
  fast überall auf den Zentimeter übereinanderliegen, was zwei getrennte Scans nie tun. Ein später
  hinzugefügter Scan oder eine zweite Datei derselben Art ist ein neuer Scan-Durchgang, wie ähnlich seine
  Wände auch sind. Jedes Detail nimmt, was die Datei gemessen
  hat (Größen, Höhen und Arten von RoomPlan vor den Schätzungen eines DXF).
- Möbel folgen dem neuesten Scan (danach, wann er gemacht wurde: an dem Tag, den seine Datei nennt,
  sonst als er hinzugefügt wurde), der einen Raum ganz gesehen hat (seine Wände und seinen Boden) und
  dort Möbel hat: Ein Möbel, das er gesehen hat, bleibt, und eines, das nur ältere Scans in diesem Raum
  hatten, ist weg (ganz: seine Wände entlang der Wände, die ein Scan dort gemessen hat, und sein Boden).
  Ein Möbel, das zwei Scans mehr als 15 cm, bis 0,6 m auseinander gesehen haben (verrückt, oder der
  Umriss eines Scans etwas daneben), wird einmal gezeichnet, nie doppelt und nie auf halbem Weg: dort,
  wo der neueste von ihnen, der seinen Raum ganz gesehen hat, es gesehen hat, sonst dort, wo es vorher
  gesehen wurde. Zwei, die weiter auseinander gesehen wurden, sind zwei Möbel, außer der neuere Scan hat
  den Raum ganz gesehen: Dann bleibt nur sein Möbel. Ein neuerer Scan, der nur einen Teil eines Raums gesehen hat, fügt seine Möbel hinzu und
  entfernt oder verschiebt nichts, ebenso ein Scan ohne Möbel dort (ein DXF, das ohne seine Möbel
  exportiert wurde). Nach Möbeln wird nie gefragt.
- Ein Detail, das nur ein Scan gesehen hat und bei dem er unsicher war, wird heller gezeichnet, nie
  weggelassen. Ebenso ein Teil eines Scans, der außerhalb aller auf dem Plan gezeichneten Räume liegt
  (ein Raum, der noch nicht gezeichnet ist), und die Karte sagt, wo. Ebenso ein Möbel, das ein Scan
  durch eine Öffnung gesehen hat, jenseits des Raums, den er gemessen hat (größtenteils außerhalb des
  Bodens dieses Scans): Die Karte sagt es, und es entscheidet nie über die Möbel eines Raums.

Alles, was Scans liest, liest den Ort als eins: **Möbel aus Scans** in Live Aboard und im Atlas,
**Vermutung des Scans platzieren** und **An den Scan anpassen** in Furnish, die Verbindungen der Räume, die
Treppen und Galerien, die ein Scan anbietet (jede einmal je Ort, auf der Zeile eines Scans; die andere
sagt, welcher), die Größenprüfung eines Grundrisses (eine andere Datei desselben Scans ist keine zweite
Meinung), die Prüfung der Etagenstapelung und der Nutzungsbericht. Ein Scan, der sich nicht am Rest
seines Ortes ausrichten lässt (die meisten seiner Wände dort liegen auf nichts, was die anderen gesehen
haben, oder stehen, wo sie freien Boden gesehen haben), gehört nicht dazu, bis du ihn ausrichtest: Er
wird für sich gezeigt, wo er steht, heller gezeichnet, ohne Raumverbindung von ihm, und keines seiner
Möbel, das auf dem Ort steht, wird gezeichnet (nie ein zweiter Satz über den eigenen des Ortes). Ein Ort
aus einem Scan, dessen Wände dort, wo er steht, nicht auf den Räumen des Plans liegen, wird ebenfalls
heller gezeichnet, ohne Raumverbindung von ihm, seine Karte sagt, ihn auszurichten, und er wird nie von
selbst neu platziert. Ein auf den äußeren Linien der Außenwände gezeichneter Plan wird so gelesen: Der
Scan eines Raums, richtig platziert, liegt auf ihm (seine Wände bis 0,5 m innerhalb des Außenrands des
Plans). Ein Scan, dessen Grundriss du auf ein anderes Stockwerk
verschoben hast, wird auf jenem Stockwerk für sich gezeigt (er wird nie auf die Räume dieses
Stockwerks gelegt). Ein Scan, dessen Bild du nach dem
Hinzufügen zuschneidest, drehst oder erweiterst, fällt aus seinem Ort heraus: Was er gesehen hat, läge
an der falschen Stelle, also wird es nicht genutzt (seine Möbelvorlage geht wie bisher auch).

**Der Ort liegt über jedem Raum, den er abdeckt.** Welche Räume ein Ort abdeckt, wird daraus ermittelt,
wo er jetzt liegt, auf dem Stockwerk, zu dem seine Scans hinzugefügt wurden (solange ein Grundriss von
ihm noch dort ist): ein gezeichneter Raum, der zu 60 % darin liegt. Ein Scan, den eine ältere Version auf weniger Räume gelegt hat, als er abdeckt, oder
der aus den Räumen ragt, auf die er gelegt ist (ein offenes Wohnzimmer mit Küche, nur auf das
Wohnzimmer gelegt, ragt in die Nachbarräume), wird nach dem Update einmal von selbst neu platziert,
wo beides gilt: Jeder Scan des Ortes liegt sicher noch dort, wo sein Hochladen ihn hingelegt hat,
richtet sich am Ort aus und dreht sich dabei höchstens um 4°, und seine Lage über jedem Raum, den er abdeckt, deckt sie deutlich besser ab als dort, wo er liegt (nie ein
Ort aus einem Scan, dessen Wände nicht auf den Räumen des Plans liegen). Dann wird er nach einer
PadSpan-Sicherung über jeden Raum gelegt, den er abdeckt, alle Dateien und Scans des Ortes zusammen;
sonst wird er gezeichnet, wo er liegt, seine Teile außerhalb der gezeichneten Räume heller, und seine
Karte bietet **Platzieren** an. Er wird
dort zurechtgerückt, wo er liegt, nie in einen anderen Raum getragen und nie mehr als 15° gedreht.
Seine Zeile sagt **Neu über … platziert**, und seine Karte hat **Rückgängig** (solange ihn seitdem
nichts bewegt hat). Ein neuer Scan, durch den sein Ort mehr Räume abdeckt, platziert ihn genauso neu,
auch einen schon einmal neu platzierten (außer du hast ein Neu-Platzieren von ihm rückgängig gemacht);
das frühere Rückgängig bleibt. Ein neuer Scan, der keinen Raum hinzufügt, bewegt nichts von selbst (die
Karte bietet es weiter an). Ein Scan, den du von Hand ausgerichtet oder auf ein anderes Stockwerk
verschoben hast, oder einer, bei dem PadSpan
sein Hochladen nicht sicher kennt (hinzugefügt, bevor Scans Einträge hatten, ohne Notiz, wohin sein
Hochladen ihn gelegt hat), wird nie von selbst über die Räume gelegt: Seine Karte fragt **Dieser Scan deckt … ab.
Über beide platzieren?**, und **Platzieren** tut dasselbe, mit Sicherung und Rückgängig, alle Scans
des Ortes zusammen, die sich ausrichten lassen (einer, der sich nicht ausrichten lässt, bleibt, wo er
ist, bis du ihn ausrichtest; ein von Hand ausgerichteter bleibt danach deiner: Ein späterer Scan platziert
ihn nie von selbst neu). Eine wiederhergestellte
PadSpan-Sicherung platziert nie etwas von selbst neu, wann immer sie gemacht wurde.
Kalibrierpunkte, Empfänger und Raumumrisse bewegen sich nie mit einem Scan (auf dem Grundriss eines neu
platzierten Scans werden sie dort neu gezeichnet, wo sie sind); der Umriss eines Raums ändert sich nur,
wenn du **Neuen Umriss übernehmen** drückst.

**Ein Ort liegt, wo du ihn platziert hast.** Ein Ort, der auf einem von Hand platzierten Scan liegt,
wird nie von selbst an die gezeichneten Räume angepasst: Seine anderen Scans, die sich daran ausrichten
lassen und daneben liegen, werden darauf gelegt. Einmal nach dem Update (und wenn ein neuer Scan den Ort
mehr Räume abdecken lässt) werden sie von selbst auf einen Scan gelegt, den du selbst platziert hast, nach
einer PadSpan-Sicherung, alle zusammen oder keiner: nur wo jeder von ihnen sicher von seinem Hochladen
platziert wurde (nie einer, der hinzugefügt wurde, bevor Scans Einträge hatten, und dessen Platzierung beim
Hochladen niemand vermerkt hat, und nie einer, von dem aus eine Korrektur gemacht wurde), sich höchstens um
4° dreht und die Hälfte seines Bodens dort behält, wo er lag. Sie folgen deinem Ausrichten auch dort, wo es
neben dem gezeichneten Raum liegt. Die Karte sagt dann **Auf den Scan ausgerichtet, den du von Hand
platziert hast.** und hat **Rückgängig**. Sonst, und auf einem Scan, der auf andere Weise von Hand
platziert wurde, fragt die Karte anstelle der Frage nach den Räumen: **Dieser Ort steht auf dem Scan, den
du von Hand ausgerichtet hast. Seine anderen Scans darauf legen?** (sonst **Die anderen Scans dieses Ortes
auf den Scan legen, auf dem er steht?**), und **Platzieren** tut es. Der Scan, auf dem er liegt, bewegt
sich nie von selbst.

Die Zeile des Scans sagt **Ein neuer Scan von …**, und **Den Ort ansehen** zeichnet, was die Scans
zusammen wissen, über diesen Scan, sagt, wie viele Scan-Dateien und Aufnahmen (Scan-Durchgänge) er hat,
wie viele Details zwei oder mehr Scans gesehen haben und bei wie vielen ein Scan unsicher war, listet
jeden Scan mit dem, was er hinzugefügt hat (einer, der doppelt exportiert wurde, zählt einmal),
und sagt, welche Galerien die Scans zusammen zeigen: Die Galeriesuche liest sie alle auf einmal, so
wird eine Galerie gefunden, die jeder nur zum Teil gesehen hat, und auf der Zeile des neuesten Scans
unter **Galerien ansehen** angeboten.

- Eine Wand mehr als 10 cm (und höchstens 0,6 m) neben der Stelle, wo frühere Scans sie hatten, oder
  eine Treppe an anderer Stelle, ist eine Änderung: **Die des späteren Scans übernehmen** oder **Das
  Bisherige behalten**. Eine so weit entfernte Wand wird nie gemittelt.
- **Weglassen** nimmt einen Scan aus dem Ort heraus (**Wieder aufnehmen** holt ihn zurück).
- **Neuen Umriss übernehmen** gibt einem Raum den Umriss des neuen Scans, auf den Ort gelegt, nach
  einer Sicherung, auch auf seinem Grundriss; **Wie gezeichnet lassen** lässt ihn; **Rückgängig**
  setzt ihn zurück. Empfänger, Kalibrierpunkte, Signalwände und Möbel bleiben, wo sie sind.

Vor jeder Antwort wird eine Sicherung angelegt. Ein Ort, der mehrere Räume abdeckt (ein offener
Grundriss), bietet jedem Raum seinen eigenen Teil des Umrisses der Scans an, mit eigenem **Neuen Umriss
übernehmen** und **Rückgängig**: was in diesem Raum liegt, und bis zu 0,6 m jenseits seiner
gezeichneten Wände, wo die Scans weiter gesehen haben (weiter ist ein noch nicht gezeichneter Raum,
niemandes), nie auf dem Boden eines anderen gezeichneten Raums; die Linie zwischen zwei Räumen, die er
abdeckt, bleibt, wo sie gezeichnet aneinanderstoßen. Ein Raum, von dem die Scans weniger als 60 %
gesehen haben, wird nicht angeboten (sein Umriss würde ihn verkleinern). Übernehmen ändert nur diesen
Raum.

### Die Karte des Saugroboters auf einer Etage mit Räumen

Hat die Etage schon einen Grundriss und Räume, richtet der Import die Karte des Saugroboters an ihnen
aus und lässt deine Räume, wie sie sind (bei einer Karte von der Adresse oder der Kartenkamera des
Saugroboters; eine Kartendatei kann den Saugroboter nicht verknüpfen). Unter der Vorschau zeichnet **An den
Räumen dieser Etage ausrichten** die Karte des Saugroboters dort über die Räume der Etage, wo sie am
besten passt, mit deinen Raumnamen, ihrem Wert und dem Raum, in dem jeder Raum des Saugroboters landet.
Hat seine Karte noch keine eigenen Räume, wird sie an der Fläche ausgerichtet, die sie abdeckt.
Passt es nicht ganz, zieh die Karte des Saugroboters, oder schieb sie und dreh sie mit den Tasten
daneben um eine Vierteldrehung; gibt es keine Anpassung vorzuschlagen, legt **Von Hand platzieren**
sie in die Mitte der Etage. **Saugroboter mit dieser Etage verknüpfen (deine Räume bleiben)** verknüpft
ihn dann, damit er live auf dieser Etage erscheinen und in deinen Räumen fahren kann. Vorher wird
nichts gespeichert. Wo die Integration des Saugroboters seine Kartendaten liefert, zeichnet die Vorschau
Boden und Wände des Saugroboters unter deine Räume, wie seine Karte es tut (unten).

Ein Saugroboter kann seine Karte verlieren und eine neue anlegen. Seine Karte (die zum Gedrückthalten)
sagt dann, dass sich seine Karte geändert hat, mit **Seine Karte neu an seine Etage anpassen**:
unter Karten → Aufteilung liest das die Karte des Saugroboters noch einmal (**Karte des Saugroboters neu
anpassen**, unter seiner Verknüpfung), sagt, ob sie sich seit dem Verknüpfen verschoben hat, und
**Neu verknüpfen (deine Räume bleiben)** verknüpft ihn wieder. Die frühere Karte des Saugroboters bleibt
bei den Grundrissen der Etage, bis du sie entfernst. Ein Saugroboter der Dreame-Familie, der auf seiner
Karte eingerichtet ist, bietet zuerst an, seine gespeicherte Karte aus ihrer Kopie wiederherzustellen
(Schritt 1 unter [Ein Saugroboter über Home Assistant](#ein-saugroboter-über-home-assistant)).

### Raumortung mit dem Saugroboter

Ein Saugroboter mit Valetudo, dessen Karte so importiert wurde, kann PadSpan auch helfen, deine Räume
zu lernen. Das ist freiwillig, und nichts passiert, bis du eine Fahrt startest. Kleb einen
Bluetooth-Beacon mit fester Adresse (iBeacon oder Eddystone) oben auf den Saugroboter, weg vom
Laserturm. Kein AirTag und kein Tile: deren Adressen ändern sich ständig. PadSpan hört nie den
Saugroboter selbst, nur den Beacon auf ihm.

Die Funktionen des Saugroboters (seine Karte als Grundriss, der Saugroboter im Atlas und im 3D-Haus
mit seiner Karte, die Raumortungsfahrten, **Fehler finden** und das WLAN beim Saugen) brauchen PadSpan
Pro oder das Add-on Saugroboter ([Kapitel 25](25-padspan-pro.md#add-ons)); ein Bright-Pro-Schlüssel
hat sie auch. Ohne eins davon wird der Saugroboter nicht gezeichnet, und der Import
und **Fahrt starten** sagen, was sie brauchen. Nichts Gespeichertes wird gelöscht: Die Verbindung,
die Karte und frühere Fahrten bleiben, **Stopp** und **Diese Fahrt rückgängig machen** gehen immer,
und mit einem Schlüssel kommt alles zurück. Dasselbe Add-on gilt für einen Saugroboter über Home
Assistant ([unten](#ein-saugroboter-über-home-assistant)).

Der Saugroboter erscheint im Atlas und im 3D-Haus, solange seine Live-Position an ist und der
Saugroboter-Import eingeschaltet ist, ob dort Personen und Tags gezeigt werden oder nicht. Halte
ihn gedrückt, oder drück den runden Saugroboter-Knopf in der Ecke des Atlas
([unten](#der-saugroboter-im-atlas-und-seine-reinigungs-presets)), um seine Karte zu öffnen. Bei einem Saugroboter mit Valetudo spricht die Karte direkt mit
dem Valetudo des Saugroboters, also braucht es weder die Saugroboter-Entität von Home Assistant noch
MQTT (jeder andere Saugroboter geht [über Home Assistant](#ein-saugroboter-über-home-assistant)). Sie zeigt,
was der Saugroboter gerade tut, und seinen Akku, mit **Starten**, **Pausieren** und
**Zur Station**. Nur ein Administrator kann sie benutzen.

Unter **Raumortung** zeigt die Karte, was eine Fahrt braucht: die Adresse des Saugroboters (und seinen
Valetudo-Benutzer und sein Passwort, wenn die Anmeldung an ist), seine Karte aus Valetudo und den
Beacon auf dem Saugroboter, und ob PadSpan ihn gerade hört. **Fahrt starten** schickt den Saugroboter zu
Stellen etwa 1,5 m auseinander in jedem Raum oder in dem, den du wählst, jede mindestens 40 cm von
den Wänden, und nie in einen Sperrbereich oder an eine virtuelle Wand oder ein Hindernis auf der
Karte des Saugroboters. An jeder Stelle steht er etwa 20 Sekunden still, während PadSpan dem Beacon
zuhört, jedem Paket, das jeder Empfänger hört (etwas länger, wenn zu wenige Empfänger ihn gehört
haben, und die Stelle wird übersprungen, wenn es dann immer noch zu wenige sind). Hat sich der
Saugroboter während des Halts bewegt, fällt die Stelle weg; eine, die er nicht erreicht, wird
übersprungen. Vor jeder Fahrt wird die Kalibrierung gesichert, und eine Fahrt beginnt nicht, wenn
sich die Karte des Saugroboters seit dem Import geändert hat (seine Station ist umgezogen; ein Saugroboter
kann seine Karte verlieren und eine neue anlegen). Die Karte sagt das beim Öffnen neben seiner
Karte, mit **Seine Karte neu an seine Etage anpassen**, das seine neue Karte wieder an deinen Räumen
ausrichtet (oben). Startet ein Valetudo-Zeitplan den Saugroboter innerhalb von zwei Stunden, sagt die
Karte es.

PadSpan zählt den Beacon als auf dem Saugroboter, wie bei einer Reinigung, und fragt dich nie, ob er es
ist. Fällt der Beacon vom Saugroboter (ein Teppich oder ein Tisch kann ihn abstreifen), wird er dort,
wo er liegt, weiter gehört, und seine Messwerte ändern sich nicht mehr, während der Saugroboter
weiterfährt. Jeder Messwert schwankt, und wie stark, hängt vom Haus ab; deshalb zählen die Messwerte
jedes Empfängers an einer Stelle mit ihrer eigenen Streuung: ein Empfänger, der dort weniger als 8 Mal
gehört wurde, setzt bei dieser Stelle aus, und jede der folgenden Grenzen wächst mit der Schwankung
der beiden Stellen. Eine Stelle kommt in die Kalibrierung, sobald sich die Messwerte des Beacons an
zwei späteren Stellen deutlich von ihren eigenen entfernt haben (mindestens zwei der Empfänger, die
ihn an beiden gehört haben, mindestens drei, um mehr als 2 dB und mehr als das Dreifache der
Schwankung) und die Messwerte dieser beiden Stellen auch voneinander deutlich abweichen (zwei
Empfänger um 4 dB und das Vierfache der Schwankung oder mehr), denn nach einem Sturz ist jeder
Messwert der still liegende Beacon. Die Stellen, die noch warten, wenn die Fahrt endet, wie auch
immer, kommen dann hinein. Nur ein Beweis, dass der Beacon abgefallen ist, lässt Stellen weg: Stellen
2 m oder weiter auseinander (weiter, wenn die Messwerte stark schwanken), an denen die Messwerte gleich
blieben (jeder Empfänger innerhalb von 2 dB oder der doppelten Schwankung, bei mindestens drei
Empfängern), keine von einer anderen entfernt. Die Fahrt endet dort, die Karte sagt es, und die
Stellen, die nach der letzten gemessen wurden, von der feststeht, dass der Beacon dabei auf dem
Saugroboter war, werden weggelassen: sie kommen weder in die Kalibrierung noch zu **Fehler finden**.
Die davor bleiben, mit dem **Rückgängig** der Fahrt. Hören nur zwei Empfänger den Beacon, kann PadSpan
keinen Sturz zeigen, und die Stellen zählen. Ein Vergleich, der nichts entscheiden kann (zu wenige
Empfänger haben beide Stellen oft genug gehört, oder nur einer hat sich bewegt), zählt nicht. Ist die
Fahrt an jeder Stelle gewesen, fährt der Saugroboter zu bis zu zwei Stellen zurück, an denen er schon
stand, mindestens 2 m von den letzten Stellen entfernt, und steht dort noch einmal, um nach einem
Beacon zu sehen, der vor ihnen abgefallen ist; diese Messwerte werden nur verglichen, nie hinzugefügt;
nach **Stopp** oder wenn jemand den Saugroboter übernimmt, fährt er vorher nicht zurück.

Fahrten früherer Versionen können noch Stellen haben, die für die alte Frage **Ist der Tag noch auf
dem Saugroboter?** zurückgehalten wurden. Die Karte listet sie mit **Hinzufügen**, das die Kalibrierung
sichert und sie als Punkte dieser Fahrt aufnimmt (Rückgängig nimmt sie mit dem Rest heraus); ohne das werden
sie 7 Tage nach der Fahrt weggelassen und nie aufgenommen. Nur ein Administrator kann sie hinzufügen.

Eine Stelle, an der schon eine andere Fahrt stand (innerhalb von 0,5 m, im selben Raum auf
derselben importierten Karte), kommt trotzdem als eigener Punkt dieser Fahrt hinein, und die
Besuche dort teilen sich das Gewicht, sodass die Stelle insgesamt so viel zählt wie ein Punkt
statt zweier, die sich widersprechen, wie viele Fahrten auch dort standen. Jeder Punkt gehört genau
einer Fahrt, die seine Beschriftung nennt: Rückgängig nimmt genau die Punkte dieser Fahrt heraus,
und die Besuche der anderen Fahrten dort zählen wieder voll. Das gilt auch, nachdem du eine
beliebige Sicherung wiederhergestellt hast: eine Fahrt, deren Punkte eine Wiederherstellung
zurückgebracht hat, auch eine schon rückgängig gemachte, steht wieder mit ihrem Rückgängig da. Eine
Wahl auf frühere Fahrten anzuwenden bringt nie einen Punkt zurück, den du von Hand gelöscht hast,
und fügt nie die Stellen einer Fahrt aus einer früheren Version hinzu, die noch nicht auf einen
abgefallenen Beacon geprüft wurden: ihre Punkte bleiben, wie sie sind, und ihr Rückgängig
funktioniert weiter. Die Karte sagt, wie viele
Stellen einer Fahrt mit dem Besuch einer anderen Fahrt geteilt sind. Jede Stelle speichert auch,
in welche Richtung der Saugroboter schaute, damit sich deren Einfluss später prüfen lässt; noch nutzt
das nichts.

Vor der ersten Fahrt stellst du auf der Karte des Saugroboters den Regler **Kalibrierung vom Saugroboter**
ein; nichts wird für dich gewählt, und du kannst ihn jederzeit ändern:

- **Aus**: nichts kommt in die Kalibrierung.
- **Leicht**: ein neuer Punkt mit einem Viertel des Gewichts deiner Punkte, nur wo im Umkreis von 1 m
  keiner liegt und der Raum weniger als 3 Punkte hat oder PadSpan den Saugroboter mehr als 1 m daneben
  geortet hat.
- **Mittel**: ein neuer Punkt mit halbem Gewicht überall, wo im Umkreis von 1 m keiner liegt, oder
  neben den alten, wo PadSpan den Saugroboter mehr als 1 m daneben geortet hat.
- **Stark**: ein neuer Punkt mit vollem Gewicht überall, wo der Saugroboter im Umkreis von 0,5 m keinen
  hat, dazu die Stellen von Mittel.

Auf Mittel und Stark teilt eine Stelle, die der Saugroboter erneut besucht, ihr Gewicht zwischen den
Besuchen; auf Leicht und Aus fügt sie nichts hinzu. Ein neuer Punkt ändert nie einen vorhandenen.
Derselbe Regler entscheidet, was die Messungen des Beacon-Verbesserungsprogramms hinzufügen (unten).

Die Messwerte jeder Stelle bleiben so oder so bei ihrer Fahrt. Verstellst du den Regler, sagt die
Karte, was sich für frühere Fahrten ändern würde, und lässt dich das anwenden (**Auf frühere Fahrten
anwenden**: in einem Schritt, nach einer Sicherung, rückgängig zu machen) oder sie lassen, wie sie
sind. Nach jeder Fahrt zeigt die Karte, wie deine eigenen Teststellen davor und danach abgeschnitten
haben. **Stopp** beendet die Fahrt und schickt den Saugroboter zurück zur
Station; das tun auch das Ende der Fahrt, ein Problem oder zwei Stunden. Fährt der Saugroboter von sich
aus zur Station, übernimmt ihn jemand oder ein Valetudo-Zeitplan (er saugt, wird gesteuert oder
pausiert), oder fällt sein Akku unter 20 %, endet die Fahrt dort, und PadSpan schickt ihm nichts
mehr; unter 20 % beginnt keine Fahrt. **Diese Fahrt rückgängig machen** nimmt genau die
Punkte heraus, die diese Fahrt hinzugefügt hat, und keinen deiner eigenen; jede frühere Fahrt,
deren Punkte noch da sind, steht mit ihrem eigenen **Rückgängig** auf der Karte. Eine Fahrt, die
beim Neustart von Home Assistant lief oder als PadSpan neu geladen oder eine Sicherung
wiederhergestellt wurde, ist vorbei (der Saugroboter wird zur Station geschickt); ihre Punkte bleiben
und lassen sich weiterhin rückgängig machen.

Die Punkte des Saugroboters zählen als PadSpans eigene, wie die automatischen Punkte eines
angehefteten Beacons, nicht als deine. Nur das Rückgängigmachen einer Fahrt entfernt sie: die
Aufräumarbeiten der Beacons rühren sie nie an.

**Fehler finden** auf der Karte öffnet eine eigene Karte. Aus dem, was schon gespeichert ist (ohne
weitere Fahrt), listet sie die Empfänger auf, deren Platz auf der Karte einen Blick wert ist, mit einem
Link zur Platzierung jedes Empfängers. Ein Empfänger muss an sechs Stellen oder mehr gehört worden sein, über 3 m verteilt und rund um ihn, denn eine
Fahrt durch einen Raum sagt nichts über einen Empfänger im nächsten; die anderen stehen unter zu
wenigen Messwerten. Sie verschiebt nie etwas. Sie nennt dieselben Empfänger wie die Karte
**Aufräumen** (unten): eine Prüfung für alle Karten.

### Aufräumen: verdächtige Punkte und Empfänger

Die Karte **Aufräumen** steht auf der Karte des Saugroboters und in der Kalibrierung, für Administratoren.
Drück **Verdächtige Punkte prüfen**: PadSpan vergleicht deine ältere Kalibrierung mit dem, was der
Saugroboter an den genauen Stellen gehört hat, an denen er stand, und listet auf:

- **Empfänger**, die einen Blick wert sind. PadSpan hat drei Prüfungen, jede mit eigenen Messungen: wo das
  Signal des Empfängers passt, über die von dir gesammelten Punkte und die Raumortungsfahrten; dasselbe nur über die
  Pausen des Saugroboters; und ob sich seine Messungen seit der Kalibrierung an einem Datum verändert haben
  (er wurde bewegt, getauscht oder anders versorgt). **Ein Empfänger steht hier nur, wenn zwei der drei
  übereinstimmen oder eine allein sehr deutlich ist**, und nur, wenn die Live-Positionen dort nicht
  schlechter würden. Es ist eine Frage, keine Tatsache: Signale können täuschen, etwa durch eine Wand, die
  nicht auf der Karte ist, und wo er hängt, weißt du. Empfänger stehen zuerst, denn ein bewegter lässt gute
  Punkte in seiner Nähe falsch aussehen.
- **Verdächtige Punkte**: Punkte, denen die Messungen des Saugroboters an mindestens 4 verschiedenen
  Stellen widersprochen haben. Die Punkte, die ein Beacon an einer Stelle hinterlassen hat, sind eine
  Zeile und eine Änderung. Die Punkte, die PadSpan selbst von einem gepinnten Beacon genommen hat, stehen
  nicht dort: Sie gehen mit seinem Pin.

Nichts ändert sich, außer du drückst es, eins nach dem anderen:

- bei einem Punkt **Behalten**, **Weniger zählen** (halbes Gewicht), **Verschieben** (dorthin, wohin er
  nach den Messungen des Saugroboters gehört) oder **Löschen**;
- bei einem Empfänger **Er ist richtig platziert** (dafür steht er nicht wieder hier), **Zeig es mir**,
  **Seine Messungen von vor dem** Tag der Änderung **ignorieren** (aufbewahrt, nicht gelöscht) oder **Er
  ist wirklich dort: verschieben**, nur wenn du weißt, dass er dort hängt.

Vor einer Änderung sagt die Karte, was sie bewirkt: wie viele Teststellen im ganzen Haus PadSpan jetzt
und mit der Änderung in den richtigen Raum setzt und wie viele Messungen des Saugroboters in der Nähe
zugeordnet werden. Wird es schlechter, sagt sie das. Bei einem Punkt, den du von Hand gesetzt hast,
fragt sie zweimal. Die Kalibrierung oder die Karte wird zuerst gesichert (ohne Sicherung keine
Änderung), und **Rückgängig** unter **Deine Änderungen** stellt alles genau so wieder her, wie es war.

Auf einem Wandbildschirm zeigt die Karte die Bedienung des Saugroboters, seine Reinigungs-Presets, seine
Karte und seine eigenen Einstellungen, größer; nichts von seiner Einrichtung oder seinen Ergebnissen.

An jeder Stelle meldet der Saugroboter auch sein eigenes WLAN-Signal. PadSpan behält die letzten 2.000
davon für die WLAN-Abdeckungskarte, und andere Integrationen können sie lesen.

Der Saugroboter kann sein WLAN auch melden, während er von sich aus saugt. Schalte dazu auf seiner Karte
**WLAN beim Saugen erfassen** ein (bis dahin ist es aus). Während der Saugroboter saugt oder fährt und
seine Live-Position an ist, liest PadSpan etwa alle 5 Sekunden sein WLAN und wo er ist, und nichts,
solange er in der Station steht oder eine Fahrt läuft. Diese Messwerte entstehen während der Fahrt,
deshalb zählt jeder nur ein Zehntel eines Messwerts im Stillstand; PadSpan behält die letzten 5.000,
getrennt von den Stellen der Fahrten. Auf dem Bildschirm zur WLAN-Abdeckung sind sie blasse Quadrate
unter den Rauten, mit **Beim Saugen** zum Ausblenden.

### Ein Saugroboter über Home Assistant

Ein Saugroboter ohne Valetudo bekommt seine Karte trotzdem, über die Saugroboter-Entität von Home
Assistant. Wähle ihn einmal aus: unter **Karten → Aufteilung → 🤖 Import from a robovac**, bei
**Dein Saugroboter**, drück **Aus Home Assistant wählen**, wähle den Saugroboter und drück **Diesen
nehmen**. Seine Karte bietet dieselbe Wahl unter **Wie PadSpan den Saugroboter erreicht**, solange weder
ein Saugroboter noch eine Adresse eingestellt ist, und **Ändern** auf der Karte wählt einen anderen. Ein
Saugroboter mit Adresse geht immer über seine Adresse, ein Saugroboter mit Valetudo behält also alles oben
Beschriebene. Von einem Saugroboter wird nichts gelesen, bevor du ihn wählst, und **Seine Karte öffnen**
dort öffnet die Karte auch, wenn der Saugroboter nicht im Atlas gezeichnet ist.

Die Liste sagt, wie weit PadSpan mit jedem Saugroboter kommt, die besten zuerst:

- **Raumortungsfahrten**: die Dreame-Familie (Dreame, MOVA, Mijia und Trouver, über die
  Dreame-Integration aus HACS).
- **Karte und Live-Position**: ein Saugroboter mit Valetudo, den Home Assistant über MQTT kennt. Seine
  Karte bietet seine eigene Adresse mit einem Tipp an (die Adresse und **nehmen**), und ab dann ist
  er ein Saugroboter mit Valetudo wie oben, mit Fahrten und WLAN.
- **nur Status und Tasten**: jeder andere Saugroboter in Home Assistant.

Die Karte zeigt, was der Saugroboter gerade tut, und seinen Akku, mit **Starten**, **Pausieren** und
**Zur Station**, wo seine Integration sie hat, und **In Home Assistant öffnen**. **Was mit diesem
Saugroboter geht** geht jede Funktion durch (Starten, Pausieren und Zur Station; seine Karte als
Grundriss; der Saugroboter auf den Karten; Raumortungsfahrten; **Fehler finden**; WLAN an jedem Halt und
beim Saugen): ein ✓, ein → mit dem einen Schritt, verlinkt mit der Seite, auf der du ihn machst, oder
ein ✗ und der Grund. Ein Saugroboter, dessen Karte und Ort über die Cloud seines Herstellers kommen, sagt
das, und etwa wie oft sie kommen; PadSpan liest sie aus Home Assistant und schickt selbst nichts an
eine Cloud. Die beiden WLAN-Zeilen stehen auf ✗, wenn seine Integration das WLAN-Signal des Saugroboters
nicht meldet; bei einem Saugroboter mit Valetudo über MQTT sind sie ein → zu seiner eigenen Adresse, wie
oben.

Seine Karte kommt mit demselben Import von seiner Kartenkamera. Bei einem Saugroboter der Dreame-Familie
ist das seine Live-Kartenkamera, und eine Fahrt plant ihre Stellen dann auf PadSpans eigenen Räumen;
schalte seine Kamera **Map data** in Home Assistant ein und importiere von dieser, damit Fahrten die
echten Wände des Saugroboters nutzen (PadSpan schaltet nie selbst eine Entität ein). Ein Saugroboter, der
noch keine Karte hat (ein neuer, oder einer, dessen Kartierungsfahrt abgebrochen wurde), sagt das:
lass ihn zuerst eine Kartierungsfahrt zu Ende fahren.

Ein Xiaomi-Saugroboter über die Xiaomi-Miio-Integration und ein Roborock (kein Q7 oder Q10) machen auch
Raumortungsfahrten und damit **Find mistakes**, sobald ihre Karte von der Kamera des Xiaomi Cloud
Map Extractor (aus HACS) importiert und an deiner Etage ausgerichtet ist. PadSpan schickt den
Saugroboter über Home Assistant zu jeder Stelle und liest von dieser Kamera, wo er steht; sie liest die
Karte des Saugroboters etwa alle 5 Sekunden aus der Cloud von Xiaomi. Eine Fahrt plant ihre Stellen auf
PadSpans eigenen Räumen. Bis dahin verlinkt **What works with this robovac** den Extractor. Diese sind
noch an keinem echten Saugroboter ausprobiert.

Raumortungsfahrten mit diesen Saugrobotern sind experimentell. Die erste Fahrt einer Art, die PadSpan
selbst noch nie gesteuert hat, fragt dich einmal, bevor sie beginnt. Manche Saugroboter der
Dreame-Familie erreichen eine Stelle, indem sie dort ein Quadrat von 10 cm mit der leisesten
Saugstufe saugen oder es bei einem Saugroboter ohne selbstreinigende Station mit wenig Wasser wischen;
die Dreame-Integration von Home Assistant stellt die Einstellungen danach zurück. Die anderen erreichen
jede Stelle in ihrer Kamera-Patrouille, und diese Patrouille sagt ihre eigene Ansage laut, auch wenn die
Lautstärke des Saugroboters auf 0 steht: die Karte sagt das vor einer Fahrt, und solange seine
Einstellung **Streaming voice prompt** an ist, bietet sie **Ausschalten** an (PadSpan ändert sie nie,
ohne dass du drückst). Eine Fahrt beginnt
nur, wenn der Saugroboter in seiner Station lädt und mindestens 40 % Akku hat, nie während er saugt: eine
Station ohne Strom oder ein Saugroboter, der nicht richtig darin steht, wird klar gesagt, bevor etwas
gesendet wird. Ein Saugroboter, der seit einigen Minuten nichts Neues geschickt hat, während Home
Assistant sagt, dass er fährt, wird als nicht antwortend gezeigt (er ist vielleicht aus, steckt fest
oder hat keinen Akku mehr), und eine laufende Fahrt endet dann. Ein Zeitplan in der App des
Herstellers kann den Saugroboter während einer Fahrt trotzdem starten; die Fahrt endet dann. Alles andere
an einer Fahrt (der Beacon, die Sicherung, **Diese Fahrt rückgängig machen**, **Fehler finden**) ist
wie oben. Auf einem Wandbildschirm zeigt die Karte die Bedienung des Saugroboters, seine Reinigungs-Presets, seine
Karte und seine eigenen Einstellungen, größer; nichts von seiner Einrichtung oder seinen Ergebnissen.

**Einrichten ohne die App des Herstellers.** Ein Saugroboter der Dreame-Familie braucht die App seines
Herstellers einmal, zum Anmelden und für dein WLAN. Der Rest geht unter **Einrichten** auf seiner
Karte, durch einen Administrator, in dieser Reihenfolge. Jeder Schritt zeigt ✓, wenn er erledigt
ist, und →, wenn er als Nächstes dran ist, und die Karte nennt oben den nächsten Schritt, damit du
immer weißt, was zu tun ist:

1. **Dieses Stockwerk kartieren** schickt den Saugroboter los, das Stockwerk zu kartieren, auf dem er
   steht. Er fährt nur, wenn er in seiner Station lädt und mindestens 40 % Akku hat; wenn nicht, sagt
   die Karte vorher, warum (eine Station ohne Strom, ein Saugroboter, der nicht richtig darin steht, zu
   wenig Akku). Während er kartiert, zeigt die Karte, wie viel Fläche er schon abgedeckt hat, seinen
   Akku und wie lange er schon fährt. Der Saugroboter speichert seine Karte, wenn er von selbst in seine
   Station zurückkommt, und die Karte sagt dann, ob er das getan hat. Endete er fern von seiner
   Station (vielleicht war der Akku leer), wurde keine Karte gespeichert: stell ihn zurück in seine
   Station, lass ihn laden und drücke **Erneut kartieren**. Ist eine Karte gespeichert, fragt
   **Erneut kartieren** zuerst: die neue Karte kann an die Stelle der gespeicherten treten, mit den
   Namen ihrer Räume und allem, was in der App des Herstellers darauf eingestellt ist (etwa
   Sperrzonen), und die neue Karte muss erneut an deinem Stockwerk ausgerichtet werden. Ist das
   Beacon-Verbesserungsprogramm an, kann der Saugroboter auch beim Kartieren an ein oder zwei Stellen für
   90 s anhalten, für seine Beacon-Messungen (höchstens 30 % mehr Fahrzeit).

   **Erneut kartieren über einer ausgerichteten Karte.** Ist die gespeicherte Karte des Saugroboters an
   diesem Stockwerk ausgerichtet, sagt **Erneut kartieren** auch, ob diese Karte auf dem Saugroboter
   gesichert ist. Während der Saugroboter kartiert, richtet PadSpan die neue Karte an seiner Station aus:
   wo die Station jetzt steht und wohin sie zeigt, gegenüber dem, was die Verknüpfung von ihr wusste.
   So bleibt der Saugroboter beim Kartieren an der richtigen Stelle auf deinen Karten, und deine Räume
   bleiben, wie sie sind. Die Karte sagt dann, dass PadSpan die neue Karte an seiner Station
   ausgerichtet hat (und wie weit es sie gedreht hat); **Karte des Saugroboters neu anpassen** unter
   Karten → Aufteilung passt sie genauer an. Ist die neue Karte gespeichert, prüft Schritt 2 sie noch einmal.

   **Wenn der Saugroboter eine andere Karte zeigt.** Zeigt der Saugroboter eine andere gespeicherte Karte als
   die, die an diesem Stockwerk ausgerichtet ist, oder hat sich seine Karte verschoben, sagt Schritt 1
   das und bietet zuerst die Wiederherstellung an: **… aus der Kopie vom … wiederherstellen**, mit
   dem Namen der Karte und dem Datum der Kopie, legt die auf dem Saugroboter gesicherte Kopie zurück
   (mit Rückfrage; lass den Saugroboter dabei in seiner Station). Die neue Karte erneut auszurichten, in
   Schritt 2 oder von Hand unter Karten, ist die zweite Wahl, wenn der Saugroboter keine Kopie hat.
2. **An deinem Stockwerk ausrichten.** PadSpan richtet die gespeicherte Karte des Saugroboters direkt auf
   der Karte an deinen Räumen aus. Dieser Schritt wartet, bis der Saugroboter eine Karte gespeichert hat:
   eine Karte, die er nicht gespeichert hat, entsteht bei jeder Fahrt neu, oft gedreht oder
   verschoben, darum richtet PadSpan sie nie aus. Ist die Karte gespeichert, drücke **An deinem
   Stockwerk ausrichten**. PadSpan probiert jedes Stockwerk mit Räumen. Ist es sich sicher (eine gute
   Anpassung, fast die ganze Fläche des Saugroboters in deinen Räumen, und kein anderes Stockwerk passt
   fast genauso gut), verknüpft es den Saugroboter sofort, sagt das und bietet **Rückgängig** an. Ist es
   sich nicht sicher, zeichnet es die Karte des Saugroboters über deine Räume, listet, wo jeder Raum des
   Saugroboters landet, und wartet, bis du **Verknüpfen** drückst; von Hand geht es wie bisher unter
   **Karten → Aufteilung → 🤖 Import from a robovac**. Sind in deinem Haus noch keine Räume
   gezeichnet, legt **Dieses Stockwerk aus der Karte des Saugroboters anlegen** das Stockwerk aus der
   gespeicherten Karte an, mit ihren Räumen. Nach **Dieses Stockwerk kartieren** macht PadSpan diesen
   Schritt von selbst, sobald der Saugroboter mit gespeicherter Karte in seiner Station steht: Hat sich
   seine Station nicht bewegt, übernimmt die Verknüpfung einfach die neue gespeicherte Karte; sonst
   wird die neue Ausrichtung mit der verglichen, die beim Kartieren an der Station entstand, und nur
   dort von selbst verknüpft, wo beide übereinstimmen, sonst dir zum Prüfen gezeigt. Deine Räume
   werden nie geändert, und nichts geht in die Kalibrierung.
3. **Die Räume nach deinem Grundriss benennen.** Seine Karte muss dafür zuerst an deinem Stockwerk
   ausgerichtet sein (Schritt 2). Dann wird jeder eigene Raum des Saugroboters deinen Räumen nach der
   Fläche zugeordnet, die sie teilen:
   - einer, der in einem deiner Räume liegt, bekommt dessen Namen;
   - einer, der zwei deiner Räume umfasst (eine Küche und eine Speisekammer), kann an deiner Wand
     dazwischen geteilt werden; dann wird jeder Teil benannt. Hat dein Grundriss keine Wand
     dazwischen, bekommt er den Namen des größeren; einer, der kaum in die Speisekammer kommt, heißt
     vielleicht einfach Küche;
   - zwei oder mehr, die in einem deiner Räume liegen, heißen „Küche“, „Küche 2“, der größte zuerst,
     und bleiben so getrennte Räume; stattdessen kannst du sie zu einem zusammenlegen (wenn sie sich
     berühren);
   - einer, der in keinem deiner Räume liegt, behält seinen Namen, wenn du keinen auswählst.

   Prüfe die Liste, ändere, was nicht stimmt, und drücke **Auf dem Saugroboter benennen**. Eine Frage
   sagt alles, was geschehen wird (jedes Teilen und Zusammenlegen und wie viele Räume benannt werden),
   bevor etwas gesendet wird. Jedes Teilen und Zusammenlegen wird auf der Karte des Saugroboters
   nachgelesen, bevor seine Räume benannt werden; Presets aus den Räumen des Saugroboters müssen danach
   vielleicht neu eingerichtet werden. Ist die Kamera „Map data“ des Saugroboters in Home Assistant
   eingeschaltet, nutzt die Zuordnung die Umrisse seiner eigenen Räume; sonst die Rechtecke seiner
   Räume auf seiner Live-Karte, und die Karte sagt das. Die Liste wartet, bis PadSpan geprüft hat,
   dass die Karte des Saugroboters noch dort liegt, wo sie ausgerichtet wurde; hat sie sich verschoben
   (der Saugroboter hat eine neue Karte gemacht), bittet die Karte dich, sie zuerst erneut auszurichten,
   damit kein Raum einen falschen Namen bekommt. Zum Benennen braucht es die eigenen Räume des
   Saugroboters, und er bekommt sie, wenn er seine Karte speichert: ein Saugroboter, dessen Karte nicht
   gespeichert ist, sagt das, und bis dahin kommen seine Räume aus deinem Grundriss, und Presets
   reinigen jeden davon als Zone.
4. **Seine Karte sichern.** Sind seine Räume benannt, sichert PadSpan die gespeicherte Karte auf dem
   Saugroboter, damit sie sich über die Karte wiederherstellen lässt, falls der Saugroboter einmal eine andere
   Karte zeigt (Schritt 1). **Jetzt sichern** geht jederzeit, und die Karte zeigt das Datum der
   Kopie, die der Saugroboter gemacht hat.
5. **Beacon-Messungen**, wo der Saugroboter sie machen kann: Ein und Aus für das
   Beacon-Verbesserungsprogramm. Bei jeder Reinigung, die PadSpan startet, kann der Saugroboter an einer
   neuen Stelle für 90 s anhalten, damit PadSpan prüfen kann, wo es den mitfahrenden Beacon verortet;
   das macht eine Reinigung höchstens 30 % länger. Weil PadSpan die Fläche, die der Saugroboter erreicht,
   beim Ausrichten aus seiner gespeicherten Karte lernt, macht schon die erste Reinigung mehrere
   Messungen.
6. **Reinigungs-Presets**, weiter unten auf der Karte, aus diesen Räumen.

### Der Saugroboter im Atlas, und seine Reinigungs-Presets

Hat ein Haus den Saugroboter-Import an (mit dem Add-on Saugroboter), hat
jeder Bildschirm unten rechts auf der Karte einen runden Saugroboter-Knopf, gemacht wie der Notfall-Knopf
oben rechts, flach und in 3D, auch auf Wandbildschirmen (**Saugroboter: Steuerung, Karte und
Einstellungen**). Er öffnet die vollständige Karte des Saugroboters, wie es Gedrückthalten des Saugroboters
tut: was er gerade tut, **Starten**, **Pausieren** und **Zur Station**, seine Reinigungs-Presets
unter **Reinigen**, seine Karte und alle seine eigenen Einstellungen, dann **Einrichtung und
Ergebnisse**. Der Knopf ist für einen Administrator, und er ist auch da, während der Saugroboter nicht
antwortet, denn auf seiner Karte wird das behoben. Nimm den Haken bei **Schaltfläche Saugroboter** in
der Liste **⋯** eines Bildschirms raus (**Auf diesem Bildschirm zeigen**), um ihn auf diesem
Bildschirm auszublenden.

Über dem Knopf kann eine kleinere Karte sitzen, aus, bis ein Bildschirm **Saugroboter** in seiner
Liste **⋯** anhakt: was der Saugroboter gerade tut, sein Akku und seine Presets, nur solange PadSpan den
Saugroboter lesen kann.

Beide Karten beginnen mit dem **Reinigungsmodus** des Saugroboters, wo seine Integration einen hat (die
Dreame-Integration von Home Assistant, Ecovacs, Valetudo über MQTT): **Saugen**, **Wischen** oder
**Saugen + Wischen**, der eingestellte mit einem ✓ gefüllt. Ein Saugroboter, der erst saugen und danach
wischen kann, hat auch **Erst saugen, dann wischen**, und **Beides zugleich** für den einen Durchgang,
der beides zusammen macht. Manche Saugroboter bieten **Erst saugen, dann wischen** nur an, solange sie
nicht reinigen. Ein Tippen stellt die eigene Einstellung
des Saugroboters, nach der jede Reinigung geht, wer sie auch startet. Einstellungen wie **Mop extend**
lassen den Saugroboter nicht wischen; sie ändern nur, wie er wischt. Dieselbe Einstellung steht zuoberst
in der Gruppe **Wischen** der eigenen Einstellungen des Saugroboters.

Unter **Reinigen** auf der vollen Karte des Saugroboters ist **Neue Reinigungen starten mit** die
feste Wahl für jede Reinigung, die PadSpan startet, von beiden Karten aus: **Saugen**, **Wischen**
oder **Saugen + Wischen** (was der Saugroboter davon hat) oder **Zuletzt genutzt**, die
Voreinstellung. Bei einer der ersten drei stellt PadSpan den Saugroboter kurz vor jeder neuen
Reinigung auf diesen Modus, und er bleibt danach darin. Ein Knopf oben, kurz vor dem Start gedrückt,
gilt für diese eine Reinigung; die Karte sagt es. Lässt sich der Modus nicht stellen, startet die
Reinigung nicht, und die Karte sagt, warum. **Zuletzt genutzt** lässt den Modus des Saugroboters, wie
er ist. Reinigungen, die in der eigenen App des Saugroboters gestartet werden, ändert PadSpan nicht.
Jeder Saugroboter hat seine eigene Wahl, ändern kann sie ein Administrator, und sie steht da, wo Home
Assistant seinen Modus für Saugen oder Wischen stellen kann (wie bei den Integrationen von Dreame und
Ecovacs oder Valetudo über MQTT).

**Wenn er mit einem Fehler stehen bleibt:** Bleibt der Saugroboter bei einer von PadSpan gestarteten
Reinigung mit einem Fehler stehen und hält der Fehler eine halbe Minute an, schickt PadSpan ihn mit seinem
eigenen Befehl zur Station. Steht er danach nur angehalten da, schickt PadSpan ihn noch einmal los, nie ein
drittes Mal. Seine Karte und die kleine Karte auf dem Atlas sagen, wo und wann er stehen blieb und was
daraus wurde: dass er unterwegs ist, dass er wieder in der Station steht oder dass er sich nicht bewegt und
dort Hilfe braucht. Das verschwindet, sobald er in der Station steht oder wieder reinigt; dass PadSpan ihn
zur Station geschickt hat, bleibt bis zur nächsten Reinigung stehen, denn diese wurde nicht fertig. Einen
Saugroboter, den gerade jemand angehalten hat oder dem gerade jemand etwas anderes befohlen hat, lässt PadSpan
in Ruhe, und nach einem Neustart von Home Assistant sagt PadSpan nur, dass er steht. Reinigungen aus der eigenen App des
Saugroboters oder nach seinem Zeitplan lässt PadSpan ebenfalls in Ruhe, außer ein Administrator schaltet auf
seiner Karte unter **Einrichtung und Ergebnisse** den Schalter **Auch bei Reinigungen, die außerhalb von
PadSpan gestartet wurden** ein. Den Raum nennt die Meldung, sobald die Karte des Saugroboters verknüpft ist.

Während der Saugroboter saugt oder eine Reinigung angehalten hält, sagt die Statuszeile der Karte, wie
weit die Reinigung ist („Saugt Küche · 42 %“), ein kleines Abzeichen neben dem Symbol des Saugroboters
auf der flachen Karte sagt dasselbe, sein Name in 3D lautet „Saugroboter · 42 %“, und ein Tipp auf
das Symbol sagt „42 % dieser Reinigung erledigt“. Die Zahl ist die des Saugroboters, wo seine
Integration eine meldet (die Dreame-Integration von Home Assistant tut das, für Saugroboter von Dreame,
MOVA, Mijia und Trouver). Sonst schätzt PadSpan sie bei einer Reinigung, die im Atlas gestartet
wurde, aus der bisher gereinigten Fläche und den Räumen der Reinigung (bei **Ganzes Haus** aus der
Fläche, die der Saugroboter erreicht hat). Ohne beides steht keine Zahl da. Vor dem Ende der Reinigung
zeigt sie nie 100 %, und sie
verschwindet, sobald der Saugroboter andockt, untätig wird oder heimfährt.

Solange der Saugroboter starten kann, listet die kleine Karte, was er reinigen kann: zuerst **Ganzes Haus**,
dann jeden Raum, den der Saugroboter von PadSpan aus reinigen kann, je einen Knopf, nebeneinander und
nach Namen sortiert, dann jedes Preset, das für ihn eingerichtet ist. Es sind dieselben Räume, die
die Karte des Saugroboters für ein Preset anbietet (siehe
unten), unter denselben Namen; bei vielen Räumen lassen sich ihre Knöpfe in der Karte blättern. Ein Preset aus nur
einem Raum, das so heißt wie der Knopf dieses Raums, steht nicht ein zweites Mal da; es bleibt auf
der Karte des Saugroboters. Ein Preset aus einem Raum mit eigenem Namen (etwa „Kinderzimmer“ für das
Schlafzimmer) steht weiter da.

Ein Tipp auf einen Raum wählt ihn aus: er füllt sich grün mit einem ✓, ein zweiter Tipp nimmt ihn
wieder heraus. Sobald ein Raum ausgewählt ist, erscheint direkt nach den Räumen **Los · 1 Raum**
(oder **Los · 3 Räume**), nie mit ihnen weggeblättert; es startet eine Reinigung der ausgewählten
Räume. PadSpan schickt sie in der Reihenfolge, in der du sie gewählt hast: ein Saugroboter mit Valetudo
unter seiner eigenen Adresse hält sich bei seinen eigenen Räumen daran (ein Viomi, ein Midea oder ein
Roborock M1S nicht), andere Saugroboter wählen vielleicht ihre eigene Reihenfolge, vor allem wenn sie Zonen
oder Bereiche von Home Assistant reinigen. Die Auswahl gilt nur an diesem Bildschirm: sie
verschwindet, wenn die Reinigung startet, wenn die Karte zugeht oder der Reiter eines anderen
Saugroboters gewählt wird, nach 5 Minuten ohne Tipp auf die Räume und sobald der Saugroboter saugt, egal wer
die Reinigung gestartet hat; ein ausgewählter Raum, den der Saugroboter nicht mehr anbietet, fällt
heraus. Gefüllt sind nur ausgewählte Räume: **Ganzes Haus** hat einen grünen Rand.
Jeder am Bildschirm kann eine Reinigung starten. **Ganzes Haus** fragt zuerst („Das ganze Haus
reinigen?“), damit ein versehentlicher Tipp an der Wand den Saugroboter nie durchs ganze Haus schickt;
**Los** und ein Preset starten beim Tipp. Räume, die als Zonen gereinigt werden, gehen höchstens zu
viert (bei einem Roborock zu fünft); mehr lehnt PadSpan ab und bittet, weniger auszuwählen. Einen seiner eigenen Räume, den der
Saugroboter unter dieser Nummer und diesem Namen nicht mehr hat, lehnt PadSpan ab, statt einen anderen
Raum zu reinigen:
fehlt einer der ausgewählten Räume, wird nichts gereinigt, und die Karte zeigt dann die Räume, wie
sie jetzt sind. Während mehrere Räume gereinigt werden, nennt die Statuszeile zwei („Saugt Küche,
Waschküche · 42 %“) oder zählt mehr („Saugt 3 Räume · 42 %“). Die vollständige Karte des Saugroboters
listet dasselbe unter **Reinigen**, mit derselben Auswahl und **Los**. Während er saugt, bietet die Karte **Pausieren** und **Zur Station**, die
nichts fragen. Während einer Raumortungsfahrt bietet sie nur **Zur Station (beendet die Fahrt)**:
die Fahrt endet, der Saugroboter fährt zur Station zurück, und die bisherigen Punkte bleiben.

Ein Administrator richtet Presets für Gruppen von Räumen auf der eigenen Karte des Saugroboters ein, unter
**Reinigungs-Presets**: ein Name (etwa „Küche + Essen“) und seine Räume, dann **Presets speichern**;
**Löschen** nimmt eines weg. Bei einem Saugroboter mit Valetudo unter seiner eigenen Adresse oder einem
über die Dreame-Integration sind die Räume die eigenen Räume des Saugroboters von seiner Karte, nach
deinen Räumen benannt, wo seine Karte an deiner Etage ausgerichtet ist, und einer, dessen Karte
keine eigenen Räume hat (eine Karte, die er nicht gespeichert hat), wird trotzdem Raum für Raum
gereinigt: seine Presets entstehen aus deinen Räumen auf der Etage, mit der seine Karte verknüpft
ist, und werden als Zonen gereinigt, die aus diesen Räumen gezeichnet sind. Ein anderer Saugroboter
reinigt einzelne Räume nur über die eigene Raumreinigung von Home Assistant, wo seine Integration
sie hat: Seine Presets bestehen aus deinen Räumen, die auch Bereiche in Home Assistant sind, und in
Home Assistant müssen seine Räume zuerst diesen Bereichen zugeordnet sein (den Saugroboter dort öffnen,
dann seine Einstellungen). Vor der ersten Reinigung auf diesem Weg fragt PadSpan einmal. **Was mit
diesem Saugroboter geht** sagt, wie viele seiner Räume zugeordnet sind, und nennt die übrigen. Wenn du
ein Preset oder einen Raum drückst, fragt PadSpan Home Assistant nach den Räumen des Saugroboters: Ist
ein zugeordneter Raum nicht mehr auf seiner Karte (eine neu gemachte Karte), wird die Reinigung
abgelehnt und nichts gesendet, denn Home Assistant würde diesen Raum wortlos auslassen. Reinigt der
Saugroboter eine Minute nach dem Senden noch immer nicht, sagt das seine Karte auf dem Atlas. Manche
Integrationen reinigen Räume auf ihre eigene Art, wo Home Assistant keine Raumreinigung für sie hat.
Ein Xiaomi-Saugroboter über die Xiaomi-Miio-Integration und ein Roborock, dessen Home Assistant seine
Räume nicht reinigen kann (kein Q7 oder Q10), reinigen deine Räume als Zonen, sobald ihre Karte von
der Kamera des Xiaomi Cloud Map Extractor importiert und an deiner Etage ausgerichtet ist; vor jeder
Reinigung prüft PadSpan, dass die Station noch dort steht. Ein Shark-Saugroboter reinigt seine eigenen
Räume aus der Shark-App, nach Namen; angeboten werden nur Namen mit großen Anfangsbuchstaben
(„Living Room“), weil die Shark-Integration von Home Assistant keine anderen annimmt. Diese drei sind
noch an keinem echten Saugroboter ausprobiert. Ohne all das reinigt der Saugroboter nur **Ganzes Haus**, und
seine Karte sagt das unter **Reinigungs-Presets**. Einer der eigenen Räume des Saugroboters, den seine Karte unter dieser
Nummer nicht mehr hat, wird durchgestrichen, bis das Preset neu eingerichtet ist.

### Die Karte des Saugroboters und seine eigenen Einstellungen, auf seiner Karte

Die vollständige Karte des Saugroboters (der runde Knopf im Atlas oder Gedrückthalten des Saugroboters)
zeigt diese direkt unter seiner Bedienung und seinen Presets, für einen Administrator, auch auf
Wandbildschirmen:

- **Die Karte des Saugroboters**: die Karte, die er gemacht hat, alle 10 Sekunden neu gelesen, solange
  die Karte offen ist. Wo seine Home-Assistant-Integration die Daten der Karte liefert (die
  Dreame-Integration von Home Assistant tut das), zeichnet PadSpan die Karte selbst: Boden und Wände
  des Saugroboters, ohne die Raumblasen, Symbole, Nummern und Möbel des Kartenbilds der Integration.
  **Saugroboter** zeigt seine Räume in sanften Farben mit kleinen Namen, seine Station und wo er gerade
  ist. Sobald seine Karte mit einer deiner Etagen verknüpft ist, zeigt **Haus** die Räume deines
  Grundrisses mit der Stelle, an der der Saugroboter gerade ist, und **Beides** Boden und Wände des
  Saugroboters unter deinen Räumen, so ausgerichtet, wie die Verknüpfung sie passt, nur mit deinen
  Raumnamen. Ein Saugroboter, dessen Integration keine Kartendaten liefert, zeigt stattdessen das Bild
  seiner Kartenkamera. Jeder Browser merkt sich die letzte Wahl. Ein Saugroboter mit Valetudo unter seiner eigenen Adresse wird aus
  der Karte gezeichnet, die PadSpan von ihm liest, wie einer über die Dreame-Integration.
- **Die eigenen Einstellungen des Saugroboters**, aufgeklappt (ihre Überschrift klappt sie zu): jede Einstellung, die
  seine Home-Assistant-Integration für den Saugroboter hat (Reinigungsmodus, Saugstärke, Wischen,
  Lautstärke, Stimme, Nicht stören, Wartungszähler zurücksetzen und der Rest), gruppiert unter
  **Reinigung**, **Ton**, **Nicht stören**, **Wartung** und **Sonstiges**. Jede hat ein
  Bedienelement, das funktioniert (eine Liste, einen Schalter **An**/**Aus**, eine Zahl mit
  **Setzen**, eine Uhrzeit, oder **Drücken** bei einer Taste), und zeigt ihren Stand in Home
  Assistant gerade jetzt. Nichts ändert sich, bis du ein Bedienelement benutzt, und eine Änderung geht
  direkt an den Saugroboter. Eine Taste, die etwas zurücksetzt oder löscht, fragt zuerst, ebenso die Wahl
  einer anderen Karte des Saugroboters: Das trennt PadSpans Verknüpfung mit der Etage und seine Presets,
  bis er neu verknüpft ist.

Unter **Einrichtung und Ergebnisse** sagt **In 3D**, wohin die Karte des Saugroboters im 3D-Haus geht
(**Karten → Einrichten → Bauen ▾ → Aus der Saugroboterkarte**: seine Möbel, Teppiche, Durchgänge und
Öffnungen und der Boden jedes Raums, [Kapitel 17](17-furnish.md#möbel-aus-der-karte-des-saugroboters)).
**Möbel aus seiner Karte bauen** (mit PadSpan Pro und eingeschaltetem Live Aboard) öffnet Karten → Einrichten mit
der Karte des Saugroboters unter dem Haus und stellt die Betten, Sofas, Tische, Arbeitsflächen und Teppiche hinein, die
er gefunden hat, in einem Schritt: verschieben und ändern, ein **Rückgängig** nimmt sie zurück, und erst
**Speichern** behält sie. Die Zahl sagt, wie viele es hineinstellen würde.
Bei einem Saugroboter, der Fotos von dem behält, was er auf dem Boden findet (in der Dreame-Integration
**AI obstacle picture**), schaltet **Fotos von dem, was er findet, für die Farbe jedes Bodens** sie am
Saugroboter selbst ein oder aus. Sie laufen über die Cloud des Saugroboterherstellers und können Menschen oder
Haustiere zeigen; PadSpan schickt sie nur dann an deine KI, wenn du in Einrichten danach fragst.

### Das Beacon-Verbesserungsprogramm

Mit dem Beacon-Verbesserungsprogramm prüft ein Saugroboter bei seinen gewöhnlichen Reinigungen, wo
PadSpan den Tag verortet, der auf ihm mitfährt. Es gehört zum Add-on Saugroboter und ist in jedem
Haus aus, bis ein Administrator es auf der Karte des Saugroboters einschaltet (**Beacon-Verbesserungsprogramm**,
An). Es braucht die Live-Position des Saugroboters (eingeschaltet, wenn die Karte des Saugroboters auf
seiner Karte ausgerichtet wird, oder mit **Karten → Aufteilung → 🤖 Import from a robovac**),
den Tag auf dem Saugroboter, auf der Karte angegeben, und die Station auf seiner Karte; die Karte sagt,
was davon fehlt.

Bei einer Reinigung, die PadSpan startet, hält der Saugroboter mit seiner eigenen Pause für 90 Sekunden
an einer Stelle an, die er schon gereinigt hat, weg von seiner Station, der Treppe und den Wänden,
und PadSpan hört dem Tag auf ihm zu. Danach geht dieselbe Reinigung weiter: PadSpan schickt den
Saugroboter nie irgendwohin. Jede Reinigung hält an einer neuen Stelle. Die Halte verlängern eine
Reinigung um höchstens 30 %, gerechnet von der Zeit, die sie bisher gereinigt hat, und eine
Reinigung, die dafür zu kurz ist, hält nicht an.

- **Welche Reinigungen:** nur Reinigungen, die PadSpan startet, also **Ganzes Haus** und die Presets
  auf einem Atlas-Bildschirm sowie **Starten** auf der Karte des Saugroboters; dazu PadSpans eigene
  Kartierungsfahrt (**Dieses Stockwerk kartieren**), die an ein oder zwei Stellen halten kann. Eine
  Reinigung aus der App des Saugroboters oder aus ihren Zeitplänen läuft unverändert, außer **Auch
  Reinigungen anhalten, die außerhalb von PadSpan gestartet wurden** ist an (bis du es einschaltest, ist es aus). Nie während
  einer Raumortungsfahrt.
- **Nur beim Saugen:** eine Reinigung mit Wischen, oder mit Saugen und Wischen, hält nicht an, und
  ebenso wenig eine Reinigung mit angebautem Wischmopp bei einem Saugroboter, der immer wischt, wenn er
  einen hat.
- **Kleine Räume:** Ist **Auch kleine Räume beim Reinigen messen (ohne Halt)** an (bis du es
  einschaltest, ist es aus), bekommt ein Raum von 6 m² oder weniger auf PadSpans Plan, etwa eine
  Speisekammer, eine Messung aus der ganzen Zeit, die der Saugroboter darin ist, ohne Halt: auch bei
  einer Reinigung mit Wischen oder einer, die außerhalb von PadSpan gestartet wurde. Ein Raum bekommt
  eine solche Messung pro Reinigung, und keine, wo diese Reinigung in ihm schon gehalten oder
  stillgestanden hat. In die Kalibrierung geht sie wie die Momente, in denen der Saugroboter von selbst
  stillstand: nur auf Stark, mit halbem Gewicht. Solange es an ist, haben solche Räume keine
  Prüfstellen: ihre werden beiseitegelegt, sodass Messungen dort zu Punkten werden können, und **Der Tag
  des Saugroboters im Stillstand** bewertet nur die Räume über 6 m². Die Messung eines kleinen Raums wird
  auch nie wegen einer Prüfstelle im Nachbarraum zurückgehalten, sodass eine solche Prüfstelle einen Punkt in
  weniger als 1 m Abstand bekommen kann, und ihr Ergebnis ist dann weniger unabhängig. Schaltest du es aus,
  sind sie wieder da, wie sie waren.
- **Beacon-Verbesserungsprogramm umgehen,** auf der Karte des Saugroboters und auf der Saugroboterkarte im
  Atlas, für jeden am Bildschirm: die nächste Reinigung (oder die laufende) hält nicht an, und danach
  läuft das Programm von selbst weiter. **Wieder einschalten** nimmt es vorher zurück.
- **Überspringen,** ebenfalls für jeden am Bildschirm, beendet einen laufenden Halt sofort, und der
  Saugroboter reinigt weiter.

Während eines Halts sagt der Status des Saugroboters **Pause für eine Beacon-Messung (2 von 3)** statt
Pausiert, mit den restlichen Sekunden und dem Raum, und **Diese Messung überspringen**. Auf einem
Wandbildschirm zeigt die Karte die Zeile ohne die Taste.

Der Saugroboter bleibt nie angehalten:

- er macht sofort weiter bei Überspringen, Umgehen, schwachem Akku, wenn das Programm, das Add-on
  oder der Saugroboter-Import ausgeschaltet wird, wenn PadSpan entladen oder Home Assistant
  neu gestartet wird (bevor Home Assistant anhält);
- ein Befehl von jemand anderem (die Karte, der Atlas, Home Assistant, oder der Saugroboter tut etwas,
  worum er nicht gebeten wurde) lässt das Programm los, und diese Reinigung hält nicht mehr an;
- macht der Saugroboter nach einem Halt nicht weiter, sagen die Karte und der Atlas das, mit
  **Fortsetzen**, und ebenso, wenn PadSpan nicht sagen kann, ob er angehalten hat (er lässt sich
  nicht lesen). Ein Saugroboter, dessen gemeldete Position wandert, während er in PadSpans Halt steht
  (seine eigene Karte wackelt), wird fortgesetzt, und diese Messung bleibt weg. Ein Halt, der nach einem Neustart
  erst mehr als 3 Minuten zu spät gefunden wird oder dessen Saugroboter sich danach 10 Minuten lang
  nicht lesen lässt, wird genauso erfragt („Vor dem Neustart von Home Assistant für eine
  Beacon-Messung angehalten: fortsetzen?“) statt von selbst fortgesetzt. Jeder am Bildschirm kann
  **Fortsetzen** drücken, auch wenn sich das Programm selbst ausgeschaltet hat. Es sendet das Starten
  des Saugroboters nur, solange er noch angehalten ist: hat er inzwischen angedockt, ist er untätig oder
  reinigt er weiter, verschwindet die Zeile von selbst;
- nach seinem ersten Halt prüft PadSpan, dass der Saugroboter dieselbe Reinigung fortgesetzt hat und
  keine neue. Wenn nicht, schaltet es das Programm in diesem Haus aus und sagt auf der Karte, warum;
  ebenso nach zwei Halten in Folge, nach denen der Saugroboter nicht weitergemacht hat. Wieder einschalten
  versucht es noch einmal. Hat der Saugroboter stattdessen eine neue Reinigung begonnen, reinigt er
  weiter.
- Ein Problem, das der Saugroboter meldet, setzt die Halte dieser Reinigung aus; reinigt er wieder, gehen
  sie weiter.

Die Karte zeigt unter **Beacon-Verbesserungsprogramm**:

- **Diese Reinigung bisher** (oder **Letzte Reinigung**): wie viele Messungen, die Zeit, die sie
  dazugebracht haben, und ihren Anteil an der Reinigung, und warum eine Reinigung keine gemacht hat,
  wenn sie keine gemacht hat;
- **Der Tag des Saugroboters im Stillstand:** wie viele der Prüfstellen besucht wurden, dann die richtige
  Etage und der richtige Raum, jeweils als so viele von so vielen Stellen mit dem Bereich, in dem der
  wahre Anteil am wahrscheinlichsten liegt, der typische Fehler und die Entfernung, innerhalb der 3
  von 4 liegen, eine Zeile pro Raum (mit seinem Bereich) und die Räume mit noch zu wenigen Stellen.
  Prüfstellen sind eine feste Auswahl, etwa eine pro 5 m² jedes Raums, an der nie etwas abgestimmt
  wird, damit das Ergebnis ehrlich bleibt. Wo die Karte auch den richtigen Raum beim Saugen bewertet,
  steht dieses Ergebnis daneben;
- **Ergebniskarte zeigen:** die Prüfstellen auf der Etage, grün für den richtigen Raum, gelb für den
  falschen Raum auf der richtigen Etage, rot für die falsche Etage und grau für noch nicht besucht;
  je größer der Punkt, desto größer der Fehler.

Diese Ergebnisse gelten für den Tag auf dem Saugroboter, etwa 10 cm über dem Boden und im Stillstand,
nicht für ein Handy, das jemand trägt.

**Wenn der Tag abfällt:** Bleiben die Messwerte des Tags etwa zwei Minuten lang stehen, während der
Saugroboter weit weg davon reinigt, gemessen an Empfängern, die nah genug sind, um eine Änderung zu zeigen,
oder liegen sie in der Station weit unter der nächtlichen Messung dort, zeigt die Karte des Saugroboters
**Beacon bei der letzten Reinigung abgefallen**, die Saugrobotertaste auf dem Atlas blinkt, und die Handys,
an die deine Benachrichtigungen gehen, erfahren es einmal. Die Messungen dieser Reinigung nach der letzten,
die sicher gut war, bleiben weg, und es gibt keine Halte mehr, bis der Tag zurück ist: Drück **Er ist wieder drauf**, oder PadSpan sieht
bei der nächsten Reinigung selbst, dass er wieder mitfährt. Ein Tag steigt nie von selbst wieder auf:
Folgen die Messwerte derselben Reinigung dem Saugroboter wieder deutlich und hat niemand **Er ist wieder
drauf** gedrückt, war der Alarm falsch, er erlischt, und die Messungen der Reinigung zählen, und ihre
Halte gehen weiter.

Solange PadSpan das nicht feststellt, geht es davon aus, dass der Tag auf dem Saugroboter ist: Jede Messung
der Reinigung zählt, und du wirst nichts gefragt. Stellst du fest, dass der Tag doch abgefallen war, drück bei
dieser Reinigung **Rückgängig**.

**In früheren Reinigungen nach Punkten suchen** steht auf der Karte, solange frühere Reinigungen noch Punkte
liefern können. Ältere Versionen ließen Messungen weg, bei denen sie unsicher waren, und manchmal eine ganze
Reinigung. PadSpan geht diese Reinigungen noch einmal durch und zeigt zu jeder, wie viele Kalibrierpunkte sie
zu geben hat. Hinzugefügt wird erst etwas, wenn du bei einer Reinigung **Punkte hinzufügen** drückst. Die
Kalibrierung wird vorher gesichert, deine eigenen Punkte ändern sich nicht, und jede Reinigung bekommt
ihr eigenes **Rückgängig**. Sagt die Zeile einer Reinigung auf der Karte, dass eine frühere Version Messungen
zurückgehalten hat, steht in dieser Zeile **Hinzufügen**: ein Druck tut dasselbe für diese Reinigung. Hast du einer
früheren Version gesagt, dass der Tag bei einer Reinigung abgefallen war, bleibt deine Antwort: ihre Zeile sagt das und
bietet nichts zum Hinzufügen an. Messungen eines Empfängers, den du auf der Aufräumen-Karte beiseitegelegt oder
mit Radio Reset geleert hast, bleiben weg.

**Was es zur Kalibrierung hinzufügt:** Steht der Regler **Kalibrierung vom Saugroboter** auf Leicht, Mittel
oder Stark, fügen die Messungen des Saugroboters nach den Regeln des Reglers Punkte
hinzu, nach einer Sicherung, nie an einer Prüfstelle. Auf Stark fügen auch die Momente Punkte hinzu,
in denen der Saugroboter während einer Reinigung von selbst stillstand. Bei
allen dreien hat eine Reinigung so viele Halte, wie ihre 30 % erlauben, und jeder vierte Halt geht an
eine Prüfstelle. Eine Stelle, an der er schon bei einer früheren Reinigung stand, nimmt höchstens drei
Besuche auf. Wie still
der Saugroboter beim Messen stehen muss, richtet sich nach seinem eigenen gemessenen Wackeln. Die Karte
listet für jede Reinigung die Messungen auf, wie viele davon Punkte wurden und warum die anderen nicht,
mit **Rückgängig**. Die Punkte kommen schon während der Reinigung hinzu, nach jedem Halt und alle paar
Minuten. So behält sie auch eine Reinigung, die ein Fehler, ein Neustart oder eine nie erreichte Station
vorzeitig beendet; **Rückgängig** geht auch während der Reinigung.

Was es aufzeichnet, und wo: die Messwerte an jedem Halt; jede Nacht um 03:00 eine Messung von 2
Minuten an der Station, nur nachdem der Saugroboter dort 30 Minuten geladen hat, ohne ihn zu bewegen;
eine Minute an der Station nach einer Reinigung; die Spur des Saugroboters und die Momente, in denen er
während einer Reinigung von selbst stillstand. Daneben, für die letzten 40 Reinigungen, wie stark jeder
Empfänger den Tag während der ganzen Reinigung gehört hat, alle zwei Sekunden: kleine eigene Dateien (je
etwa 150 kB), die weder zur Grenze noch zum Herunterladen unten gehören. Alles
bleibt nur in diesem Home Assistant (bis zu 50
MB; die ältesten Monate gehen zuerst, nach höchstens 24 Monaten), und **Messungen herunterladen**
speichert es als eine Datei. Nichts wird irgendwohin geschickt, und nichts kommt in die Kalibrierung,
außer der Regler sagt es.
Mit dem freiwilligen Nutzungsbericht zählt es gemachte, fortgesetzte, übersprungene und umgangene
Messungen, warum eine Reinigung keine gemacht hat, und die dazugekommene Zeit jeder Reinigung in
Bereichen: nur Zählungen.

#### PadSpans Schätzungen schärfen

Unter dem Block des Programms nutzt **PadSpans Schätzungen schärfen** diese Messungen, um zu
korrigieren, wo PadSpan Dinge platziert. Beide Schalter sind aus, bis du sie einschaltest, und keiner
fügt je einen Kalibrierpunkt hinzu, ändert oder löscht einen.

- **Das Stockwerk des Raums für sich bestimmen.** Neben einem offenen Treppenhaus können Empfänger im
  Stockwerk darüber einen Raum darunter lauter hören als die seines eigenen Stockwerks, und ein Gerät,
  das unten steht, wird oben angezeigt. Ist das an, berechnet PadSpan die Position wie bisher, benennt
  den Raum und damit das angezeigte Stockwerk aber nach dem lautesten Empfänger jedes Stockwerks und
  wechselt nur dann in ein anderes Stockwerk, wenn es zwei Messungen in Folge um 8 dB vorn liegt; es
  geht zurück, sobald der Vorsprung unter 4 dB fällt. Derselbe Schalter steht unter **Einstellungen →
  Ortung → Positionierungsoptionen**. Es ändert, wie jedes Gerät platziert wird.
- **Schätzungen Raum für Raum korrigieren.** In einem Raum, in dem die Messungen des Saugroboters
  übereinstimmen, dass PadSpans Schätzungen zu einer Seite verschoben liegen, werden spätere
  Schätzungen dort um so viel zurückgeschoben: höchstens 2,5 m, und weniger nahe an den Wänden des
  Raums, damit eine Schätzung nie an einer Linie springt. Ein Raum wird erst ab 4 Messungen an 3
  verschiedenen Stellen aus 2 Reinigungen korrigiert; ein Raum, dessen Messungen sich nicht einig sind
  oder dessen Schätzungen schon innerhalb eines halben Meters liegen, bleibt, wie er ist. Nur
  Messungen auf der richtigen Etage zählen. Es verschiebt jedes Gerät, das PadSpan in diesem Raum
  platziert, nicht nur den Tag des Saugroboters.

Eine Zeile pro Raum sagt, wie viele Messungen, Stellen und Reinigungen er hat und ob seine
Schätzungen korrigiert werden, warten (und worauf) oder bleiben, wie sie sind. Die Korrekturen werden
nach jeder Reinigung neu berechnet, und jede neue Fassung wird an den Messungen gemessen, die danach
kamen: die Karte sagt, um wie viel näher PadSpans Schätzungen bei Messungen lagen, die die Korrekturen
nie gesehen hatten, oder dass es dafür noch zu wenige sind. Ein Raum, dessen neue Messungen schlechter
wurden, wird von selbst zurückgehalten, bis sie sich erholen.

**Zu den vorigen Korrekturen zurück** kehrt zur Fassung vor der neuesten zurück. **Rückgängig**
schaltet beide Schalter aus und legt jede Korrektur weg (in diesem Home Assistant aufbewahrt, nicht
gelöscht); neue werden aus den nächsten Reinigungen berechnet und erst genutzt, wenn du sie wieder
einschaltest. Mit dem freiwilligen Nutzungsbericht zählt es die Tage, an denen beides an war, die
gemachten, rückgängig gemachten und zurückgenommenen Fassungen, die Wirkung in vier Bereichen und wie
oft das Stockwerk des Raums wechselte: nur Zählungen.

#### Was der Saugroboter gefunden hat

Solange das Beacon-Verbesserungsprogramm an ist, vergleicht **Was der Saugroboter gefunden hat** auf der
Karte des Saugroboters, wo der Saugroboter beim Saugen wirklich war, mit dem, was jeder Empfänger dort
gehört hat, und mit deiner Karte, und listet in einfachen Worten, was falsch aussieht, jeweils mit
seiner Sicherheit (**Wie sicher: hoch**, mittel oder gering). Ein Fund braucht genug Messungen, bevor er erscheint;
bis dahin sagt die Karte, dass der Saugroboter erst ein paar Reinigungen mit dem Programm braucht.
Nichts ändert sich, außer du wählst es.

- **Empfänger**: einer, dessen Platz auf der Karte einen Blick wert ist oder der sich seit der Kalibrierung
  verändert hat (**Aufräumen öffnen**: Es ist die Liste der Karte Aufräumen, beantwortet wird dort); einer, der viel schwächer
  ist, als seine Entfernung zulässt, überall oder zu einer Seite (eine Wand, ein Gerät oder die
  Richtung seiner Antenne); einer, der den Tag des Saugroboters in der Nähe seines gezeichneten Platzes
  nie hört oder nur wenige seiner Pakete auffängt.
- **Boden ohne Raum**: Boden, auf dem der Saugroboter fährt, den aber kein Raum abdeckt (zeichne einen
  Raum oder erweitere einen darüber), oder Boden knapp hinter dem Rand eines Raums (seine Wand ist
  wohl zu weit innen gezeichnet).
- **Kalibrierpunkte**: Punkte, die nach einem anderen Raum benannt sind als dem, in dem sie liegen, zum
  Prüfen unter Kalibrierung; und die Punkte, die die Karte Aufräumen verdächtigt (**Aufräumen öffnen**).
- **Türen und Öffnungen**: Wo der Saugroboter zwischen zwei Räumen wechselt, fragt die Karte, was dort
  ist: **Tür, meist offen**, **Tür, meist geschlossen**, **Offener Bereich**, **Eine Wand, so
  lassen** oder **Nicht sicher, später fragen**. Sie fragt auch, wo der Saugroboter durch eine Wand
  fährt, die PadSpan hat, und wo er eine Tür, die PadSpan zwischen zwei von ihm gereinigten Räumen
  hat, nie benutzt (**Meist geschlossen**, **Offen**). Wo er auf breiter Linie frei hin und her
  fährt, fragt sie, ob es ein offener Bereich ist (**Ein offener Bereich, beide Räume behalten**,
  meist das Beste, oder **Die beiden Räume zusammenlegen**). Eine Antwort ändert nur die Wände, die
  PadSpan zur Positionierung nutzt, nach einer Sicherung: „Tür, meist offen“ schneidet die Öffnung
  aus der Wand, „Tür, meist geschlossen“ fügt eine Tür hinzu, und „Offener Bereich“ behält beide
  Räume, behandelt die Linie zwischen ihnen aber nicht mehr als Wand. Räume werden nie von selbst
  zusammengelegt: Zusammenlegen wird notiert, und du legst sie unter Karten zusammen.

Jeder Fund hat **Zeig es mir** (zur Stelle, an der du es behebst) und **Ignorieren**; ein ignorierter
Empfänger oder verdächtiger Punkt verschwindet auch von der Karte Aufräumen. Was du
übernommen oder beantwortet hast, steht unter **Von hier aus geändert**, jeweils mit
**Rückgängig**; zwei Antworten, die dieselbe Wand geändert haben, werden von der neuesten an
rückgängig gemacht.

### Mehr als ein Saugroboter

PadSpan nimmt bis zu fünf Saugroboter in einem Haus, zum Beispiel einen Dreame über Home Assistant und
einen Roborock über die Roborock-Integration von Home Assistant. Ein Saugroboter-Add-on (oder PadSpan
Pro) deckt alle ab.

- **Einen hinzufügen**: Öffne die Karte des Saugroboters, geh zu **Einrichtung und Ergebnisse** und drücke
  **Weiteren Saugroboter hinzufügen**. Wähle einen der Sauger aus Home Assistant oder gib die Adresse eines
  Saugroboters mit Valetudo an (seine Anmeldung, falls er eine hat, kommt danach auf seine eigene Karte).
- **Jeder Saugroboter für sich**: seine Karte, seine Verknüpfung und Karte, seine Reinigungs-Presets, seine
  Einstellungen, sein Tag, seine Raumortungsfahrten und sein Schalter für das
  Beacon-Verbesserungsprogramm. Jeder Saugroboter braucht ein eigenes Tag. Die Messungen, die das Programm
  sammelt, und die Korrekturen daraus gehören dem Haus, von allen Saugrobotern.
- **Reiter**: Ab zwei Saugrobotern zeigt die Karte oben eine Reihe mit ihren Namen; alles darunter gehört
  zum gewählten Saugroboter. Die Saugroboterkarte im Atlas hat dieselbe Reihe.
- **Im Atlas**: Jeder Saugroboter wird unter seinem eigenen Namen gezeichnet. Ein Tippen zeigt seine kleine
  Karte, langes Drücken öffnet seine volle Karte. Der runde Saugroboter-Knopf öffnet den Saugroboter, der gerade
  saugt, sonst den, den du an diesem Bildschirm zuletzt benutzt hast.
- **Einen entfernen**: auf der Karte dieses Saugroboters, **Einrichtung und Ergebnisse**, **Diesen Saugroboter
  entfernen**. PadSpan fragt vorher. Seine Verknüpfung, Presets, Fahrten und Einstellungen in PadSpan
  werden gelöscht; Punkte, die er zur Kalibrierung beigetragen hat, bleiben; am Saugroboter selbst ändert
  sich nichts. Der erste Saugroboter wird so nie entfernt: Trenne ihn stattdessen auf seiner Karte.
- **Karten → Aufteilung → 🤖 Import from a robovac** importiert für den Saugroboter, dessen Karte du
  zuletzt geöffnet hast, und zeigt dieselben Reiter.

Mit einem Saugroboter ändert sich nichts: keine Reiter, und er heißt weiter „Saugroboter“.

## Mehr als eine Etage: sie ausrichten

Jeder Grundriss behält seinen eigenen Platz in Metern. Mit zwei oder mehr Etagen richtest du sie so
aus, dass ein Treppenhaus auf der einen über dem Treppenhaus auf der anderen liegt. Das geht unter
**Karten → Etagen ausrichten** (Erweitert):

1. **Etagenhöhen**: wie in Schritt 4.
2. **Etagen-Zuordnung und Deckenhöhen**: eine Zeile pro Grundriss, mit seiner **HA-Etage** und
   **Etagenebene**. **Speichern** in einer Zeile behält sie. Nimm den Haken bei **Zeigen** weg, um
   einen Grundriss auszublenden.
3. **Ausrichtung überlagern**: Wähle eine **Referenz** (fest und vermessen) und ein **Ziel** (den
   Grundriss, den du bewegst). Zieh das Ziel, bis Treppenhäuser und Außenwände übereinanderliegen.
   **Maßstab +** und **Maßstab −** ändern seine Größe, **−15°**, **﹢15°** und **0°** drehen es, und
   **Deckkraft** hilft dir, beide zu sehen. Nichts wird behalten, bis du **Ausrichtung speichern**
   wählst.
4. Für eine genauere Passung **Punkte ausrichten**: Klick denselben echten Punkt auf beiden
   Grundrissen an (eine Ecke des Treppenhauses), drei Paare oder mehr, dann **Berechnen**. Es
   bewertet die Passung als Sehr gut, Mittel oder Schwach, in Metern. **Anwenden** verschiebt das
   Ziel auf dem Bildschirm; dann **Ausrichtung speichern**.

PadSpan lehnt eine Ausrichtung ab, die mehr als die Hälfte der Kalibrierpunkte eines Grundrisses von
der Karte schieben würde. **Compare Maps** in der Bibliothek bewertet, wie gut deine Etagen
übereinanderliegen, wenn du fertig bist.

Der Modus Einfach hat keinen Reiter „Etagen ausrichten“: Stell den Modus-Knopf auf Erweitert, um Etagen
auszurichten.

### Etagen übereinander: die Prüfung

Mit zwei oder mehr Etagen im Haus beginnt **Karten → Bibliothek** mit einer Zeile, **Etagen
übereinander**, die jede Etage gegen die darunter prüft, mit dem, was das Haus schon hat, das
Stärkste zuerst:

1. **Ein Scan beider Geschosse**: Eine Aufnahme misst beide Etagen in einem Rahmen, also sagt die
   Lage der Wände seines anderen Geschosses, wo diese Etage wirklich ist.
2. **Das Treppenhaus auf beiden Etagen**: Ein nach der Treppe benannter Raum (Stairs, Stairwell,
   Treppe, Escalier, Trap) auf beiden Etagen ist dasselbe Loch in beiden Decken.
3. **Die Außenwände**: Eine obere Etage steht auf den Wänden darunter, wo sie nicht übersteht oder
   zurückspringt.

Jede Quelle bekommt dieselbe Frage: Wo liegen die Linien der oberen Etage am besten auf denen der
unteren, mit einer kleinen Drehung und Verschiebung? Sie spricht nur, wenn danach mindestens die
Hälfte darauf liegt, und nennt die Etage nur dann verschoben, wo die Verschiebung manche ihrer
Linien um eine Wandstärke (15 cm) oder mehr bewegt und mindestens die Hälfte dessen auflegt, was
daneben lag. Die Zeile sagt für jedes Paar, ob die Etage passt, verschoben ist (um wie viel und in
welche Richtung auf den Grundrissen: links, rechts, oben, unten), oder ob es nicht reicht, um es zu
sagen, und was es sagen würde.

Wo eine Etage verschoben ist, listet **Ansehen**, was sich bewegen würde, und der Knopf **…
verschieben** (mit dem Namen der Etage) bewegt sie als Ganzes, nach einer Sicherung: ihre Grundrisse (so bewegt sich jedes
Bild mit) und alles, was auf dieser Etage gespeichert ist, Räume, Empfänger, Lichter und Sensoren,
Beacons, Signalwände, Unterzonen, Kalibrierpunkte und die Möbel, Treppen und Türen von Live Aboard.
Die Etage darunter bewegt sich nie. Die Karte des Saugroboters und die Punkte, die er aufgezeichnet
hat, bleiben, wo sie sind: Richte den Saugroboter danach neu aus. **Letzte Verschiebung rückgängig**
setzt alles zurück, bis ein Grundriss dieser Etage wieder bewegt wird. Wo die Hinweise sich
widersprechen oder nur wenige Außenwände passen, sagt die Karte das, und **Trotzdem verschieben**
verlangt einen zweiten Druck.

## Später ändern

- **Der Umriss eines Raums**: die Seite **Räume**, **Edit outline**; im Modus Erweitert **Karten →
  Bearbeiten**, das Werkzeug Räume, oder **Karten → Aufteilung** für die Räume in Metern.
- **Was in einem Raum steht, den du umformst oder verschiebst**: Speicherst du einen geänderten Raum
  in **Karten → Aufteilung** (**Save corrections**), wandert mit, was in ihm steht: Empfänger, Lampen
  und Sensoren, feste Beacons, Signalwände, Teilbereiche, Möbel aus Live Aboard und Kalibrierpunkte.
  Quer und längs behält jedes seinen Abstand zur nächsten Wand, so bleibt eine Lampe an der linken
  Wand an der linken Wand, und nichts landet außerhalb des Raums. Wird der Raum dafür zu klein,
  behält jedes stattdessen seinen Anteil am Weg von Wand zu Wand. Vor dem Speichern sagt PadSpan, wie
  viele Dinge wandern und wie viele davon Kalibrierpunkte sind. Kalibrierpunkte wandern nur nach
  einer Sicherung der Kalibrierung, und ein Knopf unter **Save corrections** setzt sie zurück. Punkte aus der
  eigenen Karte des Saugroboters bleiben, wo er sie gesetzt hat. Was du in derselben Bearbeitung
  selbst gezogen hast, bleibt, wo du es hingesetzt hast, und nichts in einem anderen Raum oder auf
  einer anderen Etage bewegt sich.
- **Was auf einem Grundriss stand, dessen Platz du korrigiert hast**: Seine Zeile in **Karten →
  Bibliothek** sagt es, und **Review** listet auf, was mitwandern könnte, nichts ist angehakt. Das
  Bild stimmt und sein Platz war falsch, also gehen ein auf dem Grundriss nachgezeichneter Raum und
  alles darauf Platzierte an dieselbe Stelle im Bild: Was in so einem Raum steht, bleibt darin. Was in
  keinem Raum steht, geht mit, wenn dieser Grundriss der einzige der Etage an dieser Stelle ist. Der
  Umriss aus einem Raumscan ändert die Wände eines Raums wie in der Aufteilung: Was im Raum steht,
  behält seinen Abstand zu den nächsten Wänden des neuen Umrisses.
- **Platz oder Höhe eines Empfängers**: Kalibrierung → **Feinabgleich** oder die Seite **Empfänger**
  (**Platzieren** oder **Verschieben**).
- **Der Maßstab**: Karten → Bearbeiten → 📏 Messen (Erweitert) oder der Schritt Maßstab festlegen
  der Einrichtung.
- **Ein Grundriss, den du nicht mehr willst**: Karten → Bibliothek, **Löschen**. Sein Bild und was
  darauf gezeichnet war, verschwinden; die Räume in Metern und Kalibrierpunkte mit einer Position in
  Metern bleiben.
