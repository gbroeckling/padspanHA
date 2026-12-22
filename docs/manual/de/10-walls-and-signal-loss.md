# 10. Wände und Signalverlust

[Inhalt](README.md)

Eine Wand schluckt einen Teil des Bluetooth-Signals auf seinem Weg von einem Handy oder Tag zu einem
Empfänger. Wände, die du auf der Karte zeichnest, sagen PadSpan, wie viel. Das verhindert, dass ein
Handy in der Küche im Raum hinter der Küchenwand gezählt wird, und hält die Handys der Nachbarn aus
deinem Wohnzimmer.

Du brauchst nicht jede Wand. Zeichne die zwischen Räumen, die verwechselt werden, und die
Außenwände, wenn Handys der Nachbarn drinnen auftauchen. Wände brauchen eine Karte mit Maßstab
([Kapitel 9](09-setup-the-map.md)), weil sie in Metern gespeichert werden.

## Eine Wand zeichnen

1. Öffne **Karten → Bearbeiten** und wähle das Werkzeug **Signalwände**.
2. Wähle das **Material** (unten). Gib der nächsten Wand einen Namen, wenn du willst.
3. Klick auf die Karte, um die Wand zu beginnen, klick an jeder Ecke und schließ sie ab. Sie wird in
   dem Moment gespeichert, in dem du fertig bist. **Punkt zurück** nimmt den letzten Klick zurück;
   **Zeichnen abbrechen** verwirft sie.

Jede Wand, die du zeichnest, bekommt das gewählte Material, bis du es änderst. Die Liste beginnt mit
**Metall**, dem stärksten, also wähle zuerst das Material.

**Umschließen (3-dB-Wände)** zeichnet in einem Zug dünne 3-dB-Wände rund um den gewählten Raum: gut
für gewöhnliche Innenwände.

## Die Materialien

Jedes Material ist eine Zahl, in dB: mehr dB, mehr Signal geht beim Durchgang verloren.

| Material | Verlust | Wofür |
|---|---|---|
| **Offen (Galerie) — keine Wand** | 0 dB | Keine Wand: eine Öffnung zur Etage darüber oder darunter, oder eine Raumkante, an der keine Wand ist. |
| **Innenwand (Gipskarton auf Ständern)** | 3 dB | Gipskarton oder Putz auf Holz- oder Metallständern: die meisten Wände in einem Haus. |
| **Klarglas** | 3 dB | Ein gewöhnliches Fenster oder eine Glaswand. Das 3D-Haus zeichnet es als Fenster. |
| **Ziegel** | 4 dB | Eine einschalige Wand aus Ziegeln oder Mauersteinen. |
| **Eigene** | 6 dB, oder was du einstellst | Alles andere. Eine Wand ohne Material zählt als Eigene mit 6 dB. |
| **Außenwand** | 8 dB | Eine Außenwand gewöhnlicher Bauart: Verkleidung, Beplankung, Dämmung, Gipskarton. |
| **Beton** | 8 dB | Gegossener Beton, Fundamentwände. |
| **Metall** | 12 dB | Stahltüren, Metallständer, ein Garagentor, eine Gerätewand. |
| **Low-E-Glas (Wärmeschutzglas)** | 15 dB | Beschichtetes (metallisiertes) Energiesparglas. Das 3D-Haus zeichnet es als Fenster. |
| **Außenwand, energieeffizient oder Putz auf Metallgitter** | 16 dB | Eine Außenwand mit alukaschierter Dämmung oder metallisiertem Glas, oder Putz auf Streckmetall. |

Wähle **Eigene**, und ein Feld **Dämpfung** erscheint (0 bis 30 dB). Stell es ein, bevor du
zeichnest.

Das sind Startwerte, keine Messungen deines Hauses. Ziegel, Beton, Metall und Eigene behalten die
Zahlen, die sie immer hatten: PadSpans eigene. Die anderen sind aus veröffentlichten Werten abgeleitet,
und keiner ist eine Messung genau dieser Wand in einem Haus:

- **Innenwand (Gipskarton auf Ständern)**: PadSpans Wahl zwischen zwei Werten, der
  Dichte-Näherung des NIST für zwei Gipskartonplatten (etwa 1,6 dB, bei 1,5 GHz) und der Tabelle
  eines Planungsanbieters für eine Trennwand aus Gipskarton (5,4 dB).
