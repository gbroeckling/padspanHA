# 17. Furnish

[Inhalt](README.md)

Furnish stellt Möbel, Geräte und Personen in Live Aboard, das 3D-Haus
([Kapitel 16](16-live-aboard.md)). Es braucht PadSpan Pro und eingeschaltetes Live Aboard, und es
steht unter **Karten → Einrichten**: Der Reiter erscheint neben dem Atlas-Editor, sobald Live Aboard
an ist, im Modus Erweitert. Wie in Edit wird nichts gespeichert, bis du **Save** drückst, und
**Undo** geht Schritt für Schritt durch alles zurück.

## Ein Stück hinzufügen

**Build ▾** fügt ein Möbelstück oder ein Gerät hinzu: ein Sofa, ein Bett, einen Nachttisch, eine
Sitzbank, einen Polsterhocker, einen Tisch, eine Lampe, einen Fernseher, eine Treppe und mehr, oder
eine einfache **Box**. Jede Art hat ihre eigenen Schieberegler (die Sitze und Armlehnen eines Sofas,
die Größe eines Betts, die Form eines Tischs). Es sind einfache Formen im Geist der Sims, keine
Scans.

Die **Sofaform** eines Sofas macht es gerade, zu einem L (das Seitenteil links oder rechts) oder zu
einem U, mit **Tiefe des Hauptteils** und **Breite des Seitenteils**; ein Sofa kann bis zu 5 m breit
und 3 m tief sein. Sofas, die vorher platziert wurden, bleiben gerade, genau wie sie waren.

Die anderen Wege:

- **From a photo**: Fotografier ein echtes Stück, und PadSpan baut ein passendes. Dafür brauchst du
  Home Assistant 2025.8 oder neuer mit einem **AI Task**, der Bilder lesen kann, gewählt unter
  **Einstellungen → KI**, wo sich **Furniture from a photo** auch ausschalten lässt
  ([Kapitel 19](19-ai-features.md)). Mit einem AI Task in der Cloud verlässt das Foto dein Haus, um
  gelesen zu werden; gespeichert wird es nie. Es fragt nach einem echten Maß, außer auf dem Foto ist
  etwas mit bekannter Größe (eine Tür, ein Maßband). Ergibt die Antwort keinen Sinn, bekommst du
  eine Box, nie einen Fehler.
- **Library**: Möbel, die andere PadSpan-Häuser geteilt haben. Schalte dafür zuerst
  **Shared library** in den Einstellungen von Live Aboard ein und nimm ihre Bedingungen an. Ist sie
  aus, nimmt Live Aboard nie Kontakt mit der Bibliothek auf.
- **Import**: Türen, Fenster und Möbel aus einer Sweet-Home-3D-Datei (`.sh3d`), oder, mit
  eingeschaltetem RoomPlan-Import (**Einstellungen → Funktionen**), aus dem Raumscan eines Handys
  (`.usdz` oder `.json`). Jede Tür und jedes Fenster kommt an die nächste Wand; eines ohne Wand in
  der Nähe wird weggelassen und gezählt. Du siehst sie zuerst und wählst, was du behältst.
