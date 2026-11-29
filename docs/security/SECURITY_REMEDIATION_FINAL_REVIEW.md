# Finaler Security Review der Remediation — 2026-11-29

| | |
|---|---|
| Untersuchter Stand | Branch `security/remediation`, Commit `84fefa9` (Basis `integration/core-pipeline` @ `70d8969`, dazu deren Stand `d08c56a` gemergt) |
| Ausgangsberichte | [SECURITY_AUDIT_2026-11-28.md](SECURITY_AUDIT_2026-11-28.md), [SECURITY_AUDIT_REVIEW_2026-11-28.md](SECURITY_AUDIT_REVIEW_2026-11-28.md) |
| Auftrag | [SECURITY_REMEDIATION_MANDATE.md](SECURITY_REMEDIATION_MANDATE.md); Verlauf und Entscheidungen: [SECURITY_REMEDIATION_STATUS.md](SECURITY_REMEDIATION_STATUS.md) |
| Architektur | [ADR-113](../architecture/adr/113-execution-runtime-with-a-container-per-job.md) |

Statuswerte: `FIXED`, `PARTIALLY_FIXED`, `STILL_OPEN`, `REGRESSION`, `NOT_APPLICABLE`, `NEEDS_VALIDATION`. Jede Bewertung
nennt den Test oder die Prüfung, auf der sie beruht. Die beiden Ausgangsberichte sind historische Befunde des Stands
`a7ad995`; ihre Aussagen über die Implementierung gelten für diesen Stand nicht mehr, soweit unten `FIXED` steht.

## 1. Zusammenfassung

Die zentrale Lücke beider Berichte ist geschlossen: Execute Command und das Execute Command Tool laufen nicht mehr als
Kindprozess der Anwendung, sondern jeder Job in einem eigenen Container, den ein Runner-Dienst aus Konstanten baut (ADR-113).
Die fünf Grenzen des Mandats (Host/Container, Anwendung/Code, Job/Job, Job/Lebensdauer, Workspace/Workspace) sind
implementiert und durch Negativtests gegen echte Container belegt. Verwaltete Tokens verwalten keine Zugänge und keine
Konfiguration mehr, Sessions liegen auf dem Server, Security-Events werden geschrieben, der Schlüssel lässt sich rotieren,
Backup und Restore sind geprüfte Kommandos.

Offen bleiben bewusst akzeptierte Restrisiken (Abschnitt 8). Die Einstellungen des GitHub-Repositorys (SA-06) sind seit
2026-11-29 gesetzt (Abschnitt 7). Der Compose-Verbund mit Docker-Socket durfte in der Sitzung des Reviews nicht gestartet werden;
die CI von PR #12 hat ihn gestartet und den Job-Nachweis erbracht (Abschnitt 4), und der Eigentümer hat ihn am 2026-11-29 selbst
gestartet (`tools/smoke_compose.sh`, Ende 0, Abschnitt 4).

## 2. Ursprüngliche Findings und finaler Status

