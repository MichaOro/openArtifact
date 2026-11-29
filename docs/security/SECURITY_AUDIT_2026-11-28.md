# Security- und Architektur-Audit OpenArtifact — 2026-11-28

| | |
|---|---|
| Datum | 2026-11-28 |
| Repository | `MichaOro/openArtifact` (öffentlich) |
| Geprüfter Stand | Branch `feat/github-node-writes`, Commit `a7ad995d8e387a72362f21874b4435819fafc556` (44 Commits vor `main` @ `0a5a9a8`; enthält u. a. die GitHub-Schreibfunktionen, ADR-102/103) |
| Rolle | Unabhängiger Auditor. Keine Änderung an Code, Tests oder Konfiguration; einzige neue Datei ist dieser Bericht |
| Grundlage früherer Arbeiten | Hinweise aus einem früheren KI-Audit (Abschnitt 4 des Auftrags) und [FINAL_REMEDIATION_REPORT.md](../architecture/remediation/FINAL_REMEDIATION_REPORT.md). Beides wurde als Hypothese behandelt und neu geprüft. Der verlinkte ChatGPT-Share wurde nicht geladen; maßgeblich ist der im Auftrag wiedergegebene Inhalt |

---

## 1. Executive Summary

**Wie sicher ist OpenArtifact aktuell?** Für das erklärte Einsatzmodell ist die Anwendung solide gebaut: ein Eigentümer, ein Container, ein Token, Execute Command aus. Die klassischen Web-Schutzschichten sind vorhanden und durch Tests belegt: Zugangs-Gate, CSRF-/Cross-Site-Schutz, Host-Prüfung, Body-Limit, CSP, Cookie-Attribute. Die Kryptographie des Credential Stores ist korrekt: AES-256-GCM, HKDF, Name als AAD, Nonce pro Wert. Der SSRF-Schutz der ausgehenden Verbindungen ist überdurchschnittlich gut, mit Pinning auf die geprüfte IP, ohne Redirects und ohne Proxy-Variablen. Ich habe keine kritische Schwachstelle gefunden, die in der **Standardkonfiguration** ohne Token ausnutzbar ist.

**Was ist tatsächlich kritisch?**

1. **Execute Command ist keine Sandbox** (SA-01, High, bei Aktivierung). Live reproduziert: Der Kindprozess liest die SQLite-Datenbank, erreicht Loopback- und Netzwerkdienste, kann den Elternprozess signalisieren und liest das Home-Verzeichnis des Benutzers. Der Schutz der Umgebungsvariablen (`PR_SET_DUMPABLE=0`) wirkt. Die Datenbank ist aber beschreibbar, und damit sind persistente Hintertüren möglich, etwa ein selbst eingetragener Token-Hash. Das Projekt dokumentiert diese Grenze ehrlich ([SECURITY.md](../../SECURITY.md), [security.md](../guides/security.md)). Sie bleibt dennoch die größte Lücke.
2. **Verwaltete API-Tokens sind faktisch Administrator-Tokens** (SA-02, Medium). Ein Token mit Scope `api` kann weitere Tokens erzeugen und andere rotieren oder abschalten. Ein geleaktes Token kann sich so selbst „vervielfältigen“, und sein Widerruf beendet die von ihm erzeugten Tokens nicht.
3. **Supply-Chain-Gates fehlen auf GitHub-Ebene** (SA-06, Medium). `main` hat weder Branch Protection noch Rulesets noch Required Checks. Alle Actions sind per Tag referenziert, und der Release-Workflow baut und veröffentlicht ohne vorgeschalteten CI- oder `pip-audit`-Erfolg. Es gibt weder SBOM noch Signatur.

**Was ist bereits beseitigt bzw. widerlegt?** Mehrere frühere Hypothesen treffen nicht zu oder sind ausreichend mitigiert (Abschnitt 7):

- Token und Secret Key sind für Code-Kinder nicht lesbar.
- Es gibt kein Open Redirect über `next=`.
- MCP-Clients starten keine lokalen Prozesse (kein stdio).
- Es gibt keine dynamische Plugin-Ladung.
- Eine Wartezeit verbraucht keine Run-Deadline, weil es keinen Human-Wait-Knoten gibt; ein Pause-Zustand beendet den Walk.
- Das SSE-Design ist für die Ein-Prozess-Topologie angemessen.
- Die Maßnahmen des Remediation-Berichts (Lock, `uv.lock` frozen, Digest-Pins, Event-Contract) sind im Code vorhanden.

**Was fehlt?**

- serverseitige Sessions mit Widerruf und SSO-Identität (SA-03)
- ein Security Audit Trail (SA-05)
- DNS-Rebinding-Schutz im Open Mode per Default (SA-04)
- Key-Rotation (SA-07)
- Security-Header auf 500-Antworten (SA-08)
- Rate Limiting (SA-10)
- automatisierte Restore-Tests (SA-15)

**Was blockiert einen produktiven Einsatz?** Für den Einzelnutzer-Betrieb hinter einem TLS-Proxy blockiert nichts zwingend; die Bewertung lautet `READY WITH WARNINGS`. Blockierend sind:

- jede Konstellation, in der Personen oder Agenten mit Editierrechten **nicht** voll vertrauenswürdig sind,
- Mehrbenutzerbetrieb, der nicht unterstützt wird,
- der Betrieb **ohne Token** auf einer Adresse, die ein Browser erreicht (SA-04).

**Was darf derzeit nicht aktiviert werden?**

- `OPENARTIFACT_CODE_NODES_ENABLED=true`, solange irgendein Token-Inhaber oder irgendein verwaltetes `api`-Token nicht dem Betreiber gleichgestellt ist.
- `OPENARTIFACT_CODE_NODES_WITHOUT_TOKEN=true` außerhalb einer isolierten Entwicklungsmaschine.
- Der Open Mode (kein Token) ohne gesetztes `OPENARTIFACT_ALLOWED_HOSTS`.

**Die fünf Maßnahmen mit höchster Priorität:**

1. WP-S1: Repository-Gates (Branch Protection, Required Checks inkl. `pip-audit`, SHA-Pinning, Release nur nach grünem CI, SBOM und Signatur). Geringer Aufwand, hohe Wirkung.
2. WP-S3: Rechte verwalteter Tokens trennen (Credential-Verwaltung nur für den Admin-Principal).
3. WP-S5: Open Mode schützen (Default-Host-Liste auf Loopback-Namen, Warnung bei leerer Liste mit Token).
4. WP-S2: Execute Command in einen isolierten Worker-Container verlagern (eigene UID, kein `/data`, kein oder gefiltertes Netz). Bis dahin bleibt der Schalter aus.
5. WP-S4 und WP-S6: serverseitige Sessions und ein append-only Security Event Log.

---

## 2. Audit Scope und Methodik

**Scope:** das Paket `openartifact/` (181 Python-Module, rund 41 500 Zeilen), `alembic/` (73 Migrationen), `Dockerfile`, `deploy/`, `scripts/`, `.github/` (5 Workflows, Dependabot), `docs/` (105 ADRs, arc42, Guides) und die Tests (153 Dateien unter `tests/`).

**Vorgehen:**

- Code gelesen für alle sicherheitsrelevanten Pfade: Auth, Hardening, App-Factory, Konfiguration, OIDC, Credentials, alle Executors, Code-Runner, HTTP-, GitHub-, Postgres- und SQLite-Runner, Agent-Tools, MCP-Client und -Server, Engine-Deadline, Event-Bus, Datenbank, Docker, Workflows.
- Lokale, nicht-destruktive Reproduktionen in einem Scratch-Verzeichnis außerhalb des Repos, mit temporären Datenbanken:
  - Header-Verhalten bei 401, 403, 404, 422 und unbehandelter 500 (`fastapi.testclient`)
  - DNS-Rebinding-Szenario im Open Mode (manipulierter `Host`/`Origin`)
  - SSRF-Klassifikation von 21 Adressvektoren gegen `address_problem`
  - Open-Redirect-Vektoren gegen `safe_next` plus `RedirectResponse`
  - Isolationsprobe des echten `run_code` (Python-Kind liest `/proc/<ppid>/environ`, eine Test-DB, Loopback-TCP, `kill(ppid, 0)`)
  - Auswertung des generierten OpenAPI-Schemas (216 Pfade, 298 Operationen)
- Read-only-Abfrage der GitHub-Repository-Einstellungen (`gh api`): Branch Protection, Rulesets, Actions-Policy, Security-Features.
- Gezielter Testlauf: `tests/test_security.py`, `test_http_runner.py`, `test_code_hardening.py`, `test_secret_exposure.py` und `test_logging_masking.py` mit **115 passed** (44,9 s). Die volle Suite (CI: rund 46 min) wurde bewusst nicht ausgeführt.

**Nicht durchgeführt:** Angriffe auf laufende oder produktive Instanzen, Tests gegen externe Dienste, Änderungen an Daten oder Credentials, ein `pip-audit`-Lauf (lokal nicht installiert; siehe Abschnitt 20).

**Bewertung:** Die Severity-Skala folgt dem Auftrag (Critical bis Informational). Eine CVSS-4.0-Bewertung gebe ich nur an, wo die Parameter belastbar sind. Den Status vergebe ich nach dem Modell `CONFIRMED` / `PARTIALLY_CONFIRMED` / `NOT_REPRODUCED` / `NOT_A_FINDING` / `FIXED` / `NEEDS_VALIDATION`.

**Bedrohungsmodell als Maßstab:** Das Projekt definiert ausdrücklich (security.md, „Threat model“): Wer das Token hält, ist Betreiber und darf Code ausführen. Findings, die nur innerhalb dieser Annahme bestehen, bewerte ich nach dem **realistischen Pfad, auf dem die Annahme bricht**: ein geleaktes verwaltetes Token, ein Agent unter Prompt Injection, ein Browser im Open Mode, eine kompromittierte Abhängigkeit. Die bloße Existenz einer dokumentierten Designentscheidung zählt dagegen nicht als Finding.

---

## 3. Repository- und Architekturüberblick

- **Topologie:** ein Prozess (uvicorn, kein Worker-Fork; [cli.py](../../openartifact/cli.py)) pro Datenverzeichnis, erzwungen durch `flock` ([process_lock.py](../../openartifact/process_lock.py), [ADR-094](../architecture/adr/094-one-process-per-data-directory-lock.md)). SQLite im WAL-Modus, Foreign Keys pro Verbindung an ([database.py](../../openartifact/database.py) L48-53).
- **Schichten:** `api/` und `web/` (HTTP), Domänen-Services (`tasks/`, `graph/`, `agents/`, `credentials/`, `guards/`, `activity/`, `comments/`) und `engine/` (RunEngine und Executors). Die Import-Richtung wird durch `tests/test_import_structure.py` erzwungen.
- **Middleware-Kette** ([app.py](../../openartifact/app.py) L261-265), von außen nach innen: Starlette `ServerErrorMiddleware` → `SecurityHeaders` → `HostCheck` → `BodyLimit` → `CrossSiteGuard` → `AccessGate` → `ExceptionMiddleware` → Router. `/mcp` ist zusätzlich durch `TokenProtected` geschützt (L282).
- **Authentifizierung:** Umgebungs-Token (`OPENARTIFACT_API_TOKEN`), verwaltete Tokens `oa_<id>_<secret>` (SHA-256, [ADR-051](../architecture/adr/051-managed-credentials.md)), Browser-Cookie `<issued>.<HMAC>` (30 Tage) und optional OIDC ([ADR-043](../architecture/adr/043-single-sign-on-oidc.md)), das dasselbe Cookie setzt.
- **Ausführung:** `RunEngine` ([engine/runner.py](../../openartifact/engine/runner.py)) läuft als asyncio-Task pro Run. Die Executors werden statisch registriert ([engine/executors.py](../../openartifact/engine/executors.py) L444-455): `code`, `http`, `timer`, `if`, `switch`, `agent`, `set`, `postgres`, `sqlite`, `github`, `artifact`, `context`. Agent-Tools bauen auf denselben Pfaden auf (`agents/tools.py`, `agents/local_tools.py`, `agents/mcp_client.py`).
- **Einziger Subprozess-Pfad** der Anwendung ist `engine/code_runner.py`; dazu kommt `process_lock.py` für `alembic` beim Start. Es gibt kein `eval`/`exec` und kein `pickle`, und dynamische Importe fanden sich in `openartifact/` nicht.

---

## 4. Gesamtbewertung

| Einsatz | Bewertung | Begründung |
|---|---|---|
| **Single-User, Token, TLS-Proxy, Execute Command aus** (Default-Compose) | **READY WITH WARNINGS** | Web-Schichten wirksam und getestet; offene Punkte: Sessions (SA-03), Audit (SA-05), CI-Gates (SA-06), 500-Header (SA-08) |
| Single-User **ohne Token** (Open Mode) auf einer browser-erreichbaren Adresse | **NOT READY** | SA-04: DNS-Rebinding steuert die Browser-API, reproduziert |
| **Execute Command aktiviert** | **READY WITH CRITICAL GAPS**; nur tragbar, wenn jeder Token-Inhaber (inkl. verwalteter `api`-Tokens) dem Betreiber gleichsteht | SA-01: keine Isolationsgrenze zu DB, Netz und Prozess |
| Mehrbenutzerbetrieb | **NOT READY** (nicht unterstützt) | Ein Rechte-Niveau, keine Objektautorisierung, keine Identität am Browser-Request |
| Externe MCP-Server als Agent-Tools | **READY WITH WARNINGS** | SSRF-geschützt, nur HTTP-Transport, `readOnlyHint`-Filter; Prompt-Injection-Risiko ist inhärent und dokumentiert |
| Externe LLM-Provider | **READY WITH WARNINGS** | Provider-Key maskiert und nie im Snapshot; alle gemappten Daten gehen an den Provider; Provider dürfen private Adressen ansprechen (SA-12) |