- **Außenwand** und **Außenwand, energieeffizient oder Putz auf Metallgitter**: die Hälfte der
  mittleren Gebäudeeintrittsdämpfung der ITU bei 2,4 GHz für gewöhnliche und für energieeffiziente
  Gebäude (etwa 15 und 31 dB). Die gelten für das ganze Gebäude; eine Wand als die Hälfte davon zu
  nehmen, ist PadSpans eigene Ableitung.
- **Klarglas**: die Mitte einer Herstellertabelle (2–4 dB).
- **Low-E-Glas (Wärmeschutzglas)**: das obere Ende dessen, was eine europäische Studie für
  beschichtetes Glas in ganzen Häusern fand (10–15 dB; eine einzelne Scheibe maß in einer Prüfkammer
  24 dB).

Sie sind absichtlich eher sanft: Bluetooth kommt durch Türöffnungen, Spalten und Decken um viele
Wände herum, also ist der Verlust, den PadSpan sieht, meist kleiner, als die Wand allein kosten würde.

Eine Wand behält die Zahl, mit der sie gezeichnet wurde: Ein neues Material in der Liste oder ein
neuer Startwert ändert nie eine Wand, die du schon gezeichnet hast.

**Lernen, was deine Wände kosten.** Wände behalten die Zahl, die du wählst. Ist **Lernen, was jede
Wandart kostet** an (**Einstellungen → Ortung → Positionierungsoptionen**, standardmäßig aus), lernt
PadSpan außerdem aus deinen Kalibrierpunkten und den Messwerten deines Saugroboters, wie viel mehr
oder weniger jede Wandart bei dir kostet: Innenwände, Außenwände, Glas, Ziegel und Beton, Metall und
Wände mit eigenem Wert. Das ist eine Korrektur je Wandart, nie eine je Wand (die Messwerte eines Hauses
reichen nicht, um jede Wand einzeln zu unterscheiden), höchstens 8 dB in jede Richtung, nach unten nie
mehr, als die leichteste Wand dieser Art kostet, und gar keine für eine Wandart, durch die zu wenige
Messwerte gehen. PadSpan prüft sie an deinen eigenen Stellen,
jede aus dem Lernen herausgehalten, und nutzt sie nur, wo diese damit deutlich besser platziert
werden; **Kalibrierung → Modell** zeigt das Ergebnis. Deine Wände und Kalibrierpunkte werden nie
geändert.

**Etagen sind anders.** Jede Etage zwischen zwei Orten beginnt mit 10 dB, und PadSpan lernt den
echten Wert für jedes Etagenpaar aus deinen eigenen Daten, sobald es genug davon hat.

## Kommt mein Haus da ungefähr hin?

Werte, die oft für die WLAN-Planung bei 2,4 GHz genannt werden, dem Band, das Bluetooth nutzt, geben
ein Gefühl dafür. Sie schwanken stark mit der Dicke, der Feuchtigkeit und dem, was in der Wand
steckt.

| Echte Wand | Etwa |
|---|---|
| Gipskarton auf Holzständern | 2–4 dB |
| Holztür, gewöhnliches Fenster | 2–4 dB |
| Ziegel, einschalig | 6–10 dB |
| Betonstein | 6–12 dB |
| Gegossener Beton, Naturstein | 10–20 dB oder mehr |
| Alter Putz auf Putzträger aus Draht (Metall) | 10–20 dB, manchmal viel mehr |
| Low-E- oder beschichtetes Fensterglas | 10–30 dB |
| Metall: Stahltüren, Alu-Dämmung, ein Kühlschrank, Lüftungskanäle | 15–30 dB oder mehr |

Alte Häuser erwischen einen gleich zweimal:

- **Putz auf Latten.** Holzlatten machen wenig aus. Streckmetall als Putzträger (verbreitet ab den
  1920er-Jahren, und bei Reparaturen) wirkt wie ein Schirm. Steht eine solche Wand zwischen zwei
  Räumen, die immer wieder Geräte tauschen, zeichne sie als **Metall** oder als **Eigene** mit 12
  bis 20 dB.
