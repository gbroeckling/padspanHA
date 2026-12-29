# 13. Alarme und Benachrichtigungen

[Inhalt](README.md)

Alles, worüber PadSpan dich informiert, an einem Ort: was es beobachtet, wohin die Nachricht geht und
wie du es ein- oder ausschaltest.

| Was | Wo es erscheint | Einschalten |
|---|---|---|
| Ein Gerät wechselt den Raum, kommt nach Hause oder geht | Dein Handy oder deine E-Mail | Folgen → **Bewegungshinweise** |
| Ein Alarm wegen eines Wasserlecks, Rauch, Gas oder Kohlenmonoxid | Ein rotes Banner auf jedem PadSpan-Bildschirm; der Raum bekommt im Atlas einen roten Ring | Immer an |
| Deine Alarmanlage löst aus (die Alarmzentrale in Home Assistant) | Dasselbe rote Banner auf jedem PadSpan-Bildschirm, und auf dem Notfallknopf im Atlas | Immer an, in jeder Ausgabe |
| Eine offen gelassene Tür, oder ein offenes Fenster im Regen | Der Raum bekommt im Atlas einen gelben Ring; ein Banner auf einem Wandbildschirm | **Einstellungen → Atlas → Atlas — Mapped Light Control → Alert pulse** |
| Der Urlaubsmodus endet oder wird ausgeschaltet | Eine Home-Assistant-Benachrichtigung, dorthin, wohin deine Follow-Hinweise gehen, und an die Ziele, die unter **Wohin Alarme gehen** hinzugefügt sind | Immer, solange der Urlaubsmodus genutzt wird |
| Ein Gast kommt, geht oder betritt einen Raum, den er nicht betreten soll | Dein Handy oder eine Home-Assistant-Benachrichtigung | Wenn du einen Gast-Tag verleihst |
| Gestern zu Hause: wer kam und ging, Gäste, die am längsten leeren Räume, brennende Lichter | Dein Handy oder eine Home-Assistant-Benachrichtigung, jeden Morgen | **Einstellungen → Ortung → Handys und Gast-Tags → Gestern zu Hause** (aus, bis du es einschaltest) |
| Eine Nachricht für eine einzelne Person, auf der Karte geschrieben (Nachricht an eine Person) | Ein Lautsprecher in dem Raum, in dem sie ist, sonst ihr Handy | **Einstellungen → Ortung → Handys und Gast-Tags → Nachricht an eine Person** (aus, bis du es einschaltest; PadSpan Pro) |
| PadSpan konnte ein Speichern nicht bestätigen | **Einstellungen → Reparaturen** von Home Assistant | Immer an |
| Eine Automation oder ein Skript wartet noch auf die alte Tag-ID eines Handys | **Einstellungen → Reparaturen** von Home Assistant | Immer an |
| Eine neue stabile Version | Eine Home-Assistant-Benachrichtigung | Ab Werk an; siehe [Kapitel 3](03-install-update-uninstall.md) |
| Claudes Lesevorgänge überschreiten dein Monatslimit | Eine Home-Assistant-Benachrichtigung | **Einstellungen → KI** (aus, solange du es nicht einstellst) |

PadSpan sendet an dein Handy oder deine E-Mail über die eigenen **notify**-Dienste von Home
Assistant. Für ein Handy ist das die Home Assistant Companion App. Für E-Mail eine Mail-Integration
wie SMTP. Richte sie zuerst in Home Assistant ein, unter **Einstellungen → Geräte & Dienste**.

## Was sich beim Antippen öffnet

Tipp auf deinem Handy eine Benachrichtigung von PadSpan an, und die App von Home Assistant öffnet die
Seite, um die es geht:

| Die Benachrichtigung | Öffnet |
|---|---|
| Ein Gerät ist in einen anderen Raum gegangen, nach Hause gekommen oder gegangen | **Folgen** mit diesem Gerät |
| Ein Wasser-, Rauch-, Gas- oder CO-Alarm, und wenn er endet | Den **Atlas**, mit dem Alarm und seinem **Zurücksetzen** |
| Der Beacon des Saugroboters ist abgefallen | Die Karte dieses Saugroboters auf dem Atlas, mit **Er ist wieder drauf** |
| Der Urlaubsmodus ist zu Ende oder wurde ausgeschaltet | Den **Atlas** |
| Eine Meldung zu einem Gast | **Gäste** |
| Gestern zu Hause | **Traceback** an diesem Tag |

Das geht auch, während PadSpan schon offen ist. **Test senden** in Folgen trägt denselben Link, so
kannst du das Antippen ausprobieren. Ist die eigene Seite des Atlas ausgeschaltet, öffnen die
Benachrichtigungen, die den Atlas öffnen, stattdessen die **Übersicht**, und dort öffnet sich keine Karte des Saugroboters (außer
deine Übersicht ist der Atlas: **Den Atlas als Übersicht zeigen**).

- **E-Mail** (SMTP oder Gmail von Home Assistant): Die Adresse steht in der letzten Zeile der
  Nachricht, wenn Home Assistant eine Adresse hat, die von außerhalb deines Zuhauses funktioniert
  (**Einstellungen → System → Netzwerk**, oder Home Assistant Cloud). Ohne eine solche Adresse hat die
  Nachricht keinen Link.
- **Eine Benachrichtigung in Home Assistant**: ein Link am Ende des Textes, **Open in PadSpan**.
- **Alles andere** (Telegram, eine notify-Gruppe und so weiter) bekommt die Nachricht wie bisher,
  ohne Link, egal, wie es heißt.
- Steht **Wer PadSpan sieht** auf nur Administratoren ([Kapitel 21](21-users-and-security.md)), bekommt
  ein Handy, auf dem jemand ohne Administratorrechte angemeldet ist, die Nachricht ohne den Link, denn
  die Seite ließe sich dort nicht öffnen. Eine E-Mail trägt die Adresse trotzdem, denn PadSpan weiß
  nicht, wer sie liest; die Seite öffnet sich nur für einen Administrator.
- **Ein Handy, das als notify-Entität gewählt ist**, bekommt den Link über den eigenen notify-Dienst
  der Companion App für dieses Handy. Hat es keinen (zwei Handys mit demselben Namen in der App teilen
  sich einen, und nur eines davon hat ihn), oder scheitert dieser Dienst, geht die Nachricht ohne den
  Link an das Handy, das du gewählt hast.
- Eine Nachricht mit **Nachricht an eine Person** hat keinen Link.

Lehnt Home Assistant eine Nachricht mit ihrem Link ab, schickt PadSpan sie sofort noch einmal ohne den
Link. Was danach geschieht, auf dem Weg zum Handy, kann PadSpan nicht sehen.

## Bewegungshinweise (Folgen)

Sie sagen dir, wenn ein Gerät von Raum zu Raum geht, nach Hause kommt oder geht.

