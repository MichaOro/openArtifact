# Unabhängiges Review des Security Audits OpenArtifact — 2026-11-28

| | |
|---|---|
| Gegenstand | [SECURITY_AUDIT_2026-11-28.md](SECURITY_AUDIT_2026-11-28.md) (im Folgenden „der Audit“) |
| Untersuchter Stand | Branch `feat/github-node-writes`, Commit `a7ad995d8e387a72362f21874b4435819fafc556` |
| Rolle | Unabhängiger Reviewer. Keine Änderung an Code, Tests, Konfiguration oder ADRs; einzige neue Datei ist dieser Bericht |
| Arbeitsmittel | Eigene Code-Lektüre, eigene Proben in einem Scratch-Verzeichnis außerhalb des Repositorys, ein eigens gebautes Image in Wegwerf-Containern, Read-only-Abfragen der GitHub-Einstellungen |

Alle Zeilenangaben beziehen sich auf den Commit `a7ad995`.

---

## 1. Executive Summary

Der Audit ist in seinen Kernaussagen belastbar. Von den 16 beauftragten Findings habe ich 12 mit eigener Evidenz bestätigt und 4 teilweise bestätigt; keines ist als Ganzes widerlegt. Das zusätzliche Finding SA-17 ist ebenfalls bestätigt.

Der Audit liegt an vier Stellen falsch oder zu optimistisch:

1. **Er unterschätzt SA-01.** Der Audit schreibt, im Container sei der Secret Key durch `PR_SET_DUMPABLE` geschützt, und legt damit nahe, die gespeicherten Credentials seien dort sicher. Das stimmt für den Schlüssel, nicht für die Werte. Im gehärteten Container habe ich reproduziert: Ein Execute-Command-Prozess ohne jedes zugewiesene Secret verschafft sich über die beschreibbare Datenbank API-Zugriff und liest damit einen gespeicherten Credential-Wert im Klartext aus. Die Verschlüsselung des Credential Stores ist gegenüber Execute Command keine Grenze.
2. **Eine Aussage zur Prozessbereinigung ist widerlegt.** Laut Audit werden Prozesse, die sich mit `setsid` aus der Prozessgruppe lösen, „über den Marker beim nächsten Start gefunden“. Reproduziert ist das Gegenteil: Ein solcher Prozess überlebt das Ende des Knotens, den Timeout und den Abbruch, und die Bereinigung findet ihn nicht, weil der Registry-Eintrag beim regulären Ende gelöscht wird.
3. **Es gibt keine Isolation zwischen parallelen Ausführungen.** Der Audit behandelt nur die Grenze zwischen Code und Anwendung. Reproduziert: Ein Knoten liest die Secrets, den Code und den Kontext eines gleichzeitig laufenden anderen Knotens.
4. **Zwei Detailaussagen sind falsch.** `/tmp` ist im Container `noexec` gemountet (der Audit sagt das Gegenteil). Der Read-only-Filter für MCP-Tools gilt nur für den GitHub-MCP-Knoten, nicht für beliebige MCP-Server, und lässt Tools ohne Hinweis durch.

Zwei Annahmen des Audits habe ich von der Hypothese zur reproduzierten Tatsache gemacht: die Zombie-Akkumulation ohne Init-Prozess (SA-13) und das Beenden der Anwendung durch ein Signal aus dem Code-Prozess (SA-01, im Container per `SIGTERM`, nicht per `SIGKILL`).

Die Lage des Repositorys ist schlechter als im Audit beschrieben: Dependabot-Alerts sind ganz abgeschaltet, und die letzten beiden CI-Läufe auf `main` sind rot (Browser-Tests), wodurch der Docker-Smoke-Job dort übersprungen wurde.

**Production Readiness in einem Satz:** Für einen einzelnen Eigentümer mit Token, TLS-Proxy und ausgeschaltetem Execute Command ist der Stand mit Warnungen einsetzbar; mit eingeschaltetem Execute Command ist er nur dann vertretbar, wenn jeder Code, den ein Knoten ausführt, und alles, was dieser Code nachlädt oder verarbeitet, dem Betreiber gleichgestellt ist.

**Die empfohlene Worker-Architektur des Audits** geht in die richtige Richtung, erfüllt ihre Ziele in der beschriebenen Form aber nicht vollständig: Ein langlebiger Worker, der pro Job forkt, trennt Code von der Anwendung, aber nicht Job von Job. Details in Abschnitt 9.

---

## 2. Prüfgrundlage und untersuchter Repository-Stand

| Angabe des Audits | Eigene Prüfung | Ergebnis |
|---|---|---|
| Branch `feat/github-node-writes` | `git branch --show-current` | stimmt |
| Commit `a7ad995d8e387a72362f21874b4435819fafc556` | `git rev-parse HEAD` | stimmt; der Prüfstand existiert unverändert |
| `main` @ `0a5a9a8` | `git rev-parse main origin/main`, `git ls-remote origin` | stimmt; lokal und remote identisch (`0a5a9a80a7ba…`) |
| 44 Commits vor `main` | `git rev-list --count main..HEAD` = 44, `HEAD..main` = 0 | stimmt |
| 216 Pfade, 298 Operationen im OpenAPI-Schema | eigene Auswertung von `/openapi.json` | stimmt |

Weitere Feststellungen:

- Der Arbeitsbaum enthält zwei nicht versionierte Einträge: `ARCHITECTURE_REMEDIATION_MANDATE.md` und `docs/security/`. Der Audit selbst ist also nicht eingecheckt.
- Der Branch ist nicht auf dem Remote vorhanden (`git ls-remote` listet ihn nicht). Er ist damit nie durch die CI gelaufen.
- Lokal existieren neuere Branches (`integration/core-pipeline` und `feat/security-hardening`, beide `82910ca`, 79 Commits vor dem Prüfstand). Sie waren nicht Gegenstand; `feat/security-hardening` enthält zum Prüfzeitpunkt keine Sicherheitsänderungen.
- Änderungen des Branches gegenüber `main` in sicherheitsrelevanten Kernmodulen: nur `credentials/store.py` (+16 Zeilen). `security.py`, `api/hardening.py`, `engine/code_runner.py`, `oidc.py` und `engine/http_runner.py` sind gegenüber `main` unverändert. Die Kernbefunde gelten daher auch für `main`; das habe ich aus dem Diff geschlossen, nicht auf `main` neu gemessen.

**Einschränkung der Umgebung:** Lokal gibt es kein `uv` und keine aus `uv.lock` installierte Umgebung. Tests, Ruff und mypy liefen mit den im System installierten Paketen (Python 3.12.3). Stichproben zeigen übereinstimmende Versionen (FastAPI 0.165.0, Starlette 1.10.0, pytest 9.2.0, mypy 2.4.1), Ruff weicht ab (lokal 0.17.5, Lock 0.17.6). Das Docker-Image wurde dagegen exakt aus `uv.lock` gebaut.

---

## 3. Methodik und Evidenzmodell

Jede Aussage dieses Berichts trägt eine der folgenden Evidenzstufen:

| Kürzel | Bedeutung |
|---|---|
| **R** | selbst reproduziert (eigene Probe, Ergebnis in Abschnitt 13) |
| **T** | durch eigenen Code-Trace bestätigt |
| **E** | durch einen bestehenden Test belegt, dessen Inhalt ich gelesen habe |
| **D** | lediglich dokumentiert |
| **H** | theoretisch möglich, nicht reproduziert |
| **N** | nicht überprüfbar mit den verfügbaren Mitteln |

Vorgehen:

1. Den Audit als Liste von Behauptungen gelesen, ohne Referenzen zu übernehmen.
2. Selbst gelesen: `security.py`, `api/hardening.py`, `app.py`, `config.py`, `cli.py`, `oidc.py`, die Login-Routen in `web/routes.py`, `credentials/` (Crypto, Store, Service, Tokens, Refs, Testing), `api/credentials.py`, `engine/code_runner.py`, `engine/code_registry.py`, `engine/executors.py`, `engine/http_runner.py`, `engine/sqlite_runner.py` (Guard-Logik), `engine/guard_views.py`, `agents/tools.py`, `agents/local_tools.py`, `agents/mcp_client.py` (Transport und Verbindungsaufbau), `agents/board_tool_names.py`, `agents/board_toolbox.py`, den Kopf von `api/mcp.py`, `Dockerfile`, `scripts/docker-entrypoint.sh`, `deploy/docker-compose.yml`, alle Workflows und `dependabot.yml`.
3. Eigene Proben gegen den echten Code geschrieben und ausgeführt (Abschnitt 13).
4. Das Image gebaut, den Smoke-Test des Projekts ausgeführt und die Isolation in einem Wegwerf-Container geprüft, der wie `deploy/docker-compose.yml` gestartet wurde.
5. Die GitHub-Einstellungen read-only abgefragt.

**Nicht selbst gelesen** (Aussagen dazu sind entsprechend gekennzeichnet): `engine/github_runner.py`, `engine/postgres_runner.py`, der Großteil von `engine/runner.py` und `engine/context.py`, `events.py`, die Templates und das JavaScript der Oberfläche, die Migrationen.

---

## 4. Unabhängige Architektur- und Bedrohungsmodellbewertung

### 4.1 Was das Projekt verspricht

Das Modell ist ein Rechte-Niveau: Wer das Token hält, ist Betreiber. Es gibt keine Rollen, keine Objektautorisierung und keine Mandanten. Der Audit übernimmt dieses Modell als Maßstab; das ist richtig, hat aber eine Folge, die er nicht zu Ende denkt.

### 4.2 Wo das Modell tatsächlich bricht

