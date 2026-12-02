# Security Remediation — Status

Arbeitsstand des Auftrags aus [SECURITY_REMEDIATION_MANDATE.md](SECURITY_REMEDIATION_MANDATE.md). Diese Datei ist die
Übergabestelle: Wer die Arbeit fortsetzt, beginnt hier.

## Gesamtziel

Die Findings aus [SECURITY_AUDIT_2026-11-28.md](SECURITY_AUDIT_2026-11-28.md) (SA-01 bis SA-17) und
[SECURITY_AUDIT_REVIEW_2026-11-28.md](SECURITY_AUDIT_REVIEW_2026-11-28.md) (N-01 bis N-05) sind behoben oder begründet als
Restrisiko festgehalten. Kern ist eine gemeinsame Ausführungs-Runtime für Execute Command, das Execute Command Tool und die
künftige Code Node mit einer Sicherheitsgrenze **pro Job**.

## Grundlage

| | |
|---|---|
| Arbeitsbranch | `security/remediation` (Worktree `.claude/worktrees/security-remediation`) |
| Abgezweigt von | `integration/core-pipeline` @ `70d8969` (lokal = remote; 125 Commits vor `main` @ `0a5a9a8`; enthält den Audit-Commit `a7ad995`) |
| Audit-Commit | `a7ad995` (`feat/github-node-writes`) |
| Abstand Audit → Basis | 196 Dateien unter `openartifact/` geändert; in den Sicherheits-Kernmodulen nur Fehlerarten (`error_kind`) und der Herkunftsmarker von Tool-Anfragen (ADR-110). Kein Finding ist dadurch behoben |

Sprache: Die Sicherheitsberichte, diese Datei und ADR-113 sind auf Deutsch (Vorgabe des Mandats). Die bestehenden Guides
und ADRs sind englisch und werden in ihrer Sprache fortgeschrieben.

## Finding-Matrix (Ausgangslage auf `70d8969`)

| ID | Kurzbeschreibung | Komponente | Status auf der Basis | Maßnahme | WP |
|---|---|---|---|---|---|
| SA-01 | Execute Command ohne Isolationsgrenze | `engine/code_runner.py`, `engine/executors.py`, `agents/local_tools.py` | offen (Code unverändert) | Runtime mit Container pro Job | WP-03/04 |
| N-01 | Abgelöste Prozesse überleben Ende, Timeout, Abbruch | `engine/code_runner.py`, `engine/code_registry.py` | offen | Ende des Job-Containers beendet den PID-Namespace | WP-04 |
| N-02 | Keine Isolation zwischen parallelen Jobs | `engine/code_runner.py` | offen | eigener Container, eigene UID, eigenes tmpfs pro Job | WP-04 |
| N-03 | Credential Store gegenüber Code keine Grenze | Code-Runner + DB | offen | Job hat keinen Zugriff auf `/data` und das App-Netz | WP-04 |
| SA-02 | Verwaltete Tokens = Administrator | `security.py`, `api/credentials.py`, `api/secrets.py`, `api/settings.py`, Provider-API | offen | Zugriffsart je Request; Verwaltung nur für Betreiber | WP-02 |
| N-04 | Gespeicherter Wert folgt geänderter Adresse | `credentials/service.py` | offen | geänderte Adresse verlangt den Wert neu | WP-02 |
| SA-04 | DNS-Rebinding im Open Mode | `config.py`, `api/hardening.py` | offen | Loopback-Liste als Default ohne Token | WP-01 |
| SA-08 | 500 ohne Security-Header | `app.py` | offen | Header außen um die App | WP-01 |
| SA-09 | 422-Schema widerspricht dem Verhalten | `api/contract.py` | offen | eigenes Fehlermodell für 422 | WP-01 |
| SA-10 | Kein Rate Limit; schwaches Token akzeptiert | `config.py`, `web/routes.py` | offen | Startprüfung auf Entropie (Rate Limit: Proxy, begründet) | WP-01 |
| SA-12 | SSRF-Randbereiche | `engine/http_runner.py` | offen | eingebettete IPv4 prüfen, Bereiche und Metadaten ergänzen | WP-01 |
| N-05 | `..` in Pfadparametern des HTTP-Tools | `agents/local_tools.py` | offen | Punktsegmente ablehnen | WP-01 |
| SA-13 | Kein Init, `/tmp` ohne Größe, `latest` | `deploy/docker-compose.yml` | offen | `init: true`, tmpfs-Größe; Tag dokumentiert | WP-01 |
| SA-14 | Doku-Widersprüche | `docs/guides/*` | offen | korrigieren | WP-01/09 |
| SA-03 | Sessions ohne Widerruf, ohne Identität | `security.py`, `web/routes.py` | offen | serverseitige Sessions | WP-05 |
| SA-17 | OIDC-Allowlist über veränderliche Claims | `oidc.py` | offen | Doku und Option nur `sub` | WP-05 |
| SA-05 | Kein Security Audit Trail | mehrere | offen | Security-Events (Tabelle + strukturierte Logzeile) | WP-06 |
| SA-06 | Supply Chain, CI-Gates | `.github/` | offen | SHA-Pins, Audit pro PR, Release-Gate, Sandbox-Tests in CI | WP-07 |
| SA-07 | Keine Key-Rotation | `credentials/crypto.py` | offen | Schlüsselring + `rekey` | WP-08 |
| SA-15 | Backup/Restore ungetestet | `operations.md` | offen | `backup`-Kommando + Test | WP-08 |
| SA-16 | Agent/MCP: Read-only nur für GitHub-MCP | `agents/tools.py`, `agents/mcp_client.py` | offen | Read-only-Schalter für jeden MCP-Knoten | WP-08 |
| SA-11 | Run-Zeitlimit Default 0 | `engine/limits.py` | offen | Produktentscheidung; Job-Zeitlimit greift unabhängig | WP-08 |