1. Öffne **Folgen** und wähle das Gerät unter **Tag zum Folgen wählen**.
2. Unter der Karte des Geräts findest du **Bewegungshinweise**.
3. Wähle unter **Senden an**, wohin die Hinweise gehen. Jede Zeile ist ein Ziel:
   - **Dein Handy** (oder ein anderes notify-Ziel): Wähle es in der Liste. Eine Adresse ist nicht
     nötig.
   - **Eine E-Mail-Adresse**: Lass die Liste auf **Wähle, wohin gesendet wird** und tippe die Adresse
     unter **oder eine E-Mail-Adresse**. Dein Maildienst sendet sie: Beim Senden nimmt PadSpan den
     ersten SMTP- oder Gmail-Dienst von Home Assistant (oder die SMTP-Entität, die dieses Postfach ist),
     der sie annimmt. Die Adresse bekommt den Hinweis, nicht der Dienst; ist ein Maildienst weg und ein
     anderer da, wird sie trotzdem gemailt. Ohne jeden Maildienst sagt das Speichern das.
   - **Ein Ziel mit einer Adresse daneben** gibt diesem Ziel die Adresse, wie früher gespeicherte
     Hinweise. Für eine neue Zeile braucht das einen Maildienst oder eine Gruppe mit einem darin; für
     ein Handy sagt das Speichern, die Adresse in eine eigene Zeile zu setzen. Eine Zeile von vor dem
     Update bleibt, wie sie ist.
   - **Noch ein Ziel hinzufügen** sendet an mehrere. Eine Adresse ist ein Ziel mehr, zusätzlich zu
     den anderen, nie stattdessen.

   Unter den Zeilen nennt **Geht an:** jedes Ziel. Nichts wird für dich gewählt: Ein Hinweis ohne
   gewähltes Ziel wird nicht gesendet, und **Speichern** sagt das. Dabei wird das Ziel vorgeschlagen,
   das Automatisch früher genommen hat, mit einem Knopf, um es zu nehmen.
4. Hak an, worüber du informiert werden willst. In Einfach: **Melde mir, wenn … sich bewegt**,
   **… nach Hause kommt**, **… geht**. In Erweitert: **Bei jedem Raumwechsel von „…“ melden**,
   **Melden, wenn „…“ nach Hause kommt**, **Melden, wenn „…“ geht**, und
   **Nur für diese Räume melden (nichts angehakt = alle):**, um nur einige Räume zu beobachten (ein
   Hinweis kommt dann, wenn das Gerät einen davon betritt).
5. Wähle **Speichern**. Nichts ist aktiv, bevor du speicherst; die Karte zeigt dann **Aktiv**.
6. **Test senden** schickt sofort einen, genau an die gezeigten Ziele, und sagt für jedes, das ihn
   nicht bekam, warum (nicht verfügbar, in Home Assistant nicht gefunden).

Was die Nachrichten sagen:

- **PadSpan: Alex's phone moved**: „Alex's phone moved from Kitchen to Hall“.
- **PadSpan: Alex's phone arrived**: „Alex's phone arrived (Kitchen)“.
- Wenn es geht: „Alex's phone left“.

**Hinweise auf Automatisch vor 0.38.375.** Automatisch hat bei jedem Hinweis neu entschieden, wer ihn
bekommt: das erste notify-Ziel mit „mail“ oder „smtp“ im Namen, sonst das erste, das es gab, und eine
daneben eingetippte Adresse nach eigenen Regeln. Wer ihn bekam, konnte sich also ändern, wenn ein
notify-Ziel dazukam, umbenannt oder entfernt wurde. Nach dem Update speichert PadSpan jeden solchen
Hinweis einmal mit den Zielen, an die er ging:

- **Nicht sofort.** Es wartet, bis Home Assistant fertig gestartet ist, PadSpans Dateien geladen sind,
  jede Integration, die ein notify-Ziel geben kann, geladen ist (eine, die noch eingerichtet wird, es
  erneut versucht oder gescheitert ist, etwa ein Mailkonto mit abgelaufener Anmeldung, lässt es warten:
  einmal behoben, würde 0.38.374 wieder dorthin senden) und keine SMTP-notify-Entität nicht verfügbar
  ist; dann liest es das Haus zweimal im Abstand einer Minute und speichert nur, wenn beide Male dasselbe
  herauskommt. Es zählt jedes notify-Ziel, das das Haus hat, auch eines ohne Zustand. Bis dahin geht jeder
  Hinweis und jede Meldung des Hauses (ein Alarm, die Meldung zum Beacon des Saugroboters, die des
  Urlaubsmodus) dorthin, wohin 0.38.374 sie schickte, mit dem Code von 0.38.374 (ein Ziel, das ablehnt,
  gibt an das nächste weiter, wie damals).
- **Es sagt immer, worauf es wartet.** Die Einstellungen (**Wohin Alarme gehen**) und das Formular in
  Folgen nennen es: eine Integration, eine SMTP-Entität oder die Ziele, die zwischen zwei Messungen kamen
  und gingen. Das Warten endet, wenn diese Integration behoben ist, oder deaktiviert, wenn du sie nicht
  nutzt. Ein Eintrag einer Integration, die nicht mehr installiert ist, oder einer, den du deaktiviert
  oder ignoriert hast, lässt es nie warten. Bleibt etwas für immer kaputt, kann ein Administrator unter
  **Wohin Alarme gehen** auf **Jetzt speichern** drücken. Das gibt es, sobald Home Assistant fertig
  gestartet ist, nicht in den ersten Minuten, in denen jede Integration noch lädt. Es zeigt zuerst mit
  Namen, was PadSpan in diesem Moment speichern und behalten würde: wohin Alarme gehen würden, die Ziele
  jedes noch wartenden Hinweises (und welche kein Ziel bekämen), jede zu einem Hinweis eingetippte
  Adresse, die gerade nichts mailen kann (jetzt gespeichert, bekommt sie weder den Hinweis noch die
  Alarme), und was nicht geladen ist und deshalb fehlt, so benannt, wie Home Assistant es nennt. Warten,
  bis es geladen ist, kann andere Ziele geben. **Diese Ziele speichern** speichert dann genau das, so wie
  wenn das Haus zur Ruhe kommt. Danach sagt das Formular jedes Hinweises, dass ein Administrator auf
  Jetzt speichern gedrückt hat und seine Ziele das sind, was PadSpan in dem Moment wählen konnte, und eine
  ausgelassene Adresse sagt, dass sie nicht unter den Zielen dieses Hinweises ist und dass du sie in eine eigene
  Zeile setzen und speichern kannst; solange nichts in Home Assistant dorthin mailen kann, sagt das Formular, dass
  dieses Speichern abgelehnt wird, bis etwas es kann. Wer Hinweise nicht ändern darf (ein Mitglied bei
  eingeschalteter erweiterter Sicherheit), liest bei jedem Hinweis seine Ereignisse und Räume und an wie viele
  Ziele er geht, mit „Ein Administrator legt fest, wohin er geht“ (oder dass noch keines gewählt ist): nie eine
  Adresse oder ein Benachrichtigungsziel, und ohne Speichern, ohne Löschen, ohne Test senden und ohne etwas zum
  Bearbeiten. Hat sich dazwischen
  geändert, was es speichern würde, speichert
  es nichts und zeigt die neue Liste. Für einen Hinweis beendet das Wählen seiner Ziele das
  Warten sofort: Die automatische Wahl bekommt ihn nicht mehr. Für Alarme bekommen die unter
  **Wohin Alarme gehen** hinzugefügten Ziele sie zusätzlich zur automatischen Wahl, nicht statt ihr, bis
  das Haus gespeichert ist; gibst du deinen Follow-Hinweisen ihre Ziele, ändert das sofort, wohin Alarme
  gehen. **Test senden** bei einem noch wartenden Hinweis geht dorthin, wohin der Hinweis geht, und sagt das.
  Solange ein Hinweis wartet, zeigt sein Formular die automatische Wahl, die PadSpan als seine Ziele
  speichert, und die Ziele, an die Alarme über ihn gehen. Speichern, ohne ein Ziel zu wählen, lässt seine
  Ziele, wie sie sind, auch wenn PadSpan sie gespeichert hat, während das Formular offen war, und ändert nur,
  was du sonst geändert hast; nach dem Speichern zeigt das Formular, was gespeichert ist.
  In den Sekunden, bevor PadSpans Hinweise beim Start geladen sind (in jedem Haus, gespeichert oder nicht),
  ist nicht bekannt, wohin eine Meldung des Hauses geht: Sie geht an niemanden, erscheint nur in den
  Benachrichtigungen von Home Assistant und geht einmal an alle ihre Ziele, sobald die Hinweise geladen sind.
  Scheitert das Laden (die Datei lässt sich gar nicht lesen, etwa bei einem Fehler der Festplatte),
  würde dieses Warten nie enden: Bis Home Assistant
  neu gestartet ist, geht eine solche Meldung sofort an die Ziele in den Einstellungen (**Wohin Alarme
  gehen**: die hinzugefügten und das eine, das PadSpan beim Update behielt, die Meldung des Urlaubsmodus
  aber nie an dieses), einmal, und die Einstellungen sagen das. Ist dort kein Ziel, erscheint sie nur in
  den Benachrichtigungen von Home Assistant und im roten Banner. Zwei Dinge sieht
  es nicht: eine in YAML eingerichtete Mail-Plattform, die beim Start einmal scheiterte und es nie erneut
  versucht, und eine eigene Integration, die ihre notify-Dienste lange nach dem Start anmeldet.