Das Modell „Token-Inhaber = Betreiber“ sagt etwas über **Personen**. Es sagt nichts über **Code und Daten**, die im Namen dieser Person verarbeitet werden. Die realistischen Bruchstellen sind deshalb weniger „ein Token leakt“ als:

1. **Ein Skript eines Execute-Command-Knotens verarbeitet fremde Eingaben.** Der Kontext (`context.json`) enthält Ausgaben früherer Knoten: HTTP-Antworten, Agent-Antworten, Kartentexte. Der Code-Text selbst wird nicht mit Platzhaltern gefüllt (**T**: `executors.py` L222-232 übergibt `config["code"]` unverändert), eine Einschleusung über die Vorlage gibt es also nicht. Ein Skript, das Werte aus dem Kontext ungeprüft in eine Shell-Zeile einsetzt, öffnet die Lücke aber selbst. Dann läuft fremd bestimmter Code mit allen Folgen aus SA-01.
2. **Ein Skript lädt etwas nach** (`pip install`, `curl | sh`, ein Git-Checkout). Eine kompromittierte Abhängigkeit hat dann denselben Zugriff.
3. **Ein Agent mit dem Execute Command Tool** reicht Modellargumente an ein Skript weiter (`local_tools.py` L200-211). Der Code stammt vom Autor, die Argumente vom Modell. Die Sicherheit hängt allein am Skript.
4. **Ein Browser im Open Mode** (SA-04).
5. **Ein geleaktes verwaltetes Token** (SA-02).

In den Fällen 1 bis 3 ist der Angreifer nicht der Token-Inhaber. Genau dort zählt, ob Execute Command eine Grenze hat, und genau dort hat es keine.

### 4.3 Die fünf Isolationsebenen

Der Auftrag verlangt die Unterscheidung dieser Ebenen. Ist-Zustand im Compose-Deployment mit eingeschaltetem Execute Command:

| Ebene | Vorhanden? | Evidenz |
|---|---|---|
| Host gegenüber Container | Ja, mit Docker-Standardmitteln: non-root (UID 1000), keine Capabilities (`CapEff` = 0), `NoNewPrivs` = 1, Seccomp-Filter aktiv, Read-only-Root, kein Docker-Socket | **R** (Probe C1) |
| Anwendung gegenüber Code-Prozess | **Nein.** Gleiche UID, gleiches Dateisystem, gleicher Netz- und PID-Namespace. Geschützt ist nur der Speicher und die Umgebung von PID 1 | **R** (C1, C2) |
| Job gegenüber Job | **Nein.** Umgebung, Arbeitsverzeichnis und Kontext paralleler Jobs sind gegenseitig lesbar | **R** (P3) |
| Job gegenüber seiner eigenen Lebenszeit | **Nein.** Ein abgelöster Prozess überlebt Timeout und Abbruch | **R** (P2, C3) |
| Workspace gegenüber Workspace | Nicht anwendbar; es gibt keine Workspaces | **T** |

Die Docker-Härtung ist eine Grenze zwischen Host und Container. Sie ist keine Grenze zwischen einzelnen Ausführungen und keine zwischen Code und Anwendungsdaten. Der Audit benennt das für die zweite Zeile richtig und übersieht die dritte und vierte.

---

## 5. Gesamtbewertung des ursprünglichen Audits

**Stärken:** Die Code-Referenzen, die ich nachgeprüft habe, stimmen fast durchgehend bis auf die Zeile. Die Reproduktionen zu SA-04 und SA-08 ließen sich exakt nachstellen. Der Audit trennt sauber zwischen Default und aktivierter Option und erfindet keine Findings.

**Schwächen:**

- Die Isolationsprobe lief nur nativ, nicht im Container. Dadurch fehlen die containerspezifischen Befunde (PID 1 und Signale, `noexec`, Zombies) oder sind falsch.
- Die Probe prüfte nur „lesbar/erreichbar“, nicht die Folgekette. Dadurch bleibt die Aussage zum Credential Store zu freundlich.
- Prozesslebensdauer und Job-zu-Job-Isolation wurden nicht geprüft.
- Die Aussage zur Bereinigung von `setsid`-Prozessen ist aus der Dokumentation des Moduls übernommen, nicht geprüft.
- Der CI-Zustand von `main` wurde nicht abgefragt, obwohl der Audit sich auf „die CI startet das Image so“ stützt.
- Die Priorisierung der Roadmap setzt Repository-Gates vor alles andere, obwohl es bisher kein einziges Release und kein Tag gibt.

**Urteil:** Ein sorgfältiger, ehrlicher Audit mit korrekter Grundaussage, dessen wichtigster Abschnitt (Execution) zu flach geprüft ist und dessen Architekturempfehlung daraus eine Lücke erbt.

---

## 6. Finding-by-Finding-Review

### Vergleichsmatrix

| Finding | Ursprüngliches Urteil | Eigenes Urteil | Severity vorher | Severity neu | Evidenz |
|---|---|---|---|---|---|
| SA-01 Execute Command ohne Isolation | CONFIRMED | **CONFIRMED**, unterschätzt | High (bei Aktivierung) | High (bei Aktivierung); Default: nicht ausnutzbar | **R** Proben P1, C1, C2, C4 |
| SA-02 Rechte verwalteter Tokens | CONFIRMED | **CONFIRMED**, unvollständig | Medium | Medium | **R** Probe „SA-02“ |
| SA-03 Sessions ohne Widerruf | CONFIRMED | **CONFIRMED** | Medium (OIDC) / Low | Medium (OIDC) / Low | **R** Probe „SA-03“; **T** `security.py` L119-146 |
| SA-04 DNS-Rebinding im Open Mode | CONFIRMED | **CONFIRMED** | Medium | Medium | **R** Probe „SA-04“ |
| SA-05 Kein Security Audit Trail | CONFIRMED | **CONFIRMED** | Medium | Low (Single-User) / Medium (SSO mit mehreren Personen) | **T**; **R** Probe C2 (kein Event) |
| SA-06 Supply Chain und CI | CONFIRMED | **CONFIRMED**, Lage schlechter | Medium | Medium | **R** `gh api`; **T** Workflows |
| SA-07 Keine Key-Rotation | CONFIRMED | **CONFIRMED** | Low | Low | **T** `credentials/crypto.py` L23-59 |
| SA-08 500 ohne Security-Header | CONFIRMED | **CONFIRMED** | Low | Low | **R** Probe „SA-08“ |
| SA-09 API-Contract (422, Pagination) | CONFIRMED | **CONFIRMED** (422); Pagination **N** | Low | Informational | **R** Probe „SA-09“ |
| SA-10 Rate Limiting | PARTIALLY_CONFIRMED | **PARTIALLY_CONFIRMED** | Low | Low | **R** (schwaches Token akzeptiert); **T** `web/routes.py` L296-298 |
| SA-11 Execution Limits | CONFIRMED | **PARTIALLY_CONFIRMED** (unvollständig) | Low | Low | **R** (Default 0); **T** `limits.py` L23; **R** P2 |
| SA-12 SSRF-Randfälle | PARTIALLY_CONFIRMED | **PARTIALLY_CONFIRMED** | Low | Informational bis Low | **R** Probe SSRF |
| SA-13 Container Security | CONFIRMED / NEEDS_VALIDATION | **PARTIALLY_CONFIRMED** (ein Punkt widerlegt, einer neu belegt) | Low | Low | **R** Proben C1, C3 |
| SA-14 Doku-Abweichungen | CONFIRMED | **CONFIRMED** | Informational | Informational | **T** `security.md` L122-123, `operations.md` L82 |
| SA-15 Backup und Restore | CONFIRMED | **CONFIRMED** | Low | Low | **T** `operations.md` L158-196; Suche in `tests/` |
| SA-16 Agent, MCP, Prompt Injection | CONFIRMED | **PARTIALLY_CONFIRMED** (eine Aussage falsch) | Informational | Low | **T** `mcp_client.py` L325-336, `tools.py` L297-312 |
| SA-17 OIDC-Claims | CONFIRMED / NEEDS_VALIDATION | **CONFIRMED** (Code) | Low | Low | **T** `oidc.py` L322-343 |

---

### SA-01 — Execute Command ohne Isolationsgrenze

**Behauptung des Audits:** Der Kindprozess läuft mit UID, Dateisystem und Netz der Anwendung; Token und Secret Key sind geschützt; die Datenbank ist les- und beschreibbar; im Container bleibt der Schaden auf den Container begrenzt und der Schlüssel geschützt.

**Eigene Evidenz:**

| Aussage | Nativ (P1) | Im gehärteten Container (C1) |
|---|---|---|
| Umgebung und Speicher des Elternprozesses lesbar | Nein (`PermissionError`) **R** | Nein (`PermissionError` auf `/proc/1/environ` und `/proc/1/mem`) **R** |
| Umgebung des Kindes | nur `HOME`, `LANG`, `PATH`, Marker **R** | ebenso **R** |
| Datenbank lesbar und beschreibbar | Ja, Zeile geschrieben **R** | Ja **R** |
| Loopback erreichbar | Ja **R** | Ja, `/health` der Anwendung antwortet 200 **R** |
| DNS und Netz nach außen | nicht geprüft | DNS löst auf; Default-Gateway vorhanden **R** |
| Signal an die Anwendung | `kill(ppid, 0)` erlaubt **R** | `SIGKILL` an PID 1 wirkungslos; **`SIGTERM` beendet die Anwendung**, Container endet mit Exit 0 **R** |
| Home des Benutzers lesbar | Ja **R** | leer (nur Shell-Profile) **R** |
| Root-Dateisystem beschreibbar | — | Nein (`Read-only file system`) **R** |
| Docker-Socket | — | nicht vorhanden **R** |
| Neue Namespaces anlegbar | — | Nein (`unshare` für User- und Netz-Namespace: `Operation not permitted`) **R** |

