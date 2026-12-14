# ADR-116: Externe Coding-Agenten über den Runner

**Status:** Accepted  
**Date:** 2026-11-30  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-113](113-execution-runtime-with-a-container-per-job.md) (zwei weitere Job-Arten: `agent` und `install`)  
**Amended by:** — (Nachträge 1 bis 4 und die Updates vom 2026-12-13 und 2026-12-14 stehen unten)  
**Implemented in:** `Dockerfile` (Ziel `agent`), `scripts/oa-git-askpass`, `openartifact/runtime/` (`protocol.py`, `policy.py`, `runner.py`, `installer.py`, `keys/claude-code.asc`), `openartifact/agents/external/` (`adapter.py`, `claude_code.py`, `opencode.py`, `job_script.py`, `service.py`), `openartifact/external_cli.py`, `openartifact/credentials/refs.py` (`git_header_values`), `config.py`, `deploy/docker-compose.yml`, `deploy/.env.example`, `deploy/README.md`, `.github/workflows/ci.yml`, `tests/test_runtime_agent.py`, `tests/test_installer.py`, `tests/test_external_*.py`, `tests/sandbox/test_agent_jobs.py`, `tests/sandbox/test_opencode_jobs.py`, `tests/test_installer_opencode.py`, `tests/test_external_opencode.py`; Nachtrag 2: `openartifact/agents/runtimes.py`, `openartifact/agents/external/management.py`, `openartifact/engine/external_runner.py`, `openartifact/api/settings.py` (`/settings/runtimes`), `openartifact/static/js/agents/runtime-card.js`, `runtime-model.js`, `openartifact/static/js/settings/runtimes-section.js`, `tests/test_agent_runtimes.py`, `tests/test_external_node.py`, `tests/test_runtimes_api.py`, `tests/e2e/test_runtimes.py`, `tests/js/runtime-model.test.mjs`  
**Affected chapters:** [deploy/README.md](../../../deploy/README.md), guide [configuration](../../guides/configuration.md)

Sprache: Deutsch, wie ADR-113. Grundlage: Karte #221 und ihre Prüfung S0 (echte Versuche gegen eine Attrappe des Modellservers, 2026-11-29).

## 1. Kontext

Ein Coding-Agent-CLI (Claude Code, später OpenCode) soll Aufträge ausführen, die Dateien eines Repositories ändern. Er liest fremden Text,
führt Befehle aus und braucht ein Modell über das Netz. Er darf nie auf dem Host oder im Container der Anwendung laufen. Heute steht
der Runner (ADR-113): ein Container pro Job, aus Konstanten gebaut, nichts von einer Anfrage wird Image, Pfad, Mount oder Option.
Dieser ADR legt fest, wie der Runner Agenten trägt, ohne diese Regel zu lockern. Heute ist das die **technische Grundlage** (kein UI,
keine Änderung der Agent-Definition, des Agent-Knotens oder der Engine); die Wahl intern/extern, Anbieter und Modell folgen.

## 2. Entscheidungen

1. **Der Runner, nicht Docker Sandboxes (`sbx`).** `sbx` braucht eine Installation und Virtualisierung auf dem Host: genau die
   Einrichtung, die vermieden werden soll. Der Runner kommt mit der Compose-Datei. Eine MicroVM isoliert stärker; `sbx` bleibt ein
   möglicher späterer, wählbarer Anbieter.
2. **Die CLI liegt nicht im Image der Anwendung, sondern in einem Werkzeug-Volume** (`agent-tools`, in Jobs unter `/tools`). Ein
   Installationsjob füllt es; Updates hängen nicht an einem neuen Anwendungs-Image.
3. **Ein Agent-Image** (`Dockerfile`, Ziel `agent`): derselbe gepinnte Python-Digest plus `git`, `ca-certificates`, `gpgv`; kein Node; nur
   der Einstieg des Jobs (`job_entry.py`), der öffentliche Schlüssel der Release-Signatur und der `GIT_ASKPASS`-Helfer
   (`/job` und `/tmp` sind `noexec`). Rund 317 MB (79 MB komprimiert); das Anwendungs-Image bleibt unverändert (rund 348 MB). Der Runner
   zieht nichts: ein Dienst der Compose-Datei (`agent-image`, `entrypoint: ["true"]`, `restart: "no"`) holt das Image und endet mit 0.
4. **Zwei neue Job-Arten**, gewählt durch ein Feld `kind` der Anfrage (`code` | `agent` | `install`), nie durch ein Image oder eine Option:
   - `agent`: das Agent-Image, das Werkzeug-Volume **nur lesend** unter `/tools`, ein **anonymes Volume je Job** unter `/workspace`
     (Modus 1777 im Image, Docker übernimmt Besitzer und Rechte; der Runner entfernt Container mit `v=1`, das Volume verschwindet mit),
     `HOME` auf dem vorhandenen tmpfs `/job`, `/tmp` als beschreibbares tmpfs (`noexec`), die bekannten Limits (Untergrenzen im Profil für den
     Speicher der CLI und ein längeres Transkript) und eine **harte Zeitgrenze** (`OPENARTIFACT_RUNNER_AGENT_TIMEOUT_MAX_SECONDS`, Standard
     1800 s: ein unerreichbarer Modellserver lässt die CLI minutenlang wiederholen).
   - `install`: dasselbe, das Werkzeug-Volume **lesend und schreibend**, kein `/workspace`. Der Code ist eine **Konstante der Anwendung**
     (`runtime/installer.py`); die Anfrage trägt nur drei Umgebungsvariablen (CLI, feste Version, `install` oder `rollback`), der Runner
     prüft sie und schickt seinen eigenen Text, nie den der Anfrage. Der Job läuft immer als dieselbe uid (außerhalb des Zufallsbereichs), damit die
     nächste Installation ersetzen kann, was die letzte schrieb.
   Die Anfrage bekommt zusätzlich einen `workspace_key` (für spätere, je Karte dauerhafte Volumes ohne neue Schnittstelle); heute hat
   jeder Agent-Job ein eigenes Volume. Ein Host-Workspace (`OPENARTIFACT_RUNNER_WORKSPACES`) ist für diese Arten nicht erlaubt.
5. **Netz nur bei doppelter Freigabe plus Angebot:** die Anfrage fragt, der Betreiber erlaubt es für Agenten
   (`OPENARTIFACT_EXTERNAL_AGENTS_NETWORK_ALLOWED`, ein eigener Schalter; der der Code-Knoten öffnet es nicht), und der Runner bietet ein
   Netz an (`OPENARTIFACT_RUNNER_AGENT_NETWORK`, nicht das der Code-Jobs). Compose legt dafür ein eigenes Netz `agents` an.