- **Dickes Mauerwerk.** Eine massive Stein- oder doppelte Ziegelwand liegt näher an **Beton** oder
  Eigene mit 10 bis 15 als an Ziegel.

## Offene Kanten: Räume ohne Wand dazwischen

Eine Galerie, oder Küche und Wohnzimmer als ein offener Raum: Das Signal geht schon dort durch, wo
keine Wand gezeichnet ist, aber wenn du die Kante als offen markierst, steht das auf der Karte, und
das 3D-Haus lässt dort die Wand weg.

- **Offene Kante: Raumkante antippen**: Tipp auf der Karte die Kante eines Raums an. Nur das Stück,
  das er mit dem Nachbarraum teilt, wird geöffnet; eine Kante ohne Nachbarn öffnet sich ganz.
- **Alle Kanten öffnen** gibt jeder Kante des gewählten Raums eine Wand Offen (0 dB). Es fragt
  vorher.
- **Offene Kanten entfernen** nimmt die offenen Kanten zurück, die dieses Werkzeug entlang des Raums
  markiert hat.

Die Kanten eines Raums lassen sich markieren, sobald sein Umriss gespeichert ist. In Live Aboard
kann eine offene Kante ein Glasgeländer haben oder keins: der Knopf **Geländer** in ihrer Zeile
([Kapitel 16](16-live-aboard.md)).

## Türen und Fenster, die aufgehen

Eine Stahltür blockiert das Signal, wenn sie zu ist, und gar nicht, wenn sie offen ist. PadSpan kann
dem mit dem eigenen Sensor der Tür folgen.

1. Wähle in der Zeile einer Wand **Tür** (**Tür/Fenster auf dieser Wand markieren**).
2. Klick die beiden Enden der Tür auf der Wand an. **Neu wählen** fängt von vorn an.
3. Wähle unter **Verknüpfter Sensor** einen Tür- oder Fenstersensor aus Home Assistant und unter
   **Material von Tür/Fenster** ihr Material (am Anfang das der Wand).
4. Wähle **Tür/Fenster anlegen**.

Eine Tür oder ein Fenster verliert ihre Dämpfung, solange der Sensor offen meldet, aus welchem
Material sie auch ist (eine aus **Metall** ihre 12 dB, eine Schiebetür aus **Low-E-Glas** ihre 15 dB),
und bekommt sie zurück, wenn er zu meldet. PadSpan liest den Sensor bei jeder Aktualisierung und wartet zwei
Messungen hintereinander ab, bevor es wechselt, damit ein flackernder Sensor keine Räume springen lässt.
Wände, die mit einem Sensor verknüpft sind, wechseln gemeinsam.

- **Ein Sensor, der verkehrt herum meldet** (er meldet offen, während die Tür zu ist): Drück in der
  Zeile der Tür **Umkehren**. Dann steht dort **Umgekehrt**, und die Karte wie die Positionsbestimmung
  lesen den Sensor richtig herum.
- **Ein Antrieb:** Der verknüpfte Sensor kann ein Cover aus Home Assistant sein, etwa ein
  Garagentorantrieb. Die Tür ist offen, solange ein Teil von ihr offen ist oder sie sich bewegt. Ein
  Antrieb meldet seine eigene Stellung, deshalb kehrt **Umkehren** ihn nie um.

## Welche Räume verbunden sind

Zwischen welchen Räumen man gehen kann, ist nicht dasselbe wie welche Räume dieselben Empfänger
hören: Eine Galerie und der Raum darunter hören dieselben Empfänger, aber niemand geht von einem in
den anderen. PadSpan liest die Durchgänge aus dem, was du gezeichnet und aufgezeichnet hast, und zeigt
sie unter **Karten → Aufteilung → Raumverbindungen**:

- eine Tür oder ein Durchgang auf einer Wand, in Live Aboard oder auf der Karte (eine Wand, die Tür
  heißt oder einen Türsensor hat);
- eine offene Kante zwischen zwei Räumen (ein Durchgang) oder über einem Raum darunter (eine
  Galeriekante: man sieht hinein, geht aber nicht hindurch);