**Rekonstruierter Angriffspfad (C2, reproduziert im Wegwerf-Container):**

1. Der Betreiber hat einen Credential-Wert gespeichert.
2. Ein Execute-Command-Knoten, dem **kein** Secret zugewiesen ist, schreibt direkt in die SQLite-Datei einen eigenen Eintrag für ein verwaltetes Token. Tokens werden als SHA-256-Hash ohne Bezug zum Secret Key geprüft (`credentials/tokens.py` L1-8, `service.py` L406-440).
3. Das selbst gewählte Token wird von der API akzeptiert (`/api/tasks`: 200, `/api/credentials`: 200).
4. Mit diesem Zugang lässt sich ein weiterer Knoten anlegen, dem das Secret zugewiesen ist. Der Knoten gibt den Wert in einer Form aus, die die Maskierung nicht kennt. In der Probe kam der Wert vollständig zurück; die unveränderte Form wurde korrekt zu `***` maskiert.
5. Für das eingeschleuste Token existiert kein Eintrag im Credential-Verlauf (`/api/credentials/…/events` liefert `[]`).

**Bewertung gegenüber dem Audit:**

- Der Kern ist bestätigt.
- **Unterschätzt:** Der Satz „Im Container kommt der Schlüssel aus `env_file` … und ist durch `PR_SET_DUMPABLE` geschützt“ ist für den Schlüssel richtig. Er darf nicht als Schutz der Credential-Werte gelesen werden. Die Anwendung selbst entschlüsselt auf Anfrage für jeden, der API-Zugriff hat, und API-Zugriff kann sich der Code-Prozess selbst verschaffen. Die Liste „Secrets pro Knoten“ ist damit ebenfalls keine Grenze.
- **Korrektur:** „Elternprozess signalisierbar (DoS)“ gilt im Container nur für Signale, die PID 1 behandelt. `SIGTERM` führt zu einem geordneten Ende; mit `restart: unless-stopped` startet der Container neu, laufende Runs werden unterbrochen.
- **Fehlt:** Prozesslebensdauer (N-01) und Job-zu-Job-Isolation (N-02).

**Voraussetzungen:** `OPENARTIFACT_CODE_NODES_ENABLED=true` und ein Weg, auf dem fremd bestimmter Code oder fremd bestimmte Eingaben in einen Knoten gelangen (Abschnitt 4.2). Im Default ist der Schalter aus; dann ist nichts davon ausnutzbar (**T** `executors.py` L212-215).

**Auswirkung:** vollständige Kompromittierung der Anwendungsdaten und aller gespeicherten Credentials; dauerhafter, im Verlauf unsichtbarer Zugang; Zugriff auf alles, was der Container im Netz erreicht.

**Severity:** High bei Aktivierung (wie der Audit). Die Begründung ist stärker als im Audit.

**Empfehlung des Audits (WP-S2):** Richtung richtig, in der beschriebenen Form unvollständig; siehe Abschnitt 9.

---

### SA-02 — Rechte verwalteter API-Tokens

**Eigene Evidenz (R):** Ein verwaltetes Token mit Scope `api`

- erzeugt ein weiteres `api`-Token (201),
- rotiert ein fremdes Token (200), schaltet es ab (200) und **löscht es (204)**,
- bleibt nach dem Widerruf seines Erzeugers nicht betroffen: das Kind-Token antwortet weiter mit 200,
- löscht sich selbst (204) und beendet damit den eigenen Zugang.

Ein Token vom Typ `mcp_access_token` öffnet `/api` und `/api/v1` nicht (401) und `/mcp` schon (200). Die Scope-Trennung zwischen MCP und API wirkt (**R**).

**Ergänzung zum Audit:**

- Das Löschen fremder Credentials nennt der Audit nicht. Für externe Credentials bedeutet das den Verlust des gespeicherten Werts (`service.py` L602-627, **T**).
- Der Verlauf nennt keinen Urheber. Das Ereignis „created“ des Kind-Tokens enthält nur den Typ (**R**); `_event` schreibt kein Actor-Feld (`service.py` L274-285, **T**). Wer ein Token erzeugt hat, ist nachträglich nicht feststellbar.
- Siehe auch N-04: Über die Credential-Verwaltung ist ein gespeicherter Wert an eine andere Adresse umlenkbar (nur Code-Trace).

**Severity:** Medium. Im erklärten Modell ist die Gleichstellung dokumentiert; das Finding ist das fehlende „least privilege“ für Integrations-Tokens und die fehlende Kaskade beim Widerruf.

**Empfehlung des Audits (WP-S3):** richtig und verhältnismäßig. Ergänzen: `DELETE /api/credentials/{ref}` und `PATCH` (Adresse) in die geschützten Routen aufnehmen; `created_by` ist Voraussetzung für die Kaskade, nicht Option.

---

### SA-03 — Session-Management

**Eigene Evidenz:** Der Cookie-Wert ist `<Zeit>.<64 Hex-Zeichen>` (**R**). Ein kopiertes Cookie liefert nach `POST /logout` weiter 200 (**R**). `_signature` bindet nur Zeit, Token und Secret Key ein, keine Session-ID und keine Identität (`security.py` L119-122, **T**). SSO- und Token-Login setzen dasselbe Cookie (`web/routes.py` L299-309 und L316-329, **T**). Cookie-Attribute: `HttpOnly`, `SameSite=Strict`, `Max-Age` 30 Tage (**R**).

**Bewertung:** vollständig bestätigt. Die Staffelung der Severity (Medium mit OIDC, Low im reinen Token-Betrieb) ist richtig: Im Token-Betrieb hat der Angreifer mit einem kopierten Cookie nichts, was er mit dem Token nicht auch hätte, außer dass die Rotation des Tokens das Cookie ebenfalls beendet.

**Empfehlung (WP-S4):** richtig. Für den reinen Token-Betrieb ist eine volle Session-Tabelle mehr, als das Risiko verlangt; eine kürzere Lebensdauer und ein serverseitiger Zähler „gültig ab“ (ein Logout-überall) würden dort genügen. Für OIDC ist die Session-Tabelle mit `sub` die richtige Lösung.

---

### SA-04 — DNS-Rebinding im Open Mode

**Eigene Evidenz (R):** Ohne Token und mit `Host`/`Origin` einer fremden Domain:

- `GET /api/tasks`, `/api/secrets`, `/api/credentials`, `/api/pipelines`, `/api/actions`, `/api/settings/run-limits`: 200
- `POST /api/tasks`: 201 (Karte angelegt)
- Aktion anlegen: 201; HTTP-Knoten anlegen: 201; **Execute-Command-Knoten anlegen: 201**
- Secret speichern: 409; internes Token anlegen: 409; `/api/v1` und `/mcp`: 401

Der Audit nennt als Reproduktion nur Lesezugriffe und einen abgelehnten Schreibzugriff. Tatsächlich sind Schreibzugriffe auf Board und Graphen möglich. Ein angelegter Execute-Command-Knoten läuft im Open Mode nicht (`executors.py` L214-215, **T**); er läuft aber, sobald der Betreiber später ein Token setzt und den Schalter einschaltet. Das ist ein Persistenzpfad, den der Audit nicht nennt (**H**: die spätere Ausführung habe ich nicht nachgestellt).

Im Token-Betrieb ist Rebinding wirkungslos: Die fremde Domain erhält das Cookie nicht, und ohne Credentials antwortet das Gate mit 401 (**R**).

**Severity:** Medium. Einverstanden.

**Empfehlung (WP-S5):** richtig, einfach und ohne Nebenwirkung für Compose (der Browser spricht `localhost` oder `127.0.0.1` an). Der Test `test_without_an_allowed_hosts_list_every_host_is_accepted` schreibt das heutige Verhalten fest und muss mit der Änderung bewusst ersetzt werden.

---

### SA-05 — Security Audit Trail

**Eigene Evidenz:** `CredentialEvent` hat die Felder `credential_id`, `name`, `action`, `detail`, `at` und keinen Actor (`models/credentials.py` L113-124, **T**). Activity ist auf 500 Einträge pro Artefakt begrenzt (`activity/recorder.py` L18, L63-76, **T**). Ein fehlgeschlagener Login erzeugt nur die Verzögerung (`web/routes.py` L296-298, **T**). Ein direkt in die Datenbank geschriebenes Token hat keinen Verlauf (**R**, C2).

**Abweichung:** Der Audit schreibt, der Actor eines Credential-Events sei „nicht zuverlässig“. Es gibt gar kein Actor-Feld.

**Severity:** Für einen einzelnen Eigentümer Low: Es fehlt ein Nachweisinstrument, keine Schutzfunktion. Mit SSO für mehrere Personen Medium.

**Empfehlung (WP-S6):** fachlich richtig, im Umfang für das Einsatzmodell zu groß. Solange Execute Command die Tabelle frei beschreiben kann, ist „append-only“ nicht durchsetzbar; die optionale Kopie nach stdout ist deshalb der wertvollere Teil und sollte der erste Schritt sein, nicht die Option.

---

### SA-06 — Supply Chain und CI/CD

**Eigene Evidenz (R, `gh api`, 2026-11-28):**

- `branches/main/protection`: 404 „Branch not protected“; Rulesets: `[]`.
- Actions: `allowed_actions: all`, `sha_pinning_required: false`, Default-Rechte `read`.
- `dependabot_security_updates`: disabled. **Zusätzlich:** Dependabot-Alerts sind für das Repository ganz abgeschaltet (`403 Dependabot alerts are disabled`), und private Schwachstellenmeldungen sind aus (`{"enabled": false}`). Der Audit nennt nur die Security Updates.
- Secret Scanning und Push Protection sind aktiv.
- **Es gibt kein Tag und kein Release.** Der Release-Workflow ist nie gelaufen.
- **Die letzten beiden CI-Läufe auf `main` (`0a5a9a8`, `ea1deb0`) sind fehlgeschlagen:** Ruff, mypy und pytest grün, Browser-Tests rot, Docker-Build und Smoke-Test deshalb übersprungen.