6. **Der Installer** (`runtime/installer.py`, nur Standardbibliothek): eine **feste Version** (nie ein Kanal; `stable` und `latest` zeigten in
   S0 auf verschiedene Versionen), Manifest und abgetrennte GPG-Signatur von `downloads.claude.ai`, die Signatur mit `gpgv` gegen den im
   Repository mitgelieferten Schlüssel (`runtime/keys/claude-code.asc`) und **nur** gegen den festgesetzten Fingerabdruck
   `31DDDE24DDFAB679F42D7BD2BAA929FF1A7ECACE`, danach Größe und SHA256 des Binärs gegen das signierte Manifest; Ablage in
   `/tools/claude-code/versions/<ver>`, der Zeiger `current` wird per Rename umgestellt (kein Moment ohne Zeiger), eine Sperre gegen
   parallele Installationen, die vorige Version bleibt als `previous` (Rückfall), ältere werden entfernt, `status.json` nennt Versionen,
   SHA256 und Zeit. Ein laufender Job behält seine Version: sie wird beim Start aufgelöst. Die CLI aktualisiert sich nie selbst
   (`DISABLE_AUTOUPDATER=1`, `DISABLE_UPDATES=1`, `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` in jedem Lauf).
7. **Ein kleiner Adapter, kein Plugin-System** (`agents/external/`): `CliAdapter` hat zwei Methoden, `build` (aus Prompt, Modell, Optionen
   und Geheimnissen einen Job: Programm, Auftrag, Umgebung, Netz) und `parse` (aus dem Ergebnis des Jobs ein kleines `AgentResult`).
   `ClaudeCodeAdapter` startet `claude -p` mit dem Prompt auf **stdin**, `--output-format stream-json --verbose`, `--max-turns`,
   `--dangerously-skip-permissions` (der Job ist die Sandbox: Nicht-root, Read-only-Root, ohne Capabilities) und `--bare` für nicht
   vertrauenswürdige Repositories (Vorgabe: an). **Das `result`-Ereignis entscheidet, nicht der Exit-Code.** Ein zweiter Adapter
   (OpenCode) ist ein zweites Modul mit denselben zwei Methoden.
8. **Das Programm des Jobs ist eine Konstante** (`agents/external/job_script.py`): klonen, die CLI starten, einen neuen Branch committen und
   pushen. Es liest seinen Auftrag aus `/job/context.json`.
9. **Geheimnisse bleiben in der Anwendung** (ADR-102): der Wert kommt aus den Credentials, geht nur über stdin in den Job und wird in Ausgaben
   maskiert, einschließlich der Base64-Form eines Git-Headers (`git_header_values`: `user:token` für `x-access-token`, `oauth2`, `git`; die
   Base64 des Paars enthält die des Tokens nicht).

## 3. Wer sieht welches Geheimnis