---

## 5. Security Posture Matrix

| Bereich | Status | Severity | Evidenz | Empfehlung |
|---|---|---|---|---|
| Authentication (Token, Cookie, OIDC) | Solide; Lifecycle-Lücken | Medium (SA-03) | `security.py` L119-153, `web/routes.py` L285-311, L392-398; `oidc.py` | Server-Sessions (WP-S4) |
| Authorization | Ein Rechte-Niveau; verwaltete Tokens = Admin | Medium (SA-02) | `credentials/service.py` L67, L406-440; `api/credentials.py` L59-133 | Admin-Scope (WP-S3) |
| API Security | Gut; Contract-Abweichung, 500 ohne Header | Low (SA-08, SA-09) | Reproduktion §6; `app.py` L286-319; `api/contract.py` L20-24 | WP-S7 |
| Rate Limiting | Nur 0,5 s Verzögerung | Low (SA-10) | `web/routes.py` L297 | WP-S8 |
| Code Execution / Sandbox | **Keine Isolation** | **High** bei Aktivierung (SA-01) | Probe §6; `engine/code_runner.py` L26-31, L147-154 | WP-S2 |
| Credential Management | Kryptographie korrekt; keine Rotation | Low (SA-07) | `credentials/crypto.py`; `operations.md` „Token rotation and key rotation“ | WP-S9 |
| Agent- und MCP-Sicherheit | Durchdacht (Werte nach Referenzen, Maskierung, Read-only-Filter) | Informational (SA-16) | `agents/tools.py` L128-137, L363-366; `agents/local_tools.py` L185-227 | Doku, Approval-Option |
| SSRF / Network | Stark; Randvektoren | Low (SA-12) | Vektortest §6; `engine/http_runner.py` L35-94 | WP-S13 |
| Execution Limits | Vorhanden; Default unbegrenzt | Low (SA-11) | `engine/limits.py` L23; `engine/runner.py` L1114-1127 | WP-S11 |
| Audit Logging | Kein Security Audit Trail | Medium (SA-05) | `activity/recorder.py` L18; `models/credentials.py` L113 | WP-S6 |
| Data Protection | Secrets verschlüsselt; Outputs klar | Low | security.md §4; operations.md „Backup“ | WP-S10 |
| Backup und Recovery | Dokumentiert, nicht automatisiert getestet | Low (SA-15) | `operations.md` L158-213; keine Tests | WP-S10 |
| Container Security | Gut gehärtet (Compose) | Low (SA-13) | `deploy/docker-compose.yml` L135-143; `Dockerfile` | `init: true`, Egress |
| Supply Chain | Lock, Hashes, Digests vorhanden; keine SBOM oder Signatur | Medium (SA-06) | `Dockerfile` L4-23; `release.yml` | WP-S1 |
| CI/CD | Keine Branch Protection, Tags statt SHAs | Medium (SA-06) | `gh api` (§6, SA-06); alle Workflows | WP-S1 |
| Observability / Incident Response | Logging mit Maskierung; keine Security-Events | Medium (SA-05) | `logging_config.py`; keine Login-Logs | WP-S6 |
| Testing / Quality Gates | Viele echte Angriffstests; Lücken bei 500, Restore, Token-Rechten | Low | Testliste §15 | WP-S7, WP-S10 |
| Architektur / Wartbarkeit | Gut, modulare Monolith-Struktur | Informational | Import-Test, ADRs | — |
| Open Mode (kein Token) | **DNS-Rebinding möglich** | Medium (SA-04) | Reproduktion §6 | WP-S5 |

---

## 6. Bestätigte Findings

### SA-01 — Execute Command läuft ohne Isolationsgrenze im Sicherheitskontext der Anwendung

| | |
|---|---|
| Severity | **High**, wenn `OPENARTIFACT_CODE_NODES_ENABLED=true`; im Default nicht ausnutzbar (Schalter aus) |
| Status | `CONFIRMED` (Code und Live-Probe) |
| Komponente | `engine/code_runner.py`, `engine/executors.py` (`_code`), `agents/local_tools.py` (`build_code_tool`) |
| Dateien | [code_runner.py](../../openartifact/engine/code_runner.py) L26-31 (dokumentierte Grenzen), L147-154 (Umgebung), L82-111 (Wrapper mit rlimits), L271-299 (Start); [executors.py](../../openartifact/engine/executors.py) L211-234; [security.py](../../openartifact/security.py) L265-301 |

**Beschreibung:** Der Code läuft als Kindprozess mit derselben UID und GID, im selben Mount- und Netz-Namespace und mit demselben Dateisystem wie die Anwendung. Folgende Härtungen sind wirksam:

- bereinigte Umgebung (nur `PATH`, `LANG`, `HOME`, Marker und die ausdrücklich gelisteten Secrets)
- rlimits für CPU, Adressraum, Prozessanzahl, Dateigröße, offene Dateien und Core-Dumps
- eigene Prozessgruppe mit Kill beim Timeout und beim Abbruch
- `PR_SET_PDEATHSIG` sowie Registry-Cleanup beim Neustart
- `PR_SET_DUMPABLE=0` für den Elternprozess

**Technischer Nachweis** (Probe mit dem echten `run_code`, Python-Kind, Test-DB im Scratch-Verzeichnis):

```
parent_environ:     PermissionError    ← Schutz von Token/Secret Key wirkt
parent_cmdline:     lesbar
db_rows:            [["X","ciphertext"]]  ← SQLite-Datei lesbar (und, gleiche UID, beschreibbar)
loopback_tcp_22:    connected          ← kein Netz-Filter, Loopback erreichbar
can_signal_parent:  true               ← kill(ppid, …) möglich (DoS der Anwendung)
home_ssh_readable:  true               ← nativer Start: Home des Betriebsbenutzers lesbar
env_keys:           HOME, LANG, OPENARTIFACT_CODE_RUN, PATH
```

**Angriffspfad** (realistisch, wenn das Bedrohungsmodell bricht):

1. Ein verwaltetes `api`-Token leakt (SA-02), oder ein Browser erreicht im Open Mode mit `CODE_NODES_WITHOUT_TOKEN` die API.
2. Der Angreifer legt eine Aktion mit Execute-Command-Knoten an und startet sie.
3. Der Code schreibt einen eigenen Hash in `internal_tokens` und erhält damit ein persistentes API-Token, das unabhängig vom Umgebungs-Token und vom Secret Key bleibt ([tokens.py](../../openartifact/credentials/tokens.py) L1-8). Alternativ liest er alle Klartextdaten (Boards, Execution-Outputs, Kontexte), ändert Graphen direkt in der DB unter Umgehung von Publish-Checks (ADR-102), erreicht interne Dienste (Datenbanken, LiteLLM, Docker-Netz) unter Umgehung des SSRF-Guards oder beendet die Anwendung.
4. Beim nativen Start (kein Container) kommt hinzu: `Settings` liest `.env` aus dem Arbeitsverzeichnis ([config.py](../../openartifact/config.py) L28-34). Liegt dort der Secret Key, kann der Code ihn lesen und **alle Credentials entschlüsseln**. Im Container kommt der Schlüssel aus `env_file` als Umgebungsvariable und ist durch `PR_SET_DUMPABLE` geschützt.

**Auswirkung:** vollständige Kompromittierung von Vertraulichkeit und Integrität der Anwendungsdaten. Im Container bleibt der Schaden auf den Container begrenzt (gewährleistet durch `cap_drop: ALL`, `no-new-privileges`, Read-only-Root, keinen Docker-Socket).

**Eintrittswahrscheinlichkeit:** im Default gering (Schalter aus, Token nötig). Bei Aktivierung entspricht sie der Wahrscheinlichkeit eines Token-Leaks oder einer Fehlbedienung.

**Vorhandene Mitigations:** Default aus ([ADR-075](../architecture/adr/075-execute-command-node.md)); Sperre im Open Mode; ehrliche Dokumentation; Härtung wie oben; Container-Härtung. Das Execute Command Tool für Agenten führt nur den vom Autor geschriebenen Code aus, das Modell liefert nur Argumente als `context.json` ([local_tools.py](../../openartifact/agents/local_tools.py) L200-211). Damit ist eine Prompt Injection **keine** direkte Codeausführung, solange der Autor die Argumente nicht selbst als Shell-Code auswertet.

**Empfehlung:** WP-S2, ein isolierter Worker (Abschnitt 19). Bis dahin bleibt der Schalter aus, und die Doku weist auf `.env`-Lesbarkeit bei nativen Starts hin.

**Abnahmekriterien:**

- Ein Execute-Command-Prozess kann `/data` nicht sehen.
- Er läuft unter einer anderen UID als die Anwendung.
- Ohne explizite Freigabe hat er kein Netzwerk, und in keinem Fall erreicht er Loopback und Metadaten.
- Er kann den Anwendungsprozess nicht signalisieren.
- Jeder dieser Punkte ist als Test belegt (Angriffsversuch schlägt aus dem richtigen Grund fehl).

---

### SA-02 — Verwaltete `api`-Tokens haben uneingeschränkte Administratorrechte, inklusive Token-Verwaltung

| | |
|---|---|
| Severity | Medium (CVSS 4.0 ≈ 5.x; Voraussetzung: ein geleaktes verwaltetes Token) |
| Status | `CONFIRMED` (Code) |
| Dateien | [credentials/service.py](../../openartifact/credentials/service.py) L67 (`SCOPES`), L406-440 (`verify`); [api/credentials.py](../../openartifact/api/credentials.py) L59-77 (`create_internal`), L113-133 (`set_enabled`, `rotate`); [security.py](../../openartifact/security.py) L184-218 (`AccessGate`) |

**Beschreibung:** `AccessGate` lässt ein verwaltetes Token mit Scope `api` für **jeden** Pfad außer `/mcp` durch, und es gibt keine weitere Unterscheidung nach Principal. Die Routen unter `/api/credentials` prüfen nur, ob überhaupt ein Umgebungs-Token konfiguriert ist (`create_internal` L69-73), nicht **wer** anfragt. Der Principal `ADMIN` wird nur von `comments/service.py` ausgewertet (Autorenname).

**Angriffspfad:** Ein Skript-Token (z. B. für eine CI-Integration) leakt. Mit `POST /api/credentials/internal` erzeugt der Angreifer weitere `api_access_token`. Mit `POST /api/credentials/{ref}/rotate` bzw. `PUT …/enabled` rotiert er die Tokens legitimer Integrationen oder schaltet sie ab. Der Betreiber widerruft das ursprüngliche Token, aber die neu erzeugten bleiben gültig. Außerdem kann das Token Execute-Command-Knoten anlegen (siehe SA-01).

**Auswirkung:** Persistenz nach Widerruf, Übernahme oder Sabotage anderer Integrationen, faktische Gleichstellung mit dem Betreiber.

**Mitigations:** Ablauf (`expires_in_seconds`), Widerruf und Disable greifen sofort (Abfrage pro Request), `credential_events` protokollieren die Erstellung.

**Empfehlung:** WP-S3. Die Verwaltung von Credentials und Tokens, Laufzeit-Einstellungen sowie das Anlegen oder Ändern von Execute-Command-Knoten sollen nur für `ADMIN` (Umgebungs-Token) und die Browser-Session zulässig sein. Alternativ eignet sich ein eigener Scope `admin`. Erzeugte Tokens erhalten `created_by`, und ein Widerruf kann kaskadieren.

**Abnahme:** Ein Test belegt, dass ein verwaltetes `api`-Token auf `POST /api/credentials/internal`, `…/rotate` und `…/enabled` die Antwort `403` erhält.

---

### SA-03 — Keine serverseitige Session-Verwaltung; SSO-Identität wird nicht an die Session gebunden

| | |
|---|---|
| Severity | Medium bei OIDC-Betrieb; Low im reinen Token-Betrieb |
| Status | `CONFIRMED` (Code; dokumentiert in security.md §1) |
| Dateien | [security.py](../../openartifact/security.py) L41 (`COOKIE_MAX_AGE` = 30 Tage), L119-146 (Signatur ohne Session-ID oder Identität); [web/routes.py](../../openartifact/web/routes.py) L301-311, L317-331 (gleiches Cookie für Token- und SSO-Login), L392-398 (Logout löscht nur das Cookie) |

**Nachweis:** Der Cookie-Wert ist `issued_at.HMAC(secret_key, "session:{issued_at}:{api_token}")`. Er enthält keine Session-ID und keine Identität. Daraus folgt:

1. Ein kopiertes Cookie bleibt bis zu 30 Tage gültig, auch nach einem Logout in diesem Browser.
2. Ein einzelner Widerruf ist unmöglich. Global wirkt nur die Rotation von Token oder Secret Key, und die Rotation des Secret Keys macht zugleich alle Credentials unlesbar (SA-07).
3. Ein SSO-Benutzer, der aus `OIDC_ALLOWED_*` entfernt oder beim IdP gesperrt wird, behält seine Session bis zum Ablauf.
4. Der Request trägt keine SSO-Identität; der Principal für Browser ist `None` (`security.py` L215-216). Aktionen lassen sich keiner Person zuordnen (siehe SA-05).
5. Es gibt kein Idle-Timeout und kein OIDC-RP-Logout.