**Workflows (T):** Alle 33 `uses:`-Einträge sind per Tag referenziert, keiner per SHA. `release.yml` läuft auf Tag-Push ohne Bezug zur CI und veröffentlicht `latest`; ein Tag muss nicht auf `main` liegen. `pip-audit` wird ungepinnt installiert und läuft nur wöchentlich sowie bei Änderungen der Abhängigkeitsdateien. Das Image installiert die Abhängigkeiten mit `--require-hashes` aus `uv.lock` (`Dockerfile` L18-20); das Projekt selbst wird mit `pip install --no-deps .` gebaut, wobei das Build-Backend ohne Pin und ohne Hash geladen wird (L23).

**Abweichungen vom Audit:**

- Die Aussage „die CI startet das Image so“ trifft für `main` derzeit nicht zu, weil der Job übersprungen wird.
- Die Frage nach der Provenance der GHCR-Images ist gegenstandslos, solange kein Release existiert. Ob unter dem Paketnamen Images liegen, konnte ich nicht abfragen (**N**: dem Token fehlt `read:packages`).
- `postgres:16-alpine` ohne Digest betrifft nur einen Test-Dienst und ist kein Supply-Chain-Risiko für das Artefakt.

**Severity:** Medium. Einverstanden.

**Empfehlung (WP-S1):** inhaltlich richtig. Die Einstufung als „P1 Blocker“ an erster Stelle ist für ein Ein-Personen-Repository ohne Release überzogen. Die wirksamsten Teile sind billig und gehören nach vorn: Dependabot-Alerts einschalten, ein Ruleset mit Required Checks, Release nur nach grünen Tests. SBOM, Signatur und Attestation lohnen erst, wenn es Abnehmer der Images gibt. Vor jedem Required Check muss die CI auf `main` wieder grün sein, sonst blockiert das Ruleset jede Arbeit.

---

### SA-07 — Key-Rotation

**Eigene Evidenz (T):** `VERSION = b"\x01"`, 12-Byte-Zufallsnonce, AES-GCM mit dem Namen als AAD, Schlüssel per HKDF-SHA256 mit festem `info` (`credentials/crypto.py` L23-59). Keine Key-ID, kein Re-Encrypt. Das Cookie wird mit dem rohen Secret Key signiert (`security.py` L120), der SSO-State mit einem daraus abgeleiteten Schlüssel (`oidc.py` L99).

**Bewertung:** bestätigt, Low. Die Kryptographie ist korrekt umgesetzt.

**Anmerkung:** Der Audit begründet die Schwere damit, dass Werte „absichtlich nicht exportierbar“ seien. Die API gibt tatsächlich keinen Wert zurück (**T** `SecretRead`, `store.py` L45-52). Wie SA-01 und N-04 zeigen, ist ein Wert für einen Token-Inhaber dennoch erreichbar. Ein Rekey-Kommando bleibt die saubere Lösung.

**Empfehlung (WP-S9):** richtig; nachrangig.

---

### SA-08 — 500 ohne Security-Header

**Eigene Evidenz (R):**

```
401 / 404 / 422 / 403 / 415 / 413   CSP, X-Frame-Options, nosniff vorhanden
500 (unbehandelte Ausnahme)        keiner der drei Header; Body {"detail":"Internal server error"}
```

Der Audit prüfte 413 und 415 nicht; beide tragen die Header. Der Ausnahmetext meiner Probe erschien nicht im Body.

**Severity:** Low, an der unteren Grenze: statischer JSON-Body, kein HTML, kein reflektierter Inhalt im Default.

**Empfehlung (WP-S7):** Die einfachste Variante genügt: die Header im 500-Handler setzen oder `SecurityHeaders` um die fertige App legen. Ein Eingriff in `middleware_stack` ist unnötig.

---

### SA-09 — API-Contract

**Eigene Evidenz (R):** Deklariert ist für 422 `ErrorDetail` mit `detail: string`; geliefert wird eine Liste von Objekten mit `type`, `loc`, `msg`. `input` und `ctx` fehlen in der Antwort, Eingaben werden also nicht zurückgespiegelt.

Die Zahl der Listen-Endpunkte ohne `limit` habe ich nicht nachgezählt (**N**).

**Severity:** Informational. Es ist ein Vertragsfehler ohne Sicherheitswirkung.

---

### SA-10 — Rate Limiting

**Eigene Evidenz:** `security_problems()` meldet für ein Token aus 32 gleichen Zeichen kein Problem (**R**). Die Verzögerung von 0,5 s liegt pro Request und begrenzt keine Parallelität (`web/routes.py` L296-298, **T**). Verwaltete Tokens: 256 Bit Zufall, Konstantzeitvergleich, Dummy-Vergleich bei unbekannter ID (`tokens.py`, `service.py` L422-424, **T**).

**Bewertung:** Die Einschätzung des Audits ist richtig: Der Schutz ist die Entropie, nicht das Limit. Low.

**Empfehlung (WP-S8):** Die Entropie-Warnung ist der wichtige Teil. Ein IP-basierter Token-Bucket hinter einem Proxy ist fehleranfällig (Proxy-Vertrauenskette) und bringt bei 128 Bit Entropie nichts Messbares. Ich würde ihn streichen und stattdessen auf das Rate-Limit des Proxys verweisen.

---

### SA-11 — Execution Limits

**Eigene Evidenz:** `TIME_LIMIT_DEFAULT = 0` (`limits.py` L23, **T**); die API meldet `time_limit_minutes: 0` (**R**). `asyncio.timeout(… if minutes else None)` (`runner.py` L1114-1115, **T**). Abbruch tötet die Prozessgruppe (**R**, P4).

**Abweichung:** Der Audit schreibt, Timeout und Abbruch beendeten den Knoten samt Prozessbaum. Das gilt nur für Prozesse in der Gruppe. Ein abgelöster Prozess überlebt beides (N-01). Die Tabelle der Grenzen ist deshalb an der Zeile „Execute Command“ zu optimistisch. Die Aussage zur Deadline pro Abschnitt habe ich nur an den genannten Zeilen nachvollzogen, nicht am Fortsetzungspfad (**N**).

**Severity:** Low für den Default-Wert. Der Lebensdauer-Aspekt steht unter N-01.

**Empfehlung (WP-S11):** Ein Default von 60 Minuten kann bestehende lange Runs brechen; das ist eine Produktentscheidung des Eigentümers, keine reine Sicherheitsmaßnahme.

---

### SA-12 — SSRF-Randfälle

**Eigene Evidenz (R, 38 Adressen und 9 Namensformen gegen `address_problem` und `vetted_addresses`):**

- Abgewiesen wie im Audit: Loopback, Mapped, NAT64, Link-Local, CGNAT, Benchmark, 6to4, Teredo, Unspecified, Multicast, die vier Metadaten-Adressen. Numerische Schreibweisen (`0x7f.1`, `2130706433`, `017700000001`, `127.1`) und `localhost` in allen Formen werden abgewiesen.
- Als „global“ durchgelassen wie im Audit: `::7f00:1`, `fec0::1`, `168.63.129.16`.
- **Zusätzlich durchgelassen:** `::ffff:0:127.0.0.1` (IPv4-translated, `::ffff:0:0/96`). Der Audit nennt diesen Bereich nicht.
- Mit `allow_private`: `fd20:ce::254` wird erreichbar, wie vom Audit vermutet.

Eine Ausnutzung habe ich für keinen der durchgelassenen Bereiche reproduziert; sie setzt einen Übersetzer oder Tunnel im Netz voraus (**H**).

**Robustheit des Designs (T):** Die Verbindung geht an die geprüfte Adresse; der Hostteil der URL wird durch die IP ersetzt (`http_runner.py` L241-261). Unterschiede zwischen den URL-Parsern können deshalb das Ziel nicht verschieben. Keine Redirects, kein `trust_env`. Derselbe Transport gilt für MCP (`mcp_client.py` L82-127).

**Severity:** Informational bis Low.

**Empfehlung (WP-S13):** richtig; zusätzlich `::ffff:0:0/96` aufnehmen. Einfacher und vollständiger wäre, eingebettete IPv4-Adressen generell herauszulösen und zu prüfen.

---

### SA-13 — Container Security

**Eigene Evidenz (R, Container wie Compose gestartet):** UID/GID 1000, `CapEff` 0, `NoNewPrivs` 1, Seccomp aktiv, Root read-only, kein Docker-Socket, `pids.max` 256, `memory.max` 1 GiB.

| Punkt des Audits | Ergebnis |
|---|---|
| Kein Init-Prozess; Zombies als Hypothese | **Reproduziert.** 15 abgelöste Prozesse, die nach dem Knoten enden, bleiben als Zombies mit Elternprozess 1 stehen; `pids.current` steigt entsprechend. Bei 256 PIDs ist das Limit mit wenigen solchen Knoten erreichbar |
| Kein Egress-Filter | bestätigt (DNS und Gateway erreichbar) |
| Tag `latest` | bestätigt (`docker-compose.yml`, `image:`-Zeile) |
| „`tmpfs /tmp` ist ohne `noexec` gemountet“ | **Widerlegt.** `/tmp` ist `rw,nosuid,nodev,noexec`; eine ausführbare Datei in `/tmp` lässt sich nicht starten. Skripte laufen trotzdem, weil sie dem Interpreter als Argument übergeben werden |