| ID | Thema | Status | Evidenz |
|---|---|---|---|
| SA-01 | Execute Command ohne Isolation | **FIXED** (Default `sandbox`) | `tests/sandbox/test_boundaries.py` (Grenzen AC-1 bis AC-10), `tests/sandbox/test_engine_sandbox.py` (Ende-zu-Ende über die Engine); `unsandboxed` bleibt als Entwicklungsmodus (E-6) |
| SA-02 | Verwaltete Tokens = Administrator | **FIXED** für Verwaltung; Nutzung bleibt Editor-Recht (R-1, E-3) | `tests/test_operator_routes.py` (25 Routen), Angriff des Reviews endet beim ersten Schritt |
| SA-03 | Sessions ohne Widerruf | **FIXED** | `tests/test_security.py` (Logout beendet Kopie, Leerlauf, Höchstdauer, Rotation, Liste/Widerruf), `tests/test_sso.py` (Zulassungsliste) |
| SA-04 | DNS-Rebinding im Open Mode | **FIXED** | `tests/test_security.py::test_open_mode_refuses_a_rebound_page_for_reading_and_writing` und Host-Varianten |
| SA-05 | Kein Security Audit Trail | **FIXED** (Vertrauensgrenze dokumentiert) | `tests/test_security_events.py`; `docs/guides/operations.md` „Security events and incident response“ |
| SA-06 | Supply Chain / CI | **FIXED** | SHA-Pins, Audit pro PR, gehashtes Build-Backend, Release-Gate, SBOM/Provenance, Sandbox- und Compose-Tests in CI, Dependabot-Alerts und Security Updates, Ruleset 28330233 auf `main` (kein Force-Push, kein Löschen, 4 Required Checks). Nachzuziehen nach dem Merge von PR #12: Docker/Sandbox und pip-audit als Required Checks (Abschnitt 7) |
| SA-07 | Keine Key-Rotation | **FIXED** | `tests/test_maintenance.py` (Ring, `rekey`, nicht lesbarer Wert, Sperre aus zweitem Prozess) |
| SA-08 | 500 ohne Security-Header | **FIXED** | `tests/test_exception_handlers.py::test_an_unexpected_error_carries_the_security_headers` |
| SA-09 | 422-Schema | **FIXED** | `tests/test_openapi.py::test_both_shapes_of_a_422_match_the_declared_model` |
| SA-10 | Rate Limiting, schwache Tokens | **PARTIALLY_FIXED** | Startwarnung (`tests/test_config.py`); IP-Rate-Limit bewusst beim Proxy (E-4); Fehl-Logins/Tokens als Events |
| SA-11 | Run-Zeitlimit Default 0 | **NOT_APPLICABLE** als Sicherheitsbefund | Produktentscheidung (E-10); jeder Job hat sein eigenes Timeout ≤ 600 s und endet mit seinem Container |
| SA-12 | SSRF-Randvektoren | **FIXED** | `tests/test_http_runner.py` (eingebettete IPv4, Site-Local, WireServer, GCP IPv6) |
| SA-13 | Container: Init, `/tmp`, Zombies | **FIXED** | `init: true`, `/tmp:size=256m,noexec`; Jobs mit eigenem Init (`Init: true`); Zombie-Probe des Reviews betrifft keine App-Prozesse mehr |
| SA-14 | Doku-Widersprüche | **FIXED** | Guides, README, SECURITY.md, arc42 abgeglichen (Commit `1ca9527`); Link-Prüfung 0 Fehler |
| SA-15 | Backup/Restore ungetestet | **FIXED** | `tests/test_maintenance.py` (Backup während Schreibzugriffen, Restore in frisches Verzeichnis, App startet, Ablehnungsfälle) |
| SA-16 | MCP Read-only nur für GitHub | **FIXED** (Default aus, E-9) | `tests/test_mcp_tool.py::test_read_only_offers_only_…`, `…::test_an_mcp_client_tool_node_with_read_tools_only_…` |
| SA-17 | OIDC über veränderliche Claims | **FIXED** (Option) | `tests/test_sso.py::test_the_user_list_may_be_matched_against_the_subject_only` |
| N-01 | Abgelöste Prozesse überleben | **FIXED** (Sandbox) | `test_a_detached_daemon_does_not_outlive_…` (Ende, Timeout, Abbruch), `test_several_jobs_cancelled_at_once_…` |
| N-02 | Keine Job-zu-Job-Isolation | **FIXED** (Sandbox) | `test_two_parallel_jobs_cannot_read_each_others_…`, `test_a_job_finds_nothing_of_an_earlier_job` |
| N-03 | Credential Store keine Grenze | **FIXED** (Sandbox) | `test_the_chain_of_n03_ends_at_the_first_step_the_database_is_not_there`, `test_a_job_sees_no_application_data_…` |
| N-04 | Wert folgt geänderter Adresse | **FIXED** | `tests/test_operator_routes.py::test_a_changed_address_needs_the_value_again` |
| N-05 | `..` in Pfadparametern | **FIXED** | `tests/test_local_tools.py::test_a_parameter_cannot_climb_out_of_…`, `tests/test_http_runner.py::test_a_value_of_the_run_cannot_climb_out_of_…` (auch der HTTP-Knoten war betroffen) |

Für den Entwicklungsmodus `unsandboxed` gelten SA-01, N-01, N-02 und N-03 weiter (`STILL_OPEN` in diesem Modus, bewusst;
Startwarnung, Doku).

## 3. Neue Findings