Session Fixation ist **nicht** möglich: Es gibt kein Pre-Login-Cookie, und der Wert wird serverseitig erzeugt.

**Empfehlung:** WP-S4.

**Abnahme:**

- Logout widerruft die Session serverseitig, sodass ein kopiertes Cookie nach dem Logout `401` erhält (Test).
- Eine Session trägt die SSO-`sub`.
- Eine Liste aktiver Sessions mit Einzelwiderruf existiert.
- Ein Idle-Timeout ist konfigurierbar.

---

### SA-04 — Open Mode akzeptiert DNS-Rebinding: eine fremde Webseite steuert die Browser-API

| | |
|---|---|
| Severity | Medium (nur ohne Token; dann aber ohne jede Vorbedingung außer einem Seitenbesuch) |
| Status | `CONFIRMED` (reproduziert) |
| Dateien | [config.py](../../openartifact/config.py) L60 (`allowed_hosts = ""`); [api/hardening.py](../../openartifact/api/hardening.py) L41-65 (leere Liste = keine Prüfung), L140-156 (`Origin` wird mit `Host` verglichen); [security.py](../../openartifact/security.py) L196-198 (ohne Token offen) |

**Nachweis** (frisch migrierte DB, Default-Settings ohne Token, `Host: evil.test:2909`, `Origin: http://evil.test:2909`, `Sec-Fetch-Site: same-origin`):

```
GET /api/tasks                 200
GET /api/secrets               200
GET /api/settings/run-limits   200
PUT /api/settings/stop         409 (fachliche Ablehnung – alle Middlewares passiert)
```

Nach dem Rebinding sind `Origin` und `Host` identisch (beides die Angreifer-Domain). Damit passiert `CrossSiteGuard`, und ohne `ALLOWED_HOSTS` greift `HostCheck` nicht. Der Test `test_without_an_allowed_hosts_list_every_host_is_accepted` schreibt dieses Verhalten als gewollt fest.

**Angriffspfad:** Ein Betreiber probiert OpenArtifact lokal ohne Token aus (Compose bindet an `127.0.0.1`, genau das Ziel eines Rebinding-Angriffs) und besucht eine präparierte Seite. Die Seite liest Boards, Outputs und Execution-Kontexte, legt Pipelines mit HTTP-Knoten an (öffentliche Ziele) und startet Runs.

**Mitigation:** Im Open Mode laufen Execute-Command-Knoten nicht, und Credentials lassen sich nicht speichern; `/api/v1` und `/mcp` sind zu. Beim Start erscheint eine Warnung.

**Empfehlung:** WP-S5. Ohne Token gilt als Default-Host-Liste `localhost, 127.0.0.1, [::1]`. Ein Token mit leerer Liste löst eine Warnung aus; optional erzwingt der Start dann eine Liste, sobald `HOST` nicht Loopback ist.

**Abnahme:** Ein Test belegt, dass im Open Mode ohne explizite Liste `Host: evil.test` die Antwort `400` erhält.

---

### SA-05 — Kein Security Audit Trail

| | |
|---|---|
| Severity | Medium (Forensik und Incident Response) |
| Status | `CONFIRMED` |
| Dateien | [activity/recorder.py](../../openartifact/activity/recorder.py) L18 (`MAX_PER_TASK = 500`), L64-70; [models/credentials.py](../../openartifact/models/credentials.py) L113 (`CredentialEvent`); [web/routes.py](../../openartifact/web/routes.py) L296-298 (falsches Token: kein Log), L385 (einziger SSO-Log) |

**Vorhandene Spuren und ihre Reichweite:**

| Aktion | Protokolliert? | Wo / Lücke |
|---|---|---|
| Login erfolgreich (Token oder SSO) | Nein | — |
| Login fehlgeschlagen (Token) | Nein | nur 0,5 s Delay |
| SSO abgelehnt (nicht in der Liste) | Ja, Log-Zeile mit `sub` | nur stdout, nicht persistent |
| Logout, Session-Widerruf | Nein | nicht existent |
| Bearer-Token falsch (API, MCP) | Nein | — |
| Credential anlegen, ändern, rotieren, löschen | Ja | `credential_events` (ohne FK, überlebt Löschung); Actor nicht zuverlässig (Browser = `None`) |
| Pipeline-, Graph- und Node-Änderungen | Teilweise | Versionierung mit Publish und „Published by“ (Commit `a06128b`); Draft-Änderungen ohne Spur |
| Einstellungen (Run-Limits, Retention, Stopp-Schalter) | Nein | — |
| Execution Start, Stop, Rerun | Ja | Execution History mit Origin; Retention löscht nach Policy |
| Artefakt-Änderungen | Ja | Activity, aber auf 500 pro Artefakt gekappt, überschreibbar und mit dem Artefakt löschbar |
| Abgelehnte Security-Checks (CSRF, Host, 413) | Nein | — |

Es gibt keinen Manipulationsschutz: SQLite-Tabellen sind für die App und für Execute Command beschreibbar (SA-01). Es gibt keinen Export und keine Aufbewahrungsregel für Security-Events. Die Trennung ist sauber: Activity ist operativ, die Execution History beschreibt Läufe, und ein Security Audit Trail **fehlt**.

**Empfehlung:** WP-S6.

**Abnahme:**

- Jede Aktion der Tabelle erzeugt ein Event mit Zeit, Actor (Token-Name, `ADMIN`, SSO-`sub`), Aktion, Ziel und Ergebnis, sowie Before/After-Daten für Konfigurationen, jedoch ohne Secrets.
- Die Events sind append-only und exportierbar (JSON Lines), mit eigener Retention.
- Tests decken die Erzeugung pro Aktion ab.

---

### SA-06 — Supply-Chain- und CI-Gates fehlen auf Repository-Ebene

| | |
|---|---|
| Severity | Medium |
| Status | `CONFIRMED` (`gh api`, Workflows) |
| Dateien | [.github/workflows/release.yml](../../.github/workflows/release.yml), [ci.yml](../../.github/workflows/ci.yml), [audit.yml](../../.github/workflows/audit.yml), [pr-build.yml](../../.github/workflows/pr-build.yml), [dependabot.yml](../../.github/dependabot.yml) |

**Nachweis** (read-only, 2026-11-28):

- `GET /repos/MichaOro/openArtifact/branches/main/protection` gibt `404 Branch not protected` zurück, und die Rulesets sind leer (`[]`).
- `actions/permissions` meldet `allowed_actions: all` und `sha_pinning_required: false`; die Default-Workflow-Rechte sind `read`. Das ist gut.
- Unter `security_and_analysis` ist `dependabot_security_updates` deaktiviert; Secret Scanning und Push Protection sind aktiv.

**Befunde in den Workflows:**

1. Alle Actions sind per Tag referenziert, keine per Commit-SHA: `actions/checkout@v7`, `setup-python@v7`, `astral-sh/setup-uv@v10.4.0`, `docker/*@v4/v7`, `softprops/action-gh-release@v3`, `actions/upload-artifact@v7`. Im Release-Job laufen sie mit `contents: write` und `packages: write` (release.yml L23-25).
2. Release läuft auf Tag-Push ohne Abhängigkeit von CI oder `pip-audit` (release.yml L18-21). Ein Tag auf einem ungetesteten Commit wird gebaut und als `latest` veröffentlicht (L74-78).
3. Es gibt keine SBOM, keine Signatur (cosign) und keine explizite Provenance oder Attestation. `build-push-action` hängt beim Push per Default eine minimale Provenance an; das ist nicht verifiziert und nicht dokumentiert (Status `NEEDS_VALIDATION`).
4. `pip-audit` läuft nur wöchentlich und bei PRs, die `pyproject.toml` oder `uv.lock` ändern (audit.yml L5-14), und ist kein Required Check. `pip install pip-audit` ist ungepinnt (L38).
5. Das CI-Service-Image `postgres:16-alpine` ist nicht per Digest gepinnt (ci.yml L182); das Build-Backend `hatchling` ist ungepinnt (pyproject.toml L2; bekannt als F-60).
6. Cache: `cache-to: type=gha,mode=max` in PR- und CI-Builds, `cache-from` im Release. Die Cache-Scoping-Regeln von GitHub (PR-Caches sind nur für den PR-Ref sichtbar) begrenzen das Poisoning-Risiko durch Forks. Es verbleibt das Risiko über Caches des Default-Branches (Low).
7. Injection: `${{ steps.version.outputs.* }}` wird in `run:` interpoliert (release.yml L52). Das Tag-Muster `v[0-9]+.[0-9]+.[0-9]+` lässt keine Sonderzeichen zu, und nur Schreibberechtigte setzen Tags. **Kein Finding**, aber Umgebungsvariablen wären das robustere Muster.
8. Positiv: `uv.lock --frozen`, Hash-Export mit `pip --require-hashes` und Base-Images per Digest (Dockerfile L4-20) sind vorhanden. Der Remediation-Bericht (WP-07) ist also umgesetzt.

**Empfehlung:** WP-S1.

---

### SA-07 — Keine Key-Rotation und keine Key-Versionierung für den Credential Store

| | |
|---|---|
| Severity | Low (operativ: Recovery nach Schlüsselkompromittierung) |
| Status | `CONFIRMED` |
| Dateien | [credentials/crypto.py](../../openartifact/credentials/crypto.py) L8-11, L23-59; [operations.md](../guides/operations.md) „Token rotation and key rotation“ |

Die Kryptographie ist korrekt: AES-256-GCM, 96-Bit-Zufallsnonce, Name als AAD gegen Zeilen-Vertauschung und HKDF-Trennung vom Cookie-Schlüssel. Es fehlen:

- ein Schlüsselring, wobei das Versions-Byte `\x01` existiert, aber keine Key-ID kodiert,
- ein Re-Encrypt-Kommando,
- ein Weg aus einer Kompromittierung des Secret Keys außer dem **manuellen Neueintragen aller Werte**, denn Werte sind absichtlich nicht exportierbar.

Der Secret Key signiert zugleich die Cookies; ein Cookie-Problem erzwingt also dieselbe Rotation.

**Empfehlung:** WP-S9. `OPENARTIFACT_SECRET_KEYS` als geordnete Liste (neu zuerst), Key-ID im Blob, lazy Re-Encryption beim Lesen sowie `openartifact rekey`.

**Abnahme:** Test für Rotation mit altem und neuem Key; Credentials bleiben lesbar und werden mit dem neuen Key neu geschrieben.

---

### SA-08 — Unbehandelte Ausnahmen (500) werden ohne Security-Header ausgeliefert

| | |
|---|---|
| Severity | Low |
| Status | `CONFIRMED` (reproduziert) |
| Dateien | [app.py](../../openartifact/app.py) L261-265 (`add_middleware`), L313-319 (`exception_handler(Exception)`); [api/hardening.py](../../openartifact/api/hardening.py) L159-208 |

**Nachweis:**

```
500 unhandled   500 NO-CSP NO-XFO {"detail":"Internal server error"}
401 no token    401 CSP XFO
422 validation  422 CSP XFO
404             404 CSP XFO
403 cross-site  403 CSP XFO
```

Starlette registriert den Handler für `Exception` in der äußersten `ServerErrorMiddleware`, die **außerhalb** von `SecurityHeaders` liegt und direkt über das ursprüngliche `send` antwortet. Die Auswirkung ist gering: Der Body ist statisches JSON, und mit `debug=False` enthält er keinen Exception-Text. Mit `OPENARTIFACT_DEBUG=true` gelangt `f"Error: {exc}"` in die Antwort, ebenfalls ohne Header (L318). Ein Test für die 500-Header fehlt (`test_responses_carry_the_security_headers` prüft nur reguläre Antworten).

**Empfehlung:** WP-S7. `SecurityHeaders` außen um die gesamte ASGI-App legen (z. B. `create_app` gibt `SecurityHeaders(app)` zurück, oder die Header werden im 500-Handler explizit gesetzt) und einen Test für jede Antwortklasse ergänzen.

---

### SA-09 — API-Contract: 422-Schema widerspricht dem Verhalten; uneinheitliche Pagination

| | |
|---|---|
| Severity | Low (Contract und Robustheit, kein Sicherheitsleck) |
| Status | `CONFIRMED` |
| Dateien | [api/contract.py](../../openartifact/api/contract.py) L20-24, L51; [app.py](../../openartifact/app.py) L286-293 |

**422:** OpenAPI deklariert `ErrorDetail.detail: string`, das Verhalten ist `{"detail":[{"type":…,"loc":…,"msg":…}]}`. Positiv: `input` und `ctx` werden entfernt, eingegebene Werte werden also nicht zurückgespiegelt.

**Pagination:** 42 Listen-GETs haben keinen `limit`-Parameter, darunter `/api/runs`, `/api/pipelines`, `/api/actions`, `/api/guards`, `/api/credentials` und `/api/agents`. Die meisten sind durch die Natur der Daten begrenzt (Konfigurationsobjekte). `/api/runs` wächst mit der Zahl der Artefakte (ein Run pro Artefakt). Die Execution-Listen sind begrenzt bzw. per Keyset paginiert (`contract.py` L13-17). Eine Versionierung existiert für die Integrations-API (`/api/v1`); die Browser-API `/api` ist unversioniert.

**IDOR/BOLA:** Im Ein-Rechte-Modell nicht anwendbar, da jeder Authentifizierte alles darf. Referenzen (`{ref}`: Nummer oder UUID) sind gleichwertig.