| Geheimnis | Weg in den Job | Im Job sichtbar für | Gegenmaßnahme |
|---|---|---|---|
| Modellschlüssel | stdin (nie `argv`, nie Log); das Jobprogramm setzt ihn nur in der Umgebung des CLI-Prozesses | die CLI **und alle ihre Werkzeuge**: der Agent kann ihn lesen (und mit Netz senden) | Schlüssel mit Ausgabegrenze nur für diesen Zweck; Ziel: ein Modell-Proxy, der Schlüssel gar nicht im Job (Karte #221, S4) |
| Git-Token | stdin; nur in den Prozessen **Klonen** und **Pushen**; `GIT_ASKPASS`, nie `argv`, nie in der Adresse oder in `.git/config` | nur diese Git-Prozesse, nie der Prozess der CLI | das Jobprogramm entfernt beide Werte aus seiner Umgebung und ist nicht auslesbar (`PR_SET_DUMPABLE=0`), sodass ein Kind derselben uid `/proc/<pid>/environ` nicht liest; vor dem Push wird `.git/config` gegen eine Positivliste geprüft (kein `url.*.insteadOf`, `core.fsmonitor`, `credential.*`), Hooks laufen nicht, gepusht wird an die feste Adresse |

Das Git-Token sollte auf ein Repository und auf Inhalte begrenzt sein; ein Token begrenzt Repository und Rechte, nicht Branches. Darum: ein
**neuer Branch je Lauf**, kein Mergen, nie der Basis-Branch; der Schutz des Hauptbranchs ist Sache des Repositorys.

## 4. Vier getrennte Sicherheitseigenschaften

Ein Test für eine belegt keine andere.

| # | Eigenschaft | Stand |
|---|---|---|
| 1 | Job gegen andere Agenten-Jobs | erreicht, wo Docker `enable_icc: false` durchsetzt: eigenes Netz, die Container erreichen sich nicht (S0, `tests/sandbox`) |
| 2 | Job gegen andere Anwendungscontainer | im Agenten-Netz steht sonst nichts; kein Anwendungscontainer ist darin |
| 3 | Job gegen den **Docker-Host** | **nicht erreicht** (mit dem optionalen Profil `egress` erreicht, Nachtrag 4): Dienste des Hosts bleiben über die Gateway-Adresse des Netzes erreichbar (auch `sshd`); `enable_icc: false` ändert das nicht, `--internal` auch nicht. Schließen kann es eine Firewall-Regel des Betreibers oder ein Netzfilter |
| 4 | **Ausgehende Verbindungen** des Jobs | **nicht erreicht** (mit dem optionalen Profil `egress` auf eine Liste begrenzt, Nachtrag 4): das Internet ist offen, sobald der Job Netz hat. Erst ein Netzfilter oder ein Modell-Proxy schließt es |

## 5. Einsatzbereich

Nur **vertrauenswürdige Repositories** (die eigenen des Betreibers), bis ein Netzfilter oder Modell-Proxy besteht. Ein Agent, der fremden
Text liest, kann versuchen, den Schlüssel auszugeben. Für andere Repositories gilt `--bare` (keine Hooks, MCP-Server und Plugins des
Repositories; ohne `--bare` führt `-p` sie ohne Rückfrage aus), aber auch das ersetzt den Netzschutz nicht.

**Anbieter und Bedingungen** (Primärquelle `code.claude.com/docs/en/legal-and-compliance`, gelesen am 2026-11-29): Der Zugang ist ein
**API-Key**. Die **Subscription ist als Produktfunktion nicht erlaubt**: Ein Produkt darf Claude.ai-Zugangsdaten nicht sammeln, speichern oder
weiterreichen. Ein Gateway ist von Anthropic nur für **Claude-Modelle** gestützt und muss `anthropic-beta`, `anthropic-version` und die
Anfragefelder unverändert durchreichen. Ob OpenRouter oder LiteLLM konkret laufen, ist nicht getestet.

## 6. Folgen

- Compose bringt mit: den Dienst `agent-image`, das Volume `agent-tools`, das Netz `agents` (`com.docker.network.bridge.enable_icc: "false"`)
  und die Einstellungen des Runners dafür. Auf einem Host mit erschöpftem Adresspool von Docker kann das Anlegen des Netzes scheitern.
- Befehle für den Betreiber ohne UI: `openartifact external status | install claude-code | ping claude-code --secret NAME`, im Anwendungscontainer.
- Ohne Runner sind externe Agenten aus und sagen warum (die Antwort `not reachable` des Runtime).
- Das Anwendungs-Image bekommt kein Git und keine CLI.
- Offen (nicht Teil dieses ADR): die Agent-Definition „Ausführung: Intern/Extern“ mit Anbieter und Modell, die Oberfläche, die Verdrahtung in den
  Agent-Knoten und die Engine, ein Veröffentlichungsschritt des Agent-Images in der Release-Pipeline, Netzfilter und Modell-Proxy, OpenCode,
  ein Volume je Karte mit Aufräumfrist.

## 7. Abnahme (was die Tests belegen)

`tests/sandbox/test_agent_jobs.py` gegen echte Container: ein Agent-Job schreibt nach `/workspace` als Zufalls-uid; `/tools` ist schreibgeschützt;
zwei Agent-Jobs im Agenten-Netz erreichen sich nicht; ein Ping gegen eine Attrappe des Modellservers liefert den Text mit `is_error` falsch; der
Schlüssel steht in keiner Ausgabe. Nicht belegt: ein echter Modellaufruf, GitHub mit echtem Token, OpenRouter, OpenCode.

## 8. Nachtrag: OpenCode als zweiter Agent (2026-11-30)

Quellen (offiziell, gelesen am 2026-11-30): `opencode.ai/docs/cli`, `/docs/zen`, `/docs/config`; Release `github.com/anomalyco/opencode/releases/tag/v1.19.6`
(`sst/opencode` leitet dorthin um). Alles Weitere stammt aus echten Läufen im Container (das Binär selbst, `--help`, `debug config`).

1. **Quelle und Prüfung.** Ein Release enthält ein Archiv je Plattform (`opencode-linux-x64.tar.gz`, `-arm64`), **keine Signatur und keine
   Prüfsummendatei** für die CLI (`latest-*.yml` betrifft nur die Desktop-App). Darum sind **SHA256 und Größe jedes Archivs eine Konstante des
   Installers** (`OPENCODE_PINS`, aus den Asset-Digests der Release-Seite, gegen einen echten Download geprüft). Nur eine so festgelegte Version
   ist installierbar (der Runner prüft die Bestellung, bevor er den Job startet); ein verändertes Archiv wird verworfen, bevor etwas entpackt
   wird. Das Archiv enthält genau eine Datei, `opencode` (216 MB, glibc, **kein Node/Bun nötig**); nur diese Datei wird aus dem Strom kopiert.
   Ablage, Zeiger, Sperre, Rückfall und `status.json` wie bei Claude Code (`/tools/opencode/versions/<ver>/opencode`).
   Grenze: die Prüfung ist so stark wie die Konstante im Repository; eine neue Version braucht einen Commit mit neuer Zeile.
2. **Aufruf.** `opencode run --format json -m <anbieter/modell> --auto`, der Prompt auf **stdin** (ein gepipter stdin ist die Nachricht), nie ein
   Argument. Ereignisse (`step_start`, `text`, `step_finish`, `error`) je Zeile; **sie entscheiden**, nicht der Exit-Code (Fehler: ein
   `error`-Ereignis, Exit 1). `--auto` ersetzt `--dangerously-skip-permissions` (der Job ist die Sandbox). Die Ereignisse tragen keine Version:
   das Jobprogramm ruft vorher `opencode --version` auf (ohne Schlüssel), ein kleiner neuer Schritt `version_argv` in der Bestellung.
3. **Kein Selbst-Update, kein Teilen.** `OPENCODE_DISABLE_AUTOUPDATE=1` und `{"share":"disabled","autoupdate":false}` in
   `OPENCODE_CONFIG_CONTENT`. `bare` (Vorgabe) setzt `OPENCODE_DISABLE_PROJECT_CONFIG`, `OPENCODE_PURE`, `OPENCODE_DISABLE_CLAUDE_CODE` und
   `OPENCODE_DISABLE_EXTERNAL_SKILLS`: die Konfiguration, Plugins und Skills des Repositories laufen nicht. (Die Namen stammen aus dem Binär,
   nicht aus der Dokumentation; die Wirkung von `bare` ist nicht an einem feindlichen Repository geprüft.)
4. **Schreibt nur unter `HOME`** (`.config`, `.local/share`, `.local/state`, `.cache`) und `/tmp/opencode`: `HOME=/job` (tmpfs) und ein
   `noexec`-`/tmp` genügen; läuft als Zufalls-uid ohne passwd-Eintrag, Root read-only, ohne Capabilities, `no-new-privileges`.
5. **Kostenloses Modell ohne Schlüssel und Konto**: `opencode/deepseek-v4.1-flash-free` (laut Zen-Seite: keine Aufbewahrung, kein Training; die
   Liste wechselt, `opencode models opencode` nennt die heutigen). Der echte Ping lieferte `pong` (Version 1.19.6, 1 Schritt, Kosten 0). Der
   Prompt geht an den Dienst von OpenCode; andere Anbieter (`openrouter`, `anthropic`, `openai`) brauchen einen Schlüssel, der in der Variable
   des Anbieters nur in der Umgebung der CLI steht. Ein Modellserver (`--base-url`) wird `provider.<name>.options.baseURL` (gegen eine
   Attrappe der Anthropic-API geprüft). **OpenCode fragt zusätzlich ein kleines Modell des Anbieters nach einem Titel der Sitzung** (der
   Prompt geht also auch an dieses).
6. **Nicht belegt:** ein echter Lauf mit Werkzeugen (Dateien ändern, Befehle) und das Verhalten von `--auto` bei einer verweigerten Erlaubnis
   (dafür wurde dem freien Dienst nichts außer dem Ping geschickt); ein Lauf mit Repository und Git-Token mit OpenCode; die Variante
   `-baseline` (CPU ohne AVX2) und `-musl`; die Länge sehr langer Läufe (Text aus dem abgeschnittenen Mittelteil ginge verloren, das
   Urteil bleibt im Ende des Stroms); `max_turns` (OpenCode kennt keine Grenze, die Zeitgrenze des Jobs gilt).
7. **Tests:** `tests/test_installer_opencode.py` (Prüfsumme, Größe, Zeiger, Rückfall, Archivinhalt), `tests/test_external_opencode.py` (Bau und
   Auswertung gegen echte Ausgabe in `tests/fixtures/opencode_run_json_*.jsonl`), `tests/sandbox/test_opencode_jobs.py` (echte Installation des
   festgelegten Archivs, Lauf im Agent-Job gegen eine Attrappe der Anthropic-API) und ein **Live-Test des freien Modells**, nur mit
   `OA_LIVE_OPENCODE=1` (CI hängt von keinem fremden Dienst ab).

## 9. Nachtrag 2: die Runtime gehört zur Agent-Definition (2026-11-30)

Der Betreiber hat entschieden: Claude Code und OpenCode sind aus einer Agent-Definition in einer Pipeline benutzbar und werden auf der Einstellungsseite
installiert. Es gibt keinen Weg zu Docker außer dem Runner.

1. **Die Runtime ist ein Feld der Agent-Definition.** `AgentConfig.runtime`: `internal` (Standard; alle vorhandenen Agenten bleiben, wie sie sind, keine
   Migration), `claude_code` oder `opencode`. Die Liste steht **fest im Code** (`agents/runtimes.py`, die eine Registry), nie als freie Eingabe. Ein **Knoten
   darf die Runtime und jedes externe Feld überschreiben** wie die anderen Agentenfelder (`OVERRIDABLE`, `agent.yaml` mit `inherits: agent`); es gilt, was
   die Runtime bestimmt, die am Ende gilt (`agents/resolve.py`).
2. **Externe Felder** (nur bei einer externen Runtime): `ext_provider`, `model` (freier Text, wie bisher), `ext_secret` (der NAME eines gespeicherten
   Geheimnisses, nie der Schlüssel), `ext_gateway` (Adresse eines Modellservers, geprüft wie im Adapter mit `check_url`), `repo`, `base` (Standard `main`),
   `push` (Standard ja), `git_secret`, `max_turns` (Standard 20; nur Claude Code kennt die Grenze), `bare` (Standard ja), `timeout_seconds` (Standard 900).
   Nicht gesetzt ist `null`, der Standard gilt beim Lauf. `repo`, `base` und der Prompt nehmen die Verweise von ADR-114 (`${card.x}`, `${input.x}`) und werden
   mit derselben Funktion aufgelöst wie die Prompts des internen Agenten (`agents/render.py: fill`).
3. **Anbieter je Runtime** (eine Tabelle, die Variablen sind die der Adapter): Claude Code: `anthropic` (`ANTHROPIC_API_KEY`) und das optionale Gateway;
   OpenCode: `opencode` (freie Modelle, ohne Schlüssel), `openrouter`, `anthropic`, `openai` und das optionale Gateway. Bei OpenCode ist `model` die volle
   Kennung `anbieter/name` (die Form, die der Adapter verlangt); ihr Anbieterteil muss `ext_provider` sein. **Schlüssellos** ist nur ein freies Modell des
   eigenen Anbieters (`opencode/...-free`, auch das Standardmodell). **Eigene OpenAI-kompatible Anbieter für OpenCode sind nicht Teil dieser Arbeit**
   (ungeprüft: OpenCode könnte zur Laufzeit ein Paket holen müssen). Als Bequemlichkeit bietet der Editor bei `opencode`/`openrouter` das Geheimnis des
   OpenRouter-Eintrags von OpenArtifact an, wenn das Feld leer ist.
4. **Was nicht passt, wird abgelehnt, nie ignoriert** (422 mit dem Namen des Feldes). Interne Felder, die bei einer externen Runtime leer sein müssen
   (nach dem Befund im Repository: sie gehören zur Anfrage an ein Modell von OpenArtifact und zur Werkzeugschleife): `provider_id`, `temperature`,
   `max_tokens`, `request_timeout_seconds`, `total_timeout_seconds`, `retries`, `max_iterations`, `token_budget`, `tool_result_chars`, `on_limit`,
   `answer_format`; dazu die **Werkzeug-Knoten** am Agenten (sie hängen am Knoten, nicht an der Definition: der Knoten scheitert beim Einfrieren mit dem
   Hinweis). Gelten für die interne Runtime: alle externen Felder leer. Beim **Speichern** prüft das Modell (`AgentConfig`) die Verträglichkeit, den
   Anbieter der Runtime, das Muster des Modells (die `MODEL`-Ausdrücke der Adapter), Namen von Geheimnissen, Gateway und Repository-Adresse; ein Entwurf darf
   unfertig sein. Beim **Veröffentlichen** und beim Lauf kommt dazu, was ein Lauf braucht: der Anbieter, ein Repository, wenn gepusht wird, `git_secret` für ein
   Repository (der Adapter verlangt für einen Lauf mit Repository ein Token, auch ohne Push), der Name des Modellgeheimnisses außer bei einem freien
   OpenCode-Modell. Der Knotenhinweis beim Speichern des Graphen verlangt keinen internen Anbieter mehr.
5. **Einfrieren und Versionen.** Die veröffentlichte Version enthält die neuen Felder wie die anderen; `draft_changed`, `changed` beim Veröffentlichen und die
   Liste (`AgentRead.runtime`) kennen sie. Der Schnappschuss eines Laufs hält nur Namen von Geheimnissen. Eine externe Runtime hat keinen Schalter
   „Modell und Limits“: sie ist immer wirksam (`limits_on`); der Schalter aus bedeutet die Standardwerte, also intern.
6. **Der Lauf.** `engine/executors.py::_agent` übergibt einen Knoten mit externer Runtime an `engine/external_runner.py`: Prompts, `repo` und `base`
   werden aufgelöst, der System-Prompt (wenn an) steht **vor** dem Prompt im selben Text (beide Adapter nehmen nur den Prompt auf stdin), Modell, Gateway,
   `bare`, `max_turns`, Zeitgrenze und das Git-Ziel (ein neuer Branch `openartifact/run-<Ausführung>-<Knoten>`, nie die Basis) werden zur `AgentTask`; sie geht an
   `ExternalAgents.run` über das `ExecutionRuntime` der Engine, also den Runner (kein zweiter Weg zu Docker; ohne Runner scheitert der Knoten mit `unavailable`
   und nennt `OPENARTIFACT_CODE_RUNTIME`). Modellschlüssel und Git-Token laufen durch `_with_secrets`: Antwort, Grund, Daten und Detail sind maskiert. Das
   Ergebnis: Antwort = Text der CLI; `data` = `runtime`, `model`, `cli_version`, `git` (`branch`, `commit`, `pushed`, geänderte Dateien), `usage`
   (Züge, Kosten, Tokens, soweit der Adapter sie liest), `agent_id`, `agent_version`; das Detail hält zusätzlich die Prompts wie gesendet und die Einstellungen
   (die Geheimnisse als Namen). Fehler: der Schalter `OPENARTIFACT_EXTERNAL_AGENTS_NETWORK_ALLOWED` aus ist `permission_denied` mit dem Namen der Einstellung; eine
   nicht installierte CLI ist ein Fehler mit dem Hinweis auf *Einstellungen, Persönlich, Runtimes*; ein Urteil „Fehler“ der CLI und ein Lauf ohne Urteil sind `script_failed`, die
   Zeitgrenze `timeout`, ein Runner, der nicht antwortet, `unavailable`. Ein **Probelauf** (ADR-086) führt die CLI nicht aus (er würde klonen, pushen und Tokens
   verbrauchen) und sagt, was er getan hätte. Die Vorschau („Schnelltest“) des Agent-Editors macht nie eine Modellanfrage und gilt unverändert für alle Runtimes.
7. **Installieren, aktualisieren, zurückrollen in den Einstellungen.** `GET /api/settings/runtimes` (je Runtime: installierte, vorige und **festgesetzte**
   Version aus `OPENARTIFACT_EXTERNAL_*_VERSION`, Zustand `not_installed` | `up_to_date` | `update_available`, ob eine Installation jetzt möglich ist, sonst der Grund
   mit Code `not_sandbox` | `network_off` | `runner_unreachable` | `tools_unreadable`), `POST .../{runtime}/install` (nur die festgesetzte Version, nie eine aus der Anfrage) und
   `POST .../{runtime}/rollback`. Alle drei sind **nur für den Betreiber** (`require_operator`: ein verwaltetes Token bekommt 403; getestet in `tests/test_operator_routes.py`),
   die Befehle stehen im Sicherheitsprotokoll (`settings.runtime`), und der Dienst `agents/external/management.py` ist derselbe, den `openartifact external` nutzt (Adapter,
   festgesetzte Version, Grenzen des Betreibers, Prüfung des Runners). Eine Installation läuft **einzeln** (zusätzlich zur Sperre des Installers im Volume schützt die Anwendung:
   ein zweiter Auftrag ist `409 busy`); das Ergebnis (`ok`, sicherer Text) kommt in der Antwort, und `settings.changed` mit `runtimes` aktualisiert die Seiten.
8. **Oberfläche.** Einstellungen, *Persönlich*: der dritte Reiter **Runtimes** (`#runtimes`, nur für den Betreiber: wer den Status nicht lesen darf, sieht den Reiter nicht; er war zuerst ein
   Abschnitt unter *Run limits*) mit einer Zeile je Runtime (Name mit der festgesetzten Version, Zustandsmarke, Knopf, Grund mit dem Namen der
   Einstellung unter der Zeile und als Tooltip des gesperrten Knopfes; das Ergebnis einer Installation in der Meldungsleiste der Seite). Der Knopf ist **an**, wenn die installierte Version von der festgesetzten abweicht („Installieren“ bei nichts, „Auf X aktualisieren“ bei einer anderen), **aus** („Aktuell: X“),
   wenn sie gleich sind; ein zweiter Knopf „Zurück zur vorigen Version“ erscheint, wenn es eine gibt. Im Agent-Editor heißt der Reiter **„Runtime & Limits“** (vorher „Model & Limits“):
   zuerst die Runtime, dann bei extern die Einstellungen der Karte (dieselbe Gruppe optionaler Einstellungen wie bei den anderen Karten, das Modell als `Combobox` mit Freitext und
   Vorschlägen), bei intern wie bisher; steht die CLI nicht installiert, steht oben in der Karte ein Hinweis mit Verweis auf die Einstellungen („Update verfügbar“ ist keine Warnung).
   Vorschläge für Modelle sind nur, was das Repository selbst belegt: Claude Code `sonnet`, `opus`, `haiku` (Aliasse der CLI) und `claude-sonnet-4-5` (Meldung des Adapters); OpenCode
   `opencode/deepseek-v4.1-flash-free`, `opencode/big-pickle`, `anthropic/claude-sonnet-4-5`.
9. **Nicht getan, offen.** Eigene OpenAI-kompatible Anbieter in OpenCode (siehe 3); dynamische Modelllisten (`opencode models`, die Modell-API von Anthropic); ein echter Lauf mit
   Werkzeugen, Git-Token und Push aus einer Pipeline auf dem Live-System (die Tests nutzen den Ersatz des Runners wie `tests/test_external_service.py`; echte Container gibt es nur in
   `tests/sandbox`); ein Lauf je Karte mit dauerhaftem Volume; Netzfilter und Modell-Proxy (Abschnitt 4 gilt unverändert: nur vertrauenswürdige Repositories).

## 10. Nachtrag 3: das Repository gehört zum Artefakt (2026-11-30)

Bisher stand das Repository im Agenten (`repo`, `base`, `git_secret`). Ein Agent, der auf zwei Artefakten läuft (Artefakt 1 für Repository A, Artefakt 2 für
Repository B), soll auf beiden dasselbe tun (prüfen, zusammenfassen); die **ganze Pipeline** arbeitet am Repository, das die Karte vertritt. Entscheidungen des Besitzers:

1. **Repository und Branch sind Kartenfelder beliebigen Namens** (Artefaktparameter, ADR-035; kein Name ist reserviert, `repository`, `owner`, `mco` ...). Die Einstellung des Agenten
   oder des Knotens zeigt nur darauf (`${card.NAME}`), hält eine feste Adresse oder gar keine. Der Agent kann ohne Repository laufen (Recherche) und mit einem
   Repository **nur lesend** (`push` aus); `push` an verlangt ein Repository **und** Zugangsdaten (`runtime_problems`), ein nur gelesenes öffentliches Repository braucht
   **keine** (die Prüfung „Ein Repository-Lauf braucht `git_secret`“ entfällt dafür; der Adapter verlangt ein Token nur noch für `push`). Ein Push geht wie bisher auf einen
   neuen Branch `openartifact/run-…`.
2. **Welche Kartenfelder eine Pipeline braucht, ist eine Funktion über die eingefrorene Pipeline** (`engine/needed_fields.py`): die `${card.NAME}` in den Einstellungen der
   Tabelle `NEEDS` der Knoten, **nach** dem Zusammenführen von Agent und Überschreibungen des Knotens (`snapshot["definitions"][...]["nodes"][...]["agent"]["settings"]`). Heute:
   `repo` eines Agentenknotens mit externer Runtime ist **erforderlich**, `base` **optional** (leer: `main`). Eine neue Einstellung, die ihren Wert aus der Karte nimmt (Auswahl,
   Schalter, Zahl: Karte #231), ist eine weitere Zeile der Tabelle, nichts sonst. Was jede Karte hat (`title`, `body` ...) zählt nicht. Der Wert zählt nach dem Auflösen
   verschachtelter `${card.x}` (ADR-114); ein Feld, das die Artefaktfelder nicht kennen, ist immer ein Problem (der Lauf scheiterte am Knoten).
3. **Der Start wird abgelehnt**, solange ein erforderliches Feld leer ist: `RunEngine._start` ist der eine Ort, den **jeder** Start durchläuft (REST, `/api/v1`, MCP, Regeln, Antworten auf
   Fragen); `422` mit `code: needed_fields` und `fields: [Namen]`, Text „The card has no value for repository (Knoten: Einstellung)“. Ein Probelauf klont nichts und wird nicht
   gestoppt. `GET /api/tasks/{id}/needed-fields?pipeline_id=` liefert dem Kartendialog je Feld `name`, `required`, `used_by`, `defined`, `empty` aus demselben Schnappschuss, den ein Start einfriert. Für eine Karte, die es noch nicht gibt (der Anlegen-Dialog), antwortet `GET /api/pipelines/{id}/needed-fields` ebenso, mit dem, was eine neue Karte hat (die Vorgaben der Felder).
4. **Der Wert wird einmal beim Start gelesen.** `card` des Laufs ist eine Kopie (`card_of`: sie wird während des Laufs nicht aufgefrischt), die Werte der benötigten Felder stehen zusätzlich
   in `snapshot["needed_fields"]` der Ausführung; jeder Knoten sieht dasselbe Repository, auch wenn die Karte inzwischen geändert wird. **Geändert am 2026-12-12 ([ADR-064](064-the-card-is-a-source-of-the-run.md), Nachtrag):** `card` des Laufs wird vor jedem Knoten neu gelesen, kein Feld bleibt eingefroren; der Wert des Feldes zählt beim Start des Knotens und ändert sich unter diesem Knoten nicht. Die Prüfung beim Start bleibt, `snapshot["needed_fields"]` ist nur noch eine Aufzeichnung.
5. **Das Git-Token ist das GitHub-Zugriffstoken des Besitzers** (Zugangsdaten vom Typ `github_pat`, Feld *GitHub server*, Standard `https://api.github.com`): `git_secret` ist
   eine Zugangsdaten-Einstellung (`type: credential`, `credential_types: [github_pat]`, der Agentenknoten ist Verbraucher `agent`); der Schlüssel und ein gespeicherter Name bleiben gültig.
   **Sicherheitsregel:** das Token geht **nur an den Host des GitHub-Servers dieser Zugangsdaten** (`agents/external/token_host.py`: `api.github.com` -> `github.com`, `api.NAME.ghe.com`
   -> `NAME.ghe.com`, Enterprise `https://HOST/api/v3` -> `HOST`, Port berücksichtigt). Hat die Repository-Adresse einen anderen Host, klont der Lauf **ohne** Token (ein privates Repository
   scheitert dann mit „No git token for this address: the token is only used for <host>“), ein Push dorthin wird vor dem Lauf abgelehnt. Ein Kartenfeld, das jeder ändern kann, der das Board bearbeitet, bestimmt
   also nie, wohin das Token geht. Zweite Schicht: der Auftrag trägt `token_host`, und der Askpass-Helfer des Images (`scripts/oa-git-askpass`) antwortet nur für diesen Host, auch nach einer Weiterleitung.
   Das Token bleibt nur in der Umgebung von Clone und Push, nie der CLI (unverändert).
6. **Der Agent bekommt keinen API- oder MCP-Zugriff auf GitHub.** Kommentare und Pull Requests bleiben Aufgabe des GitHub-Knotens der Pipeline.
7. **Oberfläche.** Im Kartendialog steht zwischen *Pipeline* und *Stage* der Eintrag **Benötigte Felder** (`NavGroupEntry("needed")`, dieselbe Komponente und derselbe Speicherweg wie
   *Felder*, `tasks/field-rail.js`), nur wenn die gewählte Pipeline mindestens ein Feld braucht; je Feld „(erforderlich)“ oder „(optional)“, ein fehlendes Feld des Artefakts wird benannt. Ist ein erforderliches
   Feld leer, ist *Start* `aria-disabled` (fokussierbar) und nennt den Grund im Tooltip (`attachTip`; der Server lehnt trotzdem ab). Im Agent-Editor und im Einstellungsfenster des Knotens wählt
   man für Repository und Branch **keine / ein fester Wert / aus einem Kartenfeld** (`components/card-field-choice.js`, Manifest `names: card_field`); gespeichert wird weiter ein Text (`${card.NAME}` oder der Text selbst), von Hand
   getippte Verweise bleiben gültig und lesen sich als fester Wert. *GitHub-Zugangsdaten für Git* ist eine Auswahl der `github_pat`-Zugangsdaten.
8. **Nicht getan.** Kartenfelder für weitere Einstellungen (Karte #231); die Agenten der Wächter (`guard_definitions`) zählen für die benötigten Felder nicht mit; ein Start ab einer späteren Stage verlangt
   trotzdem die Felder der ganzen Pipeline; ein echter Lauf mit einem echten Repository auf dem Live-System.


## 11. Nachtrag 4: ausgehender Verkehr über eine Positivliste, als Profil (2026-12-06)

Abschnitt 4 nannte zwei Eigenschaften als nicht erreicht: den Zugriff auf den Docker-Host (3) und die ausgehenden Verbindungen (4). Der Betreiber kann beide jetzt schließen, **wenn er das
optionale Compose-Profil `egress` einschaltet**. Der Standard bleibt, wie er war (offenes Netz `agents`, Abschnitt 5 gilt dann unverändert), damit sich für bestehende Installationen nichts ändert.

**Versuch** (eigene Testnetze, Docker 29.9.2, Squid 7.7, Claude Code 2.1.326, OpenCode 1.19.6; was in Abschnitt 4 und in den Leitfäden steht, ist daraus):

1. **`enable_icc: false` sperrt auch den Weg Job -> Proxy** im selben Netz (Zeitüberschreitung); mit `icc` an geht er. Ein **Netz je Job** geht ebenfalls (der Job und der Proxy allein in einem Netz, Jobs verschiedener Netze erreichen sich nicht).
   Gemessen: Netz anlegen 0,06 bis 0,15 s, Proxy anschließen 0,05 bis 0,07 s, trennen 0,07 s, entfernen 0,07 s, zusammen etwa 0,3 s je Job; dazu je laufendem Job ein Adressbereich aus dem Pool des Daemons (der Pool ist auf Hosts mit vielen Netzen knapp: er war im Versuch
   einmal erschöpft) und eine Schnittstelle im Proxy. Der Runner müsste Netze anlegen, den Proxy kennen, anschließen, trennen und nach einem Absturz aufräumen (`docker_api.py` hat keinen Netzaufruf).
2. **`internal: true` allein schließt den Host nicht**: auf einem internen Netz antwortete `sshd` des Hosts an der Gateway-Adresse. **`com.docker.network.bridge.gateway_mode_ipv4: isolated`** nimmt diese Adresse weg; der Job hat dann keine Route zu irgendeiner Adresse des Hosts.
3. **DNS**: in einem internen Netz löst Docker nur Containernamen auf, keine äußeren Namen. Der Job löst nichts auf und kann nichts durch DNS schleusen; der Proxy löst auf.
4. **Der Proxy sieht `CONNECT host:443`** (und bei Klartext die Anfrage), keinen Inhalt. Das genügt für eine Positivliste nach Namen.
5. **Beide CLIs** halten sich an `HTTP_PROXY`/`HTTPS_PROXY` (Modellserver über Klartext-HTTP mit beiden; HTTPS mit Claude Code, im Proxy als `CONNECT` zu sehen). OpenCode fragt zusätzlich `models.opencode.ai` und `registry.npmjs.org`; der Proxy lehnt beides ab, der Lauf gelingt trotzdem.
   **Nicht versucht:** OpenCode gegen einen HTTPS-Anbieter; andere Versionen; Werkzeuge, die der Agent selbst startet.

**Entscheidungen:**

1. **`icc` an, ein gemeinsames Netz** (`agents-egress`: `internal`, `gateway_mode_ipv4: isolated`, `enable_icc: true`) statt Netz je Job. Preis: **Eigenschaft 1 entfällt mit dem Profil**, die Jobs eines Betreibers sehen sich. Ein Netz je Job ist der Folgeschritt, der sie wieder trennt;
   er braucht den Umbau des Runners aus Punkt 1 und wurde nicht gebaut. Nicht versucht: ein Proxy hinter einem Unix-Socket mit `network_mode: none` im Job (kein Netz, kein DNS, kein Host), der einen Weiterleiter im Job bräuchte.
2. **Der Install-Job steht auf derselben Liste** (`downloads.claude.ai`, `github.com`, `release-assets.githubusercontent.com`); beide Installationen liefen im Versuch durch den Proxy. Kein eigener Schalter.
3. **Die Positivliste ist eine Datei des Betreibers** (`deploy/egress/allow.txt`, Pfad über `OPENARTIFACT_EGRESS_ALLOW_FILE`): ein Name erlaubt `CONNECT` auf Port 443 an einer öffentlichen Adresse, `name:port` jede Anfrage an diesen Port, auch an einer privaten Adresse. Das ist der **eine Eintrag für einen Modellserver auf dem Host**
   (`host.docker.internal:4000`). Ein Name ohne Port, der auf eine private oder lokale Adresse zeigt, wird abgelehnt. Eine IP-Adresse ist kein Eintrag.
4. **Der Proxy ist nur eine Adresse.** Die Proxy-Variablen setzt der Runner in den Container (`OPENARTIFACT_RUNNER_AGENT_PROXY`, nur für Agent- und Install-Jobs mit Netz), der Eintritt gibt sie weiter, das Job-Skript gibt sie jedem Prozess mit. Was den Job einsperrt, ist das interne Netz; der Runner prüft es beim Start
   und lehnt Agent-Jobs mit Netz ab, wenn ein Proxy gesetzt, das Netz aber nicht intern ist (ein Agent kann Umgebungsvariablen ignorieren, ein Netz nicht).
5. **Ein fester Bridge-Name** (`com.docker.network.bridge.name`) steht **nicht** in der ausgelieferten Datei: Compose legt ein Netz mit geänderten Optionen neu an (versucht), das hieße ein neues Netz bei jeder bestehenden Installation. Er ist ein Beispiel zum Einkopieren (`deploy/docker-compose.agents-bridge.example.yml`), mit Regeln für `INPUT` und `DOCKER-USER` im Sicherheitsleitfaden
   für Betreiber, die den Host ohne das Profil schließen wollen.

**Was offen bleibt** (Sicherheitsleitfaden 5e): ein gelistetes Ziel ist ein Ausgang; der Modellschlüssel bleibt im Job lesbar (Abhilfe: ein Schlüssel mit Budget und Ablauf, Betriebsleitfaden); der Proxy öffnet kein TLS; ein gemeinsames Netz trennt die Jobs nicht; Commits auf dem Branch des Laufs sind Sache des Repositorys.
**Abnahme:** `tests/sandbox/test_egress.py` (ein gelistetes Ziel gelingt, ein nicht gelistetes, die Gateway-Adresse des Hosts und das Internet ohne Proxy scheitern), Einheitstests des Runners, des Eintritts, des Job-Skripts, der Liste und der Compose-Datei.

## Update (2026-12-13): eigene Modellserver für beide Runtimes, OpenAI-kompatibel für OpenCode, Bearer-Token für Claude Code (Karte #663)

Der Betreiber hat einen eigenen Modellserver (LiteLLM: OpenAI-kompatibel unter `/v1/...` und im Anthropic-Format unter `/v1/messages`) und will beide Agenten damit betreiben, mit eigenen Schlüsseln (BYOK): OpenCode mit jedem
kompatiblen Anbieter, Claude Code mit jedem Anbieter, der die Anthropic-Schnittstelle spricht. Nachtrag 2, Punkt 3, hatte eigene OpenAI-kompatible Anbieter ausgeklammert („ungeprüft: OpenCode könnte zur Laufzeit ein Paket
holen müssen“). Das ist jetzt geprüft; die Anbieterliste dort bleibt die Grundlage und wird erweitert.

**Gelesen (2026-12-13):**

1. OpenCode, V1-Doku, https://opencode.ai/v1/docs/providers/ (Abschnitt „Custom provider“): `provider.<id>.npm = "@ai-sdk/openai-compatible"`, `options.baseURL`, `options.apiKey` (auch `"{env:NAME}"`), `models` (der Schlüssel ist die Modellkennung).
2. OpenCode, aktuelle Doku, https://opencode.ai/docs/providers/: dieselbe Sache in der V2-Form (`providers`, `package: "@opencode/ai/providers/openai-compatible"`, `settings.baseURL`, `env`), und https://opencode.ai/docs/migrate-v1/: „The V1 config format remains supported“,
   V2 liest die V1-Form weiter (`npm` wird `package`, `options.baseURL` wird `settings.baseURL`). Festgesetzt ist OpenCode 1.19.6 (V1, `OPENARTIFACT_EXTERNAL_OPENCODE_VERSION`); die V1-Form gilt dort und in V2.
3. Claude Code, https://docs.anthropic.com/en/docs/claude-code/llm-gateway (leitet auf https://code.claude.com/docs/en/llm-gateway) und die Seiten `llm-gateway-connect` und `llm-gateway-protocol` unter https://code.claude.com/docs/en/: `ANTHROPIC_BASE_URL` zeigt auf das Gateway, das Format ist
   Anthropic Messages (`/v1/messages`); **das Gateway entscheidet, wo der Schlüssel ankommt**: `ANTHROPIC_AUTH_TOKEN` geht als `Authorization: Bearer`, `ANTHROPIC_API_KEY` als `x-api-key`; „A credential in the wrong variable reaches the gateway in a header it doesn’t read, and the request fails with 401“.
   Ein Gateway braucht also, je nach Produkt, die eine oder die andere Form; deshalb bleibt eine Wahl nötig. Außerdem: Anthropic „doesn’t support routing Claude Code to non-Claude models through any gateway“, und Gateway-Aliasse als Modellname sind zulässig.

**Versuche** (Stand-Ins auf dem Rechner, kein Docker, leeres Home je Lauf; OpenCode 1.18.35 des Entwicklungsrechners und die festgesetzte Version 1.19.6 (das Archiv hat den SHA256 des Pins im Installer), Claude Code 2.1.346 des Entwicklungsrechners, nicht die festgesetzte 2.1.326; ein Lauf gegen ein echtes LiteLLM steht aus):

1. **OpenCode mit der V1-Form in `OPENCODE_CONFIG_CONTENT`** gegen eine Attrappe eines OpenAI-kompatiblen Servers: der Lauf gelingt. Die Anfrage ist `POST /v1/chat/completions` mit `Authorization: Bearer <Wert der Variable>`, `model` ist der Schlüssel aus `models`, auch mit `/` (`ai-hub/deepseek-v4-flash-sovereign`:
   OpenCode teilt `anbieter/modell` am ersten `/`), und die zehn Werkzeuge (`bash`, `edit`, `glob`, ...) werden mitgesendet. Die Ersetzung `{env:NAME}` gilt auch in `OPENCODE_CONFIG_CONTENT`. Der Schlüssel steht weder im Protokoll noch in der Datenbank von OpenCode.
2. **Es wird kein Paket geholt.** Mit leerem Cache und einem toten Proxy (`HTTPS_PROXY` auf einen geschlossenen Port) lief derselbe Auftrag, auch der, den der Adapter baut, mit 1.18.35 und mit 1.19.6: im Cache liegt nur `bin`. `@ai-sdk/openai-compatible` ist in der CLI enthalten. Das Agent-Image und das Werkzeug-Volume bleiben, wie sie sind;
   die Installation von Paketen zur Laufzeit gibt es dafür nicht. (Ein Plug-in von außen bleibt, wie bisher, durch `OPENCODE_PURE=1` ausgeschlossen.)
3. **Claude Code mit `-p --bare` und `ANTHROPIC_BASE_URL`** gegen eine Attrappe: mit `ANTHROPIC_AUTH_TOKEN` kommt ein Header `Authorization`, mit `ANTHROPIC_API_KEY` ein Header `x-api-key`; `--bare` lässt beide zu (die Doku nennt dafür nur `ANTHROPIC_API_KEY`). `--model ai-hub/deepseek-v4-flash-sovereign` geht
   unverändert in die Anfrage (die CLI meldet auf stderr „unrecognized_model“, ein Hinweis und kein Fehler).

**Entscheidungen:**

1. **OpenCode bekommt den Anbieter `openai-compatible`** („OpenAI-compatible“). Er braucht `ext_gateway` (die Basisadresse der OpenAI-Schnittstelle, wie die SDK sie verlangt, meist mit `/v1`: `http://litellm:4000/v1`; sie wird nicht ergänzt), `model` und `ext_secret`. `model` ist **der Name des Modells am
   Gateway**, freier Text, darf `/` enthalten und trägt **keine** Vorsilbe `openai-compatible/` (für diesen Anbieter gilt die Regel „das Modell beginnt mit `anbieter/`“ nicht; ein eigenes Muster ersetzt `MODEL`). Der Adapter ergänzt in der Config, die der Job schon in `OPENCODE_CONFIG_CONTENT` übergibt, einen Anbieter
   mit der festen Kennung `custom-gateway`: `npm` = `@ai-sdk/openai-compatible` (eine Konstante, nichts davon kommt aus einer Eingabe), `options.baseURL` = das Gateway (`check_url`), `options.apiKey` = `{env:OPENARTIFACT_GATEWAY_KEY}`, `models` = ein Eintrag mit dem Namen; der Aufruf ist `-m custom-gateway/<name>`.
   **Der Schlüssel steht nie in der Config und nie in den Argumenten**, nur der Name der Variable; der Wert geht wie bisher als `AGENT_MODEL_KEY` in den Job und vom Job-Skript allein in die Umgebung der CLI, unter `OPENARTIFACT_GATEWAY_KEY`. Die festen Anbieter (`opencode`, `openrouter`, `anthropic`, `openai`) bleiben unverändert, auch ihr Gateway
   (`options.baseURL` des Anbieters des Modells).
2. **Claude Code bekommt den Anbieter `anthropic-bearer`** („Anthropic interface, bearer token“): derselbe Adapter, der Schlüssel geht in `ANTHROPIC_AUTH_TOKEN` statt in `ANTHROPIC_API_KEY`. Er braucht `ext_gateway`: gegen die Anthropic-API selbst ist ein Bearer-Token der falsche Weg. `anthropic` bleibt `ANTHROPIC_API_KEY` (`x-api-key`)
   und nimmt weiter ein Gateway. Die Form des Schlüssels ist damit eine Wahl des Anbieters; kein neues Feld, keine Migration. Das Modell bleibt freier Text (das Muster erlaubt `/`).
3. **Prüfung.** Beim Speichern: das Gateway ist eine einfache Adresse ohne Zugangsdaten, das Geheimnis ein NAME, das Modell passt zum Muster seines Anbieters. Beim Veröffentlichen und beim Lauf zusätzlich: **beide neuen Anbieter brauchen ein Gateway**, `openai-compatible` auch ein Modell; die Gründe stehen in klaren Worten (Englisch und Deutsch in der
   Oberfläche). Der Probelauf nennt Gateway und Modell, nie ein Geheimnis.
4. **Modelle hinter einer OpenAI-Schnittstelle erreicht Claude Code nur über ein übersetzendes Gateway** (LiteLLM macht aus `/v1/messages` einen Aufruf des Modells). Anthropic unterstützt das für Nicht-Claude-Modelle ausdrücklich nicht; das Handbuch sagt es so. OpenCode spricht die OpenAI-Schnittstelle selbst.

**Nicht getan:** die V2-Form der Config; ein Anhängen von `/v1`; eigene Kopfzeilen (`options.headers`, `ANTHROPIC_CUSTOM_HEADERS`); Kontextgrenzen je Modell (`limit`); mehr als ein Modell je Anbieter; `/v1/responses` (`@ai-sdk/openai`); Modellsuche über das Gateway (`/v1/models`);
ein Lauf gegen ein echtes LiteLLM (der Koordinator prüft ihn nach dem Zusammenführen live).
**Abnahme:** `tests/test_external_opencode.py` (Config, Schlüssel nur als Verweis), `tests/test_external_adapter.py` (Claude Code, beide Schlüsselformen), `tests/test_agent_runtimes.py` (Prüfung, Katalog), `tests/test_external_node.py` (Probelauf, Lauf), `tests/js/runtime-model.test.mjs` (Regel des Editors),
`tests/test_handbook_examples_agent_tools.py` und die Seite `agents-external-gateway` des Handbuchs.

## Update (2026-12-14): keine Zuggrenze ohne Vorgabe des Autors

Nachtrag 2, Punkt 5, nannte für `max_turns` den Standard 20. Das gilt nicht mehr: ein leeres `max_turns` heißt **keine Grenze**, und Claude Code
startet ohne `--max-turns` (die CLI kennt ohne das Flag keine Grenze). Ein Lauf endete nach 21 Zügen mit `error_max_turns`, obwohl niemand eine Grenze
gesetzt hatte; eine unsichtbare Vorgabe bevormundet. Wer eine Grenze will, setzt sie selbst (weiter 1 bis 200, gespeicherte Werte gelten unverändert,
keine Migration); vor einem endlosen Lauf schützt die Zeitgrenze des Jobs (`timeout_seconds`, leer: 900 Sekunden, höchstens 3600), nicht eine Zuggrenze.
`DEFAULT_MAX_TURNS` entfällt, `AgentTask.max_turns` ist `None`. Erreicht ein Lauf eine gesetzte Grenze, nennt die Meldung sie („reached its limit of N turns“).
OpenCode ist unberührt. Der Text oben bleibt als Geschichte stehen.
