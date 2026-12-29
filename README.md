# Spotify AI DJ

Ein persönlicher Spotify-Controller mit Backend auf einem Linux-Server (NUC)
und Windows-Client für Hotkeys und Spracheingabe. Der „Standard“-Mix basiert
auf deinem Spotify-Hörverhalten; spontane Musikwünsche gehen per Text oder Sprache.

Der DJ steuert ein Spotify-Gerät und streamt selbst keine Musik. Eine Integration
des offiziellen Spotify AI DJ ist nicht enthalten. Das Dashboard bleibt auf dem
Server unter `127.0.0.1:5001`; der Windows-SSH-Tunnel macht es unter
**http://127.0.0.1:5002/** erreichbar. Privater Handy-Zugriff funktioniert über
Tailscale Serve; das Dashboard wird nicht öffentlich im Internet bereitgestellt.

## Schnellstart für eine vorhandene Installation

- Der NUC startet den eingerichteten Dienst `spotify-dj` beim Hochfahren.
- Bei der Windows-Anmeldung startet die konfigurierte Aufgabe den gemeinsamen
  Client `start_desktop_hidden.vbs`: Tunnel, Hotkeys und Voice ohne Konsolenfenster.
- Dashboard öffnen, „Standard“ wählen oder einen Musikwunsch eingeben.
- **Quit DJ** / **F13 + 5** beendet den Server-DJ. Die Windows-Bedienung bleibt bereit.
- Mit `DJ_KEEP_DASHBOARD=1` in der NUC-`.env` bleibt das Dashboard nach Quit erreichbar.
  Der Button wechselt zu **Start DJ**; auch **F13 + 6** startet den DJ wieder.
  Der Hotkey kann zusätzlich den Dienst starten, wenn dieser komplett beendet wurde
  und der unten beschriebene Dienststart eingerichtet ist.
- Zum Neustart des laufenden Dienstes: `sudo systemctl restart spotify-dj`.

Das Schließen des Browsers oder einer normalen SSH-Shell beendet den Dienst nicht.
Spotify kann nach Quit weiterspielen. Die alten separaten Windows-Launcher,
Terminal-Chat- und Linux-Hotkey-Skripte wurden entfernt. Das Backend lässt sich
für Diagnosezwecke weiterhin direkt mit `.venv/bin/python src/dj_server.py`
ausführen, nachdem der Dienst gestoppt wurde.

## Modi und Bedienung

| Taste / Dashboard | Funktion |
|---|---|
| F13 + 1 / Standard | Persönlicher Mix aus Spotify-Hörverlauf und Top-Songs; ersetzt Global |
| F13 + 2 / Skip | Nächster DJ-Song |
| F13 + 3 / Ban Artist | Aktuellen DJ-Künstler dauerhaft sperren; unabhängig von seiner Herkunft |
| F13 + 4 / Ban Track | Aktuellen Track dauerhaft sperren |
| F13 + 5 / Quit DJ | DJ stoppen; mit `DJ_KEEP_DASHBOARD=1` bleibt das Dashboard für Start DJ erreichbar |
| F13 + 6 | Beendeten NUC-DJ starten; keine Musikauswahl |
| F13 + V | Sprachaufnahme starten/stoppen; Voice ist im Windows-Client enthalten |

Das AHK-Skript enthält `RControl::F13`. Alternativ kann rechte Strg über die
Tastatursoftware auf F13 abgebildet werden. AHK verarbeitet die Ziffern-Hotkeys;
der Voice-Client verarbeitet F13 + V selbst. F13 + 7 bis 9 sind nicht belegt.
Musikwünsche werden ohne zusätzlichen Modusknopf direkt eingegeben oder gesprochen.

Das Dashboard zeigt Künstler, Titel, Modus, Status und eine Fortschrittsleiste.
Die einklappbare **Lyrics**-Anzeige über dem DJ-Log zeigt die vorherige, aktuelle
und nächste Textzeile; die aktuelle Zeile ist grün hervorgehoben. Sie funktioniert
auch auf dem Handy und folgt Pause, Fortsetzen und Positionssprüngen anhand der
vorhandenen Spotify-Wiedergabedaten. Ohne aktuelle Wiedergabedaten wird die Anzeige
ausgeblendet, damit keine falsche Zeile weiterläuft. Die Genauigkeit hängt von den
Zeitstempeln der Quelle und den Spotify-Positionsmeldungen ab.