- eine Treppe: der Raum an ihrem Fuß und der Raum oben;
- eine Tür ohne Raum dahinter: ein Weg nach draußen;
- die Wege, die dein Saugroboter von Raum zu Raum gefahren ist: auf seiner Karte und, solange
  **Die Verbindungen der Räume nutzen** an ist, auf seinen Spuren (eine Stelle, durch die er in zwei
  Reinigungen oder mehr fuhr);
- ein Raum neben einem Raum mit doppelter Höhe im Stockwerk darunter: eine Galeriekante, nach
  derselben Regel, nach der das 3D-Haus sein Geländer zeichnet.

Jede Zeile sagt, was zwei Räume verbindet und woher es kommt. Schalte einen Durchgang aus, wo es
keinen gibt, mach aus einem Durchgang eine **Grenze im offenen Wohnbereich**, wo zwei Räume ein offener Raum
sind, oder füge einen fehlenden hinzu. Was du änderst, bleibt so: PadSpan rechnet nie darüber
(**Zurück zum Ermittelten** gibt es wieder ab). Räume ohne Verbindung auf ihrem Stockwerk stehen auch
da: für sie ändert sich nichts.

**Die Verbindungen der Räume nutzen** (Einstellungen → Ortung → Positionierungsoptionen, standardmäßig aus) lässt
die Raumabstimmung sie lesen: Ein Wechsel zwischen zwei Räumen eines Stockwerks ohne Weg dazwischen
braucht jede Stimme im Fenster statt der meisten (zwei Räume, Wand an Wand gezeichnet, behalten die
übliche Regel: sie können offen zueinander sein), ebenso ein Wechsel zwischen einer Galerie und dem
Raum, in den sie schaut, und ein Wechsel über eine Grenze im offenen Wohnbereich wartet die
Abstimmung ab, statt einer starken Messung zu folgen. Wechsel in ein anderes
Stockwerk bleiben den Regeln des Stockwerks. Es wird nur genutzt, wo PadSpans eigener Test auf deinen
Kalibrierpunkten und denen des Saugroboters (nur denen des Saugroboters, wo es keine anderen gibt) es
klar besser findet als die übliche Regel (Räume 8 m auseinander); wo nur die Punkte des Saugroboters
es testen, bleiben die Wege aus seinem eigenen Fahren außen vor, weil seine Punkte sie nicht testen
können. Die Zeile unter Raumverbindungen sagt, was der Test fand.

## Ein Empfänger, der die Nachbarn hört

Wände helfen nur, wenn sie zwischen dem Handy und dem Empfänger sind. Ein Empfänger an einer
Außenwand oder auf einer Etage über einem Laden oder einer Wohnung hört auch die Straße und die
Leute unten. Für diesen einen Empfänger ignoriert **Bluetooth → Scanner → Mindestsignal**
(**Mindestsignal: aus**, wenn du nichts einstellst) alles, was er schwächer hört als die Stufe, die
du wählst, etwa **Ignorieren unter -90** an einer Außenwand oder **Ignorieren unter -80** neben
einer Haustür.

- Die Ortung und die Handyzählung von **Belegung** nutzen diese schwachen Messwerte von diesem
  Empfänger nicht mehr.
- Alles andere sieht sie weiter: die Listen der Empfänger und Advertisements, Forensik, Traceback
  und die Kalibrierung.
- Ein Handy im Raum misst bei seinem nächsten Empfänger weit stärker, also geht es nicht verloren.

## Woran du erkennst, dass eine Wand falsch ist

- **Ein Handy oder Tag klebt am Raum auf der anderen Seite einer Wand**: Die Wand ist auf der Karte
  schwächer als in Wirklichkeit. Geh eine Stufe hoch (Ziegel, dann Beton, dann Metall), oder nimm
  Eigene mit einer größeren Zahl.
- **Ein Gerät in einem Raum scheint den Empfänger direkt daneben nicht zu hören**: Vielleicht ist
  zwischen ihnen eine Wand gezeichnet, die dort nicht hingehört, oder eine viel zu starke.
- **Die Kalibrierung hilft in beiden Fällen.** Sie passt an, wie schnell das Signal in deinem Haus
  nachlässt, und fängt damit viel von dem auf, was die Wände nicht richtig treffen:
  [Kapitel 11](11-calibration.md).
