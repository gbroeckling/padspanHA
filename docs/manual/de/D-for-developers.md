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

## Die PadSpan-App fürs iPhone

Die App (eine native SwiftUI-App, bei Home Assistant angemeldet) spricht über den WebSocket von Home Assistant mit
PadSpan. Ihre Befehle sind nur für Administratoren, wie ein Raumscan.

- **Die Atlas-Seite für die App ist `/padspan-app`.** `panel.py` registriert sie bei jedem Start, ohne Eintrag in
  der Seitenleiste, in jeder Stufe und ob die Atlas-Seite an ist oder nicht. Die Suche von Home Assistant listet
  jedes Panel, dort erscheint sie also als `padspan-app`. Es ist der Atlas (`lights_panel.js`, dessen
  Panel-Konfiguration `app` sagt): nur das Haus, bildschirmfüllend (das Layout und die eingepasste Karte der Wand,
  eine Zeichnung), jedes Bedienelement für den Finger immer sichtbar, nichts, das von der Seite wegführt, und
  sonst das Verhalten eines Handys: Die Seite trägt `data-app` neben `data-wall`, und nichts, was eine Wand tut,
  weil sie eine Wand ist, geschieht dort (kein Ausblenden der Bedienelemente, kein Wake Lock, kein nächtliches
  Abdunkeln, kein Verschieben gegen Einbrennen, keine Stockwerke im Wechsel; Live Aboard rahmt ein, behält eine
  gedrehte Ansicht und öffnet seine Karten wie auf einem Handy; das Blatt eines Raums hat Handygröße). Die offenen
  Bildschirme in den Einstellungen nennen sie die der App, und der Bericht zählt für sie keine Wand. Ein älteres
  PadSpan hat diese Seite nicht: Dann nimmt die App `/padspan-lights?kiosk=1`, danach `/padspan-ha`.
- **Die eigene Welt eines Raumscans.** `padspan_ha/maps_scan_create` beantwortet einen RoomPlan-Scan mit `arkit`:
  `frame` (`"arkit_world"`), `map_id`, `floor_id`, `placed` (`"upload"`, `"hand"`, sobald er von Hand
  ausgerichtet wurde, oder `false`, wenn er nicht zwischen den Räumen platziert ist), `floor_y_m` (der Boden des
  Scans in der Welt der Sitzung), `turn_rad`, `shift_m`, `size_m`, `to_house: {a, b}` und `reference_origins`.
  Eine Pose (X, Y, Z) der AR-Sitzung, die den Scan gemacht hat, landet auf diesem Stockwerk bei
  `[x_m, y_m] = a · [X, Z] + b`, ihre Höhe über dem Boden ist `Y − floor_y_m`. RoomPlan schreibt die Flächen des
  Scans im Weltkoordinatensystem dieser Sitzung, in dem ARKit auch die Posen der Kamera angibt;
  `referenceOriginTransform` aus dem Export bleibt in `reference_origins` und wird nie angewandt
  (`roomplan_import.py` sagt, warum). `a` und `b` stammen aus derselben Kette, die jeder Punkt des Scans
  durchläuft (`scan_history.arkit`), so wie der Plan in diesem Moment platziert ist: Wird der Plan neu
  ausgerichtet, ändern sie sich. `padspan_ha/scan_arkit {map_id}` antwortet mit `{ok, arkit}`, demselben Block,
  wie die Platzierung jetzt steht, damit die AR-Ansicht ihn neu lesen kann; es schreibt nichts. Abgelehnt:
  `no_scan_world`.
- **Die Handys, mit denen die App gehen kann, und ihre Markierungen:** `padspan_ha/live_snapshot {slim: true}`
  gibt die schlanke Kopie, wann immer sie gefragt wird (die Handys und alles Platzierte, ohne unbekannte
  Bluetooth-Adressen und rohe Advertisements); die Panels fragen nur bei eingeschaltetem „Für viele Bildschirme
  optimieren“ danach. Ein Handy, das an seiner Bluetooth-Identität erkannt wird, ist ein Objekt der Art
  `private_ble` mit seiner `padspan_id`.