- **Dann für immer.** Nach dem Speichern sendet die alte Wahl nur noch für einen Hinweis von vor dem Update,
  der später zurückkommt (siehe unten), bis auch er gespeichert ist. Ein Hinweis, der später kein Ziel
  hat (etwa in 0.38.360 wieder auf Automatisch gestellt), geht an niemanden, und das Formular sagt das;
  ein neuer Hinweis braucht immer ein Ziel. Das Formular zeigt die Ziele mit **PadSpan hat das beim Update gewählt: Dorthin
  gingen sie bis dahin. Du kannst es ändern.** Niemand Neues bekommt ihn, und niemand verliert ihn.
  Ein Hinweis, der ohne eigenes Ziel gespeichert ist und dessen Adresse noch die Alarme bekommt,
  sagt das: **Alarme gehen über diesen Hinweis an ….** **Entfernen** daneben nimmt diese Ziele aus den
  Alarmen des Hauses. Es sagt zuerst, wer über diesen Hinweis nichts mehr erfährt, wer dann gar keine
  Alarme mehr bekommt, wer sie auf anderem Weg weiter bekommt und wer sie neu bekommt: Alarme lesen die
  Ziele der ersten fünf Hinweise mit verschiedenen Zielen, bei mehr als fünf rückt also das Ziel des
  nächsten Hinweises nach, und ohne ein Ziel aus den Follow-Hinweisen springt das Ziel ein, das PadSpan
  beim Update behielt. Dann sagt es, wohin Alarme danach gehen (an die Ziele deiner anderen Follow-Hinweise, an die Ziele in den Einstellungen, oder in Rot: an
  niemanden, dann erscheinen sie nur in den eigenen Benachrichtigungen von Home Assistant), und fragt noch
  einmal. Sonst ändert sich nichts am Hinweis. Solange ein Hinweis noch wartet, beschreibt seine Zeile die
  automatische Wahl und hat kein Entfernen: Das Wählen seiner Ziele beendet das.
  Eine dazu eingetippte Adresse, an die beim Update nichts im Haus mailen konnte, bekam nie etwas, und das
  Formular sagt das, bis du sie in eine Zeile setzt. Ein Haus ganz
  ohne notify-Ziel wird auf niemanden gespeichert: Seine Hinweise senden wie zuvor nichts, und ein
  später hinzugefügtes Ziel wird nie für sie gewählt. Du wählst.
- **Nie gesendete Raumwechsel bleiben ungesendet.** Ein Hinweis ohne Adresse und ohne Ziel schickte
  seine Raumwechsel nie. **Bei jedem Raumwechsel melden** bleibt angehakt, das Formular sagt, dass
  sie an niemanden gehen, und Speichern schickt sie an seine Ziele.
- **Nach dem Speichern: Scheitert das erste Ziel, springt nichts ein.** Früher wurden das nächste Ziel und dann die alte
  Wahl versucht.
- **Zurück zu 0.38.360 oder 0.38.374.** Ein älteres PadSpan liest von jedem Hinweis nur zwei
  Felder, ein Ziel und eine Adresse, und schickt danach die Hinweise selbst und die Alarme
  (Leck, Rauch). Das Update schreibt diese Felder nie, und Speichern mit unveränderten Zielen behält sie.
  Änderst du die Ziele eines Hinweises, bekommen die Felder eines davon, an das die ältere Version schickt,
  ohne jemanden zu wählen: das erste mit einem Ziel, oder eine Adresse mit dem Mail-Dienst, der sie jetzt
  mailt (eine Adresse allein hieße dort Automatisch, was auch die alte Wahl erreichen kann). Was es mit
  den Entscheidungen macht, die es nicht kennt:
  - ein Hinweis mit mehreren Zielen geht dort nur an dieses eine;
  - von **Wohin Alarme gehen** weiß es nichts: Dort hinzugefügte Ziele bekommen keine Alarme, und das
    Ziel, das PadSpan für ein Haus ohne Ziel in den Follow-Hinweisen behielt, wird dort wieder gewählt,
    auch wenn du es entfernt hast;
  - für die Alarme liest es von den ersten fünf Hinweisen, die sich darin unterscheiden, je ein Ziel und
    eine Adresse; diese Version liest alle Ziele der ersten fünf Hinweise mit verschiedenen Zielen;
  - ein Hinweis, den PadSpan mit der automatischen Wahl gespeichert hat, steht dort wieder auf
    Automatisch und wählt bei jedem Senden neu, wie vor dem Update;
  - ein Hinweis, der noch auf das Speichern des Updates wartet, geht dort wie vor dem Update;
  - **Entfernen** neben **Alarme gehen über diesen Hinweis an …** kennt es nicht: Die entfernten Ziele
    bekommen die Alarme dort wieder.
- **Ein Hinweis von vor dem Update, der später zurückkommt** (eine wiederhergestellte Sicherung deiner
  Hinweise, einer, der nach dem Zurückgehen in einem älteren PadSpan angelegt wurde), wird genauso mit
  seiner alten Wahl gespeichert und geht bis dahin dorthin, wohin 0.38.374 ihn schickte. Einer, der
  gespeichert und dann in einem älteren PadSpan auf Automatisch gestellt wurde, geht hier an niemanden,
  bis du seine Ziele wählst, und das Formular sagt das.