### 3.1 Bei der Umsetzung gefunden und behoben

| Befund | Behandlung |
|---|---|
| N-05 betraf auch den HTTP-Knoten (Werte `${var…}`/`${node…}` im Pfad), nicht nur das HTTP-Tool | behoben, Test |
| Restore übernahm eine leere Datei (SQLite meldet sie als intakt) | behoben: ohne OpenArtifact-Schema wird abgelehnt, Test |
| Policy hob Output-Limits unter 1024 Byte stillschweigend an | korrigiert, bevor es committet wurde (Bestandstest) |
| Unbekannte Sprachen liefen bisher still als `sh` | Policy lehnt ab, Test |

### 3.2 Unabhängiges Review des eigenen Diffs

Ein frischer Agent hat den Diff ohne meine Schlussfolgerungen read-only geprüft (Details in der Status-Datei, R-1 bis R-7).
Kein hoher Befund. Behoben: begrenzte Warteschlange des Runners (R-2), keine überlappenden oder System-Workspaces (R-3),
Restore beendet alte Sessions und nennt aktive Tokens, Backups 0600 (R-4), Ablehnungen bekannter Tokens werden immer
gespeichert (R-5), Provider-Modelle und persönliche Einstellungen nur für den Betreiber (R-6), kein unsicherer
Fallback im Code-Tool (R-7). Akzeptiert: R-1 (Editor-Recht, Abschnitt 8).

### 3.3 Eigene erneute Prüfung des finalen Stands

| Frage | Ergebnis |
|---|---|
| Kann eine Anfrage an den Runner Image, Mounts, Privilegien oder Netz bestimmen? | Nein: `JobRequest` ist `extra="forbid"`, die Definition entsteht in `container_definition` aus Konstanten; Test `test_a_request_cannot_carry_an_option_of_its_own`, `test_a_job_container_has_every_hardening_option_…` |
| Gelangen Secrets in die Container-Definition, das Docker-Log oder das Runner-Log? | Nein: stdin, `LogConfig: none`; Test AC-9 (`docker inspect` während des Laufs) |
| Fällt die Anwendung ohne Runner auf lokale Ausführung zurück? | Nein: `unavailable`; Test `test_the_default_runtime_is_the_sandbox_and_without_a_runner_nothing_runs` |
| Lässt `require_operator` ohne gesetztes Gate durch? | Nein: mit Token und ohne `access` wird abgelehnt (fail closed) |
| Kann ein kopiertes Session-Cookie nach Logout oder Restore wieder gelten? | Nein: Tests in `test_security.py` und `test_maintenance.py` |
| Neue Angriffsfläche durch den Runner? | Ja, bewusst: der Runner hält den Docker-Socket (Abschnitt 8). Er hat kein Netz, keine Capabilities, kein `deploy/.env`, ist nur über das Socket-Volume erreichbar |
| Regression in den Bestandstests? | Siehe Abschnitt 4: nur die 7 vorbestehenden Fehlschläge der Basis |

## 4. Evidenz und Tests