**Zusätzlich gemessen:** `/tmp` hat eine Größe von rund 8 GiB (Docker-Standard: die Hälfte des Arbeitsspeichers), das Speicherlimit des Containers ist 1 GiB. Inhalte eines tmpfs zählen zum Speicher des Containers. Die Dateigrößengrenze gilt pro Datei (64 MiB), nicht in Summe. Ein Knoten kann damit den Container in den OOM-Kill treiben (**H**, nicht ausgeführt).

**Severity:** Low. Einverstanden.

**Empfehlung:** `init: true` ist richtig und kostet nichts. Ergänzen: `tmpfs: /tmp:size=…`.

---

### SA-14 — Dokumentationsabweichungen

**Eigene Evidenz (T):** `docs/guides/security.md` L122-123: „There is no budget: a node sends up to five requests.“ `docs/guides/operations.md` L82: „There is one token and no per-session revocation“. In `agents/schemas.py` existieren `max_iterations`, `total_timeout_seconds` und `token_budget` (L160-167). Verwaltete Tokens hängen nicht am Secret Key (`tokens.py` L5-6).

Beide Widersprüche sind bestätigt. Die vom Audit genannten Zahlenwerte (Default 100, Maximum 500) habe ich nicht nachgeprüft (**N**).

Weitere Abweichung, die der Audit nicht nennt: Der Modul-Docstring von `code_registry.py` (L5-8) und der Audit selbst beschreiben die Bereinigung abgelöster Prozesse als gegeben; sie greift nur nach einem harten Ende der Anwendung (N-01).

---

### SA-15 — Backup und Restore

**Eigene Evidenz (T):** Die Anleitung nutzt die SQLite-Backup-API, schreibt zuerst nach `/data/backup.db` auf dasselbe Volume und löscht die Datei in einem eigenen Schritt (`docs/guides/operations.md` L161-167). Der Restore entfernt `-wal` und `-shm` (L189-190). Eine Suche nach „backup“ und „restore“ in `tests/` findet nur Treffer ohne Bezug zum Backup der Datenbank (Migrationen, Kartenregeln, Browser-Tests). Ein Kommando `openartifact backup` gibt es nicht (`cli.py` hat nur `main`).

**Bewertung:** bestätigt, Low. Die Anleitung habe ich nicht gegen ein Volume ausgeführt (**N**).

**Empfehlung (WP-S10):** richtig. Der CI-Test ist der wertvolle Teil. Verschlüsselung des Backups ist Sache des Betreibers und seines Backup-Werkzeugs; ein eigener Mechanismus im Projekt wäre unverhältnismäßig.

---

### SA-16 — Agenten, MCP, Prompt Injection

**Eigene Evidenz (T):**

| Aussage des Audits | Ergebnis |
|---|---|
| Modellwerte werden nach den Referenzen eingesetzt; ein Modell erreicht `${secret:…}` nicht | bestätigt (`local_tools.py` L133-146: erst `view.render`, dann `_fill` in einem Durchgang) |
| Ein Modellwert bestimmt nie Schema oder Host | bestätigt (`_check_placement`, L100-104) |
| Tool-Antworten werden vor der Rückgabe maskiert | bestätigt (`tools.py` L214-225, L363-366), auch für Ausnahmetexte (L243-244) |
| Ausnahmen werden durch generischen Text ersetzt | bestätigt (`executors.py` L195-199) |
| Das Execute Command Tool führt nur den Code des Autors aus | bestätigt (`local_tools.py` L200-211) |
| Board-Tools können keine Pipelines oder Knoten ändern | bestätigt anhand der Namensliste (`board_tool_names.py` L10-48); die Implementierung der einzelnen Tools habe ich nicht gelesen (**N**) |
| „MCP-Tools mit `readOnlyHint: false` werden im Read-only-Modus herausgefiltert“ | **Nur teilweise richtig.** Der Filter ist nur für den GitHub-MCP-Knoten aktiv (`tools.py` L311: `read_only=github and not config.get("allow_write")`). Ein allgemeiner MCP-Client-Knoten hat keinen Read-only-Modus. Außerdem behält der Filter jedes Tool, dessen Hinweis fehlt (`mcp_client.py` L325-328: `is not False`) |
| MCP nur über HTTP, kein lokaler Prozess | bestätigt (`mcp_client.py` L23, L312-314; kein `stdio`) |

**Einordnung nach den Kategorien des Auftrags:**

| Kategorie | Bewertung |
|---|---|
| Prompt Injection | nicht verhinderbar; betrifft jeden Inhalt, den ein Agent liest (Tool-Antworten, HTTP-Bodies, Kommentare, Tool-Beschreibungen fremder MCP-Server) |
| Tool Abuse | möglich im Rahmen der konfigurierten Tools. Die Lese-Tools des Boards sind immer verfügbar und umfassen Ausführungen und deren Ergebnisse (`board_tool_names.py` L10-31). Siehe N-05 für einen Pfadparameter |
| Privilege Escalation | kein direkter Pfad gefunden. Indirekt: ein Agent mit Schreib-Tools kann vorhandene Pipelines starten (`start_processing`, `rerun_execution`) |
| Credential Exfiltration | kein Pfad gefunden, auf dem ein Modell einen Secret-Wert im Klartext erhält; die Maskierung per Wert hat die im Audit genannten Grenzen |
| Indirekte Codeausführung | nur, wenn Execute Command eingeschaltet ist **und** ein Skript Modellargumente oder Kontextwerte unsicher verwendet (Abschnitt 4.2). Eine direkte Codeausführung durch Prompt Injection lässt der Code nicht zu |
| Zugriff auf nicht freigegebene Ressourcen | über einen allgemeinen MCP-Knoten auf alles, was der fremde Server anbietet, sofern „Tools to include“ nicht einschränkt |

**Severity:** Low (der Audit: Informational), weil die Read-only-Aussage für allgemeine MCP-Server nicht stimmt und ein Betreiber sich darauf verlassen könnte.

**Empfehlung des Audits:** Allowlist startbarer Pipelines und optionales Approval sind sinnvoll. Ergänzen: einen Read-only-Schalter auch für den allgemeinen MCP-Knoten, der Tools ohne Hinweis zurückhält.

---

### SA-17 — OIDC-Allowlist (im Audit zusätzlich enthalten)

**Eigene Evidenz (T):** Nur asymmetrische Algorithmen (`oidc.py` L35, L268-271); PKCE, State und Nonce mit Konstantzeitvergleich (L178-190, L211, L293-296); `aud`, `iss`, `exp`, `sub` verlangt (L281-289); Userinfo wird nur bei gleicher `sub` gemischt (L313-314); E-Mail zählt nur bei `email_verified is True` (L338); `token_endpoint` und `jwks_uri` müssen auf dem Origin des Issuers liegen (L141-150). `allowed` vergleicht `preferred_username` und `sub` gegen dieselbe Liste (L326-327).

**Bewertung:** bestätigt, Low. Eine Präzisierung: Der State ist nicht serverseitig einmalig, sondern ein signiertes Cookie mit zehn Minuten Gültigkeit; die Einmaligkeit kommt vom Autorisierungscode des Providers. Praktisch folgt daraus nichts.

---

## 7. Neu identifizierte Findings

### N-01 — Abgelöste Prozesse überleben Knoten, Timeout und Abbruch

| | |
|---|---|
| Severity | Medium bei eingeschaltetem Execute Command; im Default nicht ausnutzbar |
| Status | `CONFIRMED` (**R**, nativ und im Container) |
| Dateien | `engine/code_runner.py` L186-188, L310-317, L370-380; `engine/code_registry.py` L97-100, L131-166 |

**Beobachtung:** Ein Knoten startet einen Prozess in einer eigenen Sitzung und endet sofort. Der Prozess läuft weiter (Probe P2: lebendig nach Rückkehr des Knotens; nach einem Timeout-Knoten ebenso). `cleanup_leftovers()` findet ihn nicht: Der Registry-Eintrag wird im `finally` des Runners gelöscht (L372), und die Bereinigung arbeitet nur Einträge ab, deren Besitzer nicht mehr lebt. Ergebnis der Probe: 0 Einträge, 0 beendete Prozesse.

**Folgen:** Das Zeitlimit, der Stopp eines Runs und der Notstopp gelten für solche Prozesse nicht. Der Prozess behält die Secrets seines Knotens in der Umgebung und Netz- und Datenbankzugriff. `RLIMIT_CPU` begrenzt nur Rechenzeit, nicht Lebenszeit. Im Container endet er erst mit dem Container; bei nativem Start überlebt er auch den Neustart der Anwendung. Zusammen mit dem fehlenden Init-Prozess entstehen Zombies (SA-13).

**Empfehlung:** Innerhalb des heutigen Modells lässt sich das nicht zuverlässig schließen (ein Prozess kann seine Umgebung und damit den Marker ablegen). Die saubere Lösung ist eine Grenze, die das Ende erzwingt: ein eigener PID-Namespace oder eine eigene cgroup pro Job, deren Ende alle Prozesse beendet. Das ist ein Kriterium für die Worker-Architektur (Abschnitt 9).

### N-02 — Keine Isolation zwischen parallelen Ausführungen

| | |
|---|---|
| Severity | Medium bei eingeschaltetem Execute Command, sobald Knoten mit unterschiedlichem Vertrauen parallel laufen; sonst Low |
| Status | `CONFIRMED` (**R**) |
| Dateien | `engine/code_runner.py` L147-154, L271-281 |