Eine Seite, die noch von vor dem Update offen ist, wird beim Speichern gebeten, neu zu laden. **Test
senden** prüft eine Zeile wie **Speichern**. Der Nutzungsbericht, wenn du ihn eingeschaltet hast, sagt, ob
das Haus noch wartet, und warum, mit einem Wort; und als Zahlen, wie viele Hinweise das Update mit einem
Ziel oder ohne gespeichert hat, wie viele Ziele haben, die du gewählt hast, oder keines, wie viele noch
warten, wie viele nur ein Ziel haben, das außerhalb des Formulars dieser Version gewählt wurde (vor dem
Update oder später in einem älteren PadSpan), und wie viele ein älteres PadSpan wieder auf
Automatisch gestellt hat (zusammen alle deine Hinweise); und wie viele Hinweise, ohne Tests, nach der alten
Regel, an ihre Ziele oder an niemanden gingen; wie viele Alarme an die Ziele in den Einstellungen gingen,
weil die Hinweise nicht geladen werden konnten; ob das Haus mit **Jetzt speichern** gespeichert wurde; und wie oft der Anteil eines Hinweises an den Alarmen entfernt wurde.
Nie einen Namen, ein Ziel oder eine Adresse. Wer kein Administrator ist, sieht unter **Wohin Alarme gehen**
nur, dass ein Administrator wählt, wohin Alarme gehen, und worauf PadSpan wartet, ohne Namen.

Ein paar Regeln:

- **Höchstens ein Raumwechsel-Hinweis pro Minute für jedes Gerät.** Ein Wechsel innerhalb dieser
  Minute geht nicht verloren: Wenn die Minute um ist, sagt ein Hinweis, wohin es gegangen ist,
  ausgehend vom zuletzt gemeldeten Raum.
- **Kommen und Gehen** nutzen dasselbe Abwesenheits-Timeout wie das Abzeichen **Weg**, 5 Minuten,
  wenn du es nicht unter **Einstellungen → Ortung → Räume und Zeiten → Zuhause/Abwesend-Timeout**
  änderst.
- **Kein Hinweis nach einem Neustart.** Der erste Raum eines Geräts nach dem Start von Home Assistant
  ist kein Wechsel.
- **Ein verliehener Gast-Tag** schickt stattdessen die Hinweise seines Aufenthalts (unten), nicht
  diese.

**Verwalten → Ereignisse** hat dieselben Hinweise für alle Geräte an einem Ort: **Gespeicherte Hinweise** listet
jeden, wohin er geht, mit einem Löschknopf, und **Hinweise einrichten** richtet Raumwechsel-Hinweise für
jedes verfolgte Gerät mit denselben Zeilen ein, mit **Testbenachrichtigung**.

Kommen, Gehen und Raumwechsel lösen auch Ereignisse in Home Assistant aus (`padspan_device_arrived`,
`padspan_device_departed`, `padspan_room_change`), für deine eigenen Automationen: siehe
[Kapitel 14](14-home-assistant-reference.md).

**Kommt kein Hinweis an?** Nimm zuerst **Test senden**: Es sagt für jedes Ziel, was schiefgegangen ist. Steht gar kein
notify-Dienst in der Liste, füg in Home Assistant die Companion App (für ein Handy) oder eine
Mail-Integration hinzu. Mehr in [Kapitel 26](26-troubleshooting.md).

## Wasser-, Rauch-, Gas- und CO-Alarme: der Alarm bleibt stehen

PadSpan beobachtet jeden binären Sensor von Home Assistant der Arten **moisture** (ein Wasserleck),
**smoke**, **gas** und **carbon monoxide**, ob er im Atlas platziert ist oder nicht.

Sobald einer einen Alarm meldet:

- **Der Alarm bleibt stehen.** Er bleibt in PadSpan **2 Tage lang oder bis jemand ihn zurücksetzt**
  im Alarm, auch wenn der Sensor selbst wieder still wird. Ein kurzer Moment Nässe ist trotzdem ein
  echtes Leck. Ist der Sensor nach den 2 Tagen **noch nass** (oder meldet nichts: nicht verfügbar
  oder unbekannt ist nicht trocken), bleibt der Alarm, bis der Sensor trocken meldet oder jemand
  ihn zurücksetzt. Dasselbe gilt für einen Rauch-, Gas- oder CO-Alarm, der noch auslöst.
- **Ein rotes Banner** (🚨 und wie viele aktiv sind) erscheint auf jedem PadSpan-Bildschirm, nicht
  nur im Atlas, mit dem Namen jedes Alarms und einem Knopf **Zurücksetzen**. Auf einem Handy ist es
  eine kleine 🚨-Pille in der oberen Leiste.
- **Im Atlas** bekommt der Raum des Sensors einen roten Ring. Der Sensor sagt, was er gefunden hat
  (**WET**, **SMOKE**, **GAS**, **CO**), und **ALARM**, solange der Alarm steht.

**Zurücksetzen** fragt noch einmal (**Ja** / **Nein**), damit ein versehentliches Tippen keinen
echten Alarm wegwischt. Das Zurücksetzen löscht nur PadSpans Erinnerung an den Alarm; den echten
Zustand des Sensors fasst es nie an. Ein Sensor, der noch Alarm meldet, bleibt im Atlas rot, und das
Banner kommt wieder, wenn er das nächste Mal in Alarm geht.

Solange das Beispielhaus zu sehen ist, zeigt das Banner trotzdem die Alarme deines eigenen Hauses,
mit **Zu meinem Haus** statt Zurücksetzen.

### Regensensoren sind keine Lecks

Manche Wetterstationen und Regensensoren melden Regen als Sensor der Art **moisture**, wie ein
Lecksensor. Daraus macht PadSpan nie einen Leckalarm:

- **Der Regensensor des Atlas**: der in den Wettereinstellungen des Atlas gewählte.
- **Ein Regensensor einer Integration, die Regen so meldet**: „Is Raining“ von WeatherFlow
  Forecast (HACS), der Regensensor eines Velux-Fensters, der Piezo-Regenstatus von Ecowitt, der
  Regensensor von Homematic IP und die Regensensoren von Rachio und Hydrawise. Die eigenen
  Lecksensoren von Ecowitt und Homematic IP bleiben Lecksensoren.
Sonst wird nichts von selbst ausgelassen: Wo ein Sensor ist, spielt keine Rolle, ein Lecksensor im
Schuppen oder im Poolhaus zählt wie jeder andere. Rauch-, Gas- und CO-Alarme werden so nie
ausgelassen. Ein Alarm, der schon stand, als ein Sensor
ausgelassen wurde, bleibt, bis er endet oder jemand ihn zurücksetzt; erst sein nächstes Nasswerden
macht keinen Alarm.