| Prüfung | Ergebnis |
|---|---|
| Volle Python-Suite einschließlich `tests/sandbox` gegen echte Container (`OA_TEST_SANDBOX_IMAGE=openartifact:sandbox-test`, `pytest -n 3`, Commit `0bbd6c1`) | Lauf auf `5a91818`: 3555 bestanden, 10 fehlgeschlagen, 2 übersprungen (31 min). 7 davon vorbestehend (unten), 3 Regressionen dieses Branches (Reihenfolge der Einstellungen, ein Test, der sich auf den entfernten unsicheren Fallback verließ, die Modularitätsregel für die Policy), behoben in `0bbd6c1` und mit den betroffenen 8 Dateien erneut geprüft: 238 bestanden |
| Coverage (`coverage run` mit `patch = subprocess`, über alle xdist-Worker) | **95 %** (23 574 Anweisungen, 6 716 Zweige; Schwelle 95 % erreicht) |
| Baseline `70d8969` (vor der Remediation) | 3329 bestanden, 7 fehlgeschlagen, 2 übersprungen |
| Browser-Tests (E2E, `pytest -m e2e`) | lokal auf `d298a6a`: **955 bestanden**, 0 fehlgeschlagen (34 min); CI von PR #12 (Lauf 46220155834, `84fefa9`): **bestanden** |
| `ruff check .`, `ruff format --check .` | sauber |
| `mypy openartifact`, `mypy .` | auf `0bbd6c1`: `openartifact` sauber, `.` 47 vorbestehende Fehler in Testdateien der Basis; nach dem Merge der Integrationslinie (`d298a6a`, deren Commit `21cc960` diese Fehler behebt): **`mypy .` sauber** (592 Dateien), ebenso in der CI |
| Docker-Build (gehashtes Build-Backend), `tools/smoke_container.sh` | bestanden |
| CI von PR #12, Job „Docker build, smoke test, sandbox boundaries“ (Lauf 46212920942) | Image gebaut; Container-Smoke bestanden; **`tests/sandbox`: 32 bestanden** gegen das CI-Image (`OA_REQUIRE_SANDBOX=1`); **Compose-Smoke bestanden** mit der ausgelieferten `docker-compose.yml` (App + Runner mit Docker-Socket): der Job sah `uid 238336`, keine Datenbank, `/data` nicht lesbar, nur `lo`, das Secret im Job (29 Zeichen) und maskiert im Ergebnis; `code.run` mit `runtime: sandbox` als Security-Event. Lokal durfte der Verbund nicht gestartet werden |
| CI von PR #12 (Lauf 46220155834, `84fefa9`): alle 7 Checks — Ruff, mypy strict, JavaScript/Links, pip-audit, pytest, Browser-Tests, Docker/Sandbox/Compose | **bestanden** |
| CI von PR #12: pytest seriell mit Coverage (Lauf 46212920942, `d298a6a`) | 3532 bestanden, **1 fehlgeschlagen**, 34 übersprungen (1 h 31 min): `test_start_check::test_the_command_exits_with_2_…`. Ursache: die neue CLI deutete die Argumente des Aufrufers (in der CI die von pytest) als Wartungsbefehl; lokal unter xdist nicht sichtbar. Behoben in `4626178` (nur `rekey`, `backup`, `restore` verzweigen), Test für genau diesen Fall; der Folgelauf der CI ist das Ergebnis |
| **CI von PR #12: pytest seriell mit Coverage (Lauf 46220155834, `84fefa9`)** | **3534 bestanden, 0 fehlgeschlagen**, 34 übersprungen (1 h 28 min); **Coverage 95 %** (Schwelle der CI 95 %). Die 34 übersprungenen sind die 32 Tests in `tests/sandbox` (sie laufen im Docker-Job gegen das Image) und 2 vorbestehende |
| Socket über read-only Volume, Rechte 0660/Gruppe 1000 | geprüft mit zwei Containern ohne Docker-Socket |
| `pip-audit` 2.10.1 gegen `uv.lock` | keine bekannten Schwachstellen (Lauf vom 2026-11-28; die Abhängigkeiten sind seither unverändert) |
| Link-Prüfung der Doku | 0 Fehler |

Die 7 Fehlschläge der Basis (`test_artifact_fields::test_mcp_lists_the_fields_…`, `test_data_storage::test_every_table_is_classified_…`,
`test_edge_kinds::test_no_editor_file_branches_…`, `test_navigation_modularity::test_the_shipped_sidebar_and_rail`,
`test_tasks::test_create_task_returns_201_with_all_fields`, `test_web::test_no_hex_colors_outside_tokens`,
`test_web::test_task_dialog_has_collapsed_card_navigation_with_delete`) waren Produkt- und Vertragstests der Integrationslinie
ohne Sicherheitsbezug und wurden von diesem Branch nicht verändert. Während der Arbeit hat die Integrationslinie sie selbst
behoben (`d08c56a`); nach dem Merge (`d298a6a`, ein Konflikt in der Tabellen-Einordnung von `engine/storage.py`, beide Seiten
übernommen) bestehen sie: 244 bestanden über die 8 betroffenen Dateien. Der volle Lauf auf `d298a6a` ist der pytest-Job der CI
von PR #12.

## 5. Architekturänderungen