**Mass Assignment:** Die stichprobenartig geprüften Schemas sind `_Strict`-Modelle (`graph/schemas.py` L20); eine Vollprüfung aller 298 Operationen erfolgte nicht.

**Empfehlung:** Teil von WP-S7.

---

### SA-10 — Kein echtes Rate Limiting; Token-Entropie wird nicht geprüft

| | |
|---|---|
| Severity | Low |
| Status | `PARTIALLY_CONFIRMED` |
| Dateien | [web/routes.py](../../openartifact/web/routes.py) L296-298; [config.py](../../openartifact/config.py) L186-205; [security.py](../../openartifact/security.py) L184-218 |

**Bewertung:**

- **Brute Force gegen das Token:** Für ein Token aus `openssl rand -hex 32` (128+ Bit) ist ein Angriff auch ohne Rate Limit aussichtslos. Die Delay-Logik (`asyncio.sleep(0.5)` pro Request) begrenzt **nicht** die Parallelität. Ein Rate Limit ist deshalb **kein** Ersatz für Entropie, und die Entropie ist der eigentliche Schutz. Geprüft wird jedoch **nur die Länge** (≥ 32 Zeichen); `"a"*32` würde akzeptiert.
- **Verwaltete Tokens:** 256 Bit Secret plus öffentliche ID (kein Enumerationsgewinn), Konstantzeit-Vergleich, Dummy-Vergleich bei unbekannter ID (`service.py` L423). Das ist gut.
- **Ressourcen-Missbrauch:** Jeder Request mit `oa_`-förmigem Bearer löst eine DB-Abfrage aus, auch bei falschem Token und vor jedem Limit (`security.py` L211-213). `MAX_CONCURRENT_RUNS` (429) und `MAX_SSE_SUBSCRIBERS` (503) begrenzen die teuersten Ressourcen.
- **Reverse Proxy und Forwarded-Header:** Die Anwendung trifft **keine** IP-basierte Entscheidung. Gespoofte `X-Forwarded-For`-Header sind daher wirkungslos. `X-Forwarded-Proto` wirkt nur über uvicorns `FORWARDED_ALLOW_IPS` auf Cookie-`Secure` und HSTS (siehe reverse-proxy.md). Ein künftiger IP-Rate-Limiter muss die Proxy-Vertrauenskette respektieren.

**Empfehlung:** WP-S8. Ein kleiner prozesslokaler Token-Bucket für `/login`, `/login/sso*` und fehlgeschlagene Bearer-Prüfungen reicht unter ADR-094. Dazu kommt eine Entropie-Heuristik beim Start, die eine Warnung ausgibt.

---

### SA-11 — Execution Limits: Default ohne Zeitlimit; die Deadline gilt pro Abschnitt

| | |
|---|---|
| Severity | Low |
| Status | `CONFIRMED` (Code) |
| Dateien | [engine/limits.py](../../openartifact/engine/limits.py) L23 (`TIME_LIMIT_DEFAULT = 0`); [engine/runner.py](../../openartifact/engine/runner.py) L1114-1127, L1007-1012, L914-920 |

| Grenze | Wert | Quelle |
|---|---|---|
| Run-Deadline | Default **0 = unbegrenzt**, max. 7 Tage | `limits.py` L23 |
| Schritte pro Run | 1000 (10 bis 100 000) | `limits.py` L23, `runner.py` L212 |
| Execute Command | Timeout ≤ 600 s, CPU = Timeout + 5 s, Kill der Gruppe | `code_runner.py` L173-183, L310-317 |
| HTTP-Knoten | Gesamttimeout um DNS und Request | `http_runner.py` L188-198 |
| Agent-Knoten | `total_timeout_seconds` ≤ 1800, `max_iterations` ≤ 500 (Default 100), optional `token_budget` | `agents/schemas.py` L35-37, `agents/loop.py` L161-167 |
| Timer | ≤ 86 400 s, zählt **gegen** die Run-Deadline | `graph/node_types.py` L77, `executors.py` L355-367 |
| Parallele Runs | 8 (429), plus ein persönliches Limit (ADR-100) | `config.py` L94 |
| Guards | Timeout 600 s, Firings, Intervalle | `config.py` L101-107 |

**Prüfung der Wartezustände:** Es gibt **keinen Human-Wait-Knoten**. Eine Pause durch einen Guard (`_RunPausedError`) beendet `_execute`; beim Fortsetzen startet ein neues `_execute` mit **neuer** Deadline (L1114-1115). Wartezeit verbraucht also keine aktive Deadline. Der frühere Verdacht ist für den heutigen Stand `NOT_A_FINDING`. Umgekehrt folgt daraus: Die Deadline gilt pro Abschnitt, nicht kumuliert über Fortsetzungen.

**Abbruch:** Die Deadline bricht den laufenden Knoten per Cancellation ab. Der Code-Runner tötet im `finally` die Prozessgruppe (L370-380). Beim Shutdown werden alle Jobs abgebrochen (L914-920) und beim Neustart als „Interrupted by restart“ gestoppt (L862-890).

**Backpressure:** Es gibt keine Queue; Runs über dem Limit werden abgelehnt, nicht eingereiht.

**Empfehlung:** WP-S11. Ein konservativer Default wie 60 min, die Option einer kumulierten Laufzeit, und Timer klar als „aktive Zeit“ dokumentieren.

---

### SA-12 — SSRF-Guard: Randvektoren und bewusst offene Provider-Pfade

| | |
|---|---|
| Severity | Low |
| Status | `PARTIALLY_CONFIRMED` (Klassifikation bestätigt; Ausnutzung `NOT_REPRODUCED`) |
| Dateien | [engine/http_runner.py](../../openartifact/engine/http_runner.py) L35-63, L66-94, L222-270; [agents/runtime.py](../../openartifact/agents/runtime.py) L63-64; [ADR-042](../architecture/adr/042-provider-addresses.md) |

**Vektortest** gegen `address_problem(…, allow_private=False)`:

- **Korrekt abgewiesen:** `127.0.0.1`, `::1`, `::ffff:127.0.0.1`, `::ffff:169.254.169.254`, `64:ff9b::a9fe:a9fe` (NAT64-Metadaten), `fe80::1`, `100.64.0.1`, `198.18.0.1`, `2002:7f00:1::`, `2001::1`, `0.0.0.0`, `::`, Multicast und `fd00:ec2::254`. Alternative IPv4-Schreibweisen (`0x7f.1`) normalisiert `getaddrinfo` (getestet in `tests/test_http_runner.py` L198-208).
- **Als „global“ durchgelassen:** `::7f00:1` (veraltete IPv4-kompatible Adresse) und `fec0::1` (veraltetes Site-Local). Unter Linux wird `::a.b.c.d` ohne SIT-Tunnel nicht auf IPv4 geroutet; eine Ausnutzung habe ich nicht reproduziert.
- **Mit `allow_private=true`:** Alle Link-Local-Adressen außer den vier Metadaten-Adressen sind erreichbar. Die Azure-WireServer-Adresse `168.63.129.16` (global, liefert VM-Konfiguration) steht nicht auf der Metadatenliste.

**DNS-Rebinding und Redirects:** Die Verbindung geht an die geprüfte IP, und `Host` sowie SNI bleiben erhalten. Es gibt keine Redirects und kein `trust_env`. Bei mehreren DNS-Antworten weist eine einzige verbotene Adresse den Host ab. Es existiert kein TOCTOU-Fenster. Dieselben Garantien gelten für LLM-Provider (`agents/client.py` L190-197), MCP-Tools (`agents/mcp_client.py` L85-111), GitHub (`github_runner.py` L912-919) und Postgres (`postgres_runner.py` L488).

**Bewusst offen:** Eigene LLM-Provider dürfen **immer** private Adressen ansprechen (`runtime.py` L64: `Endpoint(…, True)`), wobei Metadaten weiterhin verboten bleiben. Ein Token-Inhaber kann damit interne HTTP-Dienste abfragen; die Antwort muss aber OpenAI-förmig sein, damit der Provider gespeichert wird. Das ist dokumentiert (security.md §3) und im Bedrohungsmodell legitim.

**Execute Command** steht **nicht** hinter dem Guard (siehe SA-01). Eine Netzwerkisolation ist dort nur auf Prozess- oder Container-Ebene erreichbar.

**Empfehlung:** WP-S13. `::/96` und `fec0::/10` explizit sperren; Azure WireServer und weitere Provider-Metadaten (z. B. `fd20:ce::254` GCP IPv6) prüfen und aufnehmen.

---

### SA-13 — Container: kein Init-Prozess, kein Egress-Filter, Tag `latest`

| | |
|---|---|
| Severity | Low |
| Status | `CONFIRMED` (Konfiguration); Zombie-Akkumulation `NEEDS_VALIDATION` |
| Dateien | [Dockerfile](../../Dockerfile) L26-53; [deploy/docker-compose.yml](../../deploy/docker-compose.yml) L123-149; [scripts/docker-entrypoint.sh](../../scripts/docker-entrypoint.sh) L43 |

**Wirksam** (Compose, nicht nur das Dockerfile):

- non-root UID 1000 (Dockerfile L28-29, L50)
- `/app` root-owned, Read-only-Root, `tmpfs /tmp`
- `cap_drop: ALL`, `no-new-privileges`
- `pids_limit: 256`, `mem_limit: 1g`
- Healthcheck
- Port standardmäßig auf `127.0.0.1`
- das Default-Seccomp-Profil von Docker (kein eigenes)

Die CI-Smoke-Tests starten das Image in dieser Form (`tools/smoke_container.sh`).

**Lücken:**

1. PID 1 ist der Python-Prozess (`exec openartifact`) ohne `init: true` oder tini. Mit `setsid` entkoppelte Enkel eines Code-Knotens werden PID 1 zugeordnet und bei Ende nicht geerntet. Zombies könnten so `pids_limit` aufzehren. Das ist eine Hypothese ohne Reproduktion.
2. Es gibt keine Egress-Beschränkung; das ist relevant nur für SA-01.
3. `image: …:${OPENARTIFACT_TAG:-latest}` verhindert reproduzierbare Deployments und Rollbacks.
4. `tmpfs /tmp` ist ohne `noexec` gemountet; das ist für Execute Command nötig und richtig dokumentiert.

---

### SA-14 — Dokumentation widerspricht dem Code an zwei sicherheitsrelevanten Stellen

| | |
|---|---|
| Severity | Informational |
| Status | `CONFIRMED` |

1. [security.md](../guides/security.md) §3 „What an Agent node sends“ sagt: „There is no budget: a node sends up to five requests“. Laut Code gilt `max_iterations` Default 100 und maximal 500, dazu ein optionales `token_budget` ([agents/schemas.py](../../openartifact/agents/schemas.py) L37; [agents/loop.py](../../openartifact/agents/loop.py) L162-167).
2. [operations.md](../guides/operations.md) „Rotate the token“ sagt: „There is one token and no per-session revocation“. Verwaltete Tokens (ADR-051) überleben eine Rotation des Umgebungs-Tokens und des Secret Keys (`tokens.py` L5-6). Wer nach einem Leak „das Token“ rotiert, hat die verwalteten Tokens nicht widerrufen.

---

### SA-15 — Backup und Restore: dokumentiert, nicht automatisiert verifiziert

| | |
|---|---|
| Severity | Low |
| Status | `CONFIRMED` (kein Test, kein Kommando) |
| Dateien | [operations.md](../guides/operations.md) L158-213; [deploy/docker-compose.yml](../../deploy/docker-compose.yml) L109-111 |

**Positiv:** Das Backup nutzt die SQLite-Backup-API und ist damit WAL-konsistent. Der Restore entfernt `-wal` und `-shm` und migriert beim Start vorwärts. Die Trennung vom Schlüsselmaterial ist dokumentiert. Die Doku sagt selbst, dass die Compose-Befehle nicht gegen ein Live-Volume getestet sind (L210-213).

**Lücken:**

- Es gibt keinen automatisierten Backup-/Restore-Test (keine Treffer in `tests/`).
- Es gibt kein `openartifact backup`-Kommando.
- Die Backup-Datei wird zunächst nach `/data/backup.db` geschrieben, also auf dasselbe Volume, im Klartext für alles außer Credentials. Ihre Löschung ist ein manueller Schritt.
- Backups sind nicht verschlüsselt, und es gibt keine Aufbewahrungs- und Rotationsvorgabe.
- Eine Rückwärtskompatibilität fehlt (nur Forward-Migration). Ein Rollback erfordert ein Backup vor dem Update; das ist dokumentiert (L104-111).

**Empfehlung:** WP-S10.

---

### SA-16 — Agenten: Datenabfluss an Provider und Grenzen der Wertmaskierung

| | |
|---|---|
| Severity | Informational |
| Status | `CONFIRMED` (dokumentierte Designgrenze) |
| Dateien | [agents/tools.py](../../openartifact/agents/tools.py) L128-137, L267-310, L363-366; [credentials/refs.py](../../openartifact/credentials/refs.py) L129-167; [engine/executors.py](../../openartifact/engine/executors.py) L164-199, L399-441 |

**Geprüft und wirksam:**