Die Lyrics stammen von [LRCLIB](https://lrclib.net/docs). Der NUC übermittelt dafür
Titel, Hauptkünstler, Album und Dauer; keine Audiodaten oder Zugangsdaten. Die
Anbindung erzeugt keine KI-Anfragen. Nicht jeder Song hat synchronisierte Lyrics;
Instrumentals, fehlende Zeitstempel und vorübergehende Fehler werden ausdrücklich
angezeigt. Texte ohne Zeitstempel werden nicht automatisch zeitlich geschätzt.
Anfragen laufen im Dashboard-Server, unabhängig von der DJ-Steuerung, mit acht
Sekunden Timeout, gemeinsamem begrenztem Speicher-Cache (128 Songs, bis zu sechs
Stunden) und Fehler-Wartezeiten. Es werden keine Lyrics-Dateien dauerhaft gespeichert.

Die Leiste dient nur zur Anzeige, nicht zum Spulen. Logs trennen unter anderem
neue Songs, Moduswechsel und AI-Anfragen; interne Playback-Telemetrie wird nicht
als Konsolentext ausgegeben.
Die Übersicht hebt Songs grün, Abschnitte violett, vorbereitete Abschnitte blau,
Warnungen gelb und Fehler rot hervor. Songs erhalten eine eigene hervorgehobene
Zeile. Künstlersuchen, doppelte Startmeldungen und technische Übergangsdetails
sind standardmäßig ausgeblendet; „Details anzeigen“ blendet die im Logpuffer
vorhandenen Originalmeldungen wieder ein. Rate-Limits, fehlgeschlagene Starts
und Freigaben der DJ-Steuerung bleiben in der Übersicht sichtbar.

## KI-Kosten im Dashboard

Die Oberfläche ist auf Englisch; DJ-Meldungen im Log bleiben auf Deutsch.
Ein eingebettetes SVG-Tab-Icon funktioniert auch auf localhost, ohne externe
Bildanfrage.

Die dezente Leiste unten zeigt **Session** und **Overall**. Über **Look** oben
rechts lässt sich ein eigenes Hintergrundbild wählen (JPG, PNG oder WebP bis
2 MB). Es wird abgedunkelt dargestellt und nur im jeweiligen Browser gespeichert,
nicht auf den Server hochgeladen. **Reset background** entfernt das Bild wieder.

Die Kostenleiste zeigt berechnete **USD-Beträge** für die laufende DJ-Session
und insgesamt seit Aktivierung der Erfassung bzw. der letzten Guthaben-Eingabe.
Alle drei Anzeigen (**Session**, **Overall**, **Balance ≈**) verwenden zwei
Nachkommastellen; intern werden kleine Beträge ohne diese Rundung aufsummiert.
Die Session beginnt beim DJ-Start;
der Gesamtbetrag bleibt in `data/ai_costs.json` erhalten. Frühere Aufrufe vor
Einführung dieser Funktion können nicht nachträglich erfasst werden.

Über **Set balance** lässt sich der aktuelle Anthropic-Kontostand in USD eingeben
(Punkt oder Komma, maximal zwei Nachkommastellen). **Save & reset**
setzt Session und Overall sichtbar auf null. Die bisherigen Kostendaten bleiben
erhalten; der Ausgangswert wird separat in `data/ai_balance.json` gespeichert.
Das geschätzte Restguthaben sinkt mit den danach erfassten Kosten und bleibt
über Neustarts erhalten. Ohne neue Eingabe gilt der bisherige Ausgangswert.
Aufladungen und Kosten anderer Anwendungen erfordern einen neuen manuellen
Abgleich. Ohne Guthaben-Eingabe steht bei Rest ein Strich. Fehlende
Verbrauchsdaten werden weiterhin als unvollständig markiert. Beide lokalen
Kostendateien sind von Git ausgeschlossen.

Die Rechnung verwendet die von Anthropic zurückgegebenen Verbrauchsdaten und
die [offiziellen Standardpreise](https://platform.claude.com/docs/en/about-claude/pricing)
für Claude Sonnet 4.6 (geprüft am 24.11.2026): $3 pro Million Input-Token,
$15 pro Million Output-Token; Cache-Schreiben $3,75/5 Minuten bzw. $6/1 Stunde,
Cache-Lesen $0,30 pro Million Token. Cache-Token werden separat berechnet.
Im Dashboard stehen Geldbeträge statt Tokenzahlen. Die Preistabelle ist fest
im Code hinterlegt und muss bei Preisänderungen aktualisiert werden.

Auch später verworfene oder abgeschnittene Modellantworten werden mitgerechnet,
ebenso bereits empfangene Antworten eines inzwischen abgebrochenen Auftrags.
Timeouts, Netzwerkfehler und Antworten ohne unterstützte Verbrauchsdaten werden
als unbekannte Kosten markiert: Die sichtbare Summe ist dann unvollständig.
Unbekannte Modelle werden nicht als kostenlose Aufrufe behandelt.

Dies ist eine lokale Kostenschätzung für diesen DJ, **kein live abgerufenes
Kontoguthaben und keine Anthropic-Rechnung**. Steuern, Wechselkurse, Rabatte und Nutzung anderer Apps
sind nicht enthalten. Gespeichert werden ausschließlich Zähler und Summen,
keine Prompts, Antworten oder Zugangsdaten. Es entstehen keine zusätzlichen
API-Abfragen für die Anzeige. Zum Aktivieren nach einem Update den DJ neu starten.

## Windows-Bedienung mit DJ auf einem NUC

Hotkeys und Voice können als Windows-Client weiterlaufen, während der DJ auf
Linux läuft. Das PC-Mikrofon und die konfigurierte Voice-Sprache bleiben lokal;
erkannte Texte und Hotkey-Befehle gehen über den bestehenden Socket.IO-Endpunkt
zum NUC. Bei einer fehlenden Bestätigung wird ein Befehl nicht wiederholt und
nicht ersatzweise an einen lokalen DJ geschrieben.

Die private, gitignorierte Datei `data/desktop_client.json` aktiviert den Client:

```json
{
  "url": "http://127.0.0.1:5002",
  "ssh_target": "marius@192.168.0.147",
  "ssh_key": "C:/Users/mariu/.ssh/nuc_ed25519",
  "autohotkey": "C:/Program Files/AutoHotkey/v2/AutoHotkey64.exe"
}
```

Adressen, Benutzer und Pfade anpassen. SSH-Schlüssel und Hostschlüssel müssen
vorher eingerichtet sein. Unbeaufsichtigtes SSH benötigt einen ohne Rückfrage
verwendbaren Schlüssel (z. B. über einen SSH-Agenten). Ohne Konfigurationsdatei
bleibt der bisherige lokale Windows-Betrieb erhalten.

`start_desktop_hidden.vbs` startet den Tunnel, AutoHotkey und Voice versteckt.
Einen vorhandenen manuellen Tunnel auf Port 5002 vorher schließen. Der Tunnel
bindet ausschließlich an 127.0.0.1 und verbindet sich nach einem Ausfall mit
15 Sekunden Abstand erneut. Das Dashboard ist auf dem PC unter
`http://127.0.0.1:5002` erreichbar. Logs stehen in `data/desktop_client.log`.
Die getrennten bisherigen DJ-/Hotkey-Autostarts durch diesen gemeinsamen
Windows-Client-Start ersetzen; keinen zweiten DJ auf Windows starten.

Client beenden (PowerShell im Repository):

```powershell
.venv\Scripts\python.exe scripts\dj_desktop.py --stop
```

Das beendet nur die PC-Bedienung. Der NUC-DJ läuft unabhängig weiter.
„Quit DJ“ hingegen stoppt den NUC-DJ. Voice und Tunnel bleiben
für die nächste NUC-Session bereit. F13+1 bis F13+5 behalten ihre Belegung,
F13+V startet/stoppt die Aufnahme am PC. Kosten und Session-Daten werden auf
dem NUC geführt; die kopierten Windows-Daten werden nicht synchronisiert.

### Wiederstart nach Quit mit F13 + 6

Einmal auf dem NUC `sudo sh scripts/setup_nuc_controls.sh marius` ausführen
(Linux-Benutzernamen anpassen). Der Helfer validiert eine sudoers-Regel und
erlaubt ausschließlich `start`, `stop` und `restart` für `spotify-dj.service`
über `/usr/bin/systemctl`, keine allgemeinen Administratorbefehle.
**F13 + 6** startet den Dienst und wartet begrenzt auf das Dashboard.
Es wird keine Musik angefordert. **F13 + 1** bleibt ausschließlich Standard.
Ein bereits laufender DJ wird dabei nicht neu gestartet. Skip und Voice
starten keinen beendeten Dienst und werden bei Fehlern nicht wiederholt.
Für den Dienststart muss der NUC eingeschaltet und per SSH erreichbar sein;
Wake-on-LAN ist nicht enthalten. Eine DHCP-Reservierung im Router sollte
die konfigurierte NUC-Adresse dauerhaft dem WLAN-Adapter zuweisen.

## Privater Handy-Zugriff mit Tailscale

Der Handy-Zugang wird über Tailscale Serve eingerichtet. Auf dem iPhone die
offizielle Tailscale-App installieren und Handy sowie NUC mit demselben privaten
Tailscale-Konto verbinden. Einmal auf dem NUC (Ubuntu 24.04):

```bash
sudo sh scripts/setup_tailscale_nuc.sh
sudo tailscale up
```

Den angezeigten Login-Link selbst im Browser öffnen; nicht veröffentlichen.
Der Helfer installiert die signierten Pakete aus dem offiziellen stabilen
Tailscale-Repository und startet den Netzwerkdienst. Nach erfolgreicher Anmeldung:

```bash
sudo tailscale serve --bg http://127.0.0.1:5001
```

Falls nötig, die angezeigte HTTPS-Einrichtung im Tailscale-Konto bestätigen.
Anschließend die von Serve ausgegebene `https://…ts.net`-Adresse auf dem iPhone
öffnen, während Tailscale verbunden ist. Es wird **Serve**, nicht das öffentlich
erreichbare **Funnel**, verwendet. Keine Router-Portfreigabe und kein Bind auf
`0.0.0.0` sind nötig. Erreichbarkeit wird durch das private Tailscale-Netz und
dessen Zugriffsregeln begrenzt; der DJ hat keinen zusätzlichen eigenen Login.
Weitere Mitglieder oder Gerätefreigaben nicht ungeprüft hinzufügen.

Der Server bleibt auf Loopback-Port 5001 und berücksichtigt genau einen lokalen
HTTPS-Proxy für Host/Protokoll. Browser-Socket.IO-Verbindungen werden auf den
gleichen Ursprung begrenzt; der vorhandene Windows-SSH-Tunnel bleibt nutzbar.
Serve mit `--bg` bleibt über einen NUC-Neustart aktiv. Nach der Einrichtung
Mobilfunk mit ausgeschaltetem WLAN testen, anschließend Tailscale am Handy
testweise trennen: Das Dashboard darf dann nicht mehr erreichbar sein.

Die Windows-Voice-Aufnahme bleibt am PC. Auf dem iPhone kann für Texteingaben
die Tastatur-Diktierfunktion genutzt werden; eine eigene Browser-Mikrofonaufnahme
ist noch nicht implementiert. Für den Handy-Betrieb `DJ_KEEP_DASHBOARD=1` in der
NUC-`.env` setzen und den Dienst einmal neu starten. „Quit DJ“ fragt nach und
stoppt dann nur den DJ-Prozess; **Start DJ** startet ihn wieder, ohne bereits Musik
anzufordern. Das Dashboard und Tailscale bleiben erreichbar. Ist der ganze Dienst
gestoppt, muss dieser weiterhin über F13+6, SSH oder einen NUC-Neustart starten.
Die erste Anmeldung, HTTPS-Freigabe und Live-Abnahme am iPhone sind manuelle
Einrichtungsschritte und werden nicht durch das Installationsskript bestätigt.

Live geprüft am 28.11.2026: Dashboard und Bedienung funktionieren auf dem iPhone
über Mobilfunk bei ausgeschaltetem WLAN. Ohne aktive Tailscale-Verbindung ist
der Zugang nicht erreichbar; nach erneutem Verbinden funktioniert er wieder.
Die Seite wurde zum Home-Bildschirm hinzugefügt. Auf kleinen Displays nutzt das
Dashboard eine Ansicht mit eigener Songzeile, scrollbaren Logs sowie dauerhaft
sichtbarer Chat-Eingabe und zweireihiger Bedienleiste am unteren Bildschirmrand.
More und Less bleiben mobil sichtbar und sind außerhalb des Standard-Modus deaktiviert.
Die Desktop-Hotkey-Hilfe wird dort ausgeblendet. Eingabefelder und Buttons sind
für Touch-Bedienung vergrößert; das Desktop-Layout bleibt erhalten.
Discovery-Regler, Aufklappmenüs und Mikrofon-/Sprachauswahl nutzen ein gemeinsames
dunkles Design mit violetten Akzenten, sichtbarem Tastaturfokus und Touch-Flächen.

## Verschlüsselte NUC-Backups auf Windows

`scripts/dj_backup.py` holt die NUC-Daten über die vorhandene SSH-Verbindung.
Zusätzlich auf dem Windows-Client installieren:

```powershell
.venv\Scripts\python.exe -m pip install -r requirements-backup.txt
powershell -ExecutionPolicy Bypass -File scripts\setup_backup_task.ps1
```

Der Setup-Helfer legt standardmäßig `F:\Backups\Spotify-AI-DJ` an, beschränkt
die Ordnerrechte auf den aktuellen Windows-Benutzer und SYSTEM und registriert
„Spotify DJ Backup“ als Aufgabe ohne Administratorrechte. Ein anderer Zielordner
kann per `-Directory` angegeben werden. Die Aufgabe prüft stündlich und bei der
Windows-Anmeldung, ob die letzte erfolgreiche Sicherung mindestens 24 Stunden
alt ist. Bei ausgeschaltetem PC wird nach der Anmeldung nachgeholt; ist der NUC
nicht erreichbar, bleiben vorhandene Backups erhalten und ein späterer Lauf
versucht es erneut. Keine Unterbrechung der Wiedergabe und keine KI-Aufrufe.

Gesichert werden `.env`, `.cache-dj`, die bekannten JSON-Datendateien für Cache,
Sperren, Verlauf, Kosten/Guthaben und Legacy-Daten sowie die NUC-systemd-Unit.
Ein Manifest enthält den Git-Commit und SHA-256-Prüfsummen. Dateien werden vor
und nach dem Lesen verglichen; ein instabiler Snapshot wird verworfen. Logs,
Locks, Steuerdateien, Python-Umgebungen und SSH-Privatschlüssel sind ausgeschlossen.
Der Code bleibt über den dokumentierten Commit in Git verfügbar. Die sudoers-Regel
kann bei einer Neuinstallation mit `setup_nuc_controls.sh` neu eingerichtet werden.

Archive werden im Arbeitsspeicher komprimiert und mit Fernet authentifiziert
verschlüsselt. Erst nach Entschlüsselung und Prüfung der geschriebenen Datei
wird eine Sicherung veröffentlicht. Die letzten **30 erfolgreichen Sicherungen**
bleiben erhalten. Der lokale Schlüssel liegt als Windows-DPAPI-geschützte Datei
`key.dpapi` im Backupordner; er ist an das Windows-Benutzerprofil gebunden.

**Wiederherstellungsschlüssel separat aufbewahren**, etwa auf einem sicheren
USB-Stick oder im Passwortmanager, damit eine Windows-Neuinstallation die
Backups nicht unbrauchbar macht. Export in eine neue Datei (Ordner vorher anlegen
und privat halten; der Schlüssel wird nicht in der Konsole ausgegeben):

```powershell
.venv\Scripts\python.exe scripts\dj_backup.py --export-recovery-key F:\Backups\Spotify-AI-DJ-Recovery\recovery.recovery-key
```

Bei der aktuellen Einrichtung wurde diese Datei bereits erzeugt. Jeder mit
diesem Schlüssel kann die Backups lesen; nicht zusammen mit dem Backup teilen.
Ein Backup auf dem PC schützt vor einem NUC-Ausfall, ist aber noch keine
außer Haus aufbewahrte Sicherung gegen den Verlust beider Geräte.

Manuelles Backup und Prüfung:

```powershell
.venv\Scripts\python.exe scripts\dj_backup.py --force
.venv\Scripts\python.exe scripts\dj_backup.py --verify
```

Status: `data/backup_status.json` und Aufgabenplanung → „Spotify DJ Backup“.
Eine Wiederherstellung schreibt ausschließlich in einen **neuen** Zielordner:

```powershell
.venv\Scripts\python.exe scripts\dj_backup.py --archive F:\Backups\Spotify-AI-DJ\dj-DATUM.fernet --recovery-key F:\Backups\Spotify-AI-DJ-Recovery\recovery.recovery-key --restore F:\Backups\DJ-Restore
```

Dieser Aufruf benötigt weder die alte Client-Konfiguration noch den alten
DPAPI-Schlüssel und funktioniert auch auf einem anderen Rechner mit Python und
den Backup-Abhängigkeiten. Vor Übertragung der wiederhergestellten Dateien auf
den NUC den DJ-Dienst stoppen, den passenden Code bereitstellen und Zugriffsrechte
wiederherstellen. `.env` und `.cache-dj` gehören in den Projektordner, `data/` in
dessen Datenordner; die Unit unter `config/` erst nach Prüfung der Benutzer/Pfade
nach `/etc/systemd/system/` übernehmen. Die Wiederherstellung startet keinen DJ.

## Einrichtung unter Windows

Alle folgenden PowerShell-Befehle werden im Repository-Ordner ausgeführt.
Python muss die verwendete Syntax unterstützen (Python 3.10 oder neuer).
Die Startskripte erwarten ausdrücklich `.venv\Scripts\python.exe`.

```powershell
git clone https://github.com/NotMariusch/Spotify-AI-DJ.git
cd Spotify-AI-DJ
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Bei einer bestehenden Installation weder `.venv` noch Daten neu anlegen oder
löschen, nur um eine Codeänderung zu übernehmen.

### Konfiguration

Eine `.env` im Projektordner anlegen. Beispielwerte ersetzen; echte Schlüssel
und Tokens niemals committen oder in Logs veröffentlichen.

```dotenv
SPOTIFY_CLIENT_ID=deine_client_id
SPOTIFY_CLIENT_SECRET=dein_client_secret
SPOTIFY_REDIRECT_URI=http://127.0.0.1:8888/callback
ANTHROPIC_API_KEY=dein_anthropic_api_key
DJ_VOICE_LANGUAGE=en-US
# Optionaler Start-Fallback, kein erzwungenes Wiedergabegerät:
# SPOTIFY_DEVICE_NAME=Mein PC
```

| Einstellung | Zweck |
|---|---|
| `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`, `SPOTIFY_REDIRECT_URI` | Spotify-Anmeldung und Wiedergabesteuerung |
| `ANTHROPIC_API_KEY` | Für AI-Anfragen und dynamische KI-Abschnitte in „Standard“; ohne Schlüssel funktioniert dort die lokale Auswahl aus Hördaten |
| `SPOTIFY_DEVICE_NAME` | Optionales bevorzugtes Gerät beim ersten Start ohne aktives Gerät |
| `DJ_VOICE_LANGUAGE` | Feste Sprache der Spracherkennung: standardmäßig `en-US`, alternativ etwa `de-DE` |
| `DJ_DEBUG=1` | Unterdrückt echte Playback-Startanfragen; für normalen Betrieb weglassen |

Die Redirect-URI muss zur Konfiguration der eigenen App im
[Spotify Developer Dashboard](https://developer.spotify.com/dashboard) passen.
Spotify-App-, Konto- und API-Berechtigungen müssen die verwendeten Endpunkte
zulassen. Zugriffsfehler werden nicht durch automatisches Neuanmelden umgangen.

Schlüssel für optionale Dienste gibt es bei
[Anthropic](https://console.anthropic.com/).
AI-Aufrufe verursachen nutzungsabhängige Kosten; dieses Projekt garantiert weder
bestimmte Kosten noch eine bestimmte Anzahl Anfragen pro Guthaben.

### Spotify einmalig freigeben

Für die vollständige Einrichtung einschließlich „Standard“ den DJ zunächst
beenden und dieses Skript ausführen:

```powershell
.\.venv\Scripts\python.exe -X utf8 scripts\authorize_history.py
```

Im Browser anmelden und die Rechte bestätigen. Das Skript fordert
Wiedergabesteuerung sowie `user-read-recently-played` und `user-top-read` an.
Es ersetzt `.cache-dj` erst nach erfolgreicher Anmeldung; ein Abbruch lässt die
vorherige Anmeldung erhalten. Bei bestehender Einrichtung dient derselbe Befehl
zum Ergänzen der Hörverlaufsrechte. Danach den DJ neu starten.

Wer nur die bisherigen Modi einrichten möchte, kann die Basisanmeldung einmal
interaktiv prüfen, ohne Hörverlaufsrechte anzufordern:

```powershell
.\.venv\Scripts\python.exe -X utf8 -c "import sys; sys.path.insert(0, 'src'); import spotify_dj as dj; dj.connect().devices(); print('Spotify-Anmeldung geprüft.')"
```

Falls dabei eine Anmelde-URL oder Eingabeaufforderung erscheint, der angezeigten
Anleitung folgen. Ohne Hörverlaufsfreigabe zeigt „Standard“ einen Hinweis; die
Musikwünsche bleiben nutzbar. Der Dashboard-Server benötigt keine eigene
Spotify-Anmeldung. Vorhandene zusätzliche Rechte bleiben beim Token-Refresh erhalten.

### Start, Autostart und Beenden

```powershell
.\start_desktop_hidden.vbs      # Tunnel, Hotkeys und PC-Voice gemeinsam starten
```

Die Aufgabe „Spotify AI DJ“ verwendet diesen Launcher anstelle des alten lokalen
Backends. Die getrennte Hotkey-Aufgabe ist deaktiviert. Die einmalige Umstellung
bestehender Aufgaben erfolgt administrativ mit `scripts/setup_desktop_task.ps1`;
der Helfer sichert die vorherigen Aufgaben in gitignorierte XML-Dateien.
Neue Installationen müssen eine Anmeldeaufgabe für den gemeinsamen Launcher anlegen.
Spotify darf noch geschlossen sein; der NUC-DJ wartet auf eine Moduswahl und ein
verfügbares Wiedergabegerät.

Server, DJ und Voice verwenden Betriebssystem-Sperren gegen doppelte Instanzen.
Der Schutz liegt im Python-Code, nicht im VBS-Launcher. Eine zurückgebliebene
Lock-Datei allein blockiert keinen Neustart; sie muss nicht gelöscht werden.

Der Server beobachtet Quit auch während langsamer DJ-Anfragen. Nach einer
begrenzten Wartezeit beendet er bei Bedarf nur seinen eigenen DJ-Prozessbaum.
AutoHotkey bleibt für spätere Starts verfügbar. Ein Neustart erfordert weder das
Beenden aller Python-Prozesse noch das Löschen von Cache- oder Lerndateien.

## „Standard“: persönlicher Spotify-Mix

Der ehemalige Global-Modus verwendet jetzt deinen Spotify-Hörverlauf statt der
Vereinigung unserer festen Künstlerpools. Pro Aktualisierung liest er höchstens:

- 50 zuletzt gehörte Titel;
- je 50 Top-Songs aus ungefähr vier Wochen, sechs Monaten und einem Jahr.

Das sind vier begrenzte Leseanfragen, keine vollständige lebenslange Hörhistorie.
Kurzfristige Top-Songs werden stärker gewichtet, längerfristige Favoriten und
kürzlich gehörte Songs ergänzen sie. Der DJ bevorzugt weniger oft in dieser Session
gespielte Titel und wechselt Künstler, wenn geeignete Alternativen vorhanden sind.
Über Abschnittsgrenzen hinweg dürfen kleine Pools wiederholen. Sperren und Versionsfilter gelten weiterhin.

Der vollständige Hördaten-Pool bleibt im RAM. Die aktive Standard-Session wird
separat lokal gespeichert: Blöcke, Musikrichtung, zuletzt gewählte Titel,
Rotation und Feedback werden nach einem Neustart wieder geladen. Die Wiedergabe
beginnt erst nach Auswahl von Standard. Beim erneuten Einstieg wird der Pool höchstens stündlich
aktualisiert; automatische Übergänge verwenden den vorhandenen Pool. Bei einer
fehlgeschlagenen Aktualisierung bleibt eine bereits geladene Auswahl erhalten.
Fehlen Rechte oder passende Songs, gibt es keinen stillen Rückfall auf den alten
Global-Künstlerpool.

Dieser Modus verändert keine dauerhaften Künstlerpools, Gewichte oder normalen
Recent-Dateien. Bekannte AI-Starts der laufenden DJ-Session
werden aus der Recent-Quelle ausgenommen. Ihr möglicher Einfluss auf Spotifys
aggregierte Top-Listen lässt sich nicht entfernen. Nach einem DJ-Neustart sind
diese temporären AI-Markierungen nicht mehr vorhanden.

### Dynamische Musikabschnitte

„Standard“ setzt eine gespeicherte Auswahl fort oder startet mit einem frischen lokalen Mix. Mit eingerichtetem
`ANTHROPIC_API_KEY` plant Claude während der Wiedergabe jeweils einen nächsten
Abschnitt: Favoriten aus deinen Top-Listen, zuletzt gehörte Musik oder neue
Empfehlungen mit Bezug zu deinen Hördaten. Die KI wählt dafür eine musikalische
Richtung. Der DJ erstellt eine passende Quellen-/Künstler-Einleitung aus der
verifizierten Auswahl. Diese erscheint beim bestätigten
Start des Abschnitts im Dashboard-Log; es gibt keine gesprochene Moderation.

Nach höchstens vier bestätigten Songstarts beginnt der nächste Abschnitt; ist
die ungespielte Auswahl vorher erschöpft, wechselt der DJ früher. Ein Skip zählt
als neuer Start; eine Pause oder ein fehlgeschlagener Start nicht. Künstler und
Songs rotieren innerhalb der Auswahl, soweit die Kandidatenmenge es erlaubt.
Innerhalb eines Abschnitts wird ein Titel nicht wiederholt, auch nicht allein
für einen Künstlerwechsel. Gleiche ISRCs werden dabei als dieselbe Aufnahme
behandelt. Ohne vorbereiteten Folgeabschnitt geht der lokale Mix weiter.
Entdeckungen müssen auf Spotify aufgelöst werden und durch die normalen Filter
passen. „Neu“ bedeutet hier außerhalb des geladenen Hördaten-Ausschnitts, nicht
nachweislich noch nie gehört. Musikalische Nähe ist eine KI-Einschätzung anhand
von Songwissen, keine Audioanalyse und keine Garantie für deinen Geschmack.

Pro Planung wird eine begrenzte Auswahl von maximal 48 Künstler-/Titel-Paaren
mit Quellenkategorie an Claude gesendet, dazu bis zu vier vorherige Abschnitte
und 24 zuletzt im persönlichen Mix gewählte Titel. Keine Spotify-IDs, Tokens
oder Abspielzeitpunkte werden als Modellkontext übertragen. Eine Planung
fordert höchstens sechs Songs von vier Künstlern an; nur Entdeckungen benötigen
zusätzliche Spotify-Suchen. Dabei entstehen laufende Claude-Nutzungskosten.

Es läuft höchstens eine Planung gleichzeitig. Bei Fehlern gelten begrenzte
Wiederholungen mit Wartezeit und Rate-Limit-Beachtung; der lokale Mix bleibt
verfügbar. Ohne KI-Ergebnis wechseln lokale Favoriten-/Verlaufsabschnitte weiter.
Einleitungen und Abschnittstitel nennen die bestätigte Quelle und tatsächlich
verfügbaren Künstler. Die KI bestimmt weiterhin die musikalische Auswahl, ihre
freien Ankündigungen werden jedoch nicht als überprüfte Tatsachen angezeigt.
Einzelne Vorschläge aus der falschen Quelle (Top-Liste statt jüngster Verlauf
oder umgekehrt) werden mit Hinweis ausgelassen; passende Vorschläge bleiben
ohne weiteren KI-Aufruf erhalten. Völlig unbekannte Titel in solchen Abschnitten
werden weiterhin abgelehnt. Die Anfrage enthält explizite zulässige Quellenindizes.
Validierungsfehler nennen den konkreten Grund; der nächste reguläre Versuch
erhält ihn als Korrekturhinweis. Zu lange Einleitungen werden lokal gekürzt,
ohne dafür erneut Claude aufzurufen. Nach sechs erfolglosen Versuchen stoppt
die automatische Planung bis zur erneuten Auswahl von Standard; die Meldung
weist ausdrücklich darauf hin. Ein erfolgreicher Abschnitt setzt den Fehlerzähler zurück.
Ein anderer Modus oder eine neue AI-Anfrage verwirft ausstehende Planungen.
Die Auswahl bleibt temporär und erzeugt keine dauerhaften Geschmackspräferenzen.

### Passung, Abwechslung und Session-Feedback

Die KI plant eine konkrete gemeinsame Richtung pro Abschnitt, etwa Groove,
Instrumentierung, Energie oder Refrain-Stil. Entdeckungen beziehen sich auf
höchstens zwei Referenzsongs aus den bereitgestellten Hördaten; weitere
Referenzen werden bei der Validierung ausgelassen. Die Richtung erscheint
ausdrücklich als **KI-Richtung** neben der verifizierten Quellen-/Künstleransage.
Das ist keine Audioanalyse: Ob die Songs musikalisch überzeugen, bleibt im
Hörtest zu prüfen. Es gibt dafür keinen zusätzlichen KI-Prüfaufruf.

Die Planung strebt einen Entdeckungsblock auf zwei vertraute Blöcke an.
Verfügbarkeit und lokale Fallbacks können dieses Verhältnis verändern.
Die Künstler der letzten zwölf bestätigten Starts erhalten bei der Auswahl
weniger Vorrang; direkte Wiederholungsvermeidung und ungespielte Songs bleiben
vorrangig. Diese Rotation gilt nur für Standard.

Während Standard aktiv ist, zeigt das Dashboard **More** und
**Less**. Auch die eigenständigen Chat-Nachrichten „mehr davon“ /
„weniger davon“ oder „more like this“ / „less like this“ funktionieren.
Im AI-Modus bleiben solche Texte gewöhnliche AI-Folgeanfragen.

Feedback bezieht sich auf den bestätigten Song und die aktuelle Richtung:
Mehr bevorzugt ähnliche Musik in der nächsten Planung und den Künstler in der
lokalen Auswahl. Die KI priorisiert aktuelle positive Votes gegenüber einem
Genrewechsel allein zur Abwechslung. Ein lokaler Ersatzblock beginnt nach Möglichkeit
mit einem positiv bewerteten Künstler aus seiner Quelle, auch wenn dieser bereits
häufiger gespielt wurde. Der unmittelbar letzte Song wird dabei nicht erzwungen;
Sperren gelten weiterhin. Dies ist eine Künstlerpräferenz, keine lokale Genreanalyse.
Weniger beendet den Abschnitt nach dem laufenden Song und
bevorzugt andere Künstler und Richtungen. Es ist keine Sperre: Ist die Auswahl
zu klein, darf der lokale Mix weiterhin auf diese Künstler zurückgreifen.
Der aktuelle Song wird weder geskippt noch pausiert. Vorbereitete Auswahl und
veraltete Hintergrundplanung werden verworfen; wiederholtes identisches
Feedback zum selben Song startet keine neue Planung.

Bis zu acht aktuelle Künstler-Feedbacks samt Song und Richtung werden mit der
Standard-Session lokal gespeichert und bei der nächsten Planung an Claude übergeben.
Ein Gegenfeedback ersetzt die vorherige Entscheidung. Beim Wechsel zu AI wird die
Standard-Session aufbewahrt und beim nächsten Standard-Start wieder geladen; auch
ein Neustart erhält sie. Es werden keine dauerhaften Lerngewichte oder AI-Künstlerpools verändert.

## AI-Modus: spontane Wünsche

Albumwünsche werden separat aufgelöst: beispielsweise „das Album The Poet von
John Michael Howell“ oder „play the latest album by John Michael Howell“.
Claude liefert nur Künstler und Albumtitel bzw. den Wunsch nach dem neuesten
Album. Spotify liefert Album-ID, Veröffentlichungsdatum und Titelliste.
Ein ausgelassenes führendes „The“ im Albumtitel wird toleriert; andere Titel
oder Deluxe-/Live-Zusätze werden nicht stillschweigend gleichgesetzt.
Mehrdeutige Veröffentlichungen erfordern eine Konkretisierung. Für „neueste“
werden nur Alben betrachtet, keine Singles, Compilations oder zukünftigen
Veröffentlichungen. Maßgeblich ist das Spotify-Katalogdatum, das auch eine
Neuauflage beschreiben kann. Die Suche ist begrenzt; unvollständige Listen
führen zu einem Hinweis statt zu einem geratenen Album.

Albumtitel laufen in der Spotify-Albumreihenfolge. Filter, Sperren und explizite
Session-Ausschlüsse bleiben wirksam; ausgelassene Titel werden gemeldet.
Bei erlaubten Wiederholungen läuft nur dieses Album wieder von vorne, ohne
andere Katalogtitel hinzuzumischen. Ohne Wiederholungen endet die Auswahl.
Der Start bleibt beim bewährten Album-Kontext mit Track-Offset.
Aus bestätigter Wiedergabe bekannte Künstlerprofile werden ausschließlich
im Arbeitsspeicher wiederverwendet, nicht als dauerhafte Vorliebe gespeichert
und nicht als IDs an Claude geschickt. „Neue AI-Session“ löscht diese Zuordnung.

Anfragen im Dashboard funktionieren auf Deutsch, Englisch und gemischt.

| Beispiel | Beabsichtigtes Verhalten |
|---|---|
| „Spiel Ado und Eve“ | Nur diese Künstler, freie geeignete Titelauswahl |
| „2000s pop from my childhood“ | Konkrete Hit-Vorschläge mit Zeitraum 2000–2009 |
| „Spiel diesen Song von diesem Künstler“ | Konkreter Song, keine ungefragten Ergänzungen |
| „Spiel diese drei Songs“ | Wunschliste in Reihenfolge; standardmäßig wiederholbar |
| „Spiel den Song und danach ähnliche Musik“ | Referenz zuerst, danach passende Vorschläge |
| „Mehr davon, aber weniger aggressiv“ | Folgeanfrage mit dem bisherigen Session-Bezug |
| „Heute keine Wiederholungen von vorhin“ | Bereits gehörte Session-Songs ausschließen |
| „Wiederholungen erlauben“ | Wiederholen erlauben, ohne Künstler-/Song-Ausschlüsse zu löschen |
| „Weniger von dem wie vorhin“ | Temporäre Verringerung, keine dauerhafte Abwertung |
| „Neue AI-Session“ | Temporären Kontext zurücksetzen und automatische Steuerung freigeben |

Der Standard ist kontinuierliche Rotation bis zu einer neuen Anfrage oder einem
DJ-Befehl. Eine konkrete Songliste ergänzt nicht automatisch ähnliche Songs.
„Nur einmal“ beziehungsweise ausdrückliche Wiederholungsverbote können die
Wiedergabe nach Ausschöpfen der Auswahl beenden. Ein einzelner angefragter Künstler
bleibt ein einzelner Künstler; die Rotation mischt keine fremden Künstler hinein.

Claude liefert strukturierte Wünsche, niemals ungeprüfte Spotify-IDs. Spotify
bestätigt Künstler und Titel. Mehrdeutige Künstlerprofile können anhand zweier
Songtitelbelege aufgelöst werden; der erste Suchtreffer oder Popularität allein
reichen nicht. Unauflösbare konkrete Wünsche werden nicht durch beliebige Songs ersetzt.

Jahresfilter beruhen auf verfügbaren Spotify-Veröffentlichungsdaten und gegebenenfalls
ISRC-Belegen für dieselbe Aufnahme. Fehlende Belege können passende Songs ausschließen.
Genre, Stimmung und musikalische Ähnlichkeit sind Modellurteile, keine von Spotify
bestätigten Eigenschaften oder Audioanalysen.

### Referenzsongs und Nachladen

„Songs zum lauten Mitsingen wie …“ wird in zwei Schritten behandelt:

1. Referenzen interpretieren und alle auf Spotify bestätigen. Serien-/Film-/Spielnamen
   werden als Kontext behandelt, nicht automatisch als Künstler.
2. Einen musikalischen Vergleich anfordern: Refrain, Rhythmus, Energie, Vortrag und
   Produktion. Nutzerkriterien haben Vorrang; beispielsweise wird eine weibliche
   Stimme nicht allein aus den Referenzen als Vorgabe abgeleitet.

Die erste Auswahl zielt auf etwa acht Ergänzungen, maximal zwölf. Kandidaten müssen
starke Modellbewertungen für die Nutzerkriterien und mindestens zwei musikalische
Referenzdimensionen erhalten. Unbekannter Klang oder fehlende nahe Treffer führen
zu einer Rückmeldung, nicht zu einer beliebigen Pop-Auswahl. Der Ablauf kann
musikalische Passung nicht garantieren.

Nach dem bestätigten Start lädt der DJ in einem Hintergrund-Thread weitere Portionen
nach, innerhalb des bestätigten Künstlerpools und mit denselben Auswahlkriterien.
Ziel sind bis zu 36 verschiedene Titel, nicht eine garantierte Mindestzahl.
Es gibt nur einen aktiven Nachladeauftrag und höchstens sechs Versuche pro Anfrage.
Zwischen erfolgreichen Versuchen liegen mindestens 30 Sekunden; bei Fehlern gelten
längere Wartezeiten und gegebenenfalls `Retry-After`.

Doppelte Titel und aktuelle Sperren werden vor der Übernahme geprüft. Ein Fehler
lässt den vorhandenen Pool unverändert. Neue Anfragen, „Standard“-Modus und
Quit entwerten alte Aufträge. Bereits laufende HTTP-Anfragen können noch auslaufen,
ihre Ergebnisse werden verworfen. Die Hintergrundaufrufe verursachen zusätzliche
AI-Nutzung. Reine erkannte Wiederholungsregel-Änderungen erzeugen keinen neuen AI-Pool.

### Temporärer Kontext und Datenweitergabe

AI-Sessions erzeugen keine dauerhaften Geschmackspräferenzen.
Wiederholungszähler, Ausschlüsse und „weniger davon“ bleiben im RAM. Der Spotify-
Katalogcache ist davon getrennt und kann Metadaten auch für AI-Anfragen speichern.

Claude erhält die Anfrage und begrenzten Session-Kontext, darunter bis zu vier
vorherige Nutzeranfragen, die aktuelle Auswahl, gegebenenfalls Referenz-Titel,
letzten bestätigten Song und temporäre Regeln. Beim Nachladen werden bereits
gewählte Titel mitgegeben. Tokens und komplette Spotify-Kataloge werden nicht
als Modellkontext übermittelt. Für „Standard“ gilt der oben beschriebene begrenzte
Hördaten-Kontext für die automatische Blockplanung.

## Spracheingabe

**Handy und Browser:** Im Dashboard auf **Mic** tippen und den Mikrofonzugriff
erlauben. **DE / EN** wählt die Erkennungssprache. **Stop** beendet die Aufnahme
(automatisch nach 30 Sekunden). Der erkannte Text wird an den vorhandenen Entwurf
angehängt; erst **Send** schickt ihn an den DJ. So lassen sich Songnamen korrigieren.
Während Berechtigungsabfrage oder Transkription bricht **Cancel** den Vorgang ab.
Beim Wechsel in eine andere App oder beim Sperren des Handys wird abgebrochen.

Auf dem iPhone die private **HTTPS-Adresse über Tailscale** in Safari oder der
Home-App verwenden; Mikrofonaufnahme benötigt einen sicheren Browserkontext.
Audio wird vom Browser über den NUC an Google zur Spracherkennung geschickt,
auf dem NUC nur im Speicher verarbeitet und nicht als Datei oder Diagnoseprotokoll
gespeichert. Dies nutzt dieselbe Erkennung wie der Windows-Client, ohne zusätzliche
Anthropic-Anfrage bis zum Senden. Falls die Aufnahme im Browser nicht funktioniert,
kann weiterhin die Diktierfunktion der iPhone-Tastatur verwendet werden.

Der gemeinsame Windows-Client startet `scripts/dj_voice.py` mit derselben
`.venv` und schreibt Diagnosen nach `data/desktop_client.log`. Ein verfügbares
PC-Mikrofon und Mikrofonzugriff für den Prozess sind erforderlich. Auf dem NUC
wird kein Voice-Prozess gestartet.

**F13 + V** startet die Aufnahme; ein zweiter Druck beendet sie und sendet die
Transkription als AI-Anfrage. Audio wird zur Google-Spracherkennung übertragen;
der erkannte Text wird anschließend wie ein Chatwunsch verarbeitet.

Standard ist **Englisch (`en-US`)**. Für Deutsch `DJ_VOICE_LANGUAGE=de-DE` in `.env`
setzen und den Voice-Client neu starten. Es gibt keine automatische Sprachumschaltung.
Künstler- und Songnamen können falsch erkannt werden; der erkannte Text erscheint
im Dashboard. Die Spracheinstellung betrifft nicht die mehrsprachige Text-AI.

## Playback, Geräte und Gedächtnis

Ein aktives steuerbares Spotify-Gerät hat Vorrang vor `SPOTIFY_DEVICE_NAME`.
Das bevorzugte Gerät ist nur beim ersten Start ohne aktives Gerät ein Fallback.
Verschwindet ein Gerät später, wartet der DJ, statt heimlich zum PC zu wechseln.

Beim Übertragen desselben Songs im selben Album-Kontext auf Handy oder Alexa folgt
der DJ dem bestätigten Gerätewechsel. Ein anderer manuell gestarteter Song gibt
die automatische Steuerung frei, bis ein eindeutiger DJ-Befehl sie wieder aktiviert.
Eine normale Pause wird respektiert; der DJ startet nicht selbständig erneut.

Playback verwendet bewusst **Album-Kontext plus Track-Offset**. Der direkte
`uris=[…]`-Start war im Projekt reproduzierbar unzuverlässig. Eine erfolgreiche
Startanfrage allein gilt nicht als Wiedergabe: Der DJ prüft Track, Gerät,
Album-Kontext, Wiedergabestatus und Startposition in vier begrenzten Abfragen.
Bei abweichender Track-URI darf eine Spotify-Verknüpfung (`linked_from`) oder
gleiche ISRC dieselbe Aufnahme bestätigen. Lokalisierte Titelnamen dürfen dabei
abweichen (etwa japanischer und englischer Name). Künstler-ID und Dauer müssen
zusammenpassen; widersprüchliche Versionskennzeichnungen und Explicit-Angaben
werden abgelehnt. Fehlen ISRCs, sind ausschließlich bei plausibler Abweichung
höchstens zwei zusätzliche Metadatenabfragen pro Start erlaubt. Ohne belastbaren
Nachweis bleibt der Start unbestätigt. Nach Bestätigung verfolgt der DJ die
tatsächlich laufende URI, während die ursprüngliche Songwunsch-Warteschlange
genau einmal weitergeschaltet wird. Der Album-Startweg bleibt erhalten.
Fehlgeschlagene Starts erzeugen keine Hörbewertung.

Der DJ kann bei ausreichend gesicherter Hördauer etwa **1,5 Sekunden vor Schluss**
wechseln, damit Spotify nicht kurz den nächsten Albumtrack anspielt. Lückenhafte
Daten oder manuelle Eingriffe können diesen vorgezogenen Übergang verhindern.

Es gibt keine automatischen Künstlergewichte, Skip-Abwertungen, zeitlichen
Gewichtsverfall oder Last.fm-Probeübernahmen mehr. Grundlage für Standard sind
Spotify-Hördaten. Session-Kontext hält Wünsche, Wiederholungsregeln und zuletzt
gespielte Musik vorübergehend fest. Nur ausdrückliche Song-/Künstlersperren werden
als dauerhafte Präferenzen gespeichert.

Alte Gewichts- und Genre-Recent-Dateien bleiben unverändert auf der Festplatte;
sie werden nicht mehr geladen oder aktualisiert. Frühere entdeckte Künstler-IDs
können weiterhin zur Spotify-Auflösung dienen, ihre Lernwerte werden nicht benutzt.
Spontane Musikwünsche verändern keine eigenen dauerhaften Geschmackspräferenzen.
Spotify kann diese Wiedergaben dennoch in seine eigenen Top-Listen aufnehmen.

## Fehlermeldungen und Grenzen

- **Spotify HTTP 429:** Eine gemeinsame Wartezeit schützt die Spotify-Aufrufe.
  Fehlendes, ungültiges oder nullwertiges `Retry-After` führt zu 30 Sekunden Ersatzwartezeit.
  Deren Ablauf garantiert nicht, dass Spotify wieder freigibt. SDK-Meldungen wie
  „Max Retries reached“ können zusätzlich vor unserer verständlichen Meldung erscheinen.
- **Claude-Timeout:** Interpretation hat 60 Sekunden Netzwerk-Zeitlimit, der
  musikalische Vergleich 90. Kein automatisches Wiederholen derselben Timeout-Anfrage;
  Hintergrund-Nachladen hat seine eigenen begrenzten Versuche mit Backoff.
- **Start nicht bestätigt:** Der Status nennt die zuletzt fehlende Bestätigung.
  Eine zusätzliche Startdiagnose zeigt angeforderten und gemeldeten Titel samt
  Track-URI, Album-Kontext und Gerät; es werden keine zusätzlichen API-Abfragen ausgelöst.
  Spotify prüfen und anschließend einen DJ-Befehl senden; keine Reauthentifizierung auf Verdacht.
- **AI wartet auf Antwort:** Wunsch konkretisieren. Ein unveränderter Prompt beseitigt
  keine fehlende Künstlerzuordnung oder tatsächlich mehrdeutige Aufnahme.
- **Standard braucht Leserechte:** `scripts/authorize_history.py` interaktiv ausführen.
- **Playback-Daten fehlen:** Keine automatische negative Bewertung und kein erzwungener Neustart.

Die Oberfläche bindet an `127.0.0.1`; sie ist kein eingerichteter Remote-Zugang.
Das Backend läuft auf Linux; die globalen Hotkeys und Mikrofonaufnahme sind
Windows-Clients. Linux-Desktop-Hotkeys werden nicht bereitgestellt.

## Dateien und Datenerhalt

| Datei / Bereich | Inhalt |
|---|---|
| `src/spotify_dj.py` | DJ-Steuerung, Playback, Filter, Standard-Mix und Musikwünsche |
| `src/playback_state.py` | Wiedergabezuordnung, Hördauer und Bewertungslogik |
| `src/ai_request.py`, `src/music_request.py`, `src/ai_session.py` | AI-Interpretation, Spotify-Auflösung, temporärer Kontext |
| `src/similarity_selection.py`, `src/background_pool.py` | Referenzvergleich und begrenztes Hintergrund-Nachladen |
| `src/personal_mix.py` | Persönliche Auswahl aus Spotify-Hördaten |
| `src/personal_director.py` | Temporäre Musikabschnitte und KI-Planung für „Standard“ |
| `src/dj_server.py`, `src/dj_dashboard.html` | Lokaler Server und Oberfläche |
| `src/instance_lock.py`, `src/shutdown_signal.py`, `src/json_store.py` | Instanzschutz, Beenden und atomare JSON-Schreibvorgänge |
| `scripts/authorize_history.py` | Interaktive Spotify-Freigabe |
| `data/dj_memory.json` | Alte Genre-Lerngewichte; ungenutzt, bleiben erhalten |
| `data/track_cache.json` | Künstlerkatalogcache, regulär sieben Tage gültig; Nachladen bei Bedarf |
| `data/recent_tracks.json` | Alte Genre-Historie; ungenutzt, bleibt erhalten |
| `data/discovered_artists.json` | Alte Künstler-IDs; nur lesend für Auflösung, kein Probe-Fortschritt mehr |
| `data/banned_tracks.json`, `data/banned_artists.json` | Dauerhafte Sperren |
| `data/dj.lock`, `data/server.lock`, `data/voice.lock` | Prozesssperren |
| `data/dj_input.txt`, `data/shutdown.signal` | Laufende Steuerung |
| `data/voice.log`, `data/dj_crash.log` | Voice-Diagnosen sowie DJ-Prozess-/Beendigungsdiagnosen |
| `data/dj_events.jsonl` und `.1` bis `.5` | Lokales Diagnoseprotokoll: bestätigte Songstarts, Musikblöcke, KI-Aufrufe mit Dauer, Versuchszahl, Ergebnis und geschätzten USD-Kosten. Automatisch angelegt, gitignored, maximal ungefähr 12 MiB. |

Das Diagnoseprotokoll beginnt mit dem nächsten DJ-Prozessstart und bleibt über
Neustarts erhalten. Zeitstempel sind in UTC; eine Session-ID trennt Prozessstarts.
Es enthält keine Prompts, vollständigen KI-Antworten oder Zugangsdaten. Songstarts
belegen keine vollständig gehörten Songs. `ai_finished` beschreibt den Modellaufruf
inklusive JSON-Verarbeitung; nachfolgende Spotify-/Blockvalidierung kann noch scheitern
(`block_failed`). Fehlende Kostendaten sind mit `unknown_cost` gekennzeichnet; ein
fehlendes Abschlussereignis kann auf einen unterbrochenen Prozess hinweisen.
Ältere Dateien rotieren automatisch (`.1` ist die jüngste Sicherung). Die Dateien
bleiben ausschließlich lokal und erzeugen keine zusätzlichen Dashboard-Meldungen.
| `.env`, `.cache-dj` | Zugangsdaten und Spotify-Token; niemals veröffentlichen |

Bestehende Lern-, Cache- und Authentifizierungsdaten **nicht zur Fehlerbehebung
pauschal löschen**. Vor Änderungen an solchen Dateien eine Sicherung erstellen.
Eine eventuell vorhandene alte `.cache` ist nicht der aktive DJ-Token und wird
nicht automatisch entfernt. Laufzeitdaten und Zugangsdaten sind in `.gitignore` erfasst.

## Nächste Verbesserungen

Auswahl vom 2. Dezember 2026. Die Punkte werden einzeln umgesetzt und getestet;
die Reihenfolge unten ist der Arbeitsplan, keine bereits implementierte Funktion.
Dashboard-Beschriftungen bleiben Englisch, DJ-Ansagen dürfen Deutsch bleiben.

1. [x] **Musikblock wechseln:** „Next block“ oberhalb des Logs wechselt im Standard-Modus
   sofort zum vorbereiteten nächsten Block. Ist keiner bereit, startet ein lokaler
   Ersatzblock aus dem Mix; eine neue KI-Richtung ist dann noch nicht garantiert.
   Laufende KI-Planung bleibt erhalten, es entsteht keine zusätzliche Anfrage durch
   den Button. Kein negatives Feedback für Song oder Künstler. Auch per Chat/Voice:
   „Musikblock wechseln“, „andere Richtung“ oder „next block“ im Standard-Modus.
   Mehrfachklicks innerhalb von drei Sekunden werden ignoriert. Live-Abnahme steht aus.
2. [x] **Entdeckungsgrad einstellen:** Im Standard-Modus öffnet „Mix“ einen Regler
   mit Familiar, Balanced (Standard) und Adventurous. Ziel ist ein Entdeckungsblock
   ungefähr alle fünf, drei bzw. zwei Blöcke; fehlende geeignete Quellen und lokale
   Ersatzblöcke können davon abweichen. Entdeckungen sind Vorschläge außerhalb der
   vorliegenden Hörhistorie, nicht garantiert noch nie gehörte Songs. Die Auswahl
   gilt für zukünftige Planungen, ohne aktuelle/vorbereitete Blöcke zu verwerfen.
   Sie wird automatisch in `data/mix_settings.json` gespeichert (gitignored und im
   NUC-Backup enthalten) und bleibt bei Neustarts erhalten. Fehlende/defekte Dateien
   verwenden Balanced. Der nächste Speichervorgang legt die Datei automatisch an.
   Live-Abnahme steht aus.
3. [x] **Verlauf im Dashboard:** „History“ oberhalb des Logs zeigt die letzten 100
   bestätigten DJ-Songstarts, neueste zuerst, mit lokaler Uhrzeit. „Play again“
   prüft den Titel erneut bei Spotify und spielt ihn ohne KI-Anfrage; der bisherige
   Modus und vorbereitete Blöcke bleiben erhalten. Ohne bisherigen Modus wird Standard
   verwendet. Gesperrte Titel/Künstler bleiben gesperrt. „Open in Spotify“ öffnet den
   Titel extern. Die Ansicht ist auch auf dem Handy nutzbar und per Refresh aktualisierbar.
   `data/listening_history.json` wird automatisch angelegt, ist gitignored, im NUC-Backup
   enthalten und bleibt über Neustarts erhalten. Erfassung beginnt ab Aktivierung;
   externe Spotify-Wiedergaben und unbestätigte Starts werden nicht aufgenommen.
   Songstarts belegen keine vollständig gehörten Songs. Live-Abnahme steht aus.
4. [x] **Standard-Session nach Neustart fortsetzen:** Aktiver und vorbereiteter Block,
   Musikrichtung, bis zu 24 zuletzt gewählte Titel, vier Blockbeschreibungen,
   Künstlerrotation und More/Less-Feedback bleiben erhalten. Gespeichert wird nach
   bestätigten Starts, vorbereiteten Blöcken und Feedback; auch beim Wechsel zu AI
   bleibt die Standard-Session gespeichert. „Standard“ setzt diese Auswahl fort.
   Ein Neustart startet keine Wiedergabe und übernimmt weder Gerät noch alte
   Playback-Bestätigung. Ein bereits gestarteter Titel wird als gespielt behandelt;
   es gibt kein sekundengenaues Fortsetzen. Spotify-Hördaten werden frisch geladen,
   aktuelle Sperren gelten weiterhin. Die atomar geschriebene Datei
   `data/standard_session.json` wird automatisch angelegt, bleibt lokal/gitignored
   und ist im NUC-Backup enthalten. Fehlende/ungültige Dateien starten einen frischen
   Mix. KI-Gesprächsverläufe werden nicht gespeichert. Live-Abnahme steht aus.
5. [x] **Sprachsteuerung direkt vom Handy:** Mic/Stop/Cancel und DE/EN im Dashboard;
   kurze Browseraufnahme, Transkription über den NUC, Text vor Send korrigierbar.
   Berechtigungsfehler, Abbruch, Uploadgrenzen und Erkennungsfehler sind getestet.
   Live-Abnahme auf dem iPhone einschließlich Home-App steht aus.
6. [ ] **Abwechslung anhand der Diagnoseprotokolle verbessern:** Nach ausreichender
   Alltagsnutzung Künstler-/Songwiederholungen, Musikblöcke und KI-Wiederholungsversuche
   auswerten. Nur durch die Daten begründete Änderungen vornehmen. Die Protokollierung
   ist bereits aktiv; Auswertung kann parallel zu den anderen Punkten erfolgen.
   Erste Auswertung am 03.12.: Zu lange KI-Richtungsbeschreibungen werden wie Titel
   und Ansagen gekürzt, statt den Musikblock zu verwerfen und neue KI-Versuche
   auszulösen. Validierungsfehler enthalten jetzt ihren konkreten Grund im
   Diagnoseprotokoll; angenommene More/Less-Votes werden mit Song und Richtung erfasst.
   Nach gescheiterten Entdeckungen dürfen bekannte Quellen die KI-Planung wieder
   in Gang bringen; die vollständige Pool-Ausschlussliste verhindert vermeintlich
   neue Vorschläge aus nicht sichtbaren Teilen des Hörverlaufs. More erhält einen
   bevorzugten Platz am Anfang lokaler Ersatzblöcke. Planungen protokollieren ihre
   verwendeten Votes; lokale Ersatzblöcke werden ausdrücklich gekennzeichnet.
   Weitere Alltagsauswertung bleibt offen.
   Auswertung vom 22.12.: Vorbereitete und aktive Blöcke werden bei jeder Auswahl
   erneut gegen die letzten 24 Standard-Titel geprüft. Sind keine frischen Titel
   verfügbar, erweitert der lokale Ersatzmix die Quelle und verwendet nötigenfalls
   die am längsten nicht gespielten Songs. Der letzte Song wird nur dann erneut
   gewählt, wenn kein anderer erlaubter Titel im gesamten Pool verfügbar ist.
   Discovery schließt zusätzlich alle Songs mit gespeicherten Standard-Abspielungen
   aus (bis zu 1000 Identitäten im Session-Checkpoint, auch nach Neustarts).
   Die begrenzten KI-Quellenstichproben bevorzugen nicht kürzlich gespielte und
   seltener gestartete Songs, damit geeignete Titel hinter den ersten zwölf
   Quelleinträgen sichtbar bleiben. Kleine Blöcke werden nicht beliebig aufgefüllt.
   Liefert Discovery nach der Spotify-Prüfung keinen geeigneten Song, wird nach
   Möglichkeit ein lokaler Favoriten-/Recent-Block ohne weitere KI-Anfrage
   vorbereitet und als Ersatz protokolliert. Fehlen auch dort frische Titel,
   bleiben die begrenzten Wiederholungsversuche mit Wartezeit erhalten.
   Nach der Folgeauswertung vom 23.12. berücksichtigt der Rhythmus auch einen
   begonnenen lokalen Ersatz für einen erfolglosen Discovery-Versuch: Danach
   folgen bei Familiar vier, bei Balanced zwei und bei Adventurous ein bekannter
   Block vor der nächsten planmäßigen Entdeckung. Die Musik bleibt korrekt als
   Favoriten/Recent bezeichnet. Der Versuchsmarker wird mit Queue und Blockverlauf
   gespeichert; ein Neustart setzt den Abstand nicht zurück. Ein nur vorbereiteter
   oder abgebrochener Start verbraucht keinen Platz im Blockrhythmus.
   `block_candidate_rejected` protokolliert Künstler, Titel, Prüfphase und Grund:
   bekannt, bereits/kürzlich gespielt, doppelte Aufnahme/Vorschlag, falsche Quelle,
   Künstler-/Referenzlimit, ungültige Modellfelder, Künstler-/Songauflösung oder
   Spotify-Auswahlfilter. Bei Filterablehnungen werden bis zu drei passende
   Spotify-Treffer mit URI, Titel, Dauer und Verfügbarkeit erfasst. Netzwerkfehler
   enthalten nur den Fehlertyp, keine Transportmeldungen oder Zugangsdaten.
   `discovery_finished` trennt brauchbare Entdeckungen von erfolglosen Versuchen
   und enthält Vorschlags-/Trefferzahlen. Eine `planning_id` verbindet Planung,
   Ablehnungen, Ergebnis und vorbereiteten/gestarteten Block; Prompts und vollständige
   Modellantworten werden weiterhin nicht protokolliert. Bereits bekannte Vorschläge
   werden vor zusätzlichen Spotify-Suchen ausgeschlossen.
   Korrektur nach der Auswertung vom 29.12.: Bereits gespielte Titel werden bei
   Discovery vor den Künstler-/Referenzlimits entfernt. Die KI erhält zusätzlich
   lesbare Künstler-/Titelnamen aus dem bestätigten DJ-Verlauf. Das Antwortschema
   erlaubt für `based_on` ausschließlich die tatsächlich vorhandenen Referenzindizes
   (numerische `enum`-Liste statt nicht unterstützter minimum/maximum-Grenzen).
   `data/recording_history.json` speichert bis zu 1000 bestätigte DJ-Starts, mit
   angeforderter und tatsächlich gestarteter Aufnahme, Titelidentitäten, URIs und
   vorhandenen ISRCs. Die letzten 24 Starts gelten auch über AI/Standard-Wechsel und
   Neustarts hinweg für den Standard-Wiederholungsschutz; explizite AI-Wünsche werden
   dadurch nicht verboten. Beim ersten Start werden vorhandene Songstart-Metadaten
   aus den begrenzten Diagnoseprotokollen übernommen, ohne zusätzliche Spotify-Abfragen.
   Der Verlauf bleibt lokal/gitignored und gehört zum bestehenden DJ-Backup. Die
   tatsächliche Discovery-Trefferquote wird nach weiterer Nutzung erneut geprüft.
   Blockvorbereitung protokolliert konkrete Kandidaten; Block- und Songstarts
   erhalten eine über Neustarts gespeicherte Block-ID für die nächste Auswertung.
   Die Blockplanung fordert außerdem strukturierte JSON-Ausgaben über das
   API-Antwortschema an; Quellen, Songanzahl, Referenzindizes und Spotify-Treffer
   werden danach weiterhin lokal validiert.

7. [ ] **Später: Songtitel nicht als Fehler einfärben:** Die Log-Farbzuordnung
   markiert z. B. „beastboy — ERROR“ fälschlich rot, weil die Fehlersuche vor der
   Song-Erkennung läuft. Songzeilen zuverlässig von Diagnosemeldungen unterscheiden;
   echte Fehler mit Künstler-/Titelangaben müssen weiterhin als Fehler erkennbar
   bleiben. Reiner Anzeigefehler ohne Einfluss auf die Wiedergabe; aktuell zurückgestellt.

**Eventuell später:** Gute Entdeckungen direkt in eine ausgewählte Spotify-Playlist
speichern. Aktuell nicht zur Umsetzung vorgesehen.

Nicht eingeplant: Geräteauswahl, „Warum dieser Song?“, Sleep-Timer, KI-Budgetlimit
und zusätzliche automatische Verbindungswiederherstellung.

## Entwicklung und Tests

```powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -q
node --test tests/test_progress_ui.cjs
git diff --check
```

Python-Tests mocken Spotify, Claude und Mikrofonzugriffe. Windows-Lifecycle-Tests
starten isolierte Testprozesse und lokale Testserver, keine echte Wiedergabe.
Node wird nur für die JavaScript-Tests benötigt. Automatisierte Tests ersetzen
nicht die Live-Prüfung von OAuth, Geräten, Mikrofon und musikalischer Qualität.

Nach Playback-Änderungen insbesondere Start, Skip, Pause/Fortsetzen, natürlichen
Übergang, manuellen Songwechsel und Gerätewechsel prüfen. Für Referenz-Anfragen
auch Hintergrund-Nachladen und einen Anfragewechsel während des Nachladens testen.

### Mobile Bedienung

Auf schmalen Displays bleiben Standard, Skip, More und Less direkt erreichbar.
Playing/Paused steht neben dem aktuellen Song. Das Drei-Punkte-Menü enthält
Start/Quit DJ und die Sperraktionen. Settings
bündelt Mix, Log-Details, Kosten/Guthaben, Hintergrund und Sprachwahl. Beim Schreiben
blenden sich Kopfzeile und Wiedergabesteuerung aus. Maus-Hover gilt nur mit einer
feinen, hoverfähigen Zeigereingabe; Touch-Tipps hinterlassen keinen Button-Fokus.
Aktive Modi, Aufnahme und eingeschaltete Optionen behalten ihre Statusfarbe.
Menüs öffnen mit Fokus auf der Überschrift, damit Close nicht als ausgewählt erscheint;
Tastatur-Fokus auf Bedienelementen bleibt sichtbar.

Settings, DJ actions und History schließen auch durch einen Tipp auf den
abgedunkelten Hintergrund. Ziehen oder Scrollen aus dem Menü heraus schließt es nicht.