- **Aus der Saugroboterkarte**: Möbel, um die dein Saugroboter herumgefahren ist ([unten](#möbel-aus-der-karte-des-saugroboters)).
- **People & devices**: siehe unten.

## Küchen und Bäder

**Build ▾** hat eine Überschrift **Kitchen** und eine **Bathroom**:

- **Kitchen**: Unterschränke (Türen, Schubladen oder eine Schublade über Türen), Hängeschränke,
  Hochschränke (mit einem Backofen, oder einem Backofen und einer Mikrowelle), eine Spüle mit einem
  oder zwei Becken, ein Kochfeld oder ein Herd, ein Geschirrspüler und ein Kühlschrank. Jeder
  Unterschrank hat seine eigene Arbeitsplatte, so wirkt eine Reihe davon wie eine.
- **Bathroom**: eine Toilette, ein Waschbecken (auf einem Unterschrank, einer Säule oder an der
  Wand), eine Badewanne und eine Dusche.
- Die **Height** einer Spüle oder eines Waschbeckens reicht bis oben an den Wasserhahn: Eine 1,2 m
  hohe Spüle hat ihre Arbeitsplatte auf 0,9 m, auf einer Höhe mit den Schränken daneben, und passt
  unter eine Fensterbank, die so hoch liegt wie ihre Arbeitsplatte.
- Um einen Hängeschrank aufzuhängen, stell seine **Height in room** auf 1,45 m (die übliche Höhe
  über einer Arbeitsplatte auf 0,9 m) und zieh ihn an die Wand, oder nimm **Hang on wall**.

Ein Unterschrank kann bis zu 7 m lang und 1,6 m tief sein, so kann ein Stück eine ganze Küchenzeile
oder eine Kücheninsel sein.

## Raumsets

**Build ▾ → Room sets** möbliert einen ganzen Raum mit einem Tipp: **Kitchen, one wall**,
**Kitchen, L-shaped**, **Bathroom**, **Bedroom**, **Living room**, **Dining room** oder **Office**.

- Dreh die Ansicht so, dass der Raum in der Mitte ist, und wähl dann ein Set.
- Die Stücke kommen an die Wände, mit dem Rücken zur Wand, weichen Türen, Fenstern und allem aus,
  was schon dort steht, und bleiben immer im Raum. PadSpan probiert jede Wand und behält die, an die
  am meisten passt.
- In einer Küche hängen die Hängeschränke über den Unterschränken, und die Spüle kommt unter ein
  Fenster.
- Ein Stück, für das kein Platz ist, wird weggelassen, und die Meldung sagt, wie viele.
- Es ist ein erster Wurf zum Anpassen. Ein **Undo** nimmt das ganze Set wieder weg.

## Möbel aus der Karte des Saugroboters

Ein Saugroboter fährt um deine Möbel herum, also steckt ihre Grundfläche in seiner Karte. Ist ein
Saugroboter mit einer deiner Etagen verknüpft ([Kapitel 9](09-setup-the-map.md#die-karte-des-saugroboters-auf-einer-etage-mit-räumen);
Saugroboter-Import an), kann Furnish sie lesen:

- **Saugroboterkarte**, neben **Bauen ▾**, legt die Karte des Saugroboters blass unter das Haus und zeigt die
  Formen, um die er herumgefahren ist, gestrichelt (gelb für eine eindeutige): ein Bett, ein Sofa,
  ein Tisch mit seinen Stühlen, eine Küchenzeile, eine Kücheninsel. **Bauen ▾** hat dasselbe unter
  **Aus der Saugroboterkarte**.
- Eine Form wird erst angeboten, wenn zwei oder mehr Karten des Saugroboters, nach verschiedenen
  Reinigungen, sie zeigen; ein Stuhl, der einen Tag lang herausgezogen war, oder eine Tasche auf dem
  Boden kommt also nicht. Benennt der Saugroboter Möbel auf seiner Karte selbst, kommen diese zuerst, mit
  Namen (**Vom Saugroboter benannt**).
- Tipp einen Umriss an, und seine Karte sagt, was er am wahrscheinlichsten ist (**Wahrscheinlich**,
  **Vielleicht** oder **Unsicher**), seinen Raum, seine Größe und wie viele Reinigungen ihn gesehen
  haben. Wähl unter **Was ist es?** diese Art oder eine andere unter **Etwas anderes…**: Sie wird in
  der Größe und an der Stelle des Saugroboters platziert, mit der eigenen Höhe der Art, zum Verschieben
  und Ändern danach. Eine Kücheninsel wird als Unterschrank mit dem Namen Kücheninsel angeboten.
- **Alle eindeutigen platzieren**, unter **Bauen ▾**, setzt die klaren Betten, Sofas, Tische und
  Küchenzeilen auf einmal; ein **Rückgängig** nimmt sie alle zurück.
- **An die Saugroboterkarte anpassen**, bei einem Stück, das du schon über eine der Formen gestellt hast,
  gibt ihm deren Breite und Tiefe; seine eigene Höhe behält es.
- **Kein Möbelstück** vergisst eine Form (eine Tasche, eine Kiste, ein Hundebett) in diesem Browser.
- **Teppiche.** Ein Saugroboter, dessen Teppichsensor Teppiche gefunden hat (ein Dreame- oder MOVA-Saugroboter
  über seine Home-Assistant-Integration), bietet jeden als Teppich an der Stelle an, wo er liegt, vom
  Saugroboter benannt, schon beim ersten Lesen seiner Karte, so zeigt der Boden, wo er Teppich ist und wo
  hart. Ein Teppich darf so groß wie der Raum sein; einer unter 0,3 m² ist ein Fleck des Sensors und
  bleibt weg, ebenso ein in der App des Saugroboters gelöschter. Nur ein Teppich, der fast den ganzen Raum
  bedeckt (85 % oder mehr), ist dessen Teppichboden; alles darunter ist ein Teppich.
- **Durchgänge und Öffnungen**, unter **Bauen ▾**, schneidet jeden Weg von einem Raum in den nächsten,
  den die Karte des Saugroboters nennt, in die Wände: einen **Durchgang**, wo er etwa so breit wie eine Tür
  ist, eine **Öffnung** (ohne Wand darüber, vom Boden bis zur Decke), wo er breiter ist. Wo schon eine
  Tür, ein Fenster oder ein Durchgang eingezeichnet ist, bleibt er weg. Die Karte eines Dreame- oder
  MOVA-Saugroboters listet sie auf; bei jedem anderen Saugroboter findet PadSpan sie auf seiner Karte: entlang
  jeder Wand, die zwei Räume teilen, wo der Saugroboter Boden quer über die Wandlinie erreicht hat, ist er
  hindurchgefahren.
- **Böden vom Saugroboter**, unter **Bauen ▾**, gibt jedem Raum, der noch keinen Boden hat, die Bodenart,
  die die App des Saugroboters für ihn kennt (Fliesen oder Holz; ein Raum, den ein Teppich des Saugroboters fast
  ganz bedeckt, ist Teppich). Einen Boden, den du selbst gewählt hast, ändert es nie. Sagt der Saugroboter
  für jeden Raum dasselbe, sagt die Meldung das: oft ist es nur seine Voreinstellung. Wo der Saugroboter
  Fotos von dem behält, was er auf dem Boden findet (seine Hindernisbilder, in seiner App oder in Home
  Assistant eingeschaltet), sagt ein Feld, wie viele und welche KI sie lesen würde (die unter
  **Einstellungen → KI**); nichts wird gesendet, bis du dort auf **Senden** drückst. Sie können Menschen
  oder Haustiere zeigen, und eine Cloud-KI wird pro Foto über dein eigenes Konto bezahlt. Die Karte des
  Saugroboters hat **Böden vom Saugroboter** auch, unter **In 3D**: sie öffnet Einrichten und drückt es dort. Bis zu acht Fotos, zwei pro Raum, werden gelesen, höchstens fünf
  Minuten lang, und beim ersten Fehler der KI hört es auf und sagt, warum.
- Ein Durchgang, den der Saugroboter schmaler als eine Tür gemessen hat, wird türbreit gezeichnet. Eine
  Öffnung ist ein Durchgang ohne Wand darüber: tippe sie in **Bearbeiten** an, und **Darüber** wechselt
  zwischen **Wand** und **Nichts: eine Öffnung**.

Nichts bleibt, bis du **Speichern** drückst. PadSpan liest die Karte des Saugroboters nach jeder
Reinigung und behält nur die gefundenen Formen und eine grobe Kopie der neuesten Karte, um sie unter
das Haus zu legen. Ein Haus ohne Furnish und ohne verknüpften Saugroboter wird nicht gelesen.
[Mehr aus deinem Saugroboter herausholen, mit PadSpan](https://padspan.traks.ca/guides/robot-vacuum/)
zeigt das mit den anderen Funktionen des Saugroboters.

## Böden und Wände

Tippe auf den Boden eines Raums (ohne dass ein Stück gewählt ist), und sein Bereich öffnet sich (für die Küche
**Küche: Boden und Wände**). Tippe auf einen anderen Raum, um zu ihm zu wechseln; tippe außerhalb des
Hauses, um ihn zu schließen.

- **Boden**: **Wie gezeichnet** (die Farbe des Raums, wie bisher) oder ein Material: **Holz**,
  **Helles Holz**, **Fliesen**, **Stein**, **Teppich** oder **Beton**. Jedes wird in seiner eigenen
  Farbe mit seinen Dielen oder Fugen gezeichnet, rechtwinklig zur längsten Wand des Raums verlegt. Auf
  **High** glänzen Holz, Fliesen, Stein und Beton: Lampen und Sonne zeigen sich darin als weiche
  Spiegelungen, die mit der Ansicht wandern (Fliesen am meisten, Teppich gar nicht); ein Raum ohne
  Material glänzt ein wenig.
- **Seine Farbe**: die eigene Farbe des Bodens, statt der des Materials.
- **Boden aus einem Foto lesen**: nimm oder wähle ein Foto vom Boden des Raums, und die KI, die du
  unter **Einstellungen → KI** gewählt hast, sagt, woraus er ist und welche Farbe er hat, und setzt
  beides. Jede KI-Aufgabe, die Home Assistant hat, geht: eine lokale (Ollama) oder eine aus der Cloud
  (OpenAI, Google, Anthropic). Das Foto wird erst verkleinert, einmal gesendet und nirgends behalten.
- **Wände**: die Farbe der Wände des Raums innen. Die andere Seite einer gemeinsamen Wand behält die
  Farbe des Nachbarraums.
- **Eine Wand in eigener Farbe**: listet die Wände des Raums mit Nummer und Länge auf; zeigst du auf
  eine Zeile, wird diese Wand umrandet. Gib einer Wand eine Akzentfarbe.
- **Außenwände**: die Farbe der Außenwände der ganzen Etage.
- **Wie gezeichnet** neben jeder Farbe setzt sie zurück, wie sie war.

Jede Änderung ist ein **Undo**, und nichts wird behalten bis **Save**. Böden und Wände stehen in Live
Aboards eigener Datei, also nimmt ein PadSpan-Backup sie mit, und eine Wiederherstellung bringt sie
zurück.

Sie erscheinen in Live Aboards eigenen Looks, **Classic** und **Studio** (**Views ▾ → Look**), und im
Look des Atlas bei ausgeschaltetem Showcase (die Farben von Classic). Ein Showcase-Theme behält seine
eigenen Farben: Dort sieht das Haus aus wie vorher. Solange du nichts wählst, ändert sich nirgends
etwas.

## Ein Stück bewegen und einstellen

- **Zieh** ein Stück über den Boden. Sein Rücken rastet an den Wänden ein, und zwei kurze Linien
  zeigen, wie weit es von den nächsten Wänden entfernt ist.
- **Pfeiltasten** schieben es um 1 cm (Shift: 10 cm); **[** und **]** drehen es um 15° (Shift: 1°).
- Sein Feld hat seine Beschriftung, seine Größe, die Einstellungen seiner Art, Farben, **Turn**,
  **Floor ▲ / ▼**, **Height in room**, genaue **X, Y, Height and Angle**, **Duplicate** und
  **Delete**. **Stand on what's under it** stellt eine Lampe auf ihren Tisch; **Hang on wall** hängt
  es in einer Höhe, die du wählst, an die Wand.
- Warnungen sagen dir, wenn ein Stück nicht passt (durch eine Wand, über den Boden hinaus).

## Treppen

**Build ▾ → House → Stairs**: in welche Richtung sie abbiegen und zu welcher Etage sie hinaufführen.
Ihre Höhe ist der Abstand bis zu dieser Etage, und sie öffnen ein Loch darin.

- **Shape**: Straight, L, U, **2 landings** oder **3 landings** (um ein offenes Treppenauge).
- **Style**: **Closed** (massive Stufen), **Open** (Trittstufen auf einer Wange an jeder Seite),
  **Treads only** (als wären sie in der Wand befestigt) oder **Floating** (Trittstufen auf einem
  einzigen Stahlholm).
- **Rail**: **None**, bis du **Both**, **Inside** oder **Outside** wählst. **Rail style**:
  **Balustrade**, **Topless** oder **Single bar**.
- **Stairs in stair rooms** (zu sehen, wenn es welche gibt): ein erster Vorschlag für jeden Raum
  namens Stairs, Stairwell oder Staircase, der noch keine Treppe und eine Etage darüber hat, in der
  Größe des Raums.
- **Read stairs off the plans (AI)** (mit eingeschaltetem **AI map-building research (experimental)**
  und **Stairs from your floor plans** unter **Einstellungen → KI** und einem gewählten AI Task):
  Deine KI sucht auf jedem Grundriss nach Treppen und fügt hinzu, was sie findet, ungespeichert. Es
  ist ein erster Vorschlag: Prüf jede einzelne. Ein Grundriss geht nur dann an deine KI, wenn du
  darauf drückst.
- **From a file**: Import holt eine Treppe aus Sweet Home 3D als Treppe herein, und die Treppen
  eines RoomPlan-Scans auch.

## Ein Stück, das ein echtes Gerät ist

**This is a device…** verknüpft ein Stück mit einer Entität in Home Assistant, und es verhält sich
wie sie: Eine Lampe leuchtet in der Farbe ihres Lichts, ein Fernseher leuchtet auf, während er
abspielt, die Flügel eines Ventilators drehen sich, eine Waschmaschine wackelt, während sie läuft,
ein Saugroboter verlässt seine Station, während er arbeitet, ein Heizkörper glüht, während er heizt.
Wird die Entität umbenannt, folgt ihr das Stück; wird sie gelöscht, zeigt das Stück **Unlinked** und
bleibt, wo es ist.

## Personen

**People & devices** zeigt jede Person aus Home Assistant im Haus:

- **Eine Figur**, gemacht mit Schiebereglern (Größe, Statur, Haare, Farben), oder aus einem Foto
  (**From a photo**). Eine Figur ist nie ein Abbild. Der Weg über ein Foto fragt zuerst, ob die
  Person einverstanden ist, und schickt nichts, bis das angehakt ist. Er empfiehlt einen lokalen AI
  Task.
- **Einfach oder lebensecht.** Eine Figur mit **Simple** ist ein glatter Körper mit Kopf. Eine mit
  **Lifelike** ist ein geformter Körper mit modelliertem Kopf und gemaltem Gesicht (Augen in der
  Farbe, die du wählst, Brauen, Nase, Mund), Haaren in einem von sechs Schnitten (keine, kurz, lang,
  Dutt, Pferdeschwanz, lockig), Händen und Schuhen. Sie trägt, was du wählst (T-Shirt, Langarm,
  Kapuzenpulli oder Jacke; Hose, kurze Hose oder Rock; die Farbe der Schuhe; einen Bart; eine
  Brille; eine Kappe), und geht auf ihren Beinen, wenn die Person sich bewegt: Jeder Fuß bleibt, wo
  er aufgesetzt wurde, während der Körper darüber hinweggeht, und die Arme schwingen gegen die
  Beine. Eine neue Figur beginnt lebensecht. Eine Figur, die du früher gemacht hast, bleibt einfach,
  bis du sie änderst. Ein Foto füllt Kleidung und Farben aus, nie den Körper, einen Bart oder die
  Augenfarbe.
- **Türen, Sitze und Stillstehen.** Geht eine Person in einen anderen Raum, geht sie durch die Tür,
  den Durchgang oder die Öffnung dazwischen, nicht durch die Wand; ist keine eingezeichnet, quert sie
  rechtwinklig die Mitte der Wand, die die Räume teilen. Wer an einer Stelle bei einem Sofa, einem
  Stuhl oder einer Bank bleibt (zwei Lesungen der Live-Karte hintereinander, ein paar Sekunden
  auseinander), geht hin und setzt sich, und steht auf, bevor er woanders hingeht. Auf **High**
  verlagert jemand, der steht, ab und zu sein Gewicht oder schaut sich um. Zwischen diesen Momenten
  kostet eine stehende oder sitzende Person kein Zeichnen.
- **Halte eine Person in Live Aboard gedrückt**, um ihre Figur dort zu ändern, wo sie steht: Die
  Karte zeigt die gehende Figur neben ihren Einstellungen, und **Save** behält sie. Wer noch keine
  Figur hat, bekommt dort eine neue. Ein Tippen zeigt weiter die kleine Karte der Person. Auf einem
  Wandbildschirm öffnet sich die Karte nicht.
- **Carries**: welche Handys und Tags jede Person trägt, aus dem, was PadSpan verfolgt. Sie setzen
  die Person in Live Aboard und auf den Atlas.
- Personen werden nie geteilt: Figuren liegen nur in der 3D-Datei dieses Hauses. Löschst du eine
  Person in Home Assistant, verschwindet ihre Figur mit ihr.

**Show people** und **Show tags & scanners**, in den Einstellungen oder in **Views ▾** von Live
Aboard, blenden sie ein oder aus.

## Ein Stück teilen

**Share…** teilt ein Stück, das du gebaut hast, in die Bibliothek: nur seine Form, Größen, Farben und
die Angaben, die du ausfüllst, nie ein Foto oder irgendetwas über dein Haus. Ein Titel mit einer
E-Mail-Adresse, Telefonnummer, Anschrift oder einem Link wird abgelehnt. Du kannst eine Freigabe
später zurückziehen.

## Alles ausräumen

**Einstellungen → Atlas → Live Aboard** hat **Remove all furniture…** (Administratoren). Vorher wird
ein Backup angelegt; um die Möbel zurückzuholen, stellst du dieses Backup wieder her
([Kapitel 22](22-backup-restore-moving.md)).