**Beobachtung (P3):** Während Knoten A mit einem Secret läuft, liest Knoten B (ohne Secret) dessen Wert aus der Prozessumgebung von A und liest A's Arbeitsverzeichnis mit `script.sh` und `context.json`. Der Schutz `PR_SET_DUMPABLE` gilt nur für die Anwendung; er wird durch `execve` zurückgesetzt, die Kinder sind also normal lesbar. Das Arbeitsverzeichnis hat Modus 0700, gehört aber derselben UID.

**Folgen:** Die Zuweisung von Secrets pro Knoten und die Trennung der Run-Kontexte gelten nicht gegenüber einem anderen laufenden Knoten.

### N-03 — Der Credential Store ist gegenüber Execute Command keine Grenze

| | |
|---|---|
| Severity | High bei eingeschaltetem Execute Command (Teil von SA-01, hier als Korrektur des Audits geführt) |
| Status | `CONFIRMED` (**R**, Probe C2 im gehärteten Container) |

Beschreibung und Evidenz unter SA-01. Zwei Aussagen des Projekts sind damit zu korrigieren: `security.py` L279-281 („the stored credentials in it are encrypted with a key …, which it cannot reach any more“) ist richtig für den Schlüssel und irreführend für die Werte; `credentials/store.py` L3-4 („nothing else reads them“) gilt nur, solange niemand außer der Anwendung die Datenbank beschreibt.

### N-04 — Ein gespeicherter Credential-Wert folgt einer geänderten Adresse

| | |
|---|---|
| Severity | Medium (Voraussetzung: ein gültiges Token, auch ein verwaltetes `api`-Token) |
| Status | `NEEDS_VALIDATION` (**T**; die Laufzeitprobe wurde nicht abgeschlossen) |
| Dateien | `credentials/service.py` L539-578 (`update_external`), L629-658 (`test`); `credentials/testing.py` L30-45, L73-80 |

**Code-Trace:** `update_external` ändert die nicht geheimen Einstellungen eines Credentials (darunter `base_url`) und behält den gespeicherten Wert, wenn kein neuer mitgegeben wird. `test` löst den Wert auf und sendet ihn an die Adresse aus den Einstellungen. Der SSRF-Schutz gilt, verhindert aber keine öffentliche Zieladresse. Ein Token-Inhaber kann damit einen Wert, den die API nie anzeigt, an einen selbst gewählten Server senden lassen. Der Verlauf zeigt „updated“ und „tested“, ohne Adresse und ohne Urheber.

**Einordnung:** Im erklärten Modell (Token = Betreiber) ist das kein Rechtegewinn; derselbe Inhaber könnte den Wert auch über einen HTTP-Knoten versenden. Es entwertet aber die Aussage „Werte sind nicht exportierbar“ und verschärft SA-02, weil ein Integrations-Token genügt.

**Empfehlung:** Eine geänderte Adresse verlangt die erneute Eingabe des Werts. Zusammen mit WP-S3 (Credential-Verwaltung nur für den Betreiber) ist das Thema erledigt.

### N-05 — Pfadparameter des HTTP Request Tools lassen `..` durch

| | |
|---|---|
| Severity | Low |
| Status | `NEEDS_VALIDATION` (**T** für das Tool, **R** für das Verhalten der HTTP-Bibliothek) |
| Dateien | `agents/local_tools.py` L72-81, L133-136 |

Ein Modellwert wird im Pfad prozentkodiert; ein Schrägstrich kann also nicht eingeschleust werden. Die Zeichenfolge `..` bleibt unverändert, und die HTTP-Bibliothek löst Punktsegmente beim Aufbau der URL auf (gemessen: `/v1/items/..` wird zu `/v1`). Ein Modell kann damit pro Pfadparameter eine Ebene nach oben gelangen, auf demselben Host und mit demselben Credential des Tools. Den Weg durch das Tool selbst habe ich nicht ausgeführt.

**Empfehlung:** Werte, die nur aus Punkten bestehen, in Pfadparametern ablehnen.

### Weitere Beobachtungen ohne eigenes Finding

- **Qualitäts-Gate auf dem Prüfstand:** Die Python-Suite hat auf diesem Branch 5 Fehlschläge (Abschnitt 13.1), und `mypy .` meldet auf diesem Branch 27 Fehler in 7 Testdateien, keinen in `openartifact/` (**R**). Auf `main` ist der mypy-Job grün. Der Branch würde die CI in diesem Zustand nicht bestehen; ob die Ursache der Branch oder die lokale Umgebung ist, habe ich nicht getrennt (**N**).
- **Geprüft und ohne Befund:** Pfad-Tricks gegen das Zugangs-Gate (`/static/../api/tasks`, `//api/tasks`, Groß-/Kleinschreibung, Schrägstrich am Ende): durchgehend 401 oder 404 (**R**). Keine WebSocket-Routen, daher kein Cross-Site-WebSocket-Thema (**T**). Kein `eval`, `exec`, `pickle`, `yaml.load` oder `shell=True` in `openartifact/`; `subprocess` nur in `process_lock.py` für Alembic (**R**, Suche). SQL mit eingesetzten Namen nur an vier Stellen mit festen oder aus dem Schema stammenden Bezeichnern (**T**). Der SQLite-Knoten arbeitet mit Read-only-Öffnung, `query_only`, Authorizer und einer festen Sperrliste (**T**; nicht mit eigenen Angriffsabfragen geprüft).
- **Nicht untersucht:** Race Conditions und TOCTOU in der Engine, Migrationen, der Event-Bus, XSS in Templates und JavaScript, der GitHub- und der Postgres-Runner. Zu diesen Bereichen mache ich keine Aussage; die Einstufungen des Audits dazu sind von mir weder bestätigt noch widerlegt.

---

## 8. Bewertung der ursprünglichen Severity-Einstufungen

| Finding | Audit | Review | Begründung der Abweichung |
|---|---|---|---|
| SA-01 | High (bei Aktivierung) | High (bei Aktivierung) | gleich; die Begründung ist stärker (Credential-Werte, Persistenz, Lebensdauer) |
| SA-05 | Medium | Low / Medium | für einen einzelnen Eigentümer fehlt ein Nachweis, keine Schutzfunktion |
| SA-09 | Low | Informational | Vertragsfehler ohne Sicherheitswirkung |
| SA-12 | Low | Informational bis Low | keine Ausnutzung ohne besondere Netzvoraussetzung |
| SA-16 | Informational | Low | eine Schutzaussage des Audits trifft für allgemeine MCP-Server nicht zu |
| übrige | — | unverändert | — |

Die Skala des Audits ist insgesamt angemessen. Kein Finding ist grob falsch eingestuft. Kritisch (Critical) ist keines: In der Standardkonfiguration habe ich, wie der Audit, keinen Pfad gefunden, der ohne Token zu einer Kompromittierung führt, mit Ausnahme des Open Mode (SA-04), der ein bewusst unsicherer Entwicklungsmodus ist.

---

## 9. Bewertung der ursprünglichen Remediation Roadmap

### 9.1 Die Work Packages

| WP | Behebt es das Problem? | Vollständig? | Neue Angriffsfläche? | Priorität angemessen? |
|---|---|---|---|---|
| WP-S1 Repository-Gates | ja | ja | nein | **zu hoch.** Ohne Release ist „P1 Blocker“ nicht begründet; die billigen Teile zuerst, SBOM und Signatur später. Voraussetzung: CI auf `main` wieder grün |
| WP-S2 Worker | teilweise | **nein** (9.2) | ja: ein internes Protokoll und ein Socket | richtig: zwingend vor jeder Aktivierung mit nicht voll vertrauenswürdigem Code |
| WP-S3 Token-Rechte | ja | fast; `DELETE` und `PATCH` fehlen in der Liste | nein | richtig |
| WP-S4 Sessions | ja | ja | gering (Lookup pro Request) | für OIDC richtig, für reinen Token-Betrieb zu groß |
| WP-S5 Open-Mode-Host | ja | ja | nein | richtig; kleinster Aufwand aller Pakete |
| WP-S6 Security Events | ja | ja | Datenschutz | zu groß für das Einsatzmodell; stdout-Log zuerst |
| WP-S7 Header und Contract | ja | ja | nein | richtig; einfachste Variante wählen |
| WP-S8 Rate Limiting | kaum | — | Fehlkonfiguration hinter Proxy | Token-Bucket streichen, Entropie-Warnung behalten |
| WP-S9 Key-Ring | ja | ja | gering | richtig (nachrangig) |
| WP-S10 Backup | ja | ja | nein | richtig; eigene Verschlüsselung streichen |
| WP-S11 Limits, Init | teilweise | behebt N-01 nicht | nein | `init: true` vorziehen, es ist eine Zeile |
| WP-S12 Doku | ja | um N-01, N-03 und die MCP-Aussage ergänzen | nein | **zu niedrig.** Solange WP-S2 fehlt, ist die Doku die einzige Schutzmaßnahme für Execute Command und sollte sofort stimmen |
| WP-S13 SSRF | ja | `::ffff:0:0/96` ergänzen | nein | richtig |

**Abhängigkeiten:** Der Audit nennt „WP-S3 sinnvoll vor WP-S2“. Das ist richtig, aber unvollständig: WP-S3 und WP-S6 sind wirkungslos gegen einen Code-Prozess, der die Datenbank direkt beschreibt (N-03). Solange Execute Command im Prozess der Anwendung läuft, schützt keine Maßnahme auf API-Ebene vor ihm. WP-S2 ist damit Voraussetzung dafür, dass WP-S3, WP-S4 und WP-S6 bei eingeschaltetem Execute Command überhaupt etwas zusichern.

### 9.2 Die vorgeschlagene Worker-Architektur

Der Audit empfiehlt einen langlebigen Worker-Container (gleiches Image, eigene UID, kein `/data`, Netz aus oder gefiltert), der über einen Unix-Socket Jobs annimmt und pro Job forkt.