- **Runtime (ADR-113):** `runtime/policy.py` (eine Policy für alle Code-Knoten), `runtime/base.py` (Schnittstelle),
  `runtime/sandbox.py` (Client), `runtime/runner.py` + `runtime/docker_api.py` (Runner-Dienst), `runtime/job_entry.py`
  (Einstieg im Job), `engine/code_runner.py` (`LocalRuntime`, gemeinsame Auswertung, `execute`). Eine künftige Code Node
  bekommt ein Profil in `PROFILES` und benutzt denselben Weg.
- **Zugriff:** `security.access` und `require_operator`; `credential_events.actor` (Migration 0082).
- **Sessions:** `sessions.py`, Tabelle `browser_sessions` (Migration 0083), `/api/sessions`.
- **Events:** `security_events.py`, Tabelle `security_events` (Migration 0083), `api/audit.py`, `/api/security-events`.
- **Wartung:** `maintenance.py` (`rekey`, `backup`, `restore`), Schlüsselring `OPENARTIFACT_SECRET_KEYS_PREVIOUS`.
- **Deployment:** Dienst `runner`, Volume `runner-socket`, `init: true`, `/tmp` begrenzt, `/data` 0700.
- **CI:** SHA-Pins, `build-requirements.txt`, Sandbox- und Compose-Tests, Release nach CI und Audit, SBOM und Provenance.

## 6. Production Readiness

| Szenario | Bewertung |
|---|---|
| Ein Eigentümer, Token, TLS-Proxy, Execute Command aus | einsetzbar |
| Wie oben, Execute Command an, Sandbox (Compose mit Runner) | einsetzbar (Compose-Smoke der CI grün); Restrisiken Abschnitt 8 |
| Execute Command mit Netz- oder Schreib-Workspace-Freigabe | einsetzbar mit Bewusstsein: der Job erreicht, was freigegeben ist |
| Verwaltete Tokens bei Integrationen | einsetzbar; ein Token ist ein Editor (kann Secrets in Knoten verwenden), aber kein Verwalter |
| OIDC mit mehreren Personen | einsetzbar mit Warnungen: alle Angemeldeten haben dieselben Rechte; Sessions, Widerruf und Zuordnung vorhanden |
| Open Mode ohne Token | nur lokal: Rebinding abgewehrt, aber jeder lokale Prozess und Browser-Tab auf Loopback ist Betreiber |
| `OPENARTIFACT_CODE_RUNTIME=unsandboxed` | nicht für Produktion |
| Mehrbenutzerbetrieb mit unterschiedlichen Rechten | nicht unterstützt |
| Veröffentlichung von Images | bereit: Repository-Ruleset und Dependabot-Alerts sind seit 2026-11-29 eingeschaltet; es fehlt die grüne CI auf `main` |

## 7. Bekannte Einschränkungen

- Der Compose-Verbund durfte in der Sitzung des Reviews nicht gestartet werden; belegt ist er durch die CI (Abschnitt 4) und durch
  den Lauf des Eigentümers vom 2026-11-29 (`tools/smoke_compose.sh` mit dem Image des Live-Stands: Job mit zufälliger uid, ohne
  Datenbank, `/data` nicht lesbar, nur `lo`, Geheimnis maskiert; Ende 0). Die Live-Instanz läuft seit dem Tag mit dem Runner.
- GitHub-Einstellungen (2026-11-29, mit Zustimmung des Eigentümers): **Dependabot-Alerts und Security Updates eingeschaltet**;
  **Ruleset 28330233 auf `main` aktiv**: kein Löschen, kein Force-Push, Required Checks `Ruff (lint + format)`,
  `JavaScript syntax + Markdown links`, `mypy (strict)`, `pytest (Python 3.12)`, `Docker build, smoke test, sandbox boundaries`
  und `pip-audit`, jeweils an GitHub Actions gebunden (ein Status von außen zählt nicht); die Rolle Admin darf die Regeln
  umgehen. Die Browser-Tests sind bewusst keine Pflicht (langsam, in der CI auf dem kleinen Runner zeitabhängig).
  **Private Schwachstellenmeldung eingeschaltet** (die Meldeadresse in `SECURITY.md` funktioniert damit).
  Image-Signatur (cosign) erst mit dem ersten Release.
- Rootless Docker und Podman sind nicht getestet (`OPENARTIFACT_DOCKER_SOCKET` ist der Schalter).
- Keine JavaScript-Laufzeit im Image: eine Code Node in JavaScript braucht ein Profil und den Interpreter im Image.
- Rate Limiting bleibt Sache des Reverse Proxy.

