# 24. Datenschutz: was das Haus verlässt

[Inhalt](README.md)

PadSpan arbeitet in deinem Home Assistant. Wo deine Handys, Tags und Personen sind, deine Räume,
deine Grundrisse, die Namen deiner Geräte und ihre Bluetooth-Adressen bleiben dort. Dieses Kapitel
listet jedes Mal auf, wenn etwas hinausgeht, was es enthält und wie du es abstellst. Die vollständige
Liste, Feld für Feld, steht im README unter [Updates & Privacy](../../../README.md#updates--privacy).

## Auf einen Blick

| Was | Geht an | Wann | Enthält | Aus |
|---|---|---|---|---|
| **Update-Prüfung** | `padspan.traks.ca` | Einmal am Tag | Nur deine PadSpan-Version | **Einstellungen → Ortung → Datenschutz, Updates und Feedback → Update-Prüfung → Deaktiviert** |
| **Lizenzprüfung** | `traks.ca` | Einmal am Tag, nur mit eingetragenem Lizenzschlüssel | Den Schlüssel, die Instanz-ID von Home Assistant, das Token dieses Zuhauses, die Version, den Namen des Zuhauses, ob der Nutzungsbericht an ist | Den Schlüssel entfernen |
| **Nutzungsbericht** | `padspan.traks.ca` | Höchstens einmal am Tag, nur wenn du zustimmst | Zahlen, Versionen und Flags | Aus, solange du ihn nicht einschaltest |
| **Tester-Anmeldung** | `padspan.traks.ca` | Nur wenn du **Send sign-up** drückst | Was du eintippst, und die Zeilen zur Einrichtung, die du angehakt lässt | Wird nie gesendet, außer du meldest dich an |
| **Eine Einladung, die du einlöst** | `traks.ca` | Nur wenn du **Claim** oder **No thanks** drückst | Das Token der Einladung, und bei Claim die E-Mail-Adresse, die du eintippst, und die Instanz-ID von Home Assistant | Nichts tun |
| **Gemeinsame Möbelbibliothek** | `padspan.traks.ca` | Nur solange sie an ist, wenn jemand sie nutzt | Suchen, die ID eines Stücks, das Rezept eines geteilten Stücks | Ab Werk aus |
| **KI-Lesevorgänge** | Die KI hinter deinem eigenen AI Task | Nur wenn jemand einen startet | Ein Bild und PadSpans Anweisungen | Kein AI Task gewählt (die Voreinstellung) |
| **Hinweise und Alarme** | Deine eigenen notify-Dienste (Handy-App, E-Mail) | Wenn einer ausgelöst wird | Seinen Text und die Adresse der Seite, die er öffnet (bei einem Hinweis aus Folgen mit der PadSpan-ID des Geräts, oder seiner Bluetooth-Adresse, wenn es keine ID hat; nie mit dem Bluetooth-Schlüssel eines Handys) | Keine Hinweise einrichten, und unter **Wohin Alarme gehen** kein Ziel lassen |

Wie bei jeder Webanfrage sieht jeder Server deine IP-Adresse.

## Die Update-Prüfung

Einmal am Tag fragt PadSpan bei `padspan.traks.ca` nach, ob es eine neuere Version gibt, und zeigt
eine Benachrichtigung in Home Assistant, wenn es eine gibt ([Kapitel 3](03-install-update-uninstall.md)).
Die Anfrage enthält nur deine installierte Versionsnummer. Auf deinem System wird keine Kennung
gespeichert, und die Prüfung allein zählt Anfragen, nicht Installationen. Die Antwort kann außerdem
PadSpans Angebote für kostenloses Pro (Tester werden, Einladungen) aus- oder einschalten, sodass ein
beendetes Angebot ohne Update verschwindet; sie enthält nur diese beiden Schalter und kann dem Panel
nichts hinzufügen.

## Die Lizenzprüfung

Nur mit einem Lizenzschlüssel (aus einem Testzeitraum oder gekauft): Einmal am Tag, ob die
Update-Prüfung an ist oder nicht, prüft PadSpan den Schlüssel bei `traks.ca`, damit ein erstatteter
oder widerrufener Schlüssel aufhört zu funktionieren. Es schickt im Body der Anfrage den Schlüssel,
die Instanz-ID von Home Assistant (der Server behält davon nur einen Einweg-Hash), das aktuelle Token
dieses Zuhauses (einen zufälligen Code, den der Server ihm gegeben hat), die PadSpan-Version, den
Namen, den du diesem Zuhause gegeben hast (falls es einen hat), und ob der Nutzungsbericht dieses
Zuhauses an ist. Ohne Schlüssel gibt es keine Lizenzprüfung. Schlüssel und Zuhause:
[Kapitel 25](25-padspan-pro.md).

## Der Nutzungsbericht (freiwillig)

**Einstellungen → Ortung → Hilf, PadSpan besser zu machen**, ab Werk aus. Das Panel fragt einmal,
mit der Vorschau neben der Frage; jede Antwort beendet das Fragen. Ein- oder Ausschalten braucht
einen Administrator.

Ist er an, schickt PadSpan höchstens einmal am Tag einen kleinen Bericht (fest begrenzt auf 32 KB)
aus **Zahlen, Versionen und Flags**: wie viele Empfänger, Etagen, Räume und platzierte Geräte;
welche Funktionsschalter an sind; wie oft jeder Bildschirm und jedes Werkzeug benutzt wurde; im Atlas,
wie oft seine Bedienelemente gedrückt wurden, benannt nach dem, was der Druck ändert (eine Etage
gewählt, Zoom, ein Satz Ebenen, eine Zeile angehakt, eine Art Karte geöffnet…), und nach dem seiner drei
Layouts, das der Bildschirm zeigte, auf dem Bildschirm zusammengezählt und etwa einmal pro Minute (und wenn
der Bildschirm weggelegt wird) an Home Assistant gegeben, nie der Name eines Raums, Geräts, einer Person,
Szene, Vorlage oder gespeicherten Ansicht; wie
viele Minuten das meistgenutzte einzelne Display PadSpan gezeigt hat, über den ganzen Tag und von
7 bis 23 Uhr (nie welches Display: seine zufällige ID bleibt in Home Assistant und wird nach jedem
Bericht vergessen); wie stark der Rechner arbeitet; die Klasse des Rechners (Größenklasse des Speichers, Art des Prozessors,
Board-Familie); bei Handys, Uhren und Tablets, wie viele es von jeder Art gibt (ein iPhone, ein iPad, eine
Apple Watch, ein anderes Apple-Gerät oder ein Android-Gerät, wie es die Companion App oder der Name des
Geräts sagt), wie jedes verfolgt wird (über seinen Schlüssel und woher der Schlüssel
kam, den Beacon der Companion App, eine Adresse, „Wo ist?“, eine andere Integration oder nicht über
Bluetooth) und wie gut das klappte (wie oft es eine frische Messung und einen Raum hatte und wie oft
es länger als 10 Minuten nicht gehört wurde, getrennt für die Zeit, in der das Handy zu Hause war,
wo seine eigene Companion App das sagt); Fehler nach PadSpan-Dateiname. Er enthält eine zufällige Installations-ID, damit
Installationen gezählt werden, nicht Anfragen.

Außerdem enthält er: welchen Kanal deine PadSpan-Kopie hat (stabil oder Beta); für jeden Bildschirm,
auf dem PadSpan offen ist, die Engine des Browsers und den Hersteller seines Grafikchips (nie ein
Modell oder einen Namen) und wie flüssig jede Seite zeichnet und wie lange der erste Bildschirm und
das 3D-Haus brauchen, in Stufen; was die Ortung von PadSpan getan hat, als Zahlen (gehaltene
Messungen, „Etage unsicher“, Wechsel, die die Verbindungen der Räume, geschlossene Türen oder die
Treppe zurückhielten, verschobene abgestellte Dinge, ein Radar, das jemanden platziert); einige
Messwerte deiner Pläne und Wände als Stufen, nie eine Größe oder ein Ort (wie weit ein Plan danebenlag,
wie gut ein Raumscan passte, die Dämpfung einer Wandart oder einer Etage in dB, richtige Räume vor und
nach dem eigenen Test des Hauses; wie viele Raumscans, aus wie vielen Scan-Durchgängen sie stammen, wie
viele Orte sie bilden, wie viele Scans sich nicht an ihrem Ort ausrichten lassen und wie viele Orte aus
einem Scan nicht auf dem Plan liegen, als Stufen); bei Raumscans eines Ortes, wie viele Details zwei Scans gesehen
haben und bei wie vielen ein Scan unsicher war, und ein Ort, der neu über die Räume gelegt wurde, die er
abdeckt, oder auf den Scan, den du von Hand ausgerichtet hast (von selbst nach einem Update, bei einem Hochladen oder auf Knopfdruck), der angezeigte Vorschlag
und sein Rückgängig, als Zahlen; wie die Frage zur Erweiterten Sicherheit beantwortet wurde; und bei
den neueren Funktionen, welche ihrer Schaltflächen benutzt wurden und wie jede ausging (geklappt,
abgelehnt oder ausgewichen): die eigenen Bedienelemente des Atlas je Layout, der Schlüsselleser, die
Rundgänge der iPhone-App, die Hinweise (wie viele das Haus hat und wie sie adressiert sind, und wie viele
gesendet wurden, als Zahlen, nie wer oder wohin; und ob eine Mitteilung jemanden erreicht hat),
wie viele alte Handy-Tags beim Update ersetzt wurden und wie viele Automatisierungen oder Skripte
noch einen alten Handy-Tag nennen, und die Einstellung „wie lange eine Messung angezeigt bleibt“,
wenn sie geändert ist. Jedes Feld steht in der README.

**Nie**: Bluetooth-Adressen, Handy-Schlüssel oder Lizenzschlüssel, den Namen oder die ID eines
Geräts, Raums, einer Etage oder Entität, IP-Adressen, Koordinaten oder Zeiten genauer als der Tag.
PadSpan führt eine Liste aller Felder, die der Bericht enthalten darf, und was jedes enthalten darf:
eine Zahl, ein Ja oder Nein oder ein Wort aus einer festen Liste. Vor jedem Senden, und in der
Vorschau, lässt es alles im Bericht weg, was nicht auf dieser Liste steht, so kann kein Name und
kein anderer Text mitgehen. Es lässt auch jeden Wert weg, der wie eine Adresse, ein Schlüssel, eine
E-Mail-Adresse oder eine Entitäts-ID aussieht, und jeden Text über 64 Zeichen. Der Rest des Berichts
wird gesendet. Die Vorschau sagt, wie viele Teile weggelassen wurden, und **Diagnose** zeigt einem
Administrator, welche (nie, was darin stand).

- **Vorschau, was gesendet würde** zeigt den Bericht genau so, wie er gerade ist, vor oder nach der
  Zustimmung.
- **Neue anonyme ID** ersetzt die Installations-ID, jederzeit.
- **Wenn du PadSpan löschst**, während der Bericht an ist, schickt es einen letzten Bericht, der das
  sagt (die ID, den Tag, die Version), ohne etwas über das Haus.
- Eine freiwillige Frage, wo du von PadSpan gehört hast, kommt einmal, mit **Überspringen**.

Der kostenlose Testzeitraum braucht den Bericht an, bis der Testzeitraum endet, und eine Lizenz, die
in mehr als zwei Zuhause genutzt wird, braucht ihn in jedem davon ([Kapitel 25](25-padspan-pro.md)).

## Tester werden

Solange der Bericht an ist, bietet seine Karte **Become a tester** an: PadSpan Pro ein Jahr
kostenlos, für Leute, die gern kontaktiert werden, um Neues auszuprobieren. Das ist die einzige
Stelle, an der PadSpan nach Kontaktdaten fragt, deshalb ist sie in jeder Hinsicht vom anonymen
Bericht getrennt: ein eigenes Einwilligungskästchen, ein eigener Knopf **Send sign-up**, eine eigene
Adresse und eine eigene zufällige ID. Was hinausgeht, ist, was du eintippst (eine E-Mail-Adresse und
wahlweise einen GitHub-Benutzernamen, einen Namen, Notizen, eine Zeitzone), dazu die Zeilen unter
**About your setup**, die du angehakt lässt. **Preview what will be sent** zeigt es vorher. Deine
anonymen Berichte werden nur damit verknüpft, wenn du **Link my anonymous usage reports** anhakst.
**Stop being a tester** löscht deine Anmeldung vom Server. Die Anmeldung braucht einen Administrator.

padspan.traks.ca gibt deine E-Mail-Adresse und eine zufällige Kennung deiner Anmeldung an den
Lizenzserver auf traks.ca weiter, der deinen Tester-Schlüssel ausstellt, und bewahrt diese Kennung und
die Nummer, die der Lizenzserver deinem Schlüssel gibt, mit deiner Anmeldung auf, bis du kein Tester
mehr bist. **Stop being a tester** gibt die Kennung, die Nummer des Schlüssels, den Zeitpunkt deiner
Anmeldung und den deines Aufhörens weiter, damit nur der Schlüssel gekürzt wird, den deine Anmeldung
bekommen hat, wenn du früher aufhörst ([Kapitel 25](25-padspan-pro.md)). Bevor du bestätigst, fragt es
padspan.traks.ca, was das Aufhören bewirken würde; damit diese Fragen wenige bleiben, zählt der Server
sie für jede Anmeldung und jeden UTC-Tag, unter einem Einweg-Code mit einem für diesen Tag neuen
Zufallsschlüssel, und seine nächtliche Prüfung löscht die Zählung und den Schlüssel, sobald der Tag
vorbei ist (eine Frage an einem späteren Tag ersetzt sie schon vorher).

## Einladungen

Hin und wieder lädt der Entwickler einige Installationen, die den Bericht schicken, ein, etwas
auszuprobieren, etwa ein Jahr Pro kostenlos. Die Einladung kommt in der Antwort auf den Bericht
dieser Installation und erscheint als Karte. Nichts wird gesendet, außer du drückst einen Knopf:
**Claim** schickt das Token und die E-Mail-Adresse, die du eintippst, damit dir der Schlüssel gemailt
werden kann, und die Instanz-ID von Home Assistant (dieselbe, die die Lizenzprüfung schickt), damit der
Lizenzserver die kostenlosen Angebote jedes Zuhauses zählen kann; **No thanks** schickt nur das Token.

## Kostenlose Angebote

Eine E-Mail-Adresse oder ein Zuhause bekommt höchstens 2 kostenlose Angebote hintereinander (den
Testzeitraum, einen Tester-Schlüssel, das kostenlose Jahr einer Einladung, ein von Hand vergebenes
kostenloses Jahr; [Kapitel 25](25-padspan-pro.md)). Um sie zu zählen, hält der Lizenzserver jedes
kostenlose Angebot und jeden bezahlten Schlüssel fest: die E-Mail-Adresse, die Lizenz-ID, das Zuhause
(ein Einweg-Hash der Instanz-ID von Home Assistant) und die Zeitpunkte, so lange, wie er die
Lizenzdaten aufbewahrt.

## Die gemeinsame Möbelbibliothek

Mit Pro kann Live Aboard Möbel mit anderen Häusern mit PadSpan tauschen. Ab Werk ist das aus, und nur
ein Administrator kann es einschalten (**Einstellungen → Atlas → Live Aboard → Shared library**).
Solange es an ist, schickt Home Assistant nur dann eine Anfrage, wenn jemand es benutzt: eine Suche
(die Wörter und Filter), der Blick auf ein Stück (seine Bibliotheks-ID), eine Meldung (das Stück und
ein Grund), ein Teilen (Form, Maße, Farben und Datenblatt des Stücks) oder das Zurückziehen eines
geteilten Stücks. Nie ein Foto, einen Grundriss, wo ein Stück steht, seinen Namen in deinem Haus oder
die ID des Nutzungsberichts. Text, der wie eine E-Mail-Adresse, eine Adresse, eine Telefonnummer oder
ein Schlüssel aussieht, wird abgelehnt, bevor etwas gesendet wird.

## KI-Lesevorgänge

PadSpan hat keine eigene KI. Ein paar Pro-Funktionen können den AI Task, den du unter
**Einstellungen → KI** gewählt hast, bitten, ein Bild zu lesen: das Foto eines Möbelstücks oder
einen Grundriss. Ab Werk ist keiner gewählt. Eine lokale KI behält das Bild bei dir zu Hause; eine
Cloud-KI schickt es an diese Firma. PadSpan fügt keine Namen, Adressen oder Positionen hinzu, aber
ein Grundriss geht so, wie er ist, mit allem, was darauf steht. Alles darüber:
[Kapitel 19](19-ai-features.md).

## Was nie das Haus verlässt

- **Handy-Schlüssel (IRKs)**: nur in deinem Home Assistant.
- **Positionen, Räume, Verlauf, Grundrisse**: nur in deinem Home Assistant.
- **Hersteller von Geräten**: PadSpan nennt den Hersteller eines Geräts aus dem, was das Gerät
  aussendet, und aus Listen, die in PadSpan eingebaut sind. Dafür wird nichts irgendwohin geschickt.
- **Namen von Gästen**: nicht im Nutzungsbericht und nicht in einem PadSpan-Backup.
- **Eine Nachricht an jemanden** (Nachricht an eine Person,
  [Kapitel 13](13-alerts.md#nachricht-an-eine-person)): PadSpan bewahrt ihre Worte nur auf, solange
  sie auf ihre Zustellung wartet, höchstens 12 Stunden, und nie im Nutzungsbericht, im Protokoll
  oder in einem PadSpan-Backup. Home Assistant selbst zeichnet den Aufruf auf, der sie spricht oder
  sendet, mit ihren Worten, wie bei jeder Automation, die spricht oder benachrichtigt, so lange
  sein Recorder Ereignisse aufbewahrt (10 Tage, wenn du das nicht geändert hast); diese
  Aufzeichnung ist in den Backups von Home Assistant. Die Worte gehen an die Sprachausgabe und die
  Benachrichtigungsdienste von Home Assistant, um gesprochen oder gesendet zu werden: Mit einer
  Cloud-Stimme oder einer Benachrichtigung an ein Handy verlassen sie über diese das Haus.
- **Die Figuren von Personen** in Live Aboard: nur in der 3D-Datei dieses Hauses, nie geteilt.
- **Diagnose und Export for support**: entstehen auf deinem Rechner und gehen nur dorthin, wohin du
  sie schickst ([Kapitel 27](27-getting-help.md)).
- **Eine geteilte Wiedergabe** (Traceback → **Wiedergabe teilen**): entsteht in deinem Browser und
  wird auf deinem Computer gespeichert, ohne Namen; PadSpan lädt nichts hoch. Wo du sie postest,
  entscheidest du.

## Wo PadSpan deine Daten aufbewahrt

Im Ordner `.storage` deines Home Assistant (die Dateien `padspan_ha.*`) und in `<config>/padspan_ha/`
(die Bilder der Grundrisse, außerhalb des Ordners, den Home Assistant ohne Anmeldung ausliefert).
Umziehen und entfernen: [Kapitel 22](22-backup-restore-moving.md) und
[Kapitel 3](03-install-update-uninstall.md).