- **Wer verfolgt wird und wer was trägt, nach PadSpan-ID:** Jedes Objekt in `live_snapshot` (voll oder schlank) hat
  `followed: true`, wenn `settings.followed_addrs` es nennt (nach seinem Schlüssel, seiner Adresse, seiner
  kanonischen ID oder seiner Entitäts-ID, Groß- und Kleinschreibung gleich; sonst fehlt das Feld), und
  `carried_by: ["person.…", …]`, die Personen, deren `settings.atlas_3d_carries` seinen Schlüssel oder seine
  kanonische ID nennt, nach ID geordnet (das Feld fehlt, wenn niemand es trägt). Richte dich nach diesen Feldern und
  der `padspan_id` des Objekts, nicht nach den Schlüsseln in den Einstellungen: Der Bluetooth-Schlüssel eines Handys
  geht nur an Administratoren (die Handy-Schlüssel-Regel in `ws_common`, ob „Erweiterte Sicherheit“ an ist oder
  nicht), und alle anderen bekommen jeden Schlüssel, in den Einstellungen und überall sonst, als Platzhalter
  (`irk:hidden-` und 12 Hex-Ziffern), den PadSpan wieder in den Schlüssel verwandelt, wenn er zurückkommt.
- **Gehen für echte Positionen** (`lidar_walk.py`):
  - `padspan_ha/walk_start {map_id, device_id}`: die Karte eines platzierten Scans und das Handy: `device_id` ist
    die `padspan_id`, die der Live-Snapshot ihm gibt (`ps_` und 12 Hex-Zeichen), so schickt die App nie einen
    Schlüssel; eine Adresse, die das Handy gerade benutzt, wird auch genommen. Ab dann werden seine Pakete live
    aufgezeichnet, auf jeder Adresse, die es benutzt. Antwortet mit `walk_id`, `map_id`, `floor_id`, `poll_s`,
    `silent_s`, `hold_s`, `max_s`, `addresses`, `sampler`, `floor_band_m` und `arkit` (der Block oben).
    Abgelehnt: `no_scan_world`, `not_placed`, `line_up_here` (sein Grundriss wurde seit dem Platzieren auf ein anderes
    Stockwerk verschoben: erst dort ausrichten), `unknown_device`, `busy`, `stopping`.
  - `padspan_ha/walk_pose {walk_id, t, x, y, z, yaw}`: eine Pose, `t` auf der Uhr des Handys in Unix-Sekunden,
    `x y z` in der Welt der Sitzung in Metern, `yaw` in Radiant um +Y. Antwortet mit `poses`. Schick sie, sobald
    sie aufgenommen sind: Der Unterschied der Uhren wird daraus genommen, wann sie ankommen. Solange das Tracking
    von ARKit eingeschränkt ist, schick stattdessen `{walk_id, t, lost: true}`, ohne Ort: Es sagt, dass die App
    da ist, und wird nie platziert oder gespeichert. Abgelehnt: `not_found`, `ended`, `saved`, `stopping`,
    `too_long`, `invalid_format` (kein Ort und kein `lost`).
  - `padspan_ha/walk_stop {walk_id}`: antwortet mit `saved`, `rooms`, `points` (je `x_m`, `y_m`, `room`,
    `device_height_m`, `receivers`), `skipped` und `why` (`poses_below_floor`, `poses_above_floor`,
    `poses_floor_unknown`, `readings_without_pose`, `readings_off_floor`, `spots_too_few_readings`), `poses`,
    `readings`, `receivers`,
    `cadence_s`, `carry_m`, `clock_offset_s`, `floor_id`, `floor_band_m`, `backup_id` und `heldout_seq` (der
    zurückhaltende Test noch einmal gelaufen; die Punkte eines Gangs sind auch Testpunkte, sein Ergebnis steht
    also für sich, nicht als Vorher und Nachher). Vom selben Benutzer noch einmal gefragt, dieselbe Antwort mit
    `again`. Abgelehnt, bevor etwas geschrieben wird, und der Gang bleibt für einen weiteren Stopp: `no_scan_world`,
    `not_placed`, `line_up_here`, `not_ready`, `backup_failed`. Außerdem abgelehnt: `stopping`, `ended`, `not_found`.
  - Das Stockwerk einer Pose richtet sich nach den Füßen: Die Tragehöhe des Gangs (`carry_m`) wird dort gemessen,
    wo das Handy auf keinem anderen Stockwerk sein kann, im Raum des Scans, so hoch über seinem Boden, wie eine Hand
    ein Handy beim Gehen hält (0,9 bis 2,1 m), und unter seiner Oberkante (der Oberkante seiner Wände oder einem
    darüber gezeichneten Stockwerk, etwa einer Galerie), nie dort, wo der Gang beginnt: Das kann ein anderes
    Stockwerk oder die Treppe sein. Eine Pose ist nicht auf dem Stockwerk des Scans, wo ihre Füße der Gehfläche eines
    anderen Stockwerks näher sind (die Stockwerkshöhen des Hauses und die Anhebung jedes Raums; ein Geschoss in der
    Höhe der Wände des Scans, wo kein Stockwerk gezeichnet ist). `floor_band_m` ist dieser Bereich für die Füße im
    Raum des Scans. Ein Gang, der nie im Raum des Scans war, hat keine gemessene Tragehöhe (`carry_m` ist null): Eine
    Pose zählt dann nur dort als auf dem Stockwerk des Scans, wo sie es bei 0,9 m wie bei 2,1 m Tragehöhe wäre, und
    `poses_floor_unknown` zählt den Rest. `device_height_m` gilt über dem Boden des Raums, in dem der Punkt liegt.
  - Nur `walk_stop` speichert. Kommt von der App `silent_s` lang nichts (65 s: die längste Wartezeit der App auf
    eine Antwort und auf eine neue Verbindung), pausiert die Aufzeichnung, behält, was sie gehört hat, und läuft
    mit der nächsten Pose oder dem nächsten `lost` weiter. Ein Gang bleibt für seinen Stopp bis `hold_s` (eine
    Stunde) nach dem letzten Wort der App; dann endet er, und nichts wird gespeichert, ebenso der Gang eines
    Handys, für das ein neuer begonnen wird. Er zeichnet höchstens eine Stunde lang auf (`max_s`); danach wird
    jede Pose mit `too_long` abgelehnt, und der Gang wartet auf seinen Stopp. `ended` sagt bei einem beendeten
    Gang, warum.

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

