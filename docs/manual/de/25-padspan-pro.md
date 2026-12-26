# 25. PadSpan Pro: Testzeitraum, Schlüssel, Zuhause, Tester, Einladungen

[Inhalt](README.md)

PadSpan HA ist kostenlos, und die Anwesenheitserkennung bleibt kostenlos: Räume, Grundrisse,
Kalibrierung, der Verlauf, die Sensoren in Home Assistant und die Hinweise. Kostenlos sind auch das
genaue Platzieren von Lichtern und Geräten im Atlas, der einfache Wandbildschirm im Vollbild und die
Grundfunktionen des 3D-Hauses (Live Aboard). **PadSpan Pro** ist ein freiwilliger
Schlüssel, der die kostenpflichtigen Teile auf derselben Installation freischaltet, ohne dass du
etwas neu installierst:

- im Atlas: Formen, Größen und Winkel, Fit room, die Advanced-Steuerung von WLED, Automorph und
  Showcase ([Kapitel 15](15-the-atlas.md));
- Power-Teams: sie anlegen und ändern, dem Tag folgen, Sleep und das Wecken
  ([Kapitel 15](15-the-atlas.md#power-teams));
- in Live Aboard, dem 3D-Haus: Furnish, Personenfiguren, der 3D-Editor, die Kamerafahrten zu
  Ereignissen und die Bibliothek ([Kapitel 16](16-live-aboard.md), [Kapitel 17](17-furnish.md));
- am Wandbildschirm: Nachtdimmung, Einbrennschutz, Etagen nacheinander und das Aufwecken per
  Bewegung in Fully Kiosk ([Kapitel 18](18-wall-screens-and-kiosks.md));
- Whole house presets und der Urlaubsmodus;
- Nachricht an eine Person ([Kapitel 13](13-alerts.md#nachricht-an-eine-person));
- Forensik, Busy Times und Finden ([Kapitel 12](12-the-screens.md));
- die KI-Funktionen ([Kapitel 19](19-ai-features.md));
- die Funktionen für den Saugroboter
  ([Kapitel 9](09-setup-the-map.md#raumortung-mit-dem-saugroboter));
- alles, was später hinter Pro kommt.

Ein PadSpan-Pro-Schlüssel schaltet auch die Werkzeuge von PadSpan Bright frei. Preise und wo du
einen Schlüssel kaufst: [padspan.traks.ca](https://padspan.traks.ca). Ohne Pro schaltet ein Add-on
eine Funktion frei ([Add-ons](#add-ons)).

Alles unten steht unter **Einstellungen → Funktionen → PadSpan-Lizenz**, wenn nichts anderes
dasteht. Einen Testzeitraum starten, einen Schlüssel eintragen und sich als Tester anmelden braucht
einen Administrator von Home Assistant.

## 90 Tage kostenlos testen

**Start 90-day free trial** (auf der Lizenzkarte und auf der Karte zum Testzeitraum, die die
Übersicht zeigt, sobald PadSpan in deinem Haus arbeitet) gibt dir ganz Pro für 90 Tage. Keine
Kreditkarte, ein Testzeitraum pro Zuhause, und deine E-Mail-Adresse wird nur benutzt, um dir deinen
Schlüssel zu schicken.

Der Testzeitraum braucht den **Nutzungsbericht** an (**Einstellungen → Ortung → Hilf, PadSpan
besser zu machen**: anonyme Zahlen dazu, was benutzt wird und was kaputtgeht,
[Kapitel 24](24-privacy.md)). Ist er aus, bittet dich die Karte zum Testzeitraum, ihn im selben
Schritt einzuschalten. **Der Nutzungsbericht bleibt den ganzen Testzeitraum an** und lässt sich
nicht ausschalten, bis der Testzeitraum endet oder du einen gekauften Schlüssel einträgst.

Wenn der Testzeitraum endet, wird nichts gelöscht, was du eingerichtet hast. Wenn du kaufst, kommt
alles so zurück, wie du es verlassen hast.

In der Woche vor dem Datum des Testzeitraums und noch einmal an diesem Datum zeigt die Übersicht
einem Administrator eine Karte: wann der Testzeitraum endet, wann Pro wirklich aufhört, bis zu vier
Dinge, die dieses Haus mit Pro eingerichtet oder benutzt hat und die dann aufhören, und den Preis.
Der Schlüssel des Testzeitraums bekommt dieselben 14 Tage nach seinem Datum wie jeder Schlüssel; Pro
funktioniert also noch bis 14 Tage nach dem Datum, das die Lizenzkarte zeigt. Wurde die Woche
verpasst, kommt die zweite Karte am ersten Tag dieser 14 Tage, an dem du PadSpan öffnest. Mit einem
Add-on-Schlüssel, der für den Testzeitraum beiseitegelegt wurde, lässt die Karte weg, was dieser
Schlüssel zurückbringt, und sagt, dass der Rest spätestens an diesem Tag wegfällt: Der
Add-on-Schlüssel kann zurückkommen und Pro aufhören, sobald das Datum des Testzeitraums vorbei ist. **Nein danke** sorgt dafür, dass die
zweite Karte nicht kommt; ✕ blendet sie nur jetzt aus. Auf einem
Wandbildschirm oder einem Bildschirm mit `?kiosk=1` erscheint sie nie.

## Einen Schlüssel eintragen

Wähle **Enter licence key** und füg ihn ein (`PSPAN-XXXX-XXXX-XXXX-XXXX`). Die Karte sagt
**Licence activated**. **Replace licence key** tauscht ihn aus; **Show licence key** zeigt ihn (nur
für Administratoren). Einmal am Tag prüft PadSpan den Schlüssel, damit ein erstatteter oder
widerrufener Schlüssel aufhört zu funktionieren; was diese Prüfung schickt, steht in
[Kapitel 24](24-privacy.md#die-lizenzprüfung).

## Ein Schlüssel, fünf Zuhause

Ein Schlüssel gilt für bis zu fünf Home Assistants (eine Hütte, das Haus der Eltern, eine
Testinstallation):

- **Zuhause 1 und 2** zählen immer.
- **Mit mehr als zwei Zuhause** muss jedes Zuhause auf dem Schlüssel seinen Nutzungsbericht anlassen,
  die ersten zwei eingeschlossen. Ein drittes Zuhause kann nur dazukommen, wenn jedes Zuhause, auch
  das neue, den Bericht an hat.
- Schaltet eines davon den Bericht aus, fällt der Schlüssel nach 14 Tagen auf seine ersten zwei
  Zuhause zurück. Die ersten zwei behalten Pro; die anderen machen bei ihrer nächsten Prüfung weiter,
  sobald der Bericht wieder an ist. Die 14 Tage summieren sich: Den Bericht kurz wieder einzuschalten
  setzt sie nicht zurück, und sie fangen erst wieder von vorn an, wenn jedes Zuhause den Bericht
  30 Tage lang an hatte. Die Lizenzkarte sagt, welches Zuhause ihn aus hat und bis wann, und auf
  einem solchen Schlüssel fragt das Ausschalten des Berichts erst nach.
- Ein Zuhause mit PadSpan vor 0.38.160 kann den Bericht nicht schicken und zählt deshalb als aus,
  bis es aktualisiert ist; die Lizenzkarte nennt es.
- Ein Zuhause, das sich 45 Tage nicht gemeldet hat, gibt seinen Platz frei, und ein neues oder neu
  installiertes Home Assistant kann den Platz eines Zuhauses einnehmen, das 14 Tage nicht gesehen
  wurde.

**Show this key's homes** listet sie auf, lässt dich dieses Zuhause benennen und eines entfernen,
das du nicht mehr nutzt. Endet PadSpan Pro in einem Zuhause, sagt die Lizenzkarte, warum und was zu tun ist.

## Add-ons

Ohne Pro eine Funktion nach der anderen: Jedes Add-on ist eine Zahlung für 2 Jahre, kein Abo, auf bis
zu drei Zuhause. **PadSpan Pro enthält sie alle.** Preise, und wo du eines kaufst:
[padspan.traks.ca/#addons](https://padspan.traks.ca/#addons).

| Add-on | Was es freischaltet |
| --- | --- |
| Audio | Lautstärke, Stummschalten und Aus für die Player jedes Raums, der Lautsprecher neben dem Namen eines Raums, in dem Musik läuft, und Raum aus: die Zeile Audio in der **⋯**-Liste am Wanddisplay und auf dem neuen Layout, **Einstellungen → Atlas → Audio** auf dem klassischen ([Kapitel 15](15-the-atlas.md#audio)) |
| Alarm & Sicherheit | Scharf und unscharf schalten im Notfallknopf, die Karte einer Tür mit Öffner und Schloss für Garagentore und Tore, **Geräte → Türöffner**, Öffner und Schlösser aus Relais und der Test der Notbeleuchtung |
| Klima & Luftqualität | Die ♨ Heatmap im Atlas und die Thermostate jedes Raums in seinem Blatt: die Zeile Thermostate in der **⋯**-Liste, **Einstellungen → Atlas → Thermostate** auf dem klassischen Layout ([Kapitel 15](15-the-atlas.md#heatmap-und-thermostate-pro-oder-das-add-on-klima--luftqualität)) |
| Urlaubsmodus & Voreinstellungen | Der Urlaubsmodus und die Whole house presets |
| Erweiterte smarte Beleuchtung | Power-Teams: anlegen, ändern und entfernen, dem Tag folgen, Sleep, die Schlafenszeit, das Nachtlicht und das Wecken; im Atlas die Advanced-Steuerung von WLED, Automorph, Fit room, Light spread, Scene, Ripple, Hide untouched, Leuchtenformen mit ihrer Größe und ihrem Winkel und das Festlegen der Art (mit Showcase im Thema Classic als Bühne). Ein Licht dort zu platzieren, wo es wirklich ist, ist kostenlos |
| WLAN-Abdeckung | Der Reiter Wi-Fi coverage |
| Looks-Paket | Die Themen Graphit, Ozean, Dämmerung und Tag; im Atlas Showcase mit seinen Themen, der West Coast Forest und die Look-Presets |
| Aktivität im ganzen Haus (in PadSpan 0.38.300 und 0.38.301 als „Zeitreise“ aufgeführt) | Der Tag noch einmal abgespielt, in Traceback auf der Atlas-Karte (Traceback → Playback) |
| Präsenz-Auswertungen | Finden, Stoßzeiten und die Aufzeichnung von Forensik (Forensik gab es vorher einzeln; ein Schlüssel mit Forensik hat alle Präsenz-Auswertungen) |
| Erweiterte Kartenerstellung | Das Lesen von Plänen mit KI ([Kapitel 19](19-ai-features.md)), die Türen, Fenster, Möbel und Treppen eines LiDAR-Scans im 3D-Haus und Grundrisse aus einem LiDAR-Scan |
| Saugroboter | Die Karte deines Saugroboters als Grundriss (**🤖 Import from a robovac** und in der Einrichtung **Die Karte deines Saugroboters nutzen**), der Saugroboter im Atlas und in 3D mit seiner Karte und seinen Reinigungs-Presets, die Raumortungsfahrten, **Fehler finden**, das WLAN beim Saugen (mit WLAN-Abdeckung), das Beacon-Verbesserungsprogramm, **Schätzungen Raum für Raum korrigieren** und **Was der Saugroboter gefunden hat** ([Kapitel 9](09-setup-the-map.md#raumortung-mit-dem-saugroboter); Schritt für Schritt: [Mehr aus deinem Saugroboter herausholen](https://padspan.traks.ca/guides/robot-vacuum/)). Möbel aus der Karte des Saugroboters stehen in Furnish, das PadSpan Pro braucht |

Ein Grundriss aus einem LiDAR-Scan und die Funktionen für den Saugroboter brauchen PadSpan Pro oder
ihr Add-on (ein Bright-Pro-Schlüssel hat die für den Saugroboter auch). Wer eines
der beiden hat, zahlt für das andere 30 % weniger: Kauf es über die Lizenzkarte, die zur Zahlung zu
diesem Preis führt, und bezahle mit der E-Mail-Adresse, an die der Schlüssel ging. Es gilt der
bessere Preis: dieser Rabatt oder ein Sonderangebot, nie beides.

Kostenlos auf jeder Installation, mit oder ohne sie: eine auslösende Alarmanlage (im Notfallknopf,
ohne etwas zum Drücken, und im roten Banner), Auf- und Zuschließen auf der Karte und in der Karte
eines Raums, die Beschattung in der Karte eines Raums, Alert pulse, der Reiter Auswertungen in Traceback, das 📍 Locate-Blinken eines Geräts und ein schon
angelegtes Power-Team als ein Licht (an, aus, dimmen, seine Stromquelle und jede Birne).

- Deine Add-ons teilen sich einen Schlüssel: Kaufst du ein weiteres mit derselben E-Mail, kommt es
  zu diesem Schlüssel dazu. Trag ihn hier ein wie jeden Schlüssel; die Lizenzkarte zeigt jedes
  Add-on mit seinem Datum. Ein Add-on-Schlüssel ist kein Pro-Schlüssel.
- Jedes Add-on bekommt nach seinem Datum dieselben 14 Tage wie ein Schlüssel.
- Der Testzeitraum von 90 Tagen bleibt dir: Er legt den Add-on-Schlüssel beiseite und setzt ihn
  wieder ein, wenn er endet. Das kostenlose Jahr einer Einladung ebenso ([Einladungen](#einladungen)).
- Wo eine Funktion gesperrt ist, steht, was sie freischaltet: „PadSpan Pro oder das Add-on …“, mit
  dem Preis.
- Ein Schlüssel nur mit Add-ons, die neuer sind als dein PadSpan, bleibt ein Add-on-Schlüssel, nie
  Pro: Die Lizenzkarte sagt „Dieses Add-on braucht ein neueres PadSpan — aktualisiere PadSpan.“
  Aktualisiere, und es funktioniert.

## Pro kostenlos bekommen, indem du es testest

**Become a tester** (auf der Lizenzkarte oder unter **Einstellungen → Ortung → Hilf, PadSpan besser
zu machen**) gibt dir ein Jahr PadSpan Pro kostenlos, für Leute, die gern kontaktiert werden, um
Neues auszuprobieren, bevor es erscheint. Der Nutzungsbericht bleibt so lange an: Er lässt
sich nicht ausschalten, solange der Schlüssel läuft. Du gibst eine E-Mail-Adresse an und kannst
sagen, was du gern testen würdest; du siehst genau, was hinausgeht, bevor etwas gesendet wird, und
**Stop being a tester** zieht deine Anmeldung jederzeit zurück. Was gesendet und aufbewahrt wird:
[Kapitel 24](24-privacy.md#tester-werden).

Früher aufzuhören gehört zur Abmachung, und die Karte und die Anmeldung sagen es, bevor du dich
anmeldest:

| Du hörst als Tester auf | Dein Tester-Schlüssel endet |
|---|---|
| innerhalb von 2 Wochen nach der Anmeldung | 2 Wochen danach |
| 2 Wochen bis 2 Monate nach der Anmeldung | 90 Tage danach |
| 2 Monate oder mehr nach der Anmeldung | wann er sowieso geendet hätte |

Er endet nie später, als er geendet hätte, und Tage, die dein Schlüssel vorher schon hatte (die eines
Testzeitraums), bleiben erhalten. **Stop being a tester** zeigt das neue Enddatum, bevor du
bestätigst, und die E-Mail-Adresse des Schlüssels bekommt es in einer Zeile mitgeteilt. Eine Anmeldung
von vor diesen Bedingungen behält die Bedingungen, unter denen sie gemacht wurde.

## Einladungen

Hin und wieder wird eine Installation, die den Nutzungsbericht schickt, zu **einem kostenlosen Jahr
PadSpan Pro** eingeladen. Die Einladung erscheint in der Übersicht und auf der Lizenzkarte, nur für
Administratoren. Der Bericht bleibt während des kostenlosen Jahres an.

- **Claim my free year**: Gib eine E-Mail-Adresse ein, und der Schlüssel kommt dort an. Keine
  Kreditkarte, nichts verlängert sich.
- **Later**: fragt in einer Woche wieder.
- **No thanks**: endgültig; die Einladung kommt nicht wieder.

Nichts wird gesendet, außer du drückst einen dieser Knöpfe.

## Höchstens 2 kostenlose Angebote hintereinander

Die kostenlosen Angebote sind der 90-tägige Testzeitraum, ein Tester-Schlüssel, das kostenlose Jahr
einer Einladung und ein kostenloses Jahr, das der Entwickler von Hand vergibt. Eine E-Mail-Adresse
kann höchstens 2 davon hintereinander bekommen, und ein Zuhause (ein Home Assistant) ebenso. Der Kauf
eines beliebigen PadSpan-Schlüssels, Pro oder ein Add-on, mit dieser E-Mail-Adresse oder in diesem
Zuhause setzt die Zählung zurück. Darüber hinaus sagt es die Karte, die du benutzt hast, in einer
Zeile, und es wird nichts ausgestellt; eine Tester-Anmeldung darüber hinaus wird wie jede andere
gespeichert, aber ihr Schlüssel geht nicht von selbst hinaus: Der Entwickler entscheidet und schreibt
dir. Was der Lizenzserver dafür aufbewahrt: [Kapitel 24](24-privacy.md#kostenlose-angebote).

## Wandbildschirme

Ein Bildschirm, der mit `?kiosk=1` geöffnet ist, zeigt nie Angebote für einen Testzeitraum oder
eine Einladung ([Kapitel 18](18-wall-screens-and-kiosks.md)).