## Work Packages

| WP | Titel | Findings | Abhängigkeit | Status |
|---|---|---|---|---|
| WP-00 | Bestandsaufnahme, Baseline, Matrix | alle | — | erledigt (Baseline-Lauf siehe Test Sessions) |
| WP-01 | Sichere Defaults und kleine Korrekturen | SA-04, SA-08, SA-09, SA-10, SA-12, SA-13, N-05, SA-14 | — | erledigt (`7b363da`) |
| WP-02 | Zugriffsarten und Credential-Verwaltung | SA-02, N-04 | — | erledigt |
| WP-03 | ADR-113 und Runtime-Abstraktion mit zentraler Policy | SA-01 | — | erledigt |
| WP-04 | Sandbox-Runner: Container pro Job | SA-01, N-01, N-02, N-03 | WP-03 | erledigt; Compose-Verbund in der CI von PR #12 bestanden |
| WP-05 | Sessions und OIDC | SA-03, SA-17 | WP-02 | erledigt |
| WP-06 | Security-Events | SA-05 | WP-02, WP-05 | erledigt |
| WP-07 | Supply Chain und CI | SA-06 | WP-04 | erledigt im Repository; Repository-Einstellungen beim Eigentümer |
| WP-08 | Recovery und weitere Härtung | SA-07, SA-15, SA-16, SA-11 | — | erledigt |
| WP-09 | Dokumentation, volle Test Session, finaler Review, PR | alle | alle | erledigt (PR #12); Repository-Einstellungen beim Eigentümer |

Abnahmekriterien stehen in den Abschnitten der WPs unten.

### WP-01 — Sichere Defaults (erledigt)

| Kriterium | Nachweis |
|---|---|
| Der reproduzierte Rebinding-Request (Host = Origin = fremde Domain) wird im Open Mode für Lesen und Schreiben mit 400 abgelehnt; Loopback-Namen mit jedem Port, IPv4 und IPv6 werden bedient | `tests/test_security.py::test_open_mode_refuses_a_rebound_page_for_reading_and_writing`, `…_answers_to_the_loopback_names_with_any_port`, `…_refuses_every_other_host` |
| Eine unbehandelte 500 trägt CSP, XFO, nosniff, auch im Debug-Modus | `tests/test_exception_handlers.py::test_an_unexpected_error_carries_the_security_headers` |
| Beide 422-Formen entsprechen dem deklarierten Modell | `tests/test_openapi.py::test_both_shapes_of_a_422_match_the_declared_model` |
| Eingebettete IPv4 (kompatibel, übersetzt, lokales NAT64), Site-Local und zwei weitere Metadaten-Adressen werden abgewiesen | `tests/test_http_runner.py::test_the_forms_python_calls_global_are_refused_by_the_address_they_carry`, `…_more_metadata_addresses_…` |
| Ein Wert `..` im URL-Pfad (HTTP-Knoten, HTTP-Tool) wird abgelehnt, ohne Anfrage | `tests/test_http_runner.py::test_a_value_of_the_run_cannot_climb_out_of_the_path_of_the_url`, `tests/test_local_tools.py::test_a_parameter_cannot_climb_out_of_the_path_the_author_wrote` |
| Schwaches Token oder schwacher Schlüssel und leere Hostliste mit Token werden beim Start gemeldet | `tests/test_config.py::test_a_token_or_key_of_few_different_characters_is_reported_as_weak`, `…_the_start_warns` |

### WP-02 — Zugriffsarten und Credential-Verwaltung (erledigt)

`security.access` (`admin`, `session`, `managed`, `open`) wird von den Gates gesetzt; `require_operator` lehnt bei konfiguriertem
Token alles außer `admin` und `session` ab (fail closed, wenn kein Gate lief). Geschützt: alle schreibenden Credential-Routen,
Secrets schreiben/löschen (`/api`, `/api/v1`), Provider anlegen/ändern/testen/löschen, Run-Limits, Retention, Storage
clean/shrink. Offen für Tokens bleiben Nutzung, Lesen und der Notstopp. Migration 0082: `credential_events.actor`.

| Kriterium | Nachweis |
|---|---|
| Ein verwaltetes Token erhält auf jeder der 19 Verwaltungsrouten 403 mit der Meldung von `require_operator`, und nichts ändert sich | `tests/test_operator_routes.py::test_a_managed_token_is_refused_on_every_route_…` (19 Fälle) |
| Der Angriff des Reviews (Token erzeugt Token, das den Widerruf überlebt) endet beim ersten Schritt | `…::test_the_attack_of_the_review_ends_at_its_first_step` |
| Betreiber per Token und per Browser-Session dürfen verwalten; ein verwaltetes Token nutzt die Anwendung weiter | `…::test_the_operator_by_token_and_by_browser_session_may_manage`, `…::test_a_managed_token_still_uses_the_application` |
| Jede Credential-Änderung nennt den Handelnden; die Historie enthält keinen Wert | `…::test_every_change_of_a_credential_names_who_made_it` |
| N-04: eine geänderte Adresse verlangt den Wert neu | `…::test_a_changed_address_needs_the_value_again` |

### WP-05 — Serverseitige Sessions und OIDC (erledigt)

Migration 0083 (`browser_sessions`, dazu `security_events` für WP-06). Das Cookie trägt ein Zufallsgeheimnis, die DB dessen
SHA-256; die HMAC-Cookies (`session_value`, `session_valid`) sind entfernt. Bindung an Token und Secret Key bleibt.

| Kriterium | Nachweis |
|---|---|
| Ein kopiertes Cookie gilt nach dem Logout nicht mehr | `tests/test_security.py::test_a_copied_cookie_stops_working_after_the_sign_out` |
| Höchstdauer und Leerlauf beenden die Session; neues Token oder neuer Schlüssel beendet alle | `…::test_a_session_ends_after_its_longest_age_and_when_it_was_idle_too_long`, `…::test_a_new_token_or_secret_key_ends_every_session` |
| Altes Cookie-Format und fremde Werte werden abgelehnt; jede Anmeldung erzeugt eine neue Session; nur Hashes gespeichert | `…::test_a_cookie_that_is_no_session_of_this_server_is_refused`, `…::test_every_sign_in_makes_a_new_session_…` |
| Betreiber listet und beendet Sessions; verwaltetes Token nicht | `…::test_the_operator_lists_and_ends_sessions_and_a_managed_token_may_not` |
| Wer von der SSO-Liste genommen wird, verliert die Session beim nächsten Request; ohne SSO-Konfiguration gilt keine SSO-Session | `tests/test_sso.py::test_a_person_taken_off_the_list_loses_the_session_…`, `…::test_an_sso_session_is_refused_when_sso_is_no_longer_configured` |
| Der Handelnde einer SSO-Session ist `session:<sub>` | `tests/test_sso.py::test_what_an_sso_session_changes_names_the_subject` |
| SA-17: `OPENARTIFACT_OIDC_USERS_BY_SUBJECT_ONLY` lässt nur `sub` gelten | `tests/test_sso.py::test_the_user_list_may_be_matched_against_the_subject_only` |

### WP-06 — Security-Events (erledigt)

`security_events.py` (Tabelle aus Migration 0083 + JSON-Logzeile auf `openartifact.security`), `api/audit.py` (eine Middleware
mit der Tabelle der Verwaltungsrouten, innerhalb des Gates), Credential-Dienst (Erfolge mit Name und Typ), Login/SSO/Logout,
abgelehnte Bearer-Tokens im Gate, jeder Code-Lauf (über `execute`). Lesen: `GET /api/security-events`, nur Betreiber.

| Kriterium | Nachweis |
|---|---|
| Anmeldung, fehlgeschlagene Anmeldung, Abmeldung mit Adresse, nie das Token | `tests/test_security_events.py::test_sign_ins_and_sign_outs_are_recorded_…` |
| Abgelehntes Token wird erfasst; eine Flut ist in der Tabelle begrenzt, die Logzeile kommt immer | `…::test_a_refused_token_is_recorded_and_a_flood_stays_bounded_in_the_table` |
| Jede Credential-Änderung und ihre Ablehnung, mit Handelndem, ohne Wert | `…::test_every_change_of_a_credential_and_its_refusal_is_recorded_without_its_value` |
| Secrets, Einstellungen, Notstopp, Sessions | `…::test_secrets_providers_settings_and_sessions_are_recorded` |
| Jeder Code-Lauf mit Runtime und Freigaben, ohne Output und Wert | `…::test_every_run_of_code_is_recorded_with_its_grants_and_without_its_output` |
| Nur der Betreiber liest; Blättern; Aufbewahrung | `…::test_only_the_operator_reads_the_events`, `…::test_the_events_page_back_and_old_ones_are_pruned` |

Vertrauensgrenze: dokumentiert in `docs/guides/operations.md` („Security events and incident response“).

### WP-07 — Supply Chain und CI (im Repository erledigt)

| Maßnahme | Stand |
|---|---|
| Alle 33 `uses:` auf Commit-SHA gepinnt, Version als Kommentar (Dependabot `github-actions` pflegt sie weiter) | erledigt |
| `pip-audit==2.10.1` gepinnt; Audit auf jedem PR, jedem Push auf `main`, wöchentlich und vor jedem Release | erledigt |
| Build-Backend: `hatchling==1.33.0` mit allen Hashes (`build-requirements.txt`), Paket ohne Build-Isolation (F-60) | erledigt |
| CI-Job `docker`: Image, Container-Smoke, **Grenz-Tests der Sandbox gegen das gebaute Image** (`OA_REQUIRE_SANDBOX=1`), **Compose-Smoke** mit Runner (`tools/smoke_compose.sh`); hängt nicht mehr an den Browser-Tests | erledigt; läuft erst in der CI (lokal nicht startbar, siehe Risiken) |
| Release: ruft CI und Audit auf und veröffentlicht nur danach; Tag-Commit muss auf `main` liegen; SBOM und Provenance (`mode=max`) als Attestations | erledigt |
| Image-Signatur (cosign) | bewusst nicht: noch kein Release, kein Abnehmer der Images (Mandat §4.7: keine Release-Infrastruktur vor stabilen Gates) |
| Dependabot-Alerts und Security Updates | eingeschaltet am 2026-11-29 (Zustimmung des Eigentümers) |
| Ruleset auf `main` | aktiv seit 2026-11-29 (ID 28330233, Zustimmung des Eigentümers): kein Löschen, kein Force-Push, Required Checks Ruff, JavaScript/Links, mypy, pytest; Admin darf umgehen. Nach dem Merge von PR #12: Docker/Sandbox und pip-audit aufnehmen |
| Private Schwachstellenmeldung | aus (Eigentümer) |

Geprüft: Socket mit `user: 0:1000` hat Modus 0660 und Gruppe 1000; die Anwendung (UID 1000) verbindet sich auch über das
read-only gemountete Volume (zwei Container ohne Docker-Socket, 2026-11-29).

### WP-08 — Recovery und weitere Härtung (erledigt)

| Finding | Maßnahme | Nachweis |
|---|---|---|
| SA-07 | Schlüsselring `OPENARTIFACT_SECRET_KEYS_PREVIOUS` (`crypto.decrypt_any`), `openartifact rekey` unter der Sperre des Datenverzeichnisses | `tests/test_maintenance.py::test_a_new_key_with_the_old_one_listed_…`, `…::test_rekey_writes_every_value_…`, `…::test_rekey_names_a_value_no_key_opens_…`, `…::test_rekey_does_not_run_beside_the_application` (Sperre aus einem zweiten Prozess) |
| SA-15 | `openartifact backup TARGET\|-` (Backup-API + `integrity_check`, `-` nach stdout) und `openartifact restore FILE` (Integrität, OpenArtifact-Schema, bekannte Revision, nur bei gestoppter App, atomar) | `…::test_a_backup_while_writes_go_on_restores_into_a_fresh_directory_…` (paralleler Schreiber, Credential lesbar, App startet), `…_to_stdout_leaves_nothing_…`, `…_no_sound_database_…` (auch leere Datei, beim Test gefundener Fehler), `…_newer_version_is_refused`, `…_does_not_run_beside_the_application` |
| SA-16 | allgemeiner MCP-Knoten: Einstellung *Read tools only* (streng: nur Tools mit `readOnlyHint: true`); Default aus | `tests/test_mcp_tool.py::test_read_only_offers_only_…`, `…::test_an_mcp_client_tool_node_with_read_tools_only_…` |
| SA-11 | keine Änderung des Run-Defaults (0 = ohne Zeitlimit) | Entscheidung E-10 |

### WP-03/04 — Runtime und Container pro Job (erledigt)

Entscheidung: [ADR-113](../architecture/adr/113-execution-runtime-with-a-container-per-job.md). Abnahme gegen echte Container
(`tests/sandbox`, 32 Tests) und ohne Docker (`tests/test_runtime*.py`, 69 Tests):

| ADR-Kriterium | Test |
|---|---|
| AC-1/2 kein `/data`, keine DB, kein Docker-Socket, keine fremden Prozesse, Signal an die App unmöglich | `test_a_job_sees_no_application_data_…`, `test_a_job_that_signals_pid_1_only_ends_itself` |
| AC-3 kein Netz ohne Freigabe; mit Freigabe nur das benannte Netz | `test_without_network_a_job_reaches_no_address_not_even_the_host`, `test_with_the_grant_a_job_joins_the_named_network_…`, `test_a_job_that_asks_for_network_is_refused_…` |
| AC-4 parallele Jobs lesen weder Secrets noch Dateien noch Prozesse des anderen | `test_two_parallel_jobs_cannot_read_each_others_…`, `test_a_job_finds_nothing_of_an_earlier_job` |
| AC-5 `setsid`-Daemon überlebt weder Ende noch Timeout noch Abbruch; mehrere Abbrüche gleichzeitig | `test_a_detached_daemon_does_not_outlive_…` (3), `test_several_jobs_cancelled_at_once_leave_no_container` |
| AC-6 verwaiste Container nach Runner-Absturz und nach Fristablauf werden entfernt | `test_the_next_runner_removes_what_a_crashed_runner_left_behind`, `test_a_container_past_its_deadline_is_removed_by_the_sweep` |
| AC-7 Speicher- und Prozessgrenze pro Job | `test_the_memory_limit_ends_a_job_and_says_so`, `test_a_fork_bomb_runs_into_the_process_limit_of_its_own_job` |
| AC-8 Workspace nur per Name, höchstens im freigegebenen Modus; Symlink nach außen löst im Job auf | `test_a_workspace_is_mounted_by_its_name_only_…`, `test_a_workspace_cannot_be_named_by_a_path` |
| AC-9 Secret nicht in der Container-Definition, Docker-Log aus | `test_a_secret_is_in_the_job_but_not_in_its_container_definition_or_the_log` |
| AC-10 kaputte oder zu große Anfrage erzeugt keinen Container | `test_a_broken_or_too_large_request_is_refused_without_a_container` |
| Ende-zu-Ende über die Engine: N-03-Kette endet am ersten Schritt; Secret maskiert; nicht gelistetes Secret fehlt | `tests/sandbox/test_engine_sandbox.py` |
| Fail closed ohne Runner | `tests/test_code_runner.py::test_the_default_runtime_is_the_sandbox_and_without_a_runner_nothing_runs` |

## Test Sessions

| Datum | WP | Befehl | Ergebnis |
|---|---|---|---|
| 2026-11-29 | WP-00 Baseline `70d8969` | `pytest -n 3` (ohne e2e) | 3329 bestanden, **7 fehlgeschlagen**, 2 übersprungen, 17 min. Vorbestehend: `test_artifact_fields::test_mcp_lists_the_fields_…`, `test_data_storage::test_every_table_is_classified_…`, `test_edge_kinds::test_no_editor_file_branches_…`, `test_navigation_modularity::test_the_shipped_sidebar_and_rail`, `test_tasks::test_create_task_returns_201_with_all_fields`, `test_web::test_no_hex_colors_outside_tokens`, `test_web::test_task_dialog_has_collapsed_card_navigation_with_delete` |
| 2026-11-29 | WP-00 | `mypy .` | 47 Fehler in 16 Testdateien (Basis), 0 in `openartifact/` |
| 2026-11-29 | WP-01 | betroffene Testdateien (security, host_guard, config, openapi, exception_handlers, http_runner, local_tools, web, sso, mcp, lifespan) | grün bis auf den vorbestehenden `test_web`-Fehler |
| 2026-11-29 | WP-03/04 | `OA_TEST_SANDBOX_IMAGE=openartifact:sandbox-test pytest -n 3` über 26 betroffene Dateien inkl. `tests/sandbox` | 603 bestanden (nach Anpassung zweier Default-Verträge) |
| 2026-11-29 | WP-03/04 | `ruff check .`, `ruff format --check .`, `mypy openartifact tests/test_runtime*.py tests/sandbox` | sauber |
| 2026-11-29 | WP-09 final | `coverage run` (`patch = subprocess`) `-m pytest -n 3` über die ganze Suite inkl. `tests/sandbox` auf `5a91818` | 3555 bestanden, 10 fehlgeschlagen (7 vorbestehend, 3 Regressionen → behoben in `0bbd6c1`, 238 bestanden), 2 übersprungen; Coverage 95 % |
| 2026-11-29 | WP-09 final | `pytest -m e2e` auf `d298a6a` (nach Merge der Integrationslinie) | 955 bestanden, 0 fehlgeschlagen (34 min) |
| 2026-11-29 | WP-09 final | CI PR #12 (Lauf 46212920942): Docker-Job | Image, Container-Smoke, `tests/sandbox` 32 bestanden, Compose-Smoke bestanden |
| 2026-11-29 | WP-09 final | CI PR #12 (Lauf 46220155834, `84fefa9`): pytest seriell mit Coverage | 3534 bestanden, 0 fehlgeschlagen, 34 übersprungen; Coverage 95 % |
| 2026-11-29 | WP-09 final | CI PR #12 (Lauf 46220155834): alle 7 Checks | bestanden (inkl. Browser-Tests und Docker/Sandbox/Compose) |
| 2026-11-29 | WP-09 final | `mypy .` | 47 Fehler, alle vorbestehend (Basis 47) |
| 2026-11-29 | WP-06 | `pytest -n 3` über 21 Dateien (logging, lifespan, exception_handlers, credentials, secrets, security, sso, operator_routes, openapi, providers, run_limits, stop_switch, execution_nodes, local_tools, code_runner, access, mcp, import_structure, secret_exposure, comments) + `tests/test_security_events.py` | 459 bestanden (nach Ergänzung des OpenAPI-Vertrags) |
| 2026-11-29 | WP-05 | `pytest -n 3` über security, sso, access, web, i18n, lifespan, app, operator_routes, openapi, comments, mcp, data_storage, sqlite_node, migrations, import_structure, navigation | 278 + 98 bestanden; 4 fehlgeschlagen = vorbestehend (`test_web` ×2, `test_data_storage`, `test_navigation_modularity`) |
| 2026-11-29 | WP-02 | `pytest -n 3` über 22 Dateien (credentials, secrets, providers, mcp, settings, access, security, migrations, sso, exposure, sqlite, …) + `tests/test_operator_routes.py` | 504 bestanden; 1 fehlgeschlagen = vorbestehender `test_data_storage`-Fehler |

## Entscheidungen

| # | Entscheidung | Begründung |
|---|---|---|
| E-1 | Basis ist `integration/core-pipeline` @ `70d8969`, nicht `main` | Mandat §3: der lokale Entwicklungsstand ist maßgeblich |
| E-2 | Verwalten von Credentials, Secrets, Providern und Einstellungen nur für den Betreiber (Umgebungs-Token oder Browser-Session); verwaltete Tokens nutzen | Mandat §4.2; Least Privilege |
| E-3 | Ein Token, das Pipelines bearbeiten darf, kann Secrets in Knoten verwenden und damit versenden. Das bleibt so und wird als Eigenschaft der Editor-Rolle dokumentiert | Ein Rechte-Niveau für Editoren (Single-User-Modell); eine Trennung würde Rollen auf Graph-Ebene verlangen |
| E-4 | SA-10: schwache Tokens werden gemeldet, nicht abgelehnt; kein IP-Rate-Limit in der App | Ablehnung bräche laufende Installationen ohne Sicherheitsgewinn bei 128-Bit-Tokens; IP-Limits hinter einem Proxy sind fehleranfällig (Proxy-Limit dokumentiert) |
| E-5 | Runtime: Container pro Job über einen Runner-Dienst (ADR-113, Option D) | einzige Option, die G2 bis G5 mit Standard-Docker-Mitteln ohne gelockerte Profile erreicht |
| E-6 | Der lokale Kindprozess bleibt als `OPENARTIFACT_CODE_RUNTIME=unsandboxed` (Entwicklung, Tests der Engine, Browser-Tests) | Bestandstests prüfen das Knotenverhalten; Grenzen prüft `tests/sandbox`; Startwarnung |
| E-7 | Tests im Open Mode setzen `allowed_hosts="testserver"` (Test-Host des Starlette-Clients) | der neue Default lehnt fremde Hosts korrekt ab; die Tests des Defaults setzen keine Liste |
| E-9 | SA-16: *Read tools only* ist standardmäßig aus | ein Default an würde bestehende Agenten mit schreibenden MCP-Tools ohne Hinweis ändern; der Schalter ist sichtbar, die Doku empfiehlt ihn. Vom Eigentümer am 2026-11-29 bestätigt (Wiedervorlage, siehe unten) |
| E-10 | SA-11: das Run-Zeitlimit bleibt Default 0 | eine Produktentscheidung des Eigentümers (lange Läufe); die Arbeit selbst ist begrenzt: Job-Timeout ≤ 600 s, Agent-Grenzen, Schrittlimit 1000. Vom Eigentümer am 2026-11-29 bestätigt (Wiedervorlage, siehe unten) |
| E-11 | Der Notstopp (`PUT /api/settings/stop`) bleibt für verwaltete Tokens erreichbar | ein Notschalter soll von Integrationen und Agenten gesetzt werden können; jede Betätigung ist ein Security-Event |
| E-12 | Ruleset auf `main`: zuerst mit den vier Checks, die `main` damals erzeugte, nach dem Merge von PR #12 um Docker/Sandbox und pip-audit auf sechs erweitert; private Schwachstellenmeldung eingeschaltet | Entscheidung des Eigentümers vom 2026-11-29; der Docker-Job hieß auf `main` vorher anders und pip-audit lief dort nur bei Abhängigkeitsänderungen, beide hätten sonst jeden PR blockiert. PR #12 hat der Eigentümer selbst gemergt (Merge-Commit `f7ac286`) |
| E-13 | Berechtigungsstufen für verwaltete Tokens (nur lesen, lesen und starten, bearbeiten) werden nicht jetzt gebaut | Entscheidung des Eigentümers vom 2026-11-29: später, falls Integrationen Tokens bekommen, denen das Bearbeiten von Pipelines nicht zugetraut wird. Heute ist jedes verwaltete Token ein Editor (E-2, E-3); die Prüfung „nur der Betreiber“ ist an einer Stelle gebündelt und lässt sich um eine Stufe erweitern |
| E-8 | Sprache: neue Sicherheitsdokumente und ADR-113 deutsch, bestehende Guides englisch fortgeschrieben | Mandat vs. Konvention des Repositorys |

**Wiedervorlage:** E-9 und E-10 hat der Eigentümer am 2026-11-29 so entschieden, soll aber bei passender Gelegenheit (vor einem Release, bei neuen Integrationen, bei Agenten mit schreibenden MCP-Tools oder sehr langen Läufen) erneut gefragt werden, ob sie noch passen. Dasselbe gilt für E-13.

## Unabhängiges Review des eigenen Diffs (2026-11-29)

Ein frischer Agent ohne Kenntnis meiner Schlussfolgerungen hat `70d8969..1ca9527` read-only geprüft. Kein Befund hoher
Schwere; die Job-Grenze und die Container-Definition hielten. Behandlung der Befunde:

| # | Befund | Behandlung |
|---|---|---|
| R-1 | Ein verwaltetes Token, das Pipelines bearbeitet, kann Secrets über Knoten versenden und Netz/Workspace-Freigaben anfordern | bekannt (E-3), Doku in `credentials.md` um Netz/Workspace und kodierte Ausgabe ergänzt; Restrisiko |
| R-2 | Runner ohne Grenze wartender Verbindungen; 256 MiB | behoben: höchstens `max_parallel + 16` Verbindungen, darüber sofortige Ablehnung; `mem_limit` 512 MiB; Test `test_beyond_its_places_and_queue_…` |
| R-3 | Verschachtelte Workspaces erlauben einen Symlink-Tausch der Bind-Quelle | behoben: überlappende Pfade und Systempfade (`/run`, `/var/run`, `/var/lib/docker`, `/etc`, …) werden beim Start abgelehnt; Test `test_overlapping_workspaces_and_system_directories_are_refused` |
| R-4 | Restore bringt widerrufene Sessions zurück; Backup-Datei mit umask-Rechten | behoben: Restore widerruft alle Sessions der Sicherung und nennt aktive Tokens; Backup und Restore mit 0600; Tests in `test_maintenance.py` |
| R-5 | Anonyme Flut verdrängt die gespeicherte Ablehnung eines bekannten Tokens | behoben: nur Ablehnungen ohne bekannten Handelnden teilen das Budget; unterdrückte werden als `events.suppressed` gezählt; Test `test_a_flood_of_anonymous_refusals_does_not_hide_…` |
| R-6 | Provider-Modelle und persönliche Einstellungen (u. a. `max_parallel_executions`) nicht nur für den Betreiber | behoben: `require_operator` und Audit-Eintrag; 6 weitere Fälle in `test_operator_routes.py`. Der Notstopp bleibt bewusst für Tokens offen (E-11) |
| R-7 | Execute Command Tool fiel ohne Limits auf `Limits()` zurück (eingeschaltet, unsandboxed) | behoben: ohne die Limits des Laufs wird abgelehnt; Test `test_the_code_tool_has_no_default_limits_to_fall_back_on` |

## Abweichungen vom Plan

- Zwei Links im ursprünglichen Audit zeigten auf `103-github-node-writes-…`; auf der Integrationslinie heißt das ADR inzwischen 104. Nur das Linkziel wurde korrigiert (sonst scheitert die Link-Prüfung der CI), der Text blieb historisch.

## Offene Risiken

| Risiko | Stand |
|---|---|
| Der Compose-Verbund (App + Runner + Docker-Socket) durfte in der Sitzung des Reviews nicht gestartet werden | erledigt: Compose-Smoke bestanden in der CI von PR #12 (Lauf 46212920942) und am 2026-11-29 vom Eigentümer lokal gestartet (Ende 0) |
| Ein Job mit Netz-Freigabe erreicht alles, was das benannte Docker-Netz erreicht | doppelte Freigabe (Betreiber + Knoten), Default aus; dokumentiert |
| Kernel-Exploit gegen die Container-Grenze | außerhalb des Bedrohungsmodells; gVisor als spätere Runtime des Runners möglich |

## Nachtrag 2026-12-02 (Karte #431): SQLite-Knoten einer Guard-Aktion

Ein `WITH`, das wie eine Sicht heißt (`v_guard_tool_calls`), las `run_node_results.detail` (Prompts, Argumente, Ergebnisse), weil SQLite die Lesezugriffe eines `WITH` wie die der gleichnamigen Sicht meldet. Behoben im
Datenbankmechanismus (Schicht aus internen Sichten mit zufälligen Namen je Verbindung, ADR-068 Nachtrag; Beschreibung in [security.md](../guides/security.md)); jede Umgehung hat einen Test (`tests/test_sqlite_shadow.py`).

## Nächste Schritte

Erledigt am 2026-11-29: PR #12 gemergt, Repository-Einstellungen gesetzt (Ruleset mit sechs Checks, Dependabot, private Schwachstellenmeldung), Live-Instanz auf den neuen Stand gebracht, Compose-Smoke lokal bestanden. Offen: Wiedervorlage von E-9, E-10 und E-13 (siehe oben).