**Was sie erreicht:**

| Ziel | Erreicht? | Begründung |
|---|---|---|
| Code sieht `/data` nicht | ja | das Volume ist nicht gemountet |
| Code kann die Anwendung nicht signalisieren | ja | anderer PID-Namespace |
| Kein Netz ohne Freigabe | ja | `network_mode: none` |
| App-Container behält seine Härtung | ja | die Alternative bubblewrap scheitert tatsächlich: `unshare` ist im Container nicht erlaubt (**R**, C1). Diese Begründung des Audits ist belegt |

**Was sie nicht erreicht:**

1. **Job gegenüber Job (N-02).** Ein Worker, der pro Job forkt, lässt alle Jobs unter derselben UID im selben Namespace laufen. Secrets in der Umgebung und Arbeitsverzeichnisse bleiben gegenseitig lesbar. Der Audit nennt „pro Job eigene UID (optional)“ und will dem Worker dafür `CAP_SETUID` geben. Das ist keine Option, sondern die Bedingung für diese Ebene, und es widerspricht `cap_drop: ALL` und `no-new-privileges` im Worker. Die Empfehlung ist an dieser Stelle in sich nicht schlüssig.
2. **Lebensdauer (N-01).** Ein abgelöster Prozess überlebt im langlebigen Worker genauso wie heute. Er sammelt dort die Secrets späterer Jobs ein, wenn Punkt 1 offen ist.
3. **Der Socket als neue Grenze.** Der Socket liegt auf einem geteilten Volume. Jeder Prozess im Worker, also auch der Job-Code, kann ihn öffnen. Die Anwendung muss alles, was vom Worker kommt, als nicht vertrauenswürdig behandeln, und der Worker darf an diesem Socket nichts annehmen, was ein Job ihm unterschieben könnte. Der Audit erwähnt nur „robust gegen fehlerhafte Nachrichten“; die Richtung der Verbindung (die Anwendung verbindet sich, der Worker lauscht) und die Dateirechte entscheiden hier über die Sicherheit.
4. **Gleiches Image.** Der Worker enthält dann den gesamten Anwendungscode samt Abhängigkeiten. Das ist kein Leck (der Code ist öffentlich), vergrößert aber, was dem Job zur Verfügung steht. Ein schlankes eigenes Image ist die sauberere Wahl.

**Was daraus folgt:** Die Trennung „Anwendung gegenüber Code“ löst der Vorschlag. Für „Job gegenüber Job“ und „Job gegenüber seiner Lebenszeit“ braucht es eine Grenze **pro Job**. Zwei Wege sind mit dem Compose-Deployment vereinbar:

- **Ein kurzlebiger Container pro Job**, gestartet von einem kleinen Dienst, der als einziger Zugriff auf die Container-Laufzeit hat und nur ein festes Image mit festen Optionen starten kann. Das Ende des Containers beendet alle Prozesse und verwirft das Dateisystem. Der Audit verwirft diese Variante als „überdimensioniert“; angesichts von N-01 und N-02 ist sie die einzige der genannten, die alle Ebenen abdeckt. Der Preis ist ein Dienst mit Zugriff auf die Laufzeit, der sehr sorgfältig eingeschränkt sein muss.
- **Ein Worker-Container, der pro Job eigene Namespaces anlegt** (PID, Mount, optional Netz). Dafür braucht der Worker ein gelockertes Profil; das ist vertretbar, weil er keine Daten und keine Secrets außer denen des laufenden Jobs hält. Der Audit lehnt gelockerte Profile für den App-Container zu Recht ab; für einen datenlosen Worker gilt das Argument nicht in gleicher Weise.

### 9.3 Gemeinsame Runtime für Execute Command und eine künftige Code Node

Eine Code Node nach dem Vorbild von n8n führt Code aus, den Nutzer im Editor schreiben, typischerweise häufiger und mit weniger Sorgfalt als ein Shell-Skript, und oft direkt auf den Daten früherer Knoten. Sicherheitlich ist sie dasselbe wie Execute Command: fremd bestimmbarer Code. Eine getrennte, „leichtere“ Laufzeit im Prozess der Anwendung (etwa ein eingeschränkter Interpreter) wäre keine Grenze. Deshalb:

- **Eine gemeinsame Ausführungsinfrastruktur** für beide Knotentypen ist richtig.
- **Getrennt sein müssen:** der Ort der Ausführung (pro Job eigene Grenze), die Zuteilung der Secrets (nur für diesen Job, nur im Speicher des Jobs) und das Netz (Default aus, Freigabe pro Knoten).
- **In der Anwendung bleiben können:** Steuerung, Zeitlimit, Maskierung, Persistenz. Hier stimme ich dem Audit zu; eine Aufteilung in Supervisor, Policy und Broker als eigene Dienste brächte bei einem Rechte-Niveau nichts.
- **Datenübergabe nur als Datei oder Nachricht**, nie durch Einsetzen in den Code. Das ist heute schon so und sollte als Regel festgehalten werden.

### 9.4 gVisor, seccomp, AppArmor, MicroVMs

| Mechanismus | Bedrohungsszenario, das ihn rechtfertigt | Bewertung für OpenArtifact |
|---|---|---|
| Docker-Standard (Seccomp-Profil, keine Capabilities, non-root) | Ausbruch über gewöhnliche Kernel-Schnittstellen | vorhanden und wirksam (**R**); für einen Eigentümer, der seinen eigenen Code ausführt, ausreichend |
| Eigenes, engeres Seccomp-Profil pro Job | Code aus weniger vertrauenswürdiger Quelle soll Kernel-Angriffsfläche verlieren | sinnvoll als zweite Stufe, sobald es einen Worker gibt; geringer Aufwand |
| AppArmor/SELinux-Profil | wie oben; zusätzlich Dateizugriffe | Standardprofil der Laufzeit genügt; ein eigenes Profil ist für Selbst-Hoster schwer zu pflegen |
| gVisor | fremder, potenziell bösartiger Code auf geteilter Infrastruktur; Kernel-Exploits als realistische Gefahr | unverhältnismäßig für Single-User; erst bei Mehrbenutzerbetrieb oder fremden Erweiterungen begründet |
| MicroVMs | Mandantentrennung zwischen einander feindlichen Parteien | nicht begründet; es gibt keine Mandanten |

Für das heutige Einsatzmodell ist die fehlende Grenze **innerhalb** des Containers das Problem, nicht die Stärke der Grenze nach außen. Mehr Isolation zum Host löst keines der reproduzierten Probleme.

---

## 10. Eigenständige Production-Readiness-Matrix

| Szenario | Bewertung | Bedingungen und Begründung |
|---|---|---|
| Ein Eigentümer, Token, TLS-Proxy, Execute Command **aus**, keine verwalteten Tokens bei Dritten | **Einsetzbar mit Warnungen** | Web-Schutzschichten reproduziert wirksam. Offen: SA-03, SA-05, SA-08; `ALLOWED_HOSTS` setzen |
| Wie oben, mit verwalteten `api`-Tokens in Skripten oder bei Integrationen | **Einsetzbar mit Warnungen**, wenn jedes dieser Tokens wie das Betreiber-Token behandelt wird | SA-02, N-04: ein solches Token ist ein Betreiber-Token |
| Wie oben, mit OIDC für mehrere Personen | **Eingeschränkt einsetzbar** | alle Angemeldeten sind Betreiber; kein Einzelwiderruf, keine Zuordnung von Aktionen (SA-03, SA-05) |
| Open Mode (kein Token) auf einem Rechner mit Browser | **Nicht einsetzbar** ohne `ALLOWED_HOSTS` | SA-04 reproduziert, einschließlich Schreibzugriffen |
| Execute Command **an**, nur eigener, geprüfter Code, keine fremden Eingaben im Skript, kein Nachladen | **Einsetzbar mit erheblichen Warnungen** | der Code läuft faktisch als die Anwendung; N-01 und SA-13 (Zombies) betreffen auch gutartigen Code |
| Execute Command **an**, Skripte verarbeiten Kontextwerte, Modellargumente oder laden Code nach | **Nicht einsetzbar** | SA-01, N-01 bis N-03: ein Fehler im Skript kompromittiert Daten und alle Credentials, dauerhaft und ohne Spur |
| Execute Command **an**, nativer Start (ohne Container) | **Nicht einsetzbar** außerhalb einer Entwicklungsmaschine | zusätzlich Home-Verzeichnis und `.env` lesbar; abgelöste Prozesse überleben den Neustart |
| Agenten mit fremden MCP-Servern | **Einsetzbar mit Warnungen** | kein Read-only-Modus für allgemeine MCP-Knoten; „Tools to include“ ist die einzige Einschränkung |
| Mehrbenutzerbetrieb, nicht vertrauenswürdige Editoren | **Nicht einsetzbar** | nicht unterstützt; ein Rechte-Niveau |
| Veröffentlichung von Images an Dritte | **Nicht bereit** | kein Release-Gate, CI auf `main` rot, Dependabot-Alerts aus (SA-06) |

„Einsetzbar“ gilt jeweils nur für das genannte Szenario. Eine pauschale Aussage „production-ready“ lässt der Stand nicht zu.

---

## 11. Priorisierte neue Remediation Roadmap

