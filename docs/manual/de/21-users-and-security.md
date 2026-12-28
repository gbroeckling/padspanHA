# 21. Benutzer und erweiterte Sicherheit

[Inhalt](README.md)

PadSpan nutzt die eigenen Benutzer von Home Assistant. Es gibt keine PadSpan-Konten oder
-Passwörter: Was jemand in PadSpan tun darf, folgt daraus, ob sein Home-Assistant-Benutzer ein
**Administrator** ist.

## Wer PadSpan öffnen kann

Jeder Benutzer von Home Assistant kann PadSpan und den Atlas in der Seitenleiste öffnen und alles
darauf sehen, außer ein Administrator behält beide den Administratoren vor
([unten](#padspan-nur-für-administratoren)). Haushaltsmitglieder können immer die Lichter, den Notbeleuchtungstest, die Alarmanlage am
Notfallknopf (soweit ihre Home-Assistant-Anmeldung die Alarmanlage bedienen kann) und die
Testbenachrichtigung von Folgen nutzen, das Design ändern und die Auswahl ändern, die in ihrem
eigenen Browser gespeichert ist (Karte oder 3D, was der Atlas zeigt, Einfach oder Erweitert).

## Was immer einen Administrator braucht

Egal, wie es eingestellt ist, nur ein Administrator kann:

- Backups anlegen, wiederherstellen und löschen, und auf Werkseinstellungen zurücksetzen;
- IRKs (Handy-Schlüssel) hinzufügen, entfernen, testen oder nach ihnen suchen;
- Grundrisse hochladen oder löschen;
- den Nutzungsbericht ein- oder ausschalten und sich als Tester anmelden;
- die Schalter von Live Aboard einschalten, die Daten aus dem Haus lassen (die gemeinsame
  Möbelbibliothek), und den AI Task wählen;
- „Nachricht an eine Person“ ein- oder ausschalten und einstellen, und die wartende Nachricht eines
  anderen abbrechen (senden kann jeder, der angemeldet ist, und die eigene abbrechen);
- Gast-Tags einschalten, einen Tag verleihen und einen Aufenthalt beenden;
- Power-Teams anlegen und ändern;
- den Urlaubsmodus (Vacation Mode) ein- oder ausschalten;
- ändern, wer ein WLED-Licht steuert;
- die erweiterte Sicherheit ein- oder ausschalten und festlegen, wer PadSpan sieht.

Wer kein Administrator ist, bekommt das gesagt, wenn er es versucht.

## PadSpan nur für Administratoren

**Einstellungen → Ortung → Datenschutz, Updates und Feedback → Wer PadSpan sieht → Nur Administratoren.** In
jedem Haus aus, bis ein Administrator es einschaltet. Solange es an ist, stehen PadSpan HA und der Atlas nur
für Administratoren in der Seitenleiste: Niemand sonst findet sie dort, und ihre Adressen öffnen sich für
niemanden sonst. Es wirkt in beide Richtungen sofort, ohne Neustart.

- Ein Wandbildschirm oder Tablet, das mit einem Benutzer ohne Administratorrechte angemeldet ist, verliert
  den Atlas ebenfalls. Lass es in einem Haus mit so einem Gerät aus.
- Es betrifft die zwei eigenen Seiten von PadSpan. Die Raumsensoren, Tracker und Lichter, die PadSpan
  anlegt, sind gewöhnliche Entitäten von Home Assistant. Alle Angemeldeten können sie also weiterhin auf
  Dashboards und in Home Assistant selbst sehen.

## Erweiterte Sicherheit

Für Haushalte, in denen andere Leute Konten in Home Assistant haben.
**Einstellungen → Ortung → Datenschutz, Updates und Feedback → Erweiterte Sicherheit.** Sie ist aus,
bis ein Administrator sie einschaltet, auch bei einer neuen Installation; ein Haus, in dem sie schon
an ist, behält sie an.

PadSpan 0.38.270 bis 0.38.367 hat sie beim ersten Start einer neuen Installation von selbst
eingeschaltet, und davor tat sie weniger (sie ließ die Entitäten in Ruhe). Seitdem notiert PadSpan
jede Änderung des Schalters: wann, an oder aus, und wie (die Karte in den Einstellungen, die Frage
unten, eine wiederhergestellte Sicherung oder ein Zurücksetzen auf Werkseinstellungen). Ein Haus, in
dem sie an ist und keine Änderung notiert ist, hat keine Wahl getroffen, von der PadSpan weiß, egal
wann es eingerichtet wurde. Sein Administrator sieht auf der Übersicht eine Karte, **Erweiterte
Sicherheit ist an: an lassen?**, mit **An lassen** und **Ausschalten**, und bis sie beantwortet ist,
wird in den Entitäten von PadSpan nichts ausgeblendet: Sie sind wie bei ausgeschaltetem Schalter.
**An lassen** blendet ihre Funkdaten sofort aus, wie unten beschrieben; **Ausschalten** schaltet sie
aus. Beide Antworten bleiben gespeichert, und die Karte kommt nicht wieder; den Schalter in den
Einstellungen zu ändern, beantwortet sie auch, und ihn dort einzuschalten ist eine eigene Wahl, also
folgen die Entitäten sofort. Mit eingeschaltetem Nutzungsbericht sagt der Bericht nur, wie die Frage
beantwortet wurde (`kept`, `off` oder noch nicht).

Solange sie an ist, kann nur ein Administrator ändern, wie PadSpan für das Haus eingerichtet ist:

- Geräte: sie zusammenführen, löschen, umbenennen und benennen;
- Kalibrierpunkte und das Kalibriermodell;
- den Aufbau des Hauses: Räume, Empfänger, Lichter, Beacons, Wände, Etagenhöhen und Kartendetails;
- die Signalanpassung der Empfänger, und Empfänger ausschalten oder als verloren markieren;
- Follow-Hinweise, zur Ortung hinzugefügte Handys und Find-My-Verknüpfungen;
- den Verlauf löschen, verlorene Objekte vergessen und das Lernen aussetzen;
- Änderungen in Live Aboard, das Teilen in seine Bibliothek und seinen Fotoleser;
- das Protokoll von PadSpan;
- Einstellungen, die für das ganze Haus gelten (die Update-Prüfung, die Positionierung und der
  Rest), und Anzeigeeinstellungen, die jeden Bildschirm ändern (den Ruhigen Modus, den Atlas als
  Übersicht, das Layout des Atlas und sein Showcase-Design).

Wer kein Administrator ist, bekommt außerdem von jedem Bildschirm von PadSpan nur das, was dieser
Bildschirm ihm zeigen darf: wo Personen und Dinge sind (den Raum, die Etage, die Stelle auf der
Karte), Namen, Zustände und Anzahlen. PadSpan führt für jeden Bildschirm eine Liste dessen, was er
senden darf, und lässt alles andere weg, sodass etwas, das PadSpan später dazubekommt, verborgen
bleibt, bis es auf eine Liste kommt. Weg bleiben damit Signalstärken, Messwerte und Entfernungen je
Empfänger (wie auch immer sie heißen), rohe Funksignale, iBeacon-UUIDs, Handy-Schlüssel, die eigene
Signalanpassung jedes Empfängers und wohin Alarme gehen. Ihre Follow-Hinweise können sie nur lesen: Sie
sehen bei jedem Hinweis seine Ereignisse und Räume und an wie viele Ziele er geht, mit „Ein Administrator
legt fest, wohin er geht“, aber nie eine E-Mail-Adresse, ein Handy oder ein anderes Benachrichtigungsziel,
und sie können keinen Test schicken. Ein Gerät erscheint statt mit seiner
Adresse mit einem Code: `HIDDEN-` (`hidden-` bei einem Handy-Schlüssel oder einer iBeacon-UUID) und
einem Code, überall derselbe, auch nach einem Neustart, den sein Bildschirm zurückschickt, wenn er
dem Gerät folgt oder es auswählt. Die Bildschirme, die rohe Signale auflisten, sagen, dass sie einem
Administrator vorbehalten sind.

Die Entitäten, die PadSpan in Home Assistant anlegt, folgen dem Schalter auch, sobald die Wahl des
Hauses notiert ist (oben). Home Assistant zeigt die
Attribute einer Entität allen, die angemeldet sind, und jeder Automation und jedem Dashboard; solange
er an ist, fehlen sie deshalb für alle, auch für einen Administrator: die Signalstärke (`rssi`), die
Sendeleistung, die Empfänger, die ein Gerät hören, und der Messwert jedes einzelnen, seine
Bluetooth-Adressen, seine PadSpan-ID, UUID, Major und Minor eines iBeacons, und in **Warum dieser Raum**
die Messwerte hinter dem Schritt, der den Raum gewählt hat. Ein Administrator sieht das alles weiterhin
in PadSpan. Jede Entität behält ihren Zustand (den Raum oder die Entfernung zum Empfänger, der sie am
besten hört) und ihre übrigen Attribute; [Kapitel 14](14-home-assistant-reference.md#entitäten) sagt, welche, Attribut für Attribut.
Ein Entfernungssensor für einen einzelnen Empfänger zeigt `unavailable`: Sein Zustand ist der Messwert
dieses einen Empfängers, in Meter umgerechnet, das Signal ließe sich also aus ihm zurückrechnen. Es
wirkt sofort, ohne Neustart. Eine Automation, die eines der weggelassenen Attribute liest oder einen
Entfernungssensor für einen einzelnen Empfänger, bekommt dafür nichts, solange der Schalter an ist.

Einiges bleibt in Home Assistant selbst, wie es ist, und alle, die angemeldet sind, sehen es weiterhin:

- Die eindeutigen IDs der Entitäten und die Kennungen der Geräte, ob der Schalter an ist oder aus.
  Ein Handy, das über seinen privaten Schlüssel (seinen IRK) hinzugefügt wurde, steht darin mit seiner
  PadSpan-ID, nie mit dem Schlüssel; ältere Versionen nahmen den Schlüssel, und der erste Start nach
  dem Update benennt diese um ([Kapitel 3](03-install-update-uninstall.md#zurück-zu-einer-älteren-version)
  sagt, was der Weg zurück zu einer älteren Version bewirkt). Die UUID eines iBeacons und eine
  Bluetooth-Adresse bleiben darin, wie sie waren: Das Gerät sendet sie offen aus.
- Die Geräteliste behält die Bluetooth-Adresse und die PadSpan-ID (als Seriennummer) eines
  PadSpan-Geräts.
- Ein Entfernungssensor für einen einzelnen Empfänger ist nach diesem Empfänger benannt, oft nach
  seiner Adresse (`sensor.keys_distance_c4_7c_8d_6a_12_34`).
- Ein Gerät, dem du folgst und das keinen eigenen Namen hat, wird nach seiner Adresse benannt, und
  nach ihr heißen dann seine Entitäten.
- Was der Verlauf von Home Assistant schon aufgezeichnet hat, bleibt dort, bis es gelöscht wird (nach
  10 Tagen, wenn nichts anderes eingestellt ist).

Zwei Optionen, die standardmäßig aus sind, liegen ebenfalls außerhalb des Schalters: Eingeschaltet
sendet **MQTT-Veröffentlichung** weiterhin Signalstärke und Entfernung jedes Geräts, und
**Tag-Ereignisse bei Raumwechsel** bilden die ID jedes Tags aus dem Schlüssel des Geräts, und so
zeigt die Tags-Liste von Home Assistant diesen Schlüssel allen, die angemeldet sind, auch den
privaten Schlüssel (IRK) eines Handys.

Haushaltsmitglieder können weiter alles andere wie oben ansehen und nutzen und einem Empfänger seinen Raum
geben (**Raum festlegen** auf der Karte **Wer ist wo** der Übersicht, oder **Zuweisen** unter
**Bluetooth-Funkempfänger**), was mit Absicht für alle offen bleibt. Versuchen sie etwas von der
Liste, sagt PadSpan **„Solange die erweiterte Sicherheit an ist, kann das nur ein Admin ändern“**.
Ist sie an, sieht nur ein Administrator **Verfolgen** neben einem Handy in **Wer ist wo**.

Später kommen vielleicht weitere Schutzmaßnahmen an denselben Schalter; die Karte dazu in den
Einstellungen listet immer, was er heute abdeckt.

## Ein Wandbildschirm oder ein gemeinsames Tablet

Ein Bildschirm im Flur oder in der Küche ist bei Home Assistant als irgendjemand angemeldet. Gib ihm
einen eigenen Home-Assistant-Benutzer, der **kein** Administrator ist, und schalte die erweiterte
Sicherheit ein. Dann kann jeder, der vorbeikommt, die Lichter nutzen und auf die Karte schauen, aber
nicht ändern, wie PadSpan eingerichtet ist, kein Backup anlegen und PadSpan nicht zurücksetzen.
Blende auch den Knopf für den Notbeleuchtungstest aus, wenn ihn nicht jeder drücken soll
([Kapitel 15](15-the-atlas.md#test-der-notbeleuchtung)). Den Bildschirm einrichten:
[Kapitel 18](18-wall-screens-and-kiosks.md).

## Was PadSpan sonst tut, um sicher zu bleiben

- Namen von Geräten, Empfängern, Räumen und Benutzern zeigt das Panel immer als reinen Text, damit
  ein Gerät, das wie ein Stück Code heißt, darin nicht ausgeführt werden kann.
- Hochgeladene und importierte Karten sind in der Größe begrenzt, und der Grundriss-Import lehnt
  unsichere Dateien ab.
- Follow-Hinweise und der Knopf Test schicken nur an Benachrichtigungsziele, und der Test schickt im
  Namen der Person, die ihn gedrückt hat.
- Handy-Schlüssel (IRKs) bleiben in deinem Home Assistant und verlassen es nie. Der Lizenzschlüssel
  geht nie mit den Einstellungen an den Browser.
- Einen Handy-Schlüssel sehen nur Administratoren, ob „Erweiterte Sicherheit“ an ist oder nicht. Wer kein
  Administrator ist, sieht an seiner Stelle `irk:hidden-` und 12 Zeichen, jedes Mal dieselben, und PadSpan
  verwandelt sie wieder in den Schlüssel, wenn der Bildschirm sie dort zurückschickt, wo ein Gerät genannt wird
  (**Folgen**, eine gespeicherte Liste), damit beim Speichern kein Schlüssel verloren geht. In einem Namen, einer
  Bezeichnung oder einer Nachricht bleiben sie, wie sie sind, und einen Handy-Schlüssel, den jemand ohne
  Administratorrechte dort eintippt, lehnt PadSpan ab. Auch in den Attributen einer PadSpan-Entität und in einer
  Tag-ID, die PadSpan schickt, steht kein Handy-Schlüssel.

**Ein Sicherheitsproblem gefunden?** Öffne kein öffentliches Issue: Melde es vertraulich, wie
[SECURITY.md](../../../SECURITY.md) es beschreibt, über die Security Advisories von GitHub oder per
E-Mail.