- Modellwerte werden **nach** den Referenzen eingesetzt; ein Modell erreicht `${secret:…}` nicht.
- Tool-Antworten werden vor der Rückgabe an das Modell maskiert.
- Ausnahmetexte werden durch `failed("The node failed (<Typ>)")` ersetzt (executors.py L197-198).
- Logs werden während der Ausführung maskiert (`masked_in_logs`).
- Der Run-Kontext entsteht aus maskierten Ergebnissen.
- Board-Tools für Agenten können **keine** Pipelines oder Knoten ändern (nur Board-Daten und Runs starten; [board_tool_names.py](../../openartifact/agents/board_tool_names.py)).
- Schreib-Tools sind ohne „Allow writes“ ausgeblendet.
- MCP-Tools mit `readOnlyHint: false` werden im Read-only-Modus herausgefiltert.

**Inhärente Grenzen:**

- Maskierung erfolgt per Wert in acht Kodierungen. Abgeleitete Formen (Hex, Base64 von `user:pass`, gesplittete Ausgaben) werden nicht erkannt.
- Alles, was in den Agent-Input gemappt ist, geht an den Provider und wird im Step gespeichert.
- Ein Agent mit `start_processing` kann **jede** Pipeline starten, auch solche mit Execute-Command-, GitHub- oder Postgres-Schreibknoten. Eine Prompt Injection kann damit vorhandene privilegierte Abläufe auslösen, aber nicht neu definieren.
- Es gibt keinen Approval-Schritt vor Tool-Aufrufen (dokumentiert).

**Empfehlung:**

- optional eine Allowlist startbarer Pipelines pro Board-Tool-Knoten,
- optional ein Human-Approval für Schreib-Tools,
- Korrektur der Doku zu SA-14.

---

### SA-17 — OIDC-Allowlist über veränderliche Claims

| | |
|---|---|
| Severity | Low |
| Status | `CONFIRMED` (Code), Auswirkung hängt vom IdP ab (`NEEDS_VALIDATION`) |
| Datei | [oidc.py](../../openartifact/oidc.py) L322-343 |

Positiv geprüft:

- nur asymmetrische Algorithmen (L34, L268-270)
- PKCE, Einmal-State und Nonce mit Konstantzeit-Vergleich
- Userinfo-Daten werden nur bei gleicher `sub` gemischt (L313)
- E-Mail zählt nur bei `email_verified is True`
- Discovery-Endpunkte müssen auf dem Issuer-Origin liegen

**Restrisiko:** `OIDC_ALLOWED_USERS` vergleicht `preferred_username`, und bei manchen IdPs ist dieser vom Benutzer änderbar. Gruppen sind so vertrauenswürdig wie die Gruppenverwaltung des IdP.

**Empfehlung:** In der Doku `sub` oder verifizierte E-Mail empfehlen; optional einen Modus „nur `sub`“ anbieten.

---

## 7. Widerlegte oder bereits behobene Findings