Ein irk-capture-ESP32 in Home Assistant ist ebenfalls ein Schlüsselleser. `padspan_ha/key_reader_state`
führt jeden unter `boards` (`board_id`, sein Name, der Name, unter dem er sendet, als `ble_name`,
`online`, `status`, `profile`, `advertising`, `preparing`, `offline_since`, `problem`, `result`). Für das
wartende Board hält `result`, was beim letzten Handy herauskam, `{kind, at, ble_name}`: `captured`,
`no_irk`, `failed` oder `reconnected` (ein früher gekoppeltes Handy kam zurück: kein neuer Schlüssel,
nichts gedrückt), wann, und den Namen, den das Handy sah. Es bleibt bis zum nächsten Handy, das sich
verbindet, zum nächsten Warten oder zu Disarm, damit ein kurzer Status zwischen zwei Abfragen nicht
verloren geht.
`padspan_ha/key_reader_arm` mit einer `board_id` macht dieses Board im Hintergrund bereit: sein BLE
Profile auf Heart Sensor (es startet neu; `status` sagt `restarting`, und `online` bleibt true, bis es
zurück ist oder 90 Sekunden ohne es vergehen), sein Advertising an, falls es aus war, und Refresh BLE
Identity gedrückt. Solange PadSpan wartet, beobachtet es den Status des Boards und
bietet den Schlüssel seines IRK-Sensors an, wenn der Status `captured` sagt (bei Firmware ohne
Status-Entität jeden Schlüssel, den der IRK-Sensor zeigt), so wie es `irk_offer` tut, löst `state: no_irk`
mit der `board_id` aus, wenn ein Handy gekoppelt hat, ohne seinen Schlüssel zu teilen, und drückt nach
jedem Handy Refresh BLE Identity (und schaltet das Advertising wieder an, falls es aus ging); das Board bleibt `preparing`, bis es seinen neuen Namen zeigt
(höchstens 10 Sekunden). Jedes Angebot nennt in `key_reader_state` und im Ereignis seine `source`
(`irk_capture`, `pasted` oder `iphone_reader`) und, wenn es von einem Board kommt, dessen `board_id`. Disarm, das Ende der Minuten, das Entladen von PadSpan oder das Beenden
von Home Assistant stellen zurück, was es geändert hat, sobald das Board wieder da ist: sein Profil
(noch ein Neustart, als `restarting` und online geführt wie oben), dann sein Advertising. Das Profil wird
nur zurückgestellt, solange das Board noch Heart Sensor zeigt: Ein Board mit einem anderen Profil hat sein
eigenes, schon zurückgestellt oder seitdem vom Besitzer gewählt, und behält es; ein Advertising, das PadSpan
eingeschaltet hat, geht trotzdem wieder aus. Ein Aufruf an
eine nicht verfügbare Entität gilt nicht als erledigt. Wird das Board bereitgemacht, während sein
Zurückstellen noch läuft, übernimmt das neue Warten es: nie als offline abgelehnt, wartet es auf einen
Neustart, den das Zurückstellen begonnen hat, und übernimmt, was das Board vor PadSpans erster Änderung
hatte, sodass sein eigenes Ende genau das zurückstellt, außer das Board zeigt bis dahin ein anderes Profil
als Heart Sensor: Dann wird dieses zurückgestellt. Das Beenden von Home Assistant wartet in seiner ersten
Stufe, seinen Shutdown-Jobs (PadSpan fügt beim Start einen hinzu), vor `homeassistant_stop` auf das Zurückstellen: Das bereitgemachte Board wird
zurückgestellt, wenn sein Warten endet, auf ein schon laufendes Zurückstellen wird gewartet, und jedes
bekommt höchstens 15 Sekunden (Home Assistant gibt dieser Stufe 20). Nur dann meldet ESPHome ein Board,
das neu startet, noch als nicht verfügbar, sodass das Zurückstellen sieht, wann es zurück ist, und nach
dem Profil sein Advertising ausschaltet; ab `homeassistant_stop` meldet es nichts mehr als nicht
verfügbar und schließt seine Verbindungen erst ganz am Ende. Ein Board bereitzumachen, während Home
Assistant beendet wird, wird mit `stopping` abgelehnt. Ein Zurückstellen, das
scheitert, bleibt für dieses Board im Speicher, bis es erledigt ist: `key_reader_state` zeigt es als
`problem` `restore` des Boards, solange das Board noch zeigt, was es ändern würde, und es wird beim nächsten Warten mit dem Board oder bei einem Disarm, während
das Board da ist, noch einmal versucht (ein Neustart von Home Assistant vergisst es). Ein Board, das
offline ist, wird mit `board_offline` abgelehnt; ein Board ohne Status-Entität ist online, wenn irgendeine
seiner Entitäten es ist. Ein
eingefügter Schlüssel von überall, auch alles aus dem Passwortfeld des Schlüsselbund-Eintrags des
Macs, wird mit `padspan_ha/irk_offer_text` angeboten, ohne zu warten.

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
