# Anhang D. Für Entwickler

[Inhalt](README.md)

Wie PadSpan aufgebaut ist, welche Regeln sein Code einhält, und jeder WebSocket-Befehl, den es
registriert. Zum Mitmachen: der Abschnitt [Development](../../../README.md#development) im README.
Die längeren Design-Notizen liegen in `docs/` und sind in jedem Teil verlinkt.

## So ist es aufgebaut

PadSpan HA ist eine einzige Custom Integration für Home Assistant, `custom_components/padspan_ha/`:

- **Das Backend** (Python): liest die Bluetooth-Daten von Home Assistant, ESPresense und Tasmota über
  MQTT und die Registries für Bereiche, Etagen, Geräte und Entitäten; ermittelt bei jeder Abfrage
  Räume und Positionen (`presence_coordinator.py`); hält seine Daten in den Stores
  `.storage/padspan_ha.*`; legt die Entitäten in `sensor.py`, `binary_sensor.py`, `device_tracker.py`
  und `light.py` an; und antwortet dem Panel über den WebSocket von Home Assistant.
- **Das Panel** (schlichte JavaScript-Module, ohne Build-Schritt): `www/padspan-ha/`, mit `panel.js`
  als Hülle und einem Modul pro Bildschirm unter `views/`. Der Atlas in der Seitenleiste ist
  `lights_panel.js`.
- **PadSpan Bright** entsteht aus demselben Quellcode (`scripts/bright_build.py`), ohne die
  Anwesenheitserkennung.

Eine Abfrage, kurz: Bluetooth-Messwerte von jedem Empfänger → Glättung über die Zeit, pro Gerät →
eine Abstimmung über den Raum und, mit drei oder mehr platzierten Empfängern, eine Position auf dem
Grundriss in Metern → die Entitäten und das Live-Bild, das jedes offene Panel abfragt.

## Das Fabric

**Das metrische Fabric ist die Wahrheit.** Raumformen, Positionen der Empfänger, Signalwände,
Beacon-Pins und Positionen der Lichter liegen in **Metern** im FabricStore
(`.storage/padspan_ha.fabric`). Ein Grundrissbild dient dazu, ein Gebäude einmal nachzuzeichnen, und
danach zum Ansehen. Kein laufender Code darf eine Position ableiten aus einem Bild, seiner
Pixelgröße, dem 0–1-Bruchteilraum einer Karte, einer Karten-ID oder einer Transformation pro Bild.
`tests/test_photo_divorce.py` sichert das ab; drei Dateien bleiben in Quarantäne (`calibration.js`,
`traceback.js`, `radio_map.js`), und der Wächter schlägt fehl, wenn diese Liste in die eine oder
andere Richtung veraltet.

| Store | Datei | Zuständig für |
|---|---|---|
| FabricStore | `padspan_ha.fabric` | Raumgeometrie, Positionen von Empfängern, Beacons und Lichtern, Signalwände (alles in Metern) |
| ModelStore | `padspan_ha.model` | Etagen, Raum-Metadaten, Nachbarschaft, Raum und Etage der Empfänger, Karten-Transformationen |
| MapsStore | `padspan_ha.maps` | Die Grundrissbilder und ihre Metadaten |

Jeder Schreibzugriff läuft über eine Methode des Stores (`ModelStore.async_remove_room`,
`FabricStore.async_remove_room` …), nie über den gespeicherten Blob: Ein Handler, der die Daten
direkt bearbeitet, verpasst alles, was seitdem ins Fabric gewandert ist. Die Höhe eines Empfängers
(`z_m`) wird von seiner eigenen Etage aus gemessen, nie absolut.
Mehr: [The mapping suite](../../03_MAPPING_SUITE.md).

## Cache-Busting

Home Assistant liefert die Dateien eines Custom Panels mit aggressivem Browser-Caching aus, deshalb
trägt die Adresse jeder Panel-Datei einen Stempel. Ein falscher Stempel sieht nicht nach Caching aus;
er sieht aus, als funktioniere dein Code nicht.

| Symbol | Wo | Bedeutung |
|---|---|---|
| `BUILD_VERSION` | `build_info.py` | Die Version, angezeigt in der Seitenleiste und in der Diagnose |
| `BUILD_ID` | `build_info.py` | Der Release-Stempel, neu geschrieben von `scripts/release.py` |
| `ASSET_ID` | `build_info.py` | `BUILD_ID` plus ein Digest der Frontend-Dateien: das, was die Adressen tragen |

`build_info._frontend_digest()` bildet einen Hash aus Pfad, Größe und Zeit jeder `.js`-, `.css`- und
`.html`-Datei unter `www/`; `panel.py` registriert das Panel mit `?v=<VERSION>&b=<ASSET_ID>`;
`panel.js` liest `b` aus seiner eigenen `import.meta.url` und nimmt es für jede View, die es
importiert. So fließt ein einziger Stempel von den Dateien auf der Platte bis in jede View, und er
ändert sich, sobald sich irgendeine Frontend-Datei ändert. Eine View importiert eine andere als
`` await import(`./x.js${new URL(import.meta.url).search}`) ``. Mehr:
[UI cache busting](../../06_UI_CACHE_BUSTING.md).

## RSSI-Aufzeichnung

Die Aufzeichnung hält fest, was die Positionsbestimmung tatsächlich als Eingabe bekam (den
vollständigen Messwert `{receiver: rssi}` pro verfolgtem Gerät und Abfrage), neben der Antwort, die
sie gab. So lässt sich derselbe Rundgang offline gegen geänderten Code noch einmal durchspielen und
der Unterschied als Zahl angeben. Ab Werk aus:
**Einstellungen → Funktionen → RSSI Vector Capture**, dann **Zustand → ⏺ Aufnehmen**,
**Raum markieren** in jedem Raum, **⏹ Stopp** und **.jsonl exportieren**.

- Aufgezeichnet werden nur benannte Geräte und solche, denen du folgst.
- Eine Sitzung stoppt von selbst nach ihrer Dauer (1 bis 60 Minuten), bei 25 MB oder wenn die
  Integration entladen wird.
- `tests/test_capture_replay.py` hat `load_capture()` und `replay()`: eine Golden-Regression (der
  nachgespielte Raum gleicht dem aufgezeichneten) und eine Genauigkeitsbewertung gegen die Räume, die
  du markiert hast.
- Die Werkzeuge des Genauigkeits-Benchmarks lesen dieselben Dateien: [Anhang C](C-accuracy-benchmark.md).

Mehr: [RSSI vector capture](../../08_RSSI_VECTOR_CAPTURE.md).

## Hart erkämpfte Regeln

Jede kam aus einem echten Fehler; den vollen Text mit der Geschichte dazu findest du in
[Hard-won rules](../../09_HARD_WON_RULES.md).

1. Eine Frontend-Änderung, die du nicht sehen kannst, ist keine Frontend-Änderung.
2. `node --check` führt den Code nicht aus.
3. Sieh es dir gerendert an.
4. Das Fabric ist die Wahrheit, und jeder Schreibzugriff läuft über seinen Store.
5. Ein Sidecar, das nichts füllt, ist schlimmer als gar kein Sidecar.
6. Ein Unterschied zwischen Indizes, der etwas bedeutet, muss auch so berechnet werden.
7. Wächter, die ihre Ziele von Hand auflisten, veralten.
8. Eine Fixture, die nicht fehlschlagen kann, ist schlimmer als gar keine Fixture.
9. Zeichne auf, was die Pipeline benutzt hat, nicht was sie herausgegeben hat.
10. Teste es an dem Ort, an dem es laufen wird.
11. Deployen, neu starten und den Knopf drücken.
12. Zwei Views, die dasselbe zeichnen, müssen sich einen Vertrag teilen, keine Vermutung.
13. Wenn etwas „nicht mehr funktioniert“, prüf, was es noch liest.

## Im Repository arbeiten

- Oft arbeiten mehrere Sitzungen gleichzeitig: jede in ihrem eigenen Worktree und Branch. Release
  Notes sind Dateien in `changelog.d/`, nie ein Abschnitt, der von Hand in `CHANGELOG.md` geschrieben
  wird. Releases laufen nur über `scripts/release.py`. Die Regeln stehen in der `CLAUDE.md` des
  Repositorys.
- Ein neuer Import eines Drittanbieters kommt im selben Commit in `requirements_test.txt`
  (`tests/test_requirements_declared.py`).
- Namen von Geräten, Empfängern und Räumen werden immer als Text gesetzt, nie als Markup
  (`tests/test_hostile_names.py`).
- PadSpan ändert nie von sich aus die Geräte oder Entitäten einer anderen Integration; ein Test
  schlägt fehl, wenn neuer Code das versucht.
- Die Referenztabellen des Handbuchs (Kapitel 12, 14, 20 und die Tabelle unten) erzeugt
  `scripts/build_manual_reference.py`, und `tests/test_manual_reference.py` hält sie fest. Schlägt
  dieser Test fehl, führ das Skript aus und committe, was es geschrieben hat.

## Der iPhone-Schlüsselleser

Ein freies iPhone kann den Schlüssel des Telefons eines Besuchers lesen, wie es der IRK-Capture-ESP32
tut: Das iPhone des Besuchers koppelt sich mit ihm, und ein Mac daneben liest den Schlüssel aus dem
Bluetooth-Protokoll des lesenden iPhones und bietet ihn PadSpan an. Die Befehle stehen in
`ws_key_reader.py`, jeder nur für Administratoren:

1. Der Dienst des Macs meldet sich jede Minute mit `padspan_ha/key_reader_hello` (sein Name, seine
   Version, ob das Bluetooth-Protokollprofil des Lesers an ist und wann es endet). Ein Leser, der sich
   in den letzten 3 Minuten gemeldet hat, steht in `padspan_ha/key_reader_state`.
2. Der Besitzer drückt **Add a phone**: `padspan_ha/key_reader_arm` (1 bis 30 Minuten, ohne Angabe 10).
   PadSpan löst das Ereignis `padspan_key_reader` mit `state: armed` und `until` aus
   ([Kapitel 14](14-home-assistant-reference.md)); `padspan_ha/key_reader_disarm` oder das Ende der
   Minuten löst es mit `state: disarmed` aus. Der Dienst tippt die Kopplungsanfrage des Lesers nur an,
   solange PadSpan wartet.
3. Der Besucher koppelt; der Dienst schickt den Schlüssel mit `padspan_ha/irk_offer`. Er wird nur
   angenommen, solange PadSpan wartet, so gelesen, wie `padspan_ha/irk_validate` einen Schlüssel liest,
   und nur im Speicher gehalten: 30 Minuten, höchstens zehn Angebote (das älteste geht zuerst), derselbe
   Schlüssel noch einmal ist dasselbe Angebot. Das Ereignis sagt `state: offer` mit der `offer_id`.
4. Der Besitzer gibt ihm einen Namen und wählt die Person oder tippt eine neue ein:
   `padspan_ha/irk_offer_save` sichert zuerst PadSpans Einstellungen (den Schlüsselspeicher) und
   speichert ihn dann so, wie es die Schritte des Schlüssellesers im Panel tun (`ws_irk.add_key`,
   `ws_objects.set_label`, `ws_settings.add_carried`), verfolgt ihn, außer `follow` ist `false`. Einen
   Schlüssel, den PadSpan schon hat, legt es nicht noch einmal an: Er bekommt den neuen Namen und die
   Person (`already: true`). Mit `new_person_name` legt es die Person in Home Assistant an und gibt ihr
   PadSpans Tracker für den Schlüssel: sofort, wenn es ihn schon gibt (`tracker: "added"`), sonst
   sobald PadSpan ihn anlegt, wenn das Handy gehört wird (`"when_heard"`, auch über einen Neustart;
   es gilt das letzte Speichern des Schlüssels, und mit dem Entfernen des Schlüssels aus PadSpan entfällt es).
   Was nicht ging, steht in `could_not` (`name`, `person`, `carries`, `tracker`).
   `padspan_ha/irk_offer_discard` verwirft ein Angebot. Die Speichern-Schritte des Panels geben einen
   Schlüssel mit `padspan_ha/atlas_carries_add` seiner Person: ein Schlüssel mehr in der Liste, wie der
   Server sie hat.

Der Schlüssel steht in keiner Antwort, keinem Ereignis und keiner Logzeile: Ein Angebot geht über seine
`offer_id`, und der Schlüssel bleibt im Speicher, bis er in PadSpans eigenem Schlüsselspeicher ist oder
verworfen wird. Ein Neustart vergisst die Leser, die Angebote und das Warten. Ein Haus ohne Leser wartet
nie und bekommt nichts angeboten.

## WebSocket-Befehle

Jeder Befehl, den die Integration registriert, aus dem Code gelesen: jeder Handler mit
`@websocket_command`, den die Integration registriert. In der Spalte **Administrator** steht `always`
für einen Handler mit `require_admin` und `with Enhanced security` für einen, der einen
Administrator braucht, während die erweiterte Sicherheit an ist
([Kapitel 21](21-users-and-security.md)). Ein Handler kann außerdem in seinem Inneren Teile einer
Anfrage ablehnen. Das sind die eigenen Befehle des Panels, keine stabile öffentliche Schnittstelle:
Sie ändern sich zwischen Versionen. Für Automationen nimm die Entitäten, Dienste und Ereignisse aus
[Kapitel 14](14-home-assistant-reference.md). Mehr: [Websocket API](../../02_WEBSOCKET_API.md).

Die folgende Tabelle ist englisch: Sie entsteht direkt aus PadSpans Code.

<!-- english:websocket -->