**Sehen und ändern, was ausgelassen ist.** **Einstellungen → Atlas → Atlas — Mapped Light Control →
Nicht als Lecksensoren gezählt** zeigt jeden Feuchtesensor, den PadSpan auslässt, mit seinem Grund:
**Der Regensensor des Atlas**, **Regensensor einer Wetter-Integration** oder **Markiert: kein
Lecksensor**. Ein Administrator kann bei einem von selbst ausgelassenen **Als Lecksensor zählen**
drücken (etwa ein Sensor einer Wetterstation, der wirklich ein Lecksensor ist):
Dann zählt er, was diese Regeln auch sagen, und steht unter **Auf Wunsch als Lecksensoren gezählt**
mit **Zurück zu automatisch**. Meldet er in dem Moment Nässe, kommt sein Alarm sofort.

**Kein Lecksensor.** Jeden anderen Feuchtesensor, der kein Lecksensor ist (etwa ein
Bodenfeuchtesensor einer Pflanze), kann ein Administrator von Hand auslassen: an seinem Leckalarm
**Kein Lecksensor**, dann **Ja, kein Lecksensor**. Der Knopf steht im roten Banner neben
Zurücksetzen und in der Zeile des Sensors in der Raumkarte und der Geräteliste des Atlas. Sein
Alarm geht sofort weg, ohne Benachrichtigung, und er macht nie wieder einen Leckalarm. Im Atlas
meldet er weiter **WET** oder **DRY**. Rückgängig: **Wieder mitzählen** in derselben Liste der
Einstellungen (meldet er dann Nässe, kommt sein Alarm sofort).

### Die Benachrichtigung

PadSpan schickt eine Benachrichtigung, wenn ein Alarm stehen bleibt, und eine, wenn er endet
(zurückgesetzt, oder nach 2 Tagen). Ist der Sensor nach 2 Tagen noch nass, kommt einmal **PadSpan:
Leak alarm still on**, und **PadSpan: Leak alarm ended**, sobald er trocken meldet. Ein- und
ausschalten unter **Einstellungen → Atlas → Atlas — Mapped Light Control**. Die Benachrichtigung ist
auf Englisch.

Sie geht dorthin, wohin deine Follow-Hinweise gehen (bis zu fünf davon), gelesen, wenn der Alarm
auslöst: Ein in Folgen geändertes Handy bekommt den nächsten. **Einstellungen → Atlas → Atlas —
Mapped Light Control → Wohin Alarme gehen**, unter dem Schalter, zeigt diese Ziele, und **Außerdem
senden an** fügt eigene hinzu (ein Administrator, mit **Speichern**). Die Meldung zum Beacon des
Saugroboters und die des Urlaubsmodus gehen denselben Weg. Geben deine Follow-Hinweise kein Ziel,
gingen Alarme vor 0.38.375 an das Ziel, das Automatisch wählte: Jedes Haus von vorher speichert es
einmal, wie oben, und die Einstellungen zeigen es mit **PadSpan hat das beim Update gewählt** und
**Entfernen**. Es gilt immer dann, wenn kein Follow-Hinweis ein Ziel gibt, und nie für den
Urlaubsmodus. Jede Person bekommt eine Meldung nur einmal. Solange das Haus wartet, gehen Alarme
dorthin, wohin 0.38.374 sie schickte, und sofort an die unter **Wohin Alarme gehen** hinzugefügten
Ziele. Eine neue
Installation hat dort niemanden. Ist niemand da, oder kann keines der Ziele ihn nehmen, erscheint er
in den eigenen Benachrichtigungen von Home Assistant, die nur dein Haushalt sieht, und die
Einstellungen bitten dich zu wählen. Ein Alarm, der so gezeigt wurde, während PadSpans Dateien noch
luden, geht an seine Ziele, sobald sie gespeichert sind. Nichts anderes springt ein.

**Wenn PadSpans Hinweise nicht geladen werden können** (die Datei lässt sich gar nicht lesen, etwa bei
einem Fehler der Festplatte; nicht nur die ersten Sekunden nach dem Start), sind die Ziele der Follow-Hinweise nicht lesbar. Bis Home Assistant neu
gestartet ist, gehen Alarme dann an die Ziele unter **Wohin Alarme gehen**: die hinzugefügten und das
eine, das PadSpan beim Update behielt (die Meldung des Urlaubsmodus nur an die hinzugefügten). Jede
Meldung geht einmal. **Wohin Alarme gehen** sagt das und nennt sie, und du kannst dort ein Ziel hinzufügen. Ist
keines da, erscheinen Alarme nur in den eigenen Benachrichtigungen von Home Assistant und im roten
Banner. Eine beschädigte Datei ist nicht das: PadSpan legt sie beiseite und startet ohne Hinweise, also
gehen Alarme nach der üblichen Regel an das Ziel, das PadSpan beim Update behielt, und an die
hinzugefügten Ziele.

Die Benachrichtigung läuft über PadSpan. Für einen Alarm, der dich auch erreichen muss, wenn PadSpan
nicht läuft, nimm zusätzlich eine Home-Assistant-Automation direkt auf dem Sensor.

## Deine Alarmanlage am Notfallknopf

Hat Home Assistant eine Alarmzentrale (eine Entität `alarm_control_panel`: Alarmo oder die eigene
Integration deiner Alarmanlage), legt PadSpan sie in den runden Notfallknopf im Atlas, oben rechts
auf der Karte. Der Knopf ändert sich mit dem, was dein Haus hat:

- **Notlichter, keine Alarmanlage**: der rote Knopf **Test emergency lighting**, wie bisher.
- **Eine Alarmanlage, keine Notlichter**: der eigene Knopf der Alarmanlage, ein schlichter Ring um
  ihr Schild.
- **Beides**: der rote Notfallring mit dem Schild der Alarmanlage als Mitte. Ein Druck auf die Mitte
  oder den Ring öffnet die Karte des Knopfs, oben die Alarmanlage, darunter die Notlichter. Der
  Lichttest startet dann mit **Start test** in der Karte, damit eine Hand, die zur Alarmanlage will,
  ihn nie startet.
- **Keins von beiden**: kein Knopf.

Der Test der Notbeleuchtung und das Scharf- und Unscharfschalten brauchen PadSpan Pro oder das
Add-on Alarm & Sicherheit (ein Bright-Pro-Schlüssel behält sie). Ohne beides ist der Knopf nur da,
solange die Alarmanlage auslöst.

**Wenn sie auslöst**, in jeder Ausgabe, auch in der kostenlosen:

- Eine Zeile im roten Banner auf jedem PadSpan-Bildschirm: „Alarm ausgelöst: Haus · Hintertür“. Auf
  einem Handy zählt die 🚨-Pille in der oberen Leiste sie mit.
- Das Schild im Notfallknopf wird rot und pulsiert; seine Karte sagt dasselbe.
- Der Sensor, der sie ausgelöst hat, wird genannt, wenn die Alarmanlage sagt, welcher es war
  (Alarmo tut das). Sonst wird nur die Alarmanlage genannt.

**Ihr Zustand, scharf und unscharf schalten** (PadSpan Pro, das Add-on Alarm & Sicherheit oder PadSpan Bright Pro):