## 8. Verbleibende Risiken

| Risiko | Einordnung |
|---|---|
| Der Runner hält den Docker-Socket: wer ihn übernimmt, übernimmt den Host | bewusst (ADR-113 §8); minimale Rechte, kein Netz, nur über das Socket-Volume erreichbar, Container aus Konstanten |
| Ein Editor (auch ein verwaltetes Token) kann Secrets in Knoten verwenden, kodiert ausgeben oder an freigegebene Ziele senden, und Netz/Workspaces anfordern, die der Betreiber anbietet | Editor-Recht im Ein-Rechte-Modell (E-3, R-1); dokumentiert in `credentials.md` |
| Ein Job mit Netz-Freigabe erreicht alles im benannten Docker-Netz | doppelte Freigabe, Default aus |
| Ein Schreib-Workspace verbindet alle Jobs, die ihn benutzen | Zweck eines Workspace; überlappende Workspaces sind verboten |
| Kernel-Exploit gegen die Container-Grenze | außerhalb des Bedrohungsmodells; gVisor als spätere Runtime möglich |
| Der Security-Trail in der Datenbank ist von der Anwendung änderbar | die Logzeile auf stdout ist die Kopie für einen externen Sammler (dokumentiert) |
| `unsandboxed` | nur Entwicklung; Startwarnung |

## 9. Abschließendes Urteil

Für den unterstützten Betrieb (ein Eigentümer, Token, TLS-Proxy, Compose mit Runner) sind die kritischen und hohen Befunde
beider Berichte behoben und mit Negativtests belegt; kein neuer hoher Befund ist bekannt. Die gemeinsame Runtime für Execute
Command, das Execute Command Tool und eine künftige Code Node besitzt pro Job eine eigene, getestete Grenze, belegt lokal und
in der CI mit der ausgelieferten Compose-Datei. Offen sind die bewusst akzeptierten Restrisiken (Abschnitt 8) und die
Repository-Einstellungen sind gesetzt (Abschnitt 7), einschließlich der Required Checks Docker/Sandbox und pip-audit.

## 10. Abschlussbedingungen des Auftrags

| Bedingung | Stand | Nachweis |
|---|---|---|
| Alle relevanten Findings geprüft und behoben oder als nicht zutreffend bzw. bewusst akzeptiertes Restrisiko dokumentiert | erfüllt | Abschnitt 2: 20 von 22 `FIXED` (SA-06 mit dem Ruleset auf `main`). Die übrigen zwei sind begründet: **SA-10** `PARTIALLY_FIXED` = Startwarnung und Events umgesetzt; IP-Rate-Limit bewusst beim Reverse Proxy (E-4, akzeptiert). **SA-11** `NOT_APPLICABLE` = Produktentscheidung, jeder Job ist durch sein eigenes Timeout begrenzt (E-10). Restrisiken: Abschnitt 8 |
| Sicherheitsgrenzen technisch implementiert und durch Tests belegt | erfüllt | ADR-113, `tests/sandbox` (32 Tests, lokal und in der CI gegen das CI-Image), Compose-Smoke der CI mit der ausgelieferten Compose-Datei |
| Alle erforderlichen Test Sessions und Quality Gates erfolgreich | erfüllt | CI von PR #12, Lauf 46220155834: alle 7 Checks bestanden (pytest 3534/0, Coverage 95 %, Browser-Tests, Docker/Sandbox/Compose, Ruff, mypy strict, pip-audit); lokal E2E 955/955 |
| Finaler Security Review liegt vor | erfüllt | dieses Dokument, ergänzt um ein unabhängiges Review des Diffs (R-1 bis R-7 in der Status-Datei) |
| Vollständiger Pull Request | erfüllt | PR #12 mit Implementierung, Tests, Dokumentation und ADR-113; der Merge liegt nach Entscheidung des Eigentümers bei ihm |
| Hindernisse transparent dokumentiert | erfüllt | Der lokale Start des Compose-Verbunds mit Docker-Socket wurde von der Berechtigungsprüfung der Sitzung abgelehnt; er wurde nicht umgangen, sondern in der CI nachgewiesen (Abschnitt 4, 7) |