| Hypothese (früherer Audit / eigener Verdacht) | Ergebnis | Status | Evidenz |
|---|---|---|---|
| Code-Kind liest Token und Secret Key aus der Umgebung oder aus `/proc/<ppid>/environ` | Widerlegt: bereinigte Umgebung; `environ` gibt `PermissionError` | `NOT_A_FINDING` | Probe SA-01; `code_runner.py` L147-154; `security.py` L265-301 |
| Open Redirect über `next=` (Tab, Newline, `%2F`, `\`) | Widerlegt: `safe_next` plus Percent-Kodierung von `RedirectResponse` (`/\t/evil` wird zu `/%09/evil`) | `NOT_A_FINDING` | Test der Vektoren; `security.py` L156-160 |
| HTTP-Knoten folgt Redirects, nutzt Proxy-Variablen, ist für DNS-Rebinding anfällig | Widerlegt | `NOT_A_FINDING` | `http_runner.py` L246-265 |
| Wartezeit verbraucht aktive Run-Deadline | Kein Human-Wait-Knoten; eine Pause beendet den Walk | `NOT_A_FINDING` | `runner.py` L1007-1012, L1114-1115 |
| MCP-Server-Konfiguration startet lokale Prozesse | Nur HTTP-Transport, SSRF-geschützt | `NOT_A_FINDING` | `mcp_client.py` L85-111, L256-310 |
| Dynamische Community-Plugins ohne Vertrauensmodell | Nicht vorhanden: statische `register_executor`-Aufrufe, keine Entry Points, kein `importlib` | `NOT_A_FINDING` | `executors.py` L444-455; Suche ohne Treffer |
| SSE: unbegrenzter Speicher, Slow Clients | Queue 100, Subscriber-Cap 50 (503), langsame Clients werden beendet und neu synchronisiert, Shutdown schließt alle Streams | `NOT_A_FINDING` (Single-Process) | `events.py` L41-87; `test_event_streams_are_limited` |
| SQLite-Knoten als Weg zu Secrets | `mode=ro`, `query_only`, Authorizer, nur gelistete Views, Floor gegen Secret-, Token- und Hash-Spalten | `NOT_A_FINDING` | `sqlite_runner.py` L1-50, L132-176, L206-219 |
| Agent-Execute-Tool erlaubt dem Modell beliebigen Code | Nein: nur der Code des Autors; das Modell liefert Argumente | `NOT_A_FINDING` | `local_tools.py` L185-227 |
| Forwarded-Header-Spoofing umgeht Schutz | Die App trifft keine IP-basierten Entscheidungen | `NOT_A_FINDING` | Suche; `cli.py` L27-35 |
| 422-Widerspruch Contract / Verhalten | Bestätigt (nicht widerlegt) | → SA-09 | — |
| 500 umgeht Security-Header | Bestätigt | → SA-08 | — |
| Ein-Prozess-Invariante nicht erzwungen (früherer Review) | `flock` vor Recovery, auch für Migrationen im Image | `FIXED` | `process_lock.py`; `app.py` L92; `docker-entrypoint.sh` L33 |
| Image installiert nicht aus dem Lock (F-63) | `uv export --frozen` plus `--require-hashes` | `FIXED` | Dockerfile L18-20 |
| Base-Images ungepinnt | Per Digest gepinnt | `FIXED` | Dockerfile L4, L8, L26 |
| Undelivered Events (F-01 bis F-03) | Contract-Test vorhanden | `FIXED` | `tests/test_event_contract.py` |
| Lost update bei gleichzeitigem Speichern von Knoten (F-76) | In-Process-Lock pro Graph (ausreichend unter ADR-094); andere Read-Merge-Write-Pfade laut Bericht nicht einzeln geprüft (F-53) | `FIXED` / Rest `NEEDS_VALIDATION` | Remediation-Bericht §3, §8 |

**Zum Remediation-Bericht:** Die geprüften Maßnahmen (WP-03 Lock, WP-07 Lock und Digests, WP-01 Events, WP-05 Importstruktur) sind im aktuellen Code vorhanden und **nicht** durch spätere Commits beschädigt. Die offen dokumentierten Restrisiken bestehen weiter (hatchling ungepinnt F-60, F-53, ESLint-Gate M02). Die Behauptung „CI grün auf PR #9“ betrifft `main`. Der hier geprüfte Branch ist nicht auf `main` gemergt, und sein CI-Status wurde nicht geprüft (Abschnitt 20).

---

## 8. Neue Findings

Nicht im früheren Audit enthalten: **SA-02** (Admin-Gleichheit verwalteter Tokens, Selbstvervielfältigung), **SA-04** (DNS-Rebinding im Open Mode, reproduziert), **SA-01 Teilaspekte** (DB-Schreibzugriff als Persistenzpfad über `internal_tokens`, Lesbarkeit von `.env` und Home bei nativem Start, Signalisierung der App), **SA-06 Teilaspekte** (keine Branch Protection, Release ohne CI-Gate, Dependabot Security Updates aus), **SA-12 Randvektoren** (`::/96`, `fec0::/10`, Azure WireServer), **SA-13** (kein Init-Prozess), **SA-14** (Doku-Widersprüche), **SA-16** (Pipelines starten als Hebel der Prompt Injection) und **SA-17** (OIDC-Claims).

---

## 9. Agent- und Workflow-Security

| Risiko | Klasse | Bewertung |
|---|---|---|
| Direkte und indirekte Prompt Injection (Tool-Antworten, HTTP-Bodies, MCP-Tool-Beschreibungen, Kommentare) | LLM-spezifisch | Nicht verhinderbar; die Anwendung begrenzt den **Wirkungsraum**: keine Pipeline-Bearbeitung durch Agenten, Schreib-Tools hinter Schaltern, GitHub ohne Merge, Löschen oder Schließen ([ADR-103](../architecture/adr/104-github-node-writes-behind-a-switch-per-group.md)), Postgres read-only durch die Datenbank selbst |
| Agent löst privilegierte Abläufe aus | LLM / AppSec | `start_processing` und `rerun_execution` können jede Pipeline starten (SA-16) |
| Credential Exposure an das Modell | AppSec | Gut gelöst: Secrets kommen nicht in den Prompt, Tool-Antworten sind maskiert; Restrisiko nur durch Werte, die der Autor selbst in Inputs mappt |
| Unkontrollierte Schleifen und Kosten | LLM / Betrieb | `max_iterations` ≤ 500, `total_timeout` ≤ 1800 s, optionales `token_budget`, Schrittlimit des Runs; **kein globales Kostenbudget** pro Instanz |
| Rekursion und Agent-zu-Agent | Workflow | Pipelines rufen Pipelines (Tiefe über `depth`); Begrenzung über `max_steps` |
| Run-Isolation | Architektur | Runs teilen sich Prozess und DB; der Kontext ist pro Execution getrennt; Execute Command hebt die Isolation auf (SA-01) |
| Untrusted Tool Results in Folgeknoten | AppSec | `${node…}` und `${var…}` werden literal eingesetzt, nie ausgewertet oder erneut gescannt, und in URLs nicht vor dem Pfad zugelassen (`context.py`, security.md §4) |

**Ergebnis:** Ein Agent kann durch manipulierte Eingaben **keine** Rechte erlangen, die seine konfigurierten Tools nicht schon haben. Er kann aber **vorhandene** Pipelines mit höheren Rechten starten. Das ist die relevante Lücke zwischen Tool-Rechten und Agent-Rechten.

---

## 10. Execution und Sandbox Architecture

**Ist-Zustand:** Es gibt einen eingeschränkten Subprozess, keine Sandbox; Details unter SA-01. Linux-Isolationsmechanismen im Einzelnen:

| Mechanismus | Vorhanden? |
|---|---|
| UID/GID-Trennung | Nein |
| Mount-Namespace / FS-Isolation | Nein (privates `cwd`, aber das gesamte FS ist sichtbar) |
| Netz-Namespace | Nein |
| PID-Namespace | Nein (`/proc` sichtbar, Elternprozess signalisierbar) |
| seccomp | Nur das Docker-Default-Profil des gesamten Containers |
| AppArmor / SELinux | Nur der Host-Default von Docker |
| Capabilities | Container `cap_drop: ALL` (wirkt für App **und** Code) |
| cgroups | Nur Container-Limits (`mem_limit`, `pids_limit`), nicht pro Ausführung |
| rlimits | Ja (CPU, AS, NPROC pro Benutzer, FSIZE, NOFILE, CORE) |
| Prozessbaum-Cleanup | Ja (Prozessgruppe, PDEATHSIG, Registry beim Start); `setsid`-Enkel entkommen der Gruppe, werden aber über den Marker beim nächsten Start gefunden (`code_registry`) |
| Docker-Socket | Nicht gemountet (Compose); Doku warnt |

**Bewertung der Alternativen** in Bezug auf die bestehende Single-Container-Architektur:

| Option | Sicherheit | Komplexität | Ressourcen | Kompatibilität mit dem heutigen Compose | Netz-/FS-Isolation | Bemerkung |
|---|---|---|---|---|---|---|
| **bubblewrap im App-Container** | Mittel bis hoch | Gering | Gering | **Schlecht**: braucht unprivilegierte User-Namespaces. Das Docker-Default-Seccomp blockiert `unshare`/`clone(CLONE_NEWUSER)` ohne `CAP_SYS_ADMIN`, Ubuntu 24.04 (Host) beschränkt sie zusätzlich per AppArmor. Erfordert ein gelockertes Seccomp-Profil für den **ganzen** App-Container | Ja (`--unshare-net`, Bind-Mounts) | Schwächt die Härtung der App, um den Code zu härten; nicht empfohlen |
| **nsjail im App-Container** | Hoch | Mittel | Gering | Gleiches Problem wie bubblewrap (Namespaces, cgroups) | Ja, plus seccomp-Policy pro Job | Wie bubblewrap |
| **Andere UID per setuid-Helfer** | Mittel (schützt `/data` per Dateirechte, aber kein Netz) | Gering | Gering | **Widerspricht** `no-new-privileges` und `cap_drop: ALL` | FS ja (Rechte), Netz nein | Nicht empfohlen |
| **Separater Worker-Container (Sidecar)** mit eigener UID, ohne `/data`-Volume, `network_mode: none` oder internem Netz, Read-only, tmpfs, eigenen `pids`- und `mem`-Limits | Hoch | Mittel | Gering bis mittel (ein zusätzlicher langlebiger Container) | **Gut**: reines Compose; App und Worker kommunizieren über einen Unix-Socket auf einem gemeinsamen tmpfs-Volume | Ja; Egress optional über einen Proxy mit Allowlist | **Empfohlen** (Abschnitt 19) |
| **Rootless Container pro Ausführung** (Podman, Docker-API) | Sehr hoch | Hoch | Hoch (Startlatenz 0,3 bis 2 s) | Erfordert einen Docker-Socket oder Podman in der App, was **neue** Root-äquivalente Angriffsfläche schafft | Ja | Nur mit einem Socket-Proxy, der ausschließlich `create`/`start`/`wait`/`rm` eines festen Images erlaubt; für ein Ein-Personen-Projekt überdimensioniert |
| **gVisor (runsc) für den Worker-Container** | Sehr hoch | Gering (bei verfügbarer Runtime) | Mittel | Ergänzung zum Sidecar (`runtime: runsc`) | Ja | Optionale Stufe 2 |

---

## 11. Credential und Secret Management

| Pfad | Secrets im Klartext? | Bewertung |
|---|---|---|
| DB `secrets` | Nein (AES-GCM) | Gut |
| Snapshots, Graphen | Nur Namen (`${secret:NAME}`); Klartext-Erkennung blockiert die Veröffentlichung ([ADR-102](../architecture/adr/102-secrets-only-through-credentials.md)) | Gut |
| Ergebnisse, Steps, Kontext, Variablen, `recorded` | Maskiert in acht Kodierungen | Gut, Grenze per Wert (SA-16) |
| Exceptions | Durch generischen Text ersetzt (`executors.py` L197-198); `debug=true` gibt Exception-Text in 500 aus (SA-08) | Gut im Default |
| Logs | `_SensitiveFilter` für Token und Key plus `masked_in_logs` für die Laufzeit | Gut (`tests/test_logging_masking.py`) |
| SSE-Events | `agent.*` trägt Namen, Zähler und Zustände, keine Argumente oder Ergebnisse (`executors.py` L383-396) | Gut |
| API-Antworten | `SecretRead` nur Name und Datum; verwaltete Tokens einmalig bei Erzeugung | Gut |
| Execute Command | Gelistete Secrets als Umgebungsvariablen; **dazu** ist die DB lesbar (SA-01) | Grenze |
| LLM-Provider-Key | Nur im Header; maskiert | Gut |
| Postgres-URL | Maskiert inkl. Passwort; Fehlermeldungen ohne URL, User und Adresse | Gut (laut Doku und Tests `test_postgres_*`) |
| Artifact Fields (`${card.*}`) | Klartext, nicht maskiert (dokumentiert) | Nutzerverantwortung |
| Backup | Credentials verschlüsselt, alles andere Klartext | SA-15 |

**Key Management:** siehe SA-07. Der Schlüssel liegt in der Umgebung (`deploy/.env` auf dem Host). Datenbank und Schlüssel sind getrennt, was dokumentiert ist und so richtig ist. Bei einem Verlust des Schlüssels sind alle Credentials unwiederbringlich, ebenfalls dokumentiert.

---

## 12. API und Application Security

- **Authentifizierung:** Ein Gate für alle Pfade inkl. WebSocket (`test_an_unauthorised_websocket_is_closed_with_a_policy_violation`). `/api/v1` und `/mcp` sind auch im Open Mode zu. Positiv geprüft.
- **CSRF und Cross-Site:**
  - `SameSite=Strict`
  - Ablehnung per `Sec-Fetch-Site`
  - Vergleich `Origin` gegen `Host`
  - JSON-Zwang auf `/api/` mit Body (415)
  - Tests: `test_unsafe_methods_of_every_kind_are_guarded`, `test_a_body_that_is_not_json_is_refused_on_the_api`
  - Restrisiko: SA-04 (Open Mode)
- **CORS:** Es gibt keine CORS-Middleware, also keine Cross-Origin-Freigabe. Korrekt.
- **Header:** CSP mit `script-src 'self'`, ohne Inline-Skripte (Test `test_no_template_carries_an_inline_script`). `style-src 'unsafe-inline'` ist bewusst gesetzt; `frame-ancestors 'none'`, XFO, nosniff und Referrer-Policy sind vorhanden. HSTS wird nur über HTTPS bzw. mit `cookie_secure=true` gesendet, ohne `includeSubDomains` oder `preload`, was für Self-Hosting vertretbar ist. Swagger nutzt eine eigene Policy mit `cdn.jsdelivr.net`; das ist ein Third-Party-Script-Origin auf `/api/docs` (Informational). Es fehlt `Permissions-Policy` (Informational). Cache-Control ist `no-cache` für HTML; API-JSON-Antworten (z. B. Execution-Kontexte) setzen kein `no-store` (Informational).
- **Request- und Response-Größen:** Body-Limit von 1 MiB, deklariert und gestreamt (Test vorhanden); Login 4 KiB. Response-Limits für ausgehende Requests sind vorhanden.
- **Fehlerbehandlung:** SA-08 und SA-09.
- **MCP-Server:** stateless, `json_response`; die SDK-eigene Rebinding-Prüfung ist bewusst aus, denn `HostCheck` und Bearer schützen (`app.py` L266-282). Werkzeuge sind unter anderem Stopp-Schalter, Guards, Observe und Heartbeat; ein MCP-Token kann den Notstopp setzen, was beabsichtigt ist.
- **Objektautorisierung:** im Ein-Rechte-Modell nicht anwendbar. Für einen künftigen Mehrbenutzerbetrieb fehlt sie vollständig. Das ist eine **zukünftige Anforderung** und kein heutiges Finding.

---

## 13. Infrastructure und Supply Chain

Siehe SA-06 und SA-13. Zusammengefasst:

- Die **Runtime-Härtung ist tatsächlich wirksam**, denn die Compose-Datei setzt sie und die CI startet das Image so.
- Die **Build-Reproduzierbarkeit** ist gut (Lock mit Hashes, Digest-Pins), mit Ausnahme von `hatchling`.
- Die **Herkunft** der Artefakte ist **nicht** nachweisbar: keine Signatur, keine SBOM, Release ohne Testgate.
- Die **Repository-Governance** fehlt: keine Branch Protection und keine Required Checks bei einem öffentlichen Repository.

---

## 14. Data Protection und Recovery

- **SQLite:** WAL, `foreign_keys=ON`, `busy timeout` 30 s, `auto_vacuum=FULL`. Retention für Executions mit Default von 50 pro Artefakt (`config.py` L113). Migrationen laufen bewusst ohne FK-Erzwingung, wobei Views Rebuilds blockieren können; dazu gibt es Projektregeln und Tests.
- **SQLite als Entscheidung** für ein Single-Container-Deployment mit erzwungenem Einzelprozess: angemessen. Der Schreibdurchsatz eines Ein-Personen-Workflow-Systems liegt weit unter den Grenzen von SQLite im WAL-Modus, und Backup über die Backup-API ist einfach. Ein Wechsel zu PostgreSQL ist **keine** Sicherheitsmaßnahme und wird nicht empfohlen.
- **Sensible Daten im Klartext:** Execution-Outputs (bis 1 MiB), Agent-Requests und -Antworten, Artifact Fields und Kommentare. Das ist für ein Single-User-System vertretbar, bei Diebstahl der DB aber vollständig lesbar.
- **Recovery:** siehe SA-15. Ein Crash wird durch WAL abgefangen; laufende Runs werden beim Start auf „Interrupted“ gesetzt und Code-Reste beseitigt (`runner.py` L862-890).

---

## 15. Testing und Security Quality Gates

Zum Testnachweis: Die 115 gezielt ausgeführten Tests bestehen. Sie simulieren echte Angriffe: Fork-Bomb, Speicher- und CPU-Spinnen, zu große Dateien, Kill bei Hard-Kill, Cross-Site-Requests aller Methoden, Host-Spoofing, manipulierte Cookies (Zeit, Token, Key), Nicht-ASCII-Bearer, SSRF über Loopback, Mapped, Hex und Metadaten, sowie Secret-Exposure in Ergebnissen und Logs.

Folgende Anforderungen sind **nicht** durch Tests belegt:

| Anforderung | Test vorhanden? |
|---|---|
| Header auf 500-Antworten | Nein (SA-08) |
| Rechte verwalteter Tokens auf Credential-Routen | Nein (SA-02) |
| Host-Prüfung im Open Mode | Gegenteil festgeschrieben (SA-04) |
| Execute Command kann `/data` oder Netz nicht erreichen | Nein; aktuell auch nicht erfüllbar (SA-01) |
| Backup und Restore inkl. Migration | Nein (SA-15) |
| Rotation des Secret Keys | Nein (SA-07) |
| 422-Schema entspricht dem Verhalten | Nein (SA-09) |
| Security-Event-Erzeugung | Nein (SA-05) |

Die Coverage-Schwelle von 95 % und Ruff/mypy strict sind gute Quality Gates. Sie greifen aber **nur, wenn sie verpflichtend sind**, und das sind sie ohne Branch Protection nicht (SA-06).

---

## 16. Production Readiness

| # | Bereich | Bewertung |
|---|---|---|
| 1 | Authentication und Session Security | READY WITH WARNINGS (SA-03, SA-10) |
| 2 | Authorization | READY WITH WARNINGS für Single-User; NOT READY für Mehrbenutzer (SA-02) |
| 3 | API Security | READY WITH WARNINGS (SA-08, SA-09) |
| 4 | Code Execution und Sandbox | **NOT READY** als Sicherheitsgrenze; Default aus (SA-01) |
| 5 | Credential Management | READY WITH WARNINGS (SA-07) |
| 6 | Agent- und MCP-Sicherheit | READY WITH WARNINGS (SA-16) |
| 7 | SSRF und Network Security | READY (Randvektoren Low, SA-12) |
| 8 | Execution Limits | READY WITH WARNINGS (SA-11) |
| 9 | Audit Logging | READY WITH CRITICAL GAPS (SA-05) |
| 10 | Data Protection | READY WITH WARNINGS |
| 11 | Backup und Recovery | READY WITH WARNINGS (SA-15) |
| 12 | Container Security | READY (SA-13 Low) |
| 13 | Supply Chain | READY WITH CRITICAL GAPS (SA-06) |
| 14 | CI/CD | READY WITH CRITICAL GAPS (SA-06) |
| 15 | Observability und Incident Response | READY WITH WARNINGS (SA-05) |
| 16 | Testing und Quality Gates | READY WITH WARNINGS (§15) |
| 17 | Architektur und Wartbarkeit | READY |

**Gesamt für das unterstützte Modell** (ein Eigentümer, Token, TLS-Proxy, Execute Command aus): **READY WITH WARNINGS**.

---

## 17. Priorisierte Remediation Roadmap

| # | Work Package | Priorität | Abhängigkeiten | Sicherheitsziel | Erwartetes Ergebnis |
|---|---|---|---|---|---|
| 1 | WP-S1 Repository- und Release-Gates | P1 Blocker | — | Integrität und Herkunft der Artefakte | Kein Merge oder Release ohne grünes CI und `pip-audit`; signierte Images mit SBOM |
| 2 | WP-S3 Rechte verwalteter Tokens | P1 Blocker | — | Kein Privilegienausbau aus einem Token-Leak | `api`-Tokens verwalten keine Credentials |
| 3 | WP-S5 Open-Mode-Hostschutz | P1 Blocker | — | Kein DNS-Rebinding | Loopback-Liste per Default ohne Token |
| 4 | WP-S7 Fehlerpfad-Header und Contract | P2 | — | Konsistente Header, korrektes OpenAPI | Alle Antwortklassen mit Headern, 422-Schema korrekt |
| 5 | WP-S6 Security Event Log | P2 Architektur | WP-S4 (Identität) teilweise | Nachvollziehbarkeit | Append-only-Events mit Actor |
| 6 | WP-S4 Server-Sessions | P2 Architektur | — | Widerruf, Identität | Session-Tabelle, Logout widerruft, SSO-`sub` |
| 7 | WP-S2 Isolierter Execute-Worker | P2 Architektur (P1, wenn Execute Command gebraucht wird) | WP-S3 sinnvoll vorher | Echte Sandbox | Worker-Container ohne `/data` und ohne Netz |
| 8 | WP-S10 Backup/Restore automatisieren | P3 Härtung | — | Wiederherstellbarkeit | Kommando plus CI-Test |
| 9 | WP-S9 Key-Ring und Rekey | P3 Härtung | — | Recovery nach Schlüsselkompromittierung | Rotation ohne manuelles Neueintragen |
| 10 | WP-S8 Rate Limiting | P3 Härtung | — | Missbrauch begrenzen | Token-Bucket auf Login und Fehl-Bearer |
| 11 | WP-S11 Limits-Defaults, `init: true` | P3 Härtung | — | Ressourcenschutz | Default-Zeitlimit, kein Zombie-Risiko |
| 12 | WP-S13 SSRF-Randvektoren | P4 optional | — | Vollständigkeit | `::/96`, `fec0::/10`, weitere Metadaten |
| 13 | WP-S12 Doku-Korrekturen | P4 optional | — | Korrekte Betreiberentscheidungen | SA-14 behoben |
| — | Objektautorisierung, Rollen | Zukunft | Mehrbenutzerbetrieb | — | Erst mit einem solchen Produktziel |
| — | Vertrauensmodell für Extensions | Zukunft | Dynamische Extensions | — | siehe §19.4 |

---

## 18. Work Packages

### WP-S1 — Repository- und Release-Gates (P1)

- **Ziel:** Nur geprüfter Code wird gemergt und veröffentlicht; Artefakte sind verifizierbar.
- **Ausgangslage:** SA-06.
- **Komponenten:** GitHub-Einstellungen, `.github/workflows/*.yml`, `dependabot.yml`.
- **Maßnahmen:**
  1. Ein Ruleset für `main`: PR-Pflicht, Required Checks (Ruff, mypy, pytest, e2e, Docker-Smoke, `pip-audit`), kein Force-Push, keine Löschung.
  2. `pip-audit` bei **jedem** PR als Required Check, mit gepinnter Version.
  3. Alle Actions auf Commit-SHA mit Versionskommentar pinnen; Dependabot `github-actions` aktualisiert die SHAs. Optional „Require SHA pinning“ und `allowed_actions: selected`.
  4. Release nur nach erfolgreichem CI für den Tag-Commit (`workflow_run` oder ein Wiederverwendungs-Job: Tests und `pip-audit` im Release-Workflow), `latest` nur danach; ein Tag-Ruleset begrenzt `v*` auf den Owner.
  5. SBOM (`anchore/sbom-action`, SPDX oder CycloneDX) als Release-Asset; `cosign sign` keyless (OIDC, `id-token: write` nur im Release-Job); `actions/attest-build-provenance`.
  6. Dependabot Security Updates aktivieren; `postgres`-Service-Image per Digest; `hatchling` im Build pinnen (`uv build` oder `pip install hatchling==… --require-hashes`).
- **Risiken:** Mehr CI-Zeit für den Release. Ein Einzelentwickler muss sich selbst PRs genehmigen; das Ruleset fordert deshalb Checks, nicht Reviews.
- **Tests:** ein bewusst roter Test-PR wird blockiert; `cosign verify` mit Issuer und Identity ist in der Release-Doku beschrieben und einmal durchgeführt.
- **Abnahme / DoD:** `gh api …/rules/branches/main` zeigt Required Checks; ein Release enthält SBOM, Signatur und Attestation; `grep -E 'uses: .*@v[0-9]' .github/workflows` ergibt 0 Treffer.

### WP-S2 — Isolierter Execute-Command-Worker (P2; P1 vor jeder Aktivierung mit nicht voll vertrauenswürdigen Editoren)

- **Ziel:** Execute Command wird von App, Daten und internem Netz getrennt.
- **Ausgangslage:** SA-01, Abschnitt 10.
- **Komponenten:** `engine/code_runner.py` (Ausführungsadapter), neuer Worker (kleines Python-Programm im selben Image, anderer Entrypoint), `deploy/docker-compose.yml`, Doku, ADR.
- **Maßnahmen:** siehe Abschnitt 19.
  - Der Worker-Dienst läuft mit UID 2000, `read_only`, `tmpfs`, `cap_drop: ALL`, `no-new-privileges` und eigenen `pids`- und `mem`-Limits, **ohne** `/data`-Volume, mit `network_mode: none` (Default) oder einem eigenen Netz mit Egress-Proxy-Allowlist (Opt-in).
  - Die Kommunikation läuft über einen Unix-Socket auf einem gemeinsamen tmpfs-Volume (nur `0660` mit gemeinsamer Gruppe). Pro Job gibt es ein Protokoll mit Code, Sprache, Kontext-JSON, den gelisteten Secrets, Limits und Timeout; zurück kommen Exit-Code, gekappte Outputs und Protokollzeile.
  - Der Worker forkt pro Job mit den heutigen rlimits und Prozessgruppen.
  - Die App bleibt Supervisor: Timeout, Abbruch (Kill-Nachricht plus Socket-Close) und Maskierung.
  - Der heutige In-Process-Pfad bleibt nur hinter einem expliziten Entwicklungsschalter.
- **Abhängigkeiten:** sinnvoll nach WP-S3.
- **Risiken:**
  - Die Startreihenfolge bestimmt, ob der Worker verfügbar ist (Healthcheck).
  - Verhaltensänderung: Code ohne Netz bricht Nutzer, die `curl` in Scripts verwenden. Deshalb gibt es einen Opt-in für das Netz pro Instanz und die Doku.
  - Der Ressourcenbedarf steigt um einen Container.
- **Tests:**
  - Angriffstests aus dem Worker: `/data` existiert nicht, `connect(127.0.0.1)` und `connect(169.254.169.254)` schlagen fehl, `kill(app_pid)` gibt `ESRCH`, UID ≠ App-UID.
  - Timeout und Abbruch beenden den Job-Prozessbaum.
  - Ein Worker-Absturz führt zu einem fehlgeschlagenen Knoten statt zu einem hängenden Run.
  - Smoke-Test im CI mit beiden Containern.
- **Abnahme / DoD:** alle Tests grün; `security.md` §5 beschreibt die neue Grenze; ein ADR dokumentiert die Entscheidung.

### WP-S3 — Rechte verwalteter Tokens (P1)

- **Ziel:** Ein geleaktes Integrations-Token kann keine weiteren Zugänge schaffen.
- **Ausgangslage:** SA-02.
- **Komponenten:** `security.py` (Principal), `api/credentials.py`, `api/settings.py`, die Speicherpfade für Code-Knoten (`api/graphs.py`), Doku.
- **Maßnahmen:**
  1. Eine Abhängigkeit `require_operator`: Principal `ADMIN` oder Browser-Session.
  2. Sie wird angewendet auf `/api/credentials/*` (Schreiben, Rotieren, Aktivieren) sowie auf Run-Limits, Retention und das Aktivieren von Code-Knoten.
  3. `created_by` an Credentials; der Widerruf kann optional kaskadieren.
  4. Optional ein Scope `admin` für ausdrücklich gewollte Automatisierung.
- **Risiken:** Bestehende Skripte, die mit verwalteten Tokens Credentials anlegen, brechen; das gehört in die Release Notes.
- **Tests:** 403 für ein `api`-Token auf jeder geschützten Route; 2xx für `ADMIN` und die Session.
- **Abnahme / DoD:** Tests grün; ADR-051 ergänzt.

### WP-S4 — Serverseitige Sessions (P2)

- **Ziel:** Einzelwiderruf, Logout mit Wirkung und Identität im Request.
- **Ausgangslage:** SA-03.
- **Maßnahmen:**
  - eine Tabelle `sessions` (ID 256 Bit; im Cookie nur die ID, signiert; Hash in der DB), mit `created_at`, `last_seen_at`, `idle_timeout`, `absolute_timeout`, `identity` (`token` oder SSO-`sub`/E-Mail), `revoked_at`, User-Agent-Kurzform
  - Logout setzt `revoked_at`
  - eine Seite bzw. API „Aktive Sessions“ mit Einzelwiderruf
  - eine Neuprüfung der OIDC-Allowlist bei jeder Verlängerung (optional)
  - Principal für Browser = Session-Identität
  - neue Session-ID bei jedem Login (Rotation)
- **Risiken:** ein DB-Lookup pro Request (gecacht, analog zu verwalteten Tokens); eine Migration.
- **Tests:** ein kopiertes Cookie gibt nach Logout 401; ein Idle-Timeout greift; ein Widerruf wirkt sofort; SSO-`sub` erscheint als Actor.
- **Abnahme / DoD:** Tests grün; die Doku in security.md §1 ist aktualisiert.

### WP-S5 — Host-Schutz im Open Mode (P1)

- **Maßnahmen:**
  - Ohne `api_token` und mit leerem `allowed_hosts` gilt als effektive Liste `localhost`, `127.0.0.1`, `[::1]` sowie der konfigurierte `host`, wenn dieser ein Name ist.
  - Mit Token und leerer Liste erscheint eine Start-Warnung.
  - Optional verweigert der Start mit Token, leerer Liste und `host` ≠ Loopback.
  - Der bestehende Test wird angepasst, mit Evidenz aus diesem Bericht.
- **Tests:** Open Mode mit `Host: evil.test` gibt 400; `Host: localhost:2909` gibt 200.
- **Abnahme / DoD:** Reproduktion aus SA-04 gibt 400.

### WP-S6 — Security Event Log (P2)

- **Maßnahmen:**
  - eine Tabelle `security_events` mit `id`, `at`, `actor_kind` (`admin`, `managed`, `session`, `system`), `actor` (Name oder `sub`), `action`, `target`, `outcome`, `details` (JSON, ohne Secrets)
  - die Events aus der Tabelle in SA-05
  - Inserts nur über einen Service, keine Update- oder Delete-API
  - eine eigene Retention (Default 365 Tage) und ein Export `GET /api/v1/security-events` (JSON Lines, paginiert)
  - optional eine Hash-Kette über die Zeilen, damit nachträgliche Änderungen auffallen
  - optional eine Kopie nach stdout als strukturierte Log-Zeile für externe Sammler
- **Risiken:** Datenschutz (IP-Adressen, Identitäten): Aufbewahrung begrenzen und dokumentieren. Eine Manipulation durch Execute Command bleibt möglich, solange WP-S2 fehlt; das gehört in die Doku.
- **Tests:** pro Aktion ein Event; Secrets kommen in `details` nicht vor (`test_secret_exposure`-Muster).
- **DoD:** Export funktioniert; operations.md beschreibt Incident Response („wer hat wann was“).

### WP-S7 — Fehlerpfad-Header und API-Contract (P2)

- **Maßnahmen:**
  1. `SecurityHeaders` (und `HostCheck`) als äußerste ASGI-Hülle: `create_app` liefert eine Wrapper-App oder setzt `app.middleware_stack` passend; alternativ setzt der 500-Handler die Header.
  2. Ein Modell `ValidationErrorDetail` (Liste) für 422.
  3. `limit`/`cursor` für `/api/runs`.
  4. Optional `Permissions-Policy` sowie `Cache-Control: no-store` für Antworten mit Execution-Kontext.
- **Tests:** parametrisiert über 200, 401, 403, 404, 413, 415, 422, 429 und 500: alle tragen CSP, XFO und nosniff; der OpenAPI-422-Typ ist ein Array.
- **DoD:** Tests grün; der Reproduktionsfall aus SA-08 hat Header.

### WP-S8 — Rate Limiting (P3)

- **Maßnahmen:**
  - ein prozesslokaler Token-Bucket (ausreichend unter ADR-094), Schlüssel = Client-IP gemäß uvicorns Proxy-Vertrauen
  - Grenzen: `/login` und `/login/sso*` 10/min, fehlgeschlagene Bearer-Prüfungen 60/min
  - Antwort 429 mit `Retry-After`
  - eine Warnung beim Start bei niedriger Token-Entropie (z. B. weniger als 16 unterschiedliche Zeichen)
- **Tests:** der 11. Login-Versuch innerhalb einer Minute gibt 429; legitime Bearer-Requests sind nicht betroffen.

### WP-S9 — Key-Ring und Rekey (P3)

- **Maßnahmen:**
  - `OPENARTIFACT_SECRET_KEYS` (neuester zuerst; `SECRET_KEY` bleibt als Alias)
  - Blob-Version `\x02` plus Key-ID (die ersten 8 Bytes von `HKDF(key, "id")`)
  - Entschlüsselung mit passender ID; beim Lesen mit altem Key Re-Encryption
  - `openartifact rekey` (unter dem Prozess-Lock) verschlüsselt alle Werte neu
  - Cookies werden mit dem neuesten Key signiert und mit allen Keys akzeptiert (Übergangszeit)
- **Tests:** Werte bleiben nach einer Rotation lesbar; nach `rekey` und dem Entfernen des alten Keys ebenfalls; ein manipulierter Blob schlägt fehl.

### WP-S10 — Backup und Restore automatisieren (P3)

- **Maßnahmen:**
  - `openartifact backup <ziel>`: Backup-API und `integrity_check`, Ziel außerhalb von `/data` (z. B. ein gemountetes `/backup`), optional verschlüsselt (age oder `openssl` mit eigenem Schlüssel)
  - `openartifact restore <datei>` unter dem Prozess-Lock, mit Prüfung der Schema-Version
  - ein CI-Test: DB mit Daten und Credential anlegen, Backup während eines laufenden Schreibvorgangs, Restore in ein frisches Verzeichnis, Migration, Lesen des Credentials mit demselben Key, `integrity_check` = ok
- **DoD:** Test grün; operations.md nutzt die Kommandos.

### WP-S11 — Ausführungsgrenzen und Prozess-Init (P3)

- **Maßnahmen:**
  - Default `time_limit_minutes` = 60, mit Migration, die bestehende explizite Werte beibehält
  - optional eine kumulierte Laufzeit über Fortsetzungen
  - `init: true` in der Compose-Datei (oder tini im Image)
  - Doku: Timer zählen als aktive Zeit
- **Tests:** Ein Run ohne eigene Einstellung endet nach dem Default; der Zombie-Test (Enkel mit `setsid`, Ende des Knotens, keine `<defunct>` in `/proc`) läuft im Container-Smoke-Test.

### WP-S12 — Doku-Korrekturen (P4)

- SA-14 (1) und (2) korrigieren.
- In security.md auf die Lesbarkeit von `.env` und Home bei nativen Starts mit Execute Command hinweisen (SA-01).
- Auf das Restrisiko „Agent startet privilegierte Pipelines“ hinweisen (SA-16).

### WP-S13 — SSRF-Randvektoren (P4)

- `::/96` (IPv4-kompatibel), `fec0::/10`, `2002::/16` mit eingebetteter privater IPv4 (bereits abgewiesen, aber explizit aufnehmen) sowie Azure `168.63.129.16` und GCP `fd20:ce::254` in die Prüfung aufnehmen.
- Tests in `test_http_runner.py` parametrisieren.

---

## 19. Architektur-Empfehlung: Sichere Ausführung

### 19.1 Komponenten und Trennungsbedarf

| Komponente | Heute | Empfehlung | Muss getrennt sein? |
|---|---|---|---|
| Application / API Layer | App-Prozess | bleibt | — |
| Execution Supervisor (`RunEngine`: Walk, Deadline, Abbruch, Recovery) | App-Prozess | bleibt im App-Prozess (er braucht DB und Events) | Nein |
| Policy Engine (darf dieser Knoten laufen, mit welchen Limits, Netz ja oder nein, welche Secrets) | verteilt (`Limits`, Schalter, Executor-Prüfungen) | eine reine Funktion `policy_for(node, principal, settings) -> ExecutionPolicy`, im App-Prozess, testbar | Nein (kein eigenes Vertrauensniveau) |
| Credential Broker | `SecretStore.resolve` plus `_with_secrets` | bleibt im App-Prozess; liefert **nur** die in der Policy genannten Werte, für **einen** Job, und maskiert das Ergebnis | Nein, aber nie im Worker: der Worker sieht nie den Store oder den Key |
| Execution Worker | — (Kindprozess der App) | eigener Container, langlebig, forkt pro Job | **Ja** |
| Isolierte Sandbox | rlimits und Prozessgruppe | im Worker: pro Job eigene UID (optional), rlimits, eigenes tmp, kein `/data`, kein Netz (Default) | **Ja** (durch den Container-Rand) |
| Event- und Result-Handling | im App-Prozess | bleibt; der Worker liefert nur Rohdaten über den Socket, die App kappt, maskiert, persistiert und publiziert | Nein |

**Begründung:** Die Vertrauensgrenze liegt zwischen dem **vom Nutzer geschriebenen Code** und allem anderen. HTTP-, GitHub-, Postgres-, SQLite- und Agent-Knoten führen keinen Fremdcode aus. Ihre Sicherheit liegt im Protokoll-Guard (SSRF, Parameterbindung, Authorizer), und sie können im App-Prozess bleiben. Eine Trennung von Supervisor, Policy und Broker brächte Komplexität ohne Sicherheitsgewinn, solange es nur ein Rechte-Niveau gibt.

### 19.2 Lebenszyklus einer Ausführung (Ziel)

1. **Run angefordert:** REST, MCP, Board-Tool, Regel oder Guard.
2. **AuthN und AuthZ:** Gate (Token, Session), danach `require_operator` für Konfigurationsänderungen (WP-S3). Der Start selbst ist für alle Authentifizierten erlaubt, und der Principal wird im Security Event Log festgehalten (WP-S6).
3. **Policy laden:** Snapshot des Graphen (heute vorhanden) plus `ExecutionPolicy` pro Knoten, unveränderlich für den Run.
4. **Ressourcenlimits:** Run-Deadline (Default ≠ 0), Schritte, pro Knoten Timeout, CPU, Speicher, Prozesse und Output.
5. **Credentials:** Der Broker löst nur die Namen der Policy auf, unmittelbar vor dem Job; die Werte leben nur im Speicher des Jobs.
6. **Worker-Start:** Die App sendet den Job über den Unix-Socket. Der Worker forkt, setzt rlimits, wechselt optional die UID (der Worker darf `CAP_SETUID` behalten, die App nicht), richtet ein leeres tmp ein und startet `sh` oder `python -I`.
7. **Ausführung:** ohne Netz (Default) oder mit Egress über einen Proxy mit Allowlist; ohne `/data`; ohne Einblick in den App-Prozess (andere PID-Namespace durch den Container).
8. **Rückgabe:** Der Worker streamt gekappte stdout/stderr-Daten und den Exit-Code. Die App wendet die Protokollzeile an, maskiert mit den Werten des Jobs und publiziert nur Metadaten als Event.
9. **Cleanup:** Bei Timeout oder Abbruch sendet die App `cancel(job_id)`; der Worker tötet die Prozessgruppe, und das tmp wird gelöscht. Bricht der Socket ab, tötet der Worker alle Jobs dieser Verbindung. Ein Worker-Neustart ist für die App ein fehlgeschlagener Knoten.
10. **Persistenz:** Step-Ergebnis (maskiert) in der Execution History, Security-Event „Code ausgeführt“ (Knoten, Principal, Dauer, Exit-Code; kein Code-Text, kein Output).

### 19.3 Vor- und Nachteile der Empfehlung

| Vorteile | Nachteile |
|---|---|
| Echte Grenze zu `/data`, zum App-Prozess und (Default) zum Netz, mit Mitteln, die Docker ohnehin hat | Ein zweiter Container; Compose und Doku werden komplexer |
| App-Container behält die volle Härtung (kein gelockertes Seccomp) | Netzloser Default bricht Scripts, die Netz brauchen (Opt-in nötig) |
| Gleiches Image, kleiner Worker-Code; das heutige `run_code` lässt sich größtenteils in den Worker verschieben | Ein neues internes Protokoll (Socket) muss gegen fehlerhafte Nachrichten robust sein |
| Stufenweise erweiterbar (gVisor, Egress-Allowlist, UID pro Job) | Nativer Start (ohne Docker) braucht einen eigenen, schwächeren Pfad oder bleibt ohne Execute Command |
| Crash des Workers kompromittiert die App nicht | Latenz pro Job steigt minimal (Fork im Worker statt in der App) |

### 19.4 Voraussetzungen für künftige dynamische Extensions

Das ist heute kein Finding, weil es keine dynamische Ladung gibt (Abschnitt 7). Vor der Einführung müssen folgende Punkte stehen:

- ein Vertrauensmodell (wer darf veröffentlichen und installieren)
- Signaturen und Integritätsprüfung der Pakete (Sigstore) sowie eine Allowlist der zulässigen Herausgeber
- ein deklaratives Berechtigungsmodell (Netzziele, Datenquellen, Secrets, Board-Schreibrechte) mit Erzwingung durch die Policy Engine
- Ausführung im Worker aus §19.1 statt im App-Prozess
- kein direkter DB-Zugriff, sondern nur Gateways
- UI-Erweiterungen in einem eigenen Origin bzw. einem Sandbox-iframe mit eigener CSP, nie im Origin der App
- Updates nur signiert; eine Deinstallation entfernt Code, Daten und Berechtigungen vollständig und hinterlässt ein Audit-Event

---

## 20. Offene Fragen und nicht verifizierbare Punkte

| Punkt | Status |
|---|---|
| CI-Status des geprüften Branches `feat/github-node-writes` (nicht gepusht bzw. nicht als PR geprüft) | `NEEDS_VALIDATION` |
| `pip-audit`-Ergebnis des aktuellen `uv.lock` (lokal nicht installiert; nicht ausgeführt) | `NEEDS_VALIDATION` |
| Ob GHCR-Images eine Provenance-Attestation tragen (`docker buildx imagetools inspect --format '{{json .Provenance}}'`) | `NEEDS_VALIDATION` |
| Zombie-Akkumulation ohne Init-Prozess im Container (SA-13) | `NOT_REPRODUCED` |
| Wirksamkeit der Compose-Härtung auf dem Live-Host (`docker inspect` der produktiven Instanz; bewusst nicht angefasst) | `NEEDS_VALIDATION` |
| Konfiguration des Reverse Proxy (TLS, `FORWARDED_ALLOW_IPS`, `ALLOWED_HOSTS`, Proxy-Rate-Limit) der produktiven Instanz | `NEEDS_VALIDATION` (außerhalb des Repos) |
| Ob `preferred_username` beim eingesetzten IdP änderbar ist (SA-17) | `NEEDS_VALIDATION` |
| Mass Assignment über alle 298 Operationen (nur stichprobenartig `_Strict`-Modelle geprüft) | `NEEDS_VALIDATION` |
| Read-Merge-Write-Races außerhalb des Graph-Locks (F-53 aus dem Remediation-Bericht) | `NEEDS_VALIDATION` |
| Inhalt des verlinkten ChatGPT-Shares über den im Auftrag zitierten Text hinaus | nicht geladen |

---

## 21. Quellen und Code-Referenzen

**Code:**

- Authentifizierung und Sessions: [openartifact/security.py](../../openartifact/security.py)
- Request-Härtung: [openartifact/api/hardening.py](../../openartifact/api/hardening.py)
- Middleware und Handler: [openartifact/app.py](../../openartifact/app.py)
- Einstellungen und Startprüfungen: [openartifact/config.py](../../openartifact/config.py)
- OIDC: [openartifact/oidc.py](../../openartifact/oidc.py)
- Login und Logout: [openartifact/web/routes.py](../../openartifact/web/routes.py)
- Credentials: [credentials/crypto.py](../../openartifact/credentials/crypto.py), [credentials/store.py](../../openartifact/credentials/store.py), [credentials/service.py](../../openartifact/credentials/service.py), [credentials/tokens.py](../../openartifact/credentials/tokens.py), [credentials/refs.py](../../openartifact/credentials/refs.py)
- Credential-API: [openartifact/api/credentials.py](../../openartifact/api/credentials.py)
- API-Contract: [openartifact/api/contract.py](../../openartifact/api/contract.py)
- Executors: [engine/executors.py](../../openartifact/engine/executors.py)
- Code-Runner: [engine/code_runner.py](../../openartifact/engine/code_runner.py), [engine/code_registry.py](../../openartifact/engine/code_registry.py)
- Ausgehende Verbindungen: [engine/http_runner.py](../../openartifact/engine/http_runner.py), [engine/github_runner.py](../../openartifact/engine/github_runner.py), [engine/postgres_runner.py](../../openartifact/engine/postgres_runner.py), [engine/sqlite_runner.py](../../openartifact/engine/sqlite_runner.py)
- Engine und Limits: [engine/runner.py](../../openartifact/engine/runner.py), [engine/limits.py](../../openartifact/engine/limits.py)
- Agenten: [agents/tools.py](../../openartifact/agents/tools.py), [agents/local_tools.py](../../openartifact/agents/local_tools.py), [agents/mcp_client.py](../../openartifact/agents/mcp_client.py), [agents/runtime.py](../../openartifact/agents/runtime.py), [agents/loop.py](../../openartifact/agents/loop.py), [agents/schemas.py](../../openartifact/agents/schemas.py), [agents/board_tool_names.py](../../openartifact/agents/board_tool_names.py)
- MCP-Server: [api/mcp.py](../../openartifact/api/mcp.py)
- Event-Bus: [openartifact/events.py](../../openartifact/events.py)
- Activity: [openartifact/activity/recorder.py](../../openartifact/activity/recorder.py)
- Persistenz und Prozess: [openartifact/database.py](../../openartifact/database.py), [openartifact/process_lock.py](../../openartifact/process_lock.py), [openartifact/cli.py](../../openartifact/cli.py)

**Deployment und CI:** [Dockerfile](../../Dockerfile), [deploy/docker-compose.yml](../../deploy/docker-compose.yml), [scripts/docker-entrypoint.sh](../../scripts/docker-entrypoint.sh), [.github/workflows/ci.yml](../../.github/workflows/ci.yml), [release.yml](../../.github/workflows/release.yml), [audit.yml](../../.github/workflows/audit.yml), [pr-build.yml](../../.github/workflows/pr-build.yml), [.github/dependabot.yml](../../.github/dependabot.yml), [tools/smoke_container.sh](../../tools/smoke_container.sh)

**ADRs:** [016](../architecture/adr/016-access-protection-integration-api-and-mcp.md), [017](../architecture/adr/017-request-hardening-and-signed-sessions.md), [023](../architecture/adr/023-safety-model-of-execution-nodes.md), [024](../architecture/adr/024-credential-store.md), [039](../architecture/adr/039-edit-fields-switch-rules-and-run-limits.md), [042](../architecture/adr/042-provider-addresses.md), [043](../architecture/adr/043-single-sign-on-oidc.md), [051](../architecture/adr/051-managed-credentials.md), [068](../architecture/adr/068-sqlite-node-for-guard-actions.md), [075](../architecture/adr/075-execute-command-node.md), [094](../architecture/adr/094-one-process-per-data-directory-lock.md), [100](../architecture/adr/100-limit-of-parallel-executions.md), [101](../architecture/adr/101-plaintext-secret-warning-and-start-messages.md), [102](../architecture/adr/102-secrets-only-through-credentials.md), [103](../architecture/adr/104-github-node-writes-behind-a-switch-per-group.md)

**Dokumentation:** [SECURITY.md](../../SECURITY.md), [docs/guides/security.md](../guides/security.md), [operations.md](../guides/operations.md), [reverse-proxy.md](../guides/reverse-proxy.md), [credentials.md](../guides/credentials.md), [execution-nodes.md](../guides/execution-nodes.md), [FINAL_REMEDIATION_REPORT.md](../architecture/remediation/FINAL_REMEDIATION_REPORT.md)

**Tests:** [tests/test_security.py](../../tests/test_security.py), [tests/test_http_runner.py](../../tests/test_http_runner.py), [tests/test_code_hardening.py](../../tests/test_code_hardening.py), [tests/test_code_runner.py](../../tests/test_code_runner.py), [tests/test_secret_exposure.py](../../tests/test_secret_exposure.py), [tests/test_logging_masking.py](../../tests/test_logging_masking.py), [tests/test_event_contract.py](../../tests/test_event_contract.py), [tests/test_import_structure.py](../../tests/test_import_structure.py), [tests/e2e/test_csp.py](../../tests/e2e/test_csp.py)

**Reproduktionen:** im Scratch-Verzeichnis der Sitzung außerhalb des Repositorys (Header bei 500, Open-Mode-Rebinding, SSRF-Vektoren, Open-Redirect-Vektoren, Code-Isolationsprobe, OpenAPI-Auswertung). Es wurden keine Artefakte im Repository erzeugt.