- Das Schild im Knopf zeigt den Zustand der Alarmanlage mit seiner Farbe: grau unscharf, blau
  scharf, gelb ausstehend, rot ausgelöst. Halte den Zeiger darauf für den Zustand in Worten:
  **Unscharf**, **Scharf (zu Hause)**, **Scharf (abwesend)**, **Scharf (Nacht)**, **Scharf
  (Urlaub)**, **Scharf (benutzerdefiniert)**, **Wird scharf geschaltet**, **Ausstehend**, **Wird
  unscharf geschaltet** oder **Ausgelöst**. Bei mehreren Alarmanlagen zeigt es den dringendsten
  Zustand, und der Zeiger zeigt jede.
- Drück auf den Knopf für seine Karte, oben die Alarmanlage. Solange sie unscharf ist: **Scharf schalten (zu
  Hause)**, **(abwesend)**, **(Nacht)**, **(Urlaub)** und **(benutzerdefiniert)**, nur die, die
  diese Alarmanlage kann. Solange sie scharf ist, scharf geschaltet wird, verzögert oder ausgelöst
  hat: **Unscharf schalten**.
- **Jedes Scharf- und Unscharfschalten fragt zuerst** („Scharf schalten (abwesend): Haus?“, „Haus
  unscharf schalten?“), damit ein versehentliches Drücken nichts tut. Will die Alarmanlage einen
  Code, hat die Frage ein Feld dafür (nur Ziffern, wenn der Code eine Zahl ist). Der Knopf tut
  nichts, bis ein Code eingetippt ist. PadSpan behält den Code nie.
- **Ein falscher Code**: Home Assistant lehnt ab, und PadSpan sagt, was Home Assistant gesagt hat
  („Haus hat abgelehnt: …“). Die Alarmanlage bleibt, wie sie war.
- **Wer darf**: jeder, dessen Home-Assistant-Anmeldung die Alarmanlage bedienen kann, wie beim
  Aufschließen einer Tür im Atlas, auch auf Wandbildschirmen. Nichts auf der Karte führt von der
  Seite weg.
- Den Knopf Test emergency lighting auszublenden (Einstellungen → Atlas → Atlas — Mapped Light
  Control → **Show the Test emergency lighting button on the Atlas**) blendet nur den Test aus; der
  Knopf der Alarmanlage bleibt.

## Alert pulse (Atlas)

Aus, bis du es einschaltest: **Einstellungen → Atlas → Atlas — Mapped Light Control → Alert pulse**.
Es wird gespeichert, sobald du es anhakst.

Ist es an, bekommt ein Raum im Atlas einen gelben Ring, wenn:

- ein Fenster oder eine Abdeckung (ein Rollo, eine Jalousie, ein Fensterladen, eine Markise)
  **offen ist, während es regnet oder schneit** (nach dem eigenen Wetter des Atlas; siehe die
  [Atlas-Anleitung](../../ATLAS_GUIDE.md#outdoor-weather));
- eine Tür, ein Fenster, ein Garagentor, ein Tor oder eine Abdeckung, die der Atlas zeigt, länger
  als 6 Stunden **offen gelassen** wurde.

Auf einem Wandbildschirm (`?kiosk=1`) nennt ein Banner oben den schlimmsten Alarm und wo er ist
(„Leak · Laundry“, „Window open in the rain · Bedroom“), dazu wie viele es noch gibt, bis er vorbei
ist. Die Reihenfolge, der schlimmste zuerst: Rauch, Gas, CO, ein Leck, eine Öffnung im Regen, eine
offen gelassene Tür.

## Meldungen des Urlaubsmodus

Der Urlaubsmodus (PadSpan Pro oder das Add-on Urlaubsmodus & Voreinstellungen) steuert deine Lichter, während du weg bist
([Atlas-Anleitung](../../ATLAS_GUIDE.md)). Er sagt dir, wenn er aufhört:

- **PadSpan: Vacation Mode ended**: Er hat das für ihn festgelegte Enddatum erreicht.
- **PadSpan: Vacation Mode turned off**: Jemand hat ihn ausgeschaltet. Die Nachricht sagt, wann, wer
  und aus welcher App oder welchem Browser: „Vacation Mode was turned off Nov 21, 18:40 by Alex from
  the iPhone app. If nobody meant to, turn it back on in Whole House Presets: within 3 weeks it
  carries on with the routine it was using.“ Ein Zurücksetzen auf Werkseinstellungen sagt das
  ebenfalls.

Die Meldung ist eine Home-Assistant-Benachrichtigung und geht außerdem dorthin, wohin deine
Follow-Hinweise gehen, und an die Ziele, die unter **Einstellungen → Atlas → Atlas — Mapped Light
Control → Wohin Alarme gehen** hinzugefügt sind.

`binary_sensor.padspan_vacation_mode` und das Ereignis `padspan_ha_vacation_mode` gibt es für deine
eigenen Automationen.

## Meldungen zu Gästen

Wenn du einen Gast-Tag verleihst (**Gäste → Lend to a guest**; Gast-Tags werden unter
**Einstellungen → Ortung → Handys und Gast-Tags** eingeschaltet), hat der Aufenthalt eigene
Meldungen:

| Meldung | Wann |
|---|---|
| **PadSpan: Sam arrived** | Der Tag wird im Haus gehört, wenn **Tell me when they arrive** angehakt ist. |
| **PadSpan: Sam left** | Der Tag wird nicht mehr gehört, wenn **Tell me when they leave** angehakt ist. Eine schwache Batterie kann genauso aussehen wie Gehen. |
| **PadSpan: Sam in the Office** | Der Gast ist eine halbe Minute lang in einem Raum, den du gesperrt hast (**Rooms they shouldn't go into**). |
| **PadSpan: Sam's stay ended** | Zum geplanten Ende des Aufenthalts, oder nach einer Woche, in der der Tag nicht gehört wurde. |

- **Tell me when they arrive** und **Tell me when they leave** sind am Anfang angehakt.
- **Send notices to**: ein Handy oder ein anderes notify-Ziel, oder
  **A Home Assistant notification**. Ein neuer Aufenthalt beginnt mit dem Ziel des letzten
  Aufenthalts, solange es noch in der Liste steht. Gab es keinen davor, oder werden beendete
  Aufenthalte gar nicht aufbewahrt, beginnt er mit **A Home Assistant notification**.
- **Quiet hours**: dann keine Meldungen zu Ankunft oder Abschied. Meldungen zu gesperrten Räumen
  kommen trotzdem.

Jede dieser Meldungen löst auch das Ereignis `padspan_ha_guest` aus. Die
[Anleitung zu Gast-Tags](../../GUEST_TAGS_GUIDE.md) hat den Rest.

## Gestern zu Hause

Eine kurze Nachricht jeden Morgen über den Vortag. Aus, bis du sie unter
**Einstellungen → Ortung → Handys und Gast-Tags → Gestern zu Hause** einschaltest (nur ein
Administrator).

- **Senden um**: die Uhrzeit, in der Zeitzone von Home Assistant (am Anfang 08:00). Ist Home
  Assistant dann aus, geht die Nachricht, sobald es wieder läuft, am selben Tag. Nach der heutigen
  Uhrzeit eingeschaltet, kommt die erste Nachricht morgen.
- **Senden an**: ein Handy oder ein anderes notify-Ziel (die Liste, die auch die Hinweise aus Folgen
  nutzen), oder **Eine Benachrichtigung in Home Assistant** (die Voreinstellung).
- **Was sie sagt**: hake die Zeilen an, die du willst.

| Zeile | Was sie sagt |
|---|---|
| **Wer kam und ging, und wann** | Jedes benannte Gerät, das ging oder zurückkam: „Alex's phone left 08:09, back 17:40“. Fehlt es in Traceback länger als 15 Minuten, zählt das als Gehen; eine kürzere Lücke nicht. |
| **Gast-Tags, die ankamen oder gingen** | Ein an einen Gast verliehener Tag, während des Aufenthalts: „Jordan (Guest tag 1) left 09:59, arrived 14:00“. Braucht eingeschaltete Gast-Tags. Ein Gast-Tag steht nie in der Zeile darüber. |
| **Die Räume, die am längsten leer waren** | Die drei Räume mit der längsten Zeit ohne jemanden darin: „Garage all day; Living room until 17:40 (17 h 40 min); Kitchen from 08:09 (15 h 51 min)“. |
| **Lichter, die in Räumen brannten, in denen niemand war** | Ein Licht, das insgesamt eine halbe Stunde oder länger an war, während sein Raum leer war: „Ceiling light (Kitchen) 1 h 51 min“. |

Die Zahlen sind die von Traceback für diesen Tag, von Mitternacht bis Mitternacht. Die Nachricht
endet mit einem Link, der Traceback an diesem Tag öffnet, mit allen Geräten, zum Abspielen:
„Traceback for the day: https://…/padspan-ha?view=traceback&from=…&to=…“ (in einer Benachrichtigung
in Home Assistant **Open in PadSpan**).

Ein Tag ohne etwas für die angehakten Zeilen bekommt **Nothing to report.** und den Link, nie eine
leere Nachricht. Eine Nachricht am Tag: Der Tag wird als erzählt markiert, bevor die Nachricht
geht, also schickt ein Neustart sie nie zweimal, und eine, die nicht ankam (etwa weil ein Handy
umbenannt wurde), wird auch nicht noch einmal geschickt. Das Protokoll sagt, warum.

Gut zu wissen:

- Die Räume sind die Räume mit einem Empfänger, und jeder Raum, in dem Traceback an dem Tag jemanden
  hatte.
- Alles, dem Traceback folgt, zählt als jemand im Raum, wie in **Traceback → Insights**: Schlüssel
  am Haken halten den Flur davon ab, leer zu sein.
- Die Lichter kommen aus dem Verlauf von Home Assistant, einem Raum über ihren Home-Assistant-Bereich
  zugeordnet.
- Die Zeilen zu leeren Räumen und Lichtern brauchen Traceback-Aufzeichnungen von vor dem Tag; eine
  neue Installation lässt sie an ihrem ersten Tag weg.
- Die Nachricht ist auf Englisch, wie alle Benachrichtigungen von PadSpan.

## Nachricht an eine Person

Eine Nachricht für eine einzelne Person, gesprochen dort, wo sie gerade ist. Es ist keine Durchsage
ans ganze Haus. Aus, bis du sie unter
**Einstellungen → Ortung → Handys und Gast-Tags → Nachricht an eine Person** einschaltest (nur ein
Administrator; PadSpan Pro). Die Personen müssen auf der Karte sein: **Show people**
([Kapitel 16](16-live-aboard.md#einschalten)). Das braucht Home Assistant 2024.10 oder neuer: Auf
einem älteren lässt sich der Schalter nicht einschalten, und seine Karte sagt das.

1. Tippe im Atlas, auf der flachen Karte oder in Live Aboard, auf eine Person und drücke auf ihrer
   Karte **Nachricht…**.
2. **An** listet jede Person in Home Assistant, jeweils mit dem Ort, an den eine Nachricht jetzt
   ginge. Wähle eine, schreibe die Nachricht (höchstens 300 Zeichen) und drücke **Senden**.

| Wo die Person ist | Was mit der Nachricht passiert |
|---|---|
| Zu Hause, in einem Raum mit einem Lautsprecher, der sprechen kann | Sie wird auf diesem Lautsprecher gesprochen, mit dem Home-Assistant-Namen des Absenders vorweg: „Sam: Das Essen ist fertig“. |
| Zu Hause, ohne solchen Lautsprecher in der Nähe | Sie geht an ihr Handy, als Benachrichtigung vom Absender. |
| Außer Haus | Sie wartet, bis die Person zu Hause ist, höchstens 12 Stunden, und wird dann wie oben gesprochen oder gesendet. |
| Zu Hause, ohne solchen Lautsprecher und ohne Handy | Sie wird nicht gesendet, und PadSpan sagt das sofort. |

- **Ein Lautsprecher, der sprechen kann**, ist ein Sonos-, Music-Assistant- oder Squeezebox-Player,
  der dem Raum in Audio zugeordnet ist ([Kapitel 15](15-the-atlas.md#audio)) und von dem Home
  Assistant sagt, dass er eine Durchsage abspielen kann, oder ein Assist-Satellit im
  Home-Assistant-Bereich des Raums. Sie spielen die Musik nach der Nachricht weiter. Ein Player,
  der keine Durchsage abspielen kann (ein Squeezebox-Player in manchen Versionen von Home
  Assistant, darunter 2025.1), und jede andere Art von Player (Google Cast, HEOS, ein Fernseher)
  würden die Musik stoppen. Deshalb spricht zuerst ein Player, der sie weiterspielt; sie selbst
  sprechen nur, wenn sie aus oder im Leerlauf sind und keine Musik läuft. Spielt einer oder ist er
  pausiert, geht die Nachricht ans Handy.
- **Ihr Raum** ist der Raum ihres Handys, ihrer Uhr oder ihres Tags, so wie PadSpan sie hört. Ein
  Raum, der zuletzt vor über einer Minute gehört wurde, oder einer, den nur ein
  Home-Assistant-Tracker liefert, wird nicht genutzt: dann das Handy. Geht jemand von Raum zu Raum,
  wartet PadSpan, bis der Raum feststeht, höchstens 45 Sekunden, und nimmt dann das Handy. Wer nach
  Hause kommt, hat anderthalb Minuten, um einen Raum mit Lautsprecher zu erreichen.
- **Ihr Handy** ist ein Handy mit der Home-Assistant-App, das in Home Assistant einer der
  Geräte-Tracker der Person ist (**Einstellungen → Personen**).
- **Sprechen mit**: die Sprachausgabe-Entität, die die Nachricht spricht. Ohne Auswahl ist es die
  erste, die Home Assistant hat. Gibt es keine, geht jede Nachricht ans Handy.
- **Ruhezeiten (dann aufs Handy)**: Zwischen den beiden Uhrzeiten wird nichts laut gesprochen.
- Eine wartende Nachricht steht auf der Karte dieser Person, mit **Abbrechen**, für den Benutzer,
  der sie gesendet hat. Ein Administrator kann jede abbrechen. Eine, die in diesem Moment
  gesprochen oder gesendet wird, lässt sich nicht mehr abbrechen. Höchstens 5 Nachrichten warten
  auf eine Person, und 20 insgesamt; mehrere für eine Person werden nacheinander gesprochen, die
  älteste zuerst.
- Senden kann jeder, der in Home Assistant angemeldet ist, auch der Benutzer eines Wandbildschirms:
  jeder eine Nachricht alle 5 Sekunden, und alle zusammen höchstens 6 Nachrichten pro Minute an
  eine Person.

Was PadSpan aufbewahrt: die Worte einer Nachricht nur, bis sie zugestellt ist. Eine sofort
gesprochene oder gesendete schreibt PadSpan nie auf die Festplatte. Eine wartende liegt im Ordner
`.storage` von Home Assistant (`padspan_ha.tell`), bis sie zugestellt oder abgebrochen ist oder 12
Stunden vergangen sind; dann wird ihr Text gelöscht. So lange ist sie in den vollständigen Backups
von Home Assistant, und nie in einem PadSpan-Backup. „Nachricht an eine Person“ auszuschalten oder
ein Werksreset löscht, was wartet. PadSpan schreibt keine Nachricht ins Protokoll, und der
Nutzungsbericht zählt sie nur.

Was Home Assistant aufbewahrt: seine eigene Aufzeichnung, die PadSpan weder verhindern noch löschen
kann. Den Aufruf, der eine Nachricht spricht oder sendet, speichert der Recorder von Home
Assistant mit den Worten der Nachricht, wie bei jeder Automation, die spricht oder benachrichtigt,
so lange der Recorder Ereignisse aufbewahrt (10 Tage, wenn du das nicht geändert hast). Diese
Aufzeichnung liegt in der Datenbank von Home Assistant und damit in dessen Backups. Die Worte
selbst gehen an die Sprachausgabe und die Benachrichtigungsdienste von Home Assistant: Eine
Cloud-Stimme und jede Benachrichtigung an ein Handy tragen sie so aus dem Haus, wie diese Dienste
es tun ([Kapitel 24](24-privacy.md)).

### Durchsage in einem Raum

Ist „Nachricht an eine Person“ an, hat das Blatt eines Raums **Durchsage…**: Tippe auf der Atlas-Karte,
flach oder in Live Aboard, auf den Raum, drücke **Durchsage…**, schreib die Nachricht und drücke
**Senden**. Sie wird in diesem Raum gesprochen, egal wer dort ist, mit deinem Home-Assistant-Namen
vorne, auf denselben Lautsprechern wie eine Nachricht an eine Person: dem Assist-Satelliten des
Raums, sonst einem zugeordneten Lautsprecher, der die Musik weiterspielt, sonst einem, der aus oder
im Leerlauf ist. Kann in dem Raum nichts sprechen, sagt PadSpan das sofort: Nichts geht ans Handy,
nichts wartet. Ruhezeiten, Schalter und Grenzen sind die von „Nachricht an eine Person“.

Ist „Nachricht an eine Person“ an, hat auch die Leiste der Atlas-Karte **📢**. Es öffnet die
Durchsage mit den Räumen, in denen gerade etwas sprechen kann, als Knöpfe: Kein Raum muss auf der
Karte gesucht werden. Ein Bildschirm wählt den Raum, in dem er zuletzt durchgesagt hat, wieder aus.

**Sprechen statt schreiben.** Darf der Browser des Bildschirms ein Mikrofon benutzen, hat die
Durchsage **🎤 Sprechen**: Sag die Nachricht, und Home Assistants eigene Spracherkennung (die der
bevorzugten Assist-Pipeline in den Sprachassistenten von Home Assistant) schreibt sie ins Feld. Lies sie, dann drücke **Senden**: Durch Sprechen wird nichts gesendet. Ein Browser
erlaubt ein Mikrofon nur über https. Ein Wandbildschirm, der Home Assistant über http öffnet, braucht
Chrome mit `--unsafely-treat-insecure-origin-as-secure=http://<Adresse deines Home Assistant>:8123`
gestartet, und einmal **Zulassen**, wenn er nach dem Mikrofon fragt.

## Reparaturen

PadSpan meldet zwei Arten von Reparatur in Home Assistant, unter **Einstellungen → Reparaturen**:

> **PadSpan konnte ein Speichern nicht bestätigen (…)**: PadSpan hat seine Daten gespeichert, aber
> die Datei auf dem Datenträger enthält nicht das Gespeicherte oder ließ sich nicht wieder lesen.

Die letzten Änderungen sind dann vielleicht nur im Arbeitsspeicher und gehen beim nächsten Neustart
verloren. Prüf, ob der Datenträger, auf dem Home Assistant läuft, voll oder schreibgeschützt ist, und
such im Protokoll von Home Assistant nach dem Fehler. Der Hinweis verschwindet von selbst, sobald ein
Speichern das nächste Mal bestätigt wird. Er bleibt über einen Neustart erhalten.

> **Automationen warten auf alte Tag-IDs von PadSpan**: Eine Automation oder ein Skript wartet noch
> auf die Tag-ID, unter der eine frühere Version die Raumwechsel eines Handys schickte (`padspan_irk_` und
> der Schlüssel des Handys).

Die Raumwechsel eines Handys gehen jetzt unter seiner PadSpan-ID ([Kapitel 14](14-home-assistant-reference.md)),
und PadSpan hat die alten Tags entfernt, die allen Angemeldeten den Schlüssel zeigten. Der Hinweis nennt
jede Automation und jedes Skript und die neue Tag-ID, die hineingehört. Er wird bei jedem Start und nach
jedem Neuladen der Automationen neu ermittelt und verschwindet, sobald keine mehr auf eine alte ID wartet.
Ein geändertes Skript wird beim nächsten Start oder Neuladen der Automationen geprüft: Home Assistant meldet
nicht, wenn Skripte neu geladen werden.

## Andere Home-Assistant-Benachrichtigungen

- **PadSpan HA update available**, einmal für jede neue stabile Version. Zum Ausschalten:
  **Einstellungen → Ortung → Datenschutz, Updates und Feedback → Update-Prüfung**. Siehe
  [Kapitel 3](03-install-update-uninstall.md).
- **PadSpan: AI credit**, einmal im Monat, wenn Claudes Lesevorgänge durch PadSpan den Anteil
  überschreiten, den du für das Monatsguthaben gewählt hast, das du unter **Einstellungen → KI**
  eingetragen hast (**Deine KI: Warne mich**). Aus, solange du nicht beides einstellst.
- **padspan_ha.dump_devices**: die Liste der benannten Geräte, wenn du diesen Dienst selbst aufrufst.

## Nur im Panel

Diese erscheinen in PadSpan und senden nichts:

- **Der Statuspunkt** in der oberen Leiste, gelb oder rot, wenn etwas einen Blick braucht. Siehe
  [Kapitel 12](12-the-screens.md#zustand).
- **Zustand → Gefundene Probleme**: die Prüfungen deiner ganzen Einrichtung.
- **Erinnerungen zur Kalibriergenauigkeit** (**Einstellungen → Ortung → Positionierung und
  Kalibrierung**, ab Werk aus): eine Erinnerung im Panel, wenn die Kalibrierung Lücken hat oder alt
  wird.