| # | Maßnahme | Bezug | Aufwand | Begründung der Reihenfolge |
|---|---|---|---|---|
| 1 | Doku korrigieren: Execute Command schützt weder Daten noch Credential-Werte; abgelöste Prozesse überleben; kein Read-only für allgemeine MCP-Knoten; SA-14 | SA-01, N-01, N-03, SA-16, SA-14 | sehr gering | einzige sofort wirksame Maßnahme für Betreiber, die den Schalter erwägen |
| 2 | Open Mode: Loopback-Namen als Default-Hostliste | SA-04 | gering | reproduzierter Angriff ohne Vorbedingung |
| 3 | `init: true` und eine Größe für `tmpfs /tmp` in Compose | SA-13, N-01 | sehr gering | zwei Zeilen; beseitigt reproduzierte Zombies |
| 4 | Credential-Verwaltung (anlegen, ändern, rotieren, abschalten, **löschen**) nur für Betreiber-Token und Browser; geänderte Adresse verlangt neuen Wert; `created_by` | SA-02, N-04 | mittel | schließt den realistischsten Leak-Pfad im Default-Betrieb |
| 5 | CI auf `main` grün bekommen; Dependabot-Alerts ein; Ruleset mit Required Checks; Release nur nach grünen Tests | SA-06 | gering bis mittel | Voraussetzung für jedes spätere Gate |
| 6 | Security-Header auf 500; 422-Schema | SA-08, SA-09 | gering | — |
| 7 | Strukturierte Security-Logzeilen nach stdout (Login, Fehl-Login, Credential-Aktionen mit Actor) | SA-05 | gering | manipulationsfester als eine Tabelle, solange Execute Command existiert |
| 8 | Ausführungs-Grenze pro Job (Abschnitt 9.2) als gemeinsame Runtime für Execute Command und Code Node; ADR vorab | SA-01, N-01, N-02, N-03 | hoch | zwingend vor jeder Aktivierung mit nicht voll vertrauenswürdigem Code und vor der Code Node |
| 9 | Serverseitige Sessions mit `sub` | SA-03 | mittel | nur bei OIDC-Betrieb nötig |
| 10 | Backup-Test in der CI; Rekey-Kommando; SSRF-Bereiche; Pfadparameter; Entropie-Warnung; Read-only-Schalter für MCP | SA-15, SA-07, SA-12, N-05, SA-10, SA-16 | je gering | Härtung |

Abnahme für Maßnahme 8, als Tests formuliert: Ein Job sieht die Datenbank nicht; ein Job sieht Umgebung und Dateien eines parallelen Jobs nicht; nach Ende, Timeout oder Abbruch eines Jobs existiert keiner seiner Prozesse mehr, auch kein abgelöster; ohne Freigabe besteht keine Netzverbindung.

---

## 12. Offene Fragen und nicht verifizierbare Sachverhalte

| Punkt | Status |
|---|---|
| N-04 zur Laufzeit (Wert erreicht die geänderte Adresse) | `NEEDS_VALIDATION`; nur Code-Trace |
| N-05 durch das Tool selbst | `NEEDS_VALIDATION` |
| Späteres Ausführen eines im Open Mode angelegten Execute-Command-Knotens (SA-04) | nicht nachgestellt |
| OOM durch Füllen von `/tmp`; Erschöpfen von `pids.max` durch parallele Knoten | nicht ausgeführt |
| Ausnutzbarkeit der durchgelassenen IPv6-Bereiche (SA-12) | netzabhängig; nicht reproduziert |
| Deadline pro Abschnitt und Verhalten bei Fortsetzung (SA-11) | nur punktuell gelesen |
| Zahl der Listen-Endpunkte ohne `limit`; Mass Assignment über alle Operationen (SA-09) | nicht geprüft |
| Zahlenwerte der Agent-Grenzen (SA-14) | nicht nachgeprüft |
| GitHub-, Postgres-Runner, Engine-Races, Event-Bus, Templates/XSS, Migrationen | nicht untersucht |
| Images in GHCR und deren Provenance | nicht abfragbar (fehlender Scope) |
| Ursache der mypy-Fehler in Testdateien dieses Branches | nicht getrennt |
| Konfiguration der produktiven Instanz und ihres Proxys | bewusst nicht angefasst |
| Backup-/Restore-Anleitung gegen ein echtes Volume | nicht ausgeführt |

---

## 13. Ausgeführte Tests und Reproduktionsergebnisse

Alle Proben lagen im Scratch-Verzeichnis der Sitzung außerhalb des Repositorys und arbeiteten mit temporären Datenbanken oder Wegwerf-Containern. Die laufende Instanz auf dem Host wurde nicht berührt.

### 13.1 Werkzeugläufe

| Prüfung | Ergebnis |
|---|---|
| Vollständige Python-Testsuite (`pytest -n 3`, ohne Coverage, System-Python 3.12.3) | **3031 bestanden, 5 fehlgeschlagen, 2 übersprungen** (24 min 10 s). Die fünf Fehlschläge sind Bestands- und Vertragstests, die den Funktionen dieses Branches (Zustände, Labels, neue Fenster) nicht nachgezogen sind: `test_artifact_fields.py::test_mcp_lists_the_fields_and_creates_and_updates_artifacts_with_values`, `test_data_storage.py::test_every_table_is_classified_as_visible_or_technical_and_none_as_both`, `test_tasks.py::test_create_task_returns_201_with_all_fields`, `test_tool_node_modularity.py::test_no_generic_file_names_a_tool_kind`, `test_window_rule.py::test_every_window_is_a_form_manifest_or_a_named_exception`. Kein Sicherheitstest ist fehlgeschlagen. Die Postgres-Tests liefen ohne `OA_TEST_POSTGRES_URL` |
| Ruff (`ruff check .`, `ruff format --check .`; lokal 0.17.5, Lock 0.17.6) | bestanden; 512 Dateien formatiert |
| mypy (`mypy .`, 2.4.1) | **27 Fehler in 7 Testdateien**, 0 in `openartifact/` |
| `pip-audit` 2.10.1 gegen den Export aus `uv.lock` (52 Pakete, `--require-hashes`) | „No known vulnerabilities found“ |
| Docker-Build (`Dockerfile`, Tag `openartifact:review-a7ad995`) | erfolgreich |
| `tools/smoke_container.sh` gegen dieses Image | bestanden (Import aller Module, `/health`, 401 ohne Token, 200 mit Token, 401 mit falschem Token) |
| Browser-Tests (E2E) | **nicht ausgeführt**: Die Rechenzeit ging an die Python-Suite und die Container-Proben; auf `main` schlägt dieser Job derzeit in der CI fehl |
| Coverage-Schwelle 95 % | **nicht gemessen** (Lauf ohne Coverage, um die Laufzeit zu begrenzen) |

### 13.2 Eigene Proben

| Probe | Gegenstand | Ergebnis |
|---|---|---|
| „SA-08“ | Header je Antwortklasse | 401, 404, 422, 403, 415, 413 mit Headern; 500 ohne |
| „SA-09“ | 422-Schema gegen Verhalten; OpenAPI-Umfang | Widerspruch bestätigt; 216 Pfade, 298 Operationen |
| „SA-03“ | Cookie nach Logout | weiter 200 |
| „SA-02“ | Rechte eines verwalteten Tokens | erzeugen 201, rotieren 200, abschalten 200, löschen 204; Kind-Token überlebt Widerruf |
| MCP-Scope | `mcp_access_token` auf `/api`, `/api/v1`, `/mcp` | 401, 401, 200 |
| „SA-10“ | Token aus 32 gleichen Zeichen | akzeptiert |
| „SA-04“ | Open Mode mit fremdem `Host`/`Origin` | Lesen 200, Karte 201, Aktion und Knoten 201; Secrets 409; `/api/v1`, `/mcp` 401 |
| Gate | 16 Pfadvarianten ohne Credentials | 401 oder 404, keine 200 |
| P1 | Code-Prozess nativ | Tabelle unter SA-01 |
| P2 | abgelöster Prozess | überlebt Knoten und Timeout; Bereinigung findet 0 |
| P3 | zwei parallele Jobs | Secret, Skript und Kontext des anderen Jobs lesbar |
| P4 | Abbruch | Prozessgruppe beendet |
| C1 | Code-Prozess im gehärteten Container | Tabelle unter SA-01 und SA-13 |
| C2 | Folgekette im Container | API-Zugriff 200; gespeicherter Wert erreichbar; Verlauf leer |
| C3 | Zombies | 15 Zombies bei PID 1 |
| C4 | Signale an PID 1 | `SIGKILL` wirkungslos; `SIGTERM` beendet die Anwendung |
| SSRF | 38 Adressen, 9 Namensformen | Liste unter SA-12 |
| GitHub | Einstellungen und CI-Läufe | Liste unter SA-06 |

Die Probe zu N-04 wurde begonnen und nicht abgeschlossen; sie ist deshalb als Code-Trace geführt.

---

## 14. Abschließendes Urteil

Der ursprüngliche Audit ist eine brauchbare Grundlage. Seine Findings stimmen, seine Referenzen stimmen, und seine Einschätzung des Default-Betriebs teile ich nach eigener Prüfung.

Er ist dort zu schwach, wo der Auftrag am meisten Gewicht legt. Execute Command ist nicht nur „keine Sandbox“. Mit eingeschaltetem Schalter gibt es innerhalb des Containers keine Grenze, auf die sich eine andere Schutzmaßnahme stützen könnte: nicht die Verschlüsselung der Credentials, nicht die Zuweisung von Secrets pro Knoten, nicht das Zeitlimit, nicht der Verlauf. Die empfohlene Worker-Architektur behebt die Grenze zur Anwendung und lässt die Grenzen zwischen Jobs und am Ende eines Jobs offen. Für eine gemeinsame Runtime, die später auch eine Code Node tragen soll, sind genau diese beiden Grenzen die entscheidenden.

Für den Betrieb heute heißt das: Mit ausgeschaltetem Execute Command ist der Stand für einen einzelnen Eigentümer vertretbar. Der Schalter sollte aus bleiben, bis eine Grenze pro Job existiert und durch Tests belegt ist.
