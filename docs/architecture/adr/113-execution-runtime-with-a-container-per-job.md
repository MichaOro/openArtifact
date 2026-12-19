# ADR-113: Eine gemeinsame Ausführungs-Runtime mit einem Container pro Job

**Status:** Accepted  
**Date:** 2026-11-29  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-023](023-safety-model-of-execution-nodes.md) (der Code läuft nicht mehr als Kind der Anwendung), [ADR-075](075-execute-command-node.md) (Execute Command läuft in der Sandbox; der Schalter bleibt)  
**Amended by:** [ADR-118](118-code-node-python-without-commands.md) (a fourth job kind, `script`, for the Code node: Python only, never a network, a workspace or a secret, a `noexec` `/job`; the hardening of the other kinds is unchanged), [ADR-116](116-external-coding-agents-through-the-runner.md), [ADR-178](178-the-sizes-a-user-sets-are-read-from-one-place.md) (the request line 32 MiB, the tail 4 MiB, code of 250,000 characters)  
**Implemented in:** `openartifact/runtime/` (`base.py`, `policy.py`, `protocol.py`, `sandbox.py`, `runner.py`, `docker_api.py`, `job_entry.py`), `engine/code_runner.py` (`LocalRuntime`, `interpret`, `execute`), `engine/executors.py`, `agents/local_tools.py`, `config.py`, `graph/nodes/code.yaml`, `graph/nodes/code_tool.yaml`, `deploy/docker-compose.yml`, `deploy/.env.example`, `Dockerfile`, `tests/test_runtime.py`, `tests/sandbox/`  
**Affected chapters:** guides [security](../../guides/security.md), [execution nodes](../../guides/execution-nodes.md), [operations](../../guides/operations.md), [configuration](../../guides/configuration.md)

Sprache: Deutsch (Vorgabe von [SECURITY_REMEDIATION_MANDATE.md](../../security/SECURITY_REMEDIATION_MANDATE.md)).

## 1. Kontext und Problemstellung

Execute Command (Kind `code`) und das Execute Command Tool eines Agenten (Kind `code_tool`) führen Shell- oder Python-Text
als Kindprozess der Anwendung aus (`engine/code_runner.py`). Rlimits, eine eigene Prozessgruppe und ein nicht auslesbarer
Elternprozess sind vorhanden; eine Sicherheitsgrenze ist es nicht. Das unabhängige Review
([SECURITY_AUDIT_REVIEW_2026-11-28.md](../../security/SECURITY_AUDIT_REVIEW_2026-11-28.md)) hat im gehärteten Container
reproduziert:

- Ein Job ohne zugewiesenes Secret schreibt ein Token in die SQLite-Datei, erhält damit API-Zugriff und liest einen gespeicherten
  Credential-Wert (N-03).
- Ein Job liest Secrets, Skript und Kontext eines parallel laufenden Jobs (N-02).
- Ein mit `setsid` abgelöster Prozess überlebt Ende, Timeout und Abbruch des Knotens; die Bereinigung findet ihn nicht (N-01).
- Ein Job beendet die Anwendung mit `SIGTERM` an PID 1 (SA-01).

Eine künftige Code Node nach dem Vorbild von n8n (Python, JavaScript) führt sicherheitlich dasselbe aus: fremd bestimmbaren
Code. Beide brauchen dieselbe Grenze.

## 2. Bedrohungsmodell

**Wer schreibt den Code?** Der Betreiber oder ein Token-Inhaber mit Editorrecht. Er ist vertrauenswürdig.

**Wodurch wird der Code trotzdem feindlich?**

1. Das Skript verarbeitet fremde Eingaben (Kontext aus HTTP-Antworten, Agent-Antworten, Kartentexten) und setzt sie unsicher ein.
2. Das Skript lädt etwas nach (`pip install`, `curl | sh`, ein Repository), oder eine nachgeladene Abhängigkeit ist kompromittiert.
3. Ein Agent reicht Modellargumente an ein Code Tool weiter; das Modell steht unter Prompt Injection.
4. Ein Editor macht einen Fehler (eine Endlosschleife, ein Daemon, ein Prozess, der nicht endet).

**Was der Angreifer dann kontrolliert:** beliebigen Code mit den Rechten des Jobs, für die Dauer des Jobs. Er kennt den
Quelltext von OpenArtifact. Er kann absichtlich versuchen, länger zu leben, fremde Jobs zu lesen, Anwendungsdaten zu erreichen
und das Netz zu benutzen.

**Was nicht im Modell ist:** ein Angreifer mit Kernel-0-Day gegen die Container-Grenze (Abschnitt 10, Restrisiko); ein
kompromittierter Betreiber; ein Angreifer, der die Anwendung selbst schon übernommen hat (dann begrenzt nur der Runner, was er
darüber hinaus erreicht: Abschnitt 8).

## 3. Sicherheitsziele

| # | Grenze | Ziel |
|---|---|---|
| G1 | Host gegenüber Container | wie bisher: non-root, keine Capabilities, `no-new-privileges`, Read-only-Root, Docker-Standard-Seccomp, kein Docker-Socket in Anwendung oder Job |
| G2 | Anwendung gegenüber Code | Kein Zugriff auf `/data`, die Datenbank, den Credential Store, App-Secrets, App-Prozesse, den Docker-Socket, interne Dienste, beliebige Host-Verzeichnisse |
| G3 | Job gegenüber Job | Kein Zugriff auf Secrets, Skript, Kontext, Umgebung, Dateien, Prozesse oder Artefakte eines anderen Jobs |
| G4 | Job gegenüber seiner Lebensdauer | Reguläres Ende, Timeout, Abbruch, Absturz von Anwendung oder Runner beenden alle Prozesse des Jobs, auch abgelöste |
| G5 | Workspace gegenüber Workspace | Ein Job sieht nur den einen freigegebenen Workspace, im freigegebenen Modus, und keinen anderen Host-Pfad |

Dazu: Secrets nur für den Job, der sie nennt, nur im Speicher und Dateisystem dieses Jobs, mit ihm verworfen, nie in Logs;
Netz standardmäßig aus; Ressourcen pro Job durch den Kernel begrenzt (cgroup), nicht pro Benutzer.

## 4. Betrachtete Alternativen

### A — Status quo: Kindprozess der Anwendung mit rlimits

Verfehlt G2, G3, G4 (reproduziert). Bleibt nur als ausdrücklich unsicherer Entwicklungsmodus (Abschnitt 6.5).

### B — Langlebiger Worker-Container, der pro Job forkt (Empfehlung des ursprünglichen Audits)

Erfüllt G2 (kein `/data`, eigener PID-Namespace gegenüber der Anwendung). Verfehlt G3 und G4: alle Jobs teilen UID, PID-
und Mount-Namespace des Workers, ein abgelöster Prozess überlebt im Worker und liest die Secrets späterer Jobs. Eigene UIDs
pro Job verlangen `CAP_SETUID` im Worker; das löst G4 nicht.

### C — Worker-Container, der pro Job eigene Namespaces anlegt (bubblewrap, nsjail)

Kann G2 bis G5 erfüllen: PID-Namespace pro Job (sein Ende beendet alle Prozesse darin), Mount-Namespace mit eigenem tmpfs,
Netz-Namespace ohne Interface, eigene UID. Voraussetzung im Container: entweder unprivilegierte User-Namespaces (vom Docker-
Standard-Seccomp und auf Ubuntu ab 24.04 zusätzlich per AppArmor gesperrt: im Review reproduziert, `unshare` gibt `EPERM`)
oder `CAP_SYS_ADMIN` für den Worker. Beides erweitert die Kernel-Angriffsfläche des Workers deutlich und ist vom Host-System
abhängig (AppArmor-Profil, gelockertes Seccomp). Ressourcenlimits pro Job brauchen eine delegierte cgroup im Container.

### D — Ein kurzlebiger Container pro Job, gestartet von einem kleinen Runner-Dienst

Jeder Job ist ein eigener Container aus einem festen Image mit fester Härtung: eigener PID-, Mount-, Netz-, IPC- und UTS-
Namespace, eigene cgroup mit Speicher-, Prozess- und CPU-Grenze, eigene zufällige UID, eigenes tmpfs, kein Netz, kein
Logging durch Docker. Das Ende des Containers beendet jeden Prozess darin, auch abgelöste (im Review und hier gemessen:
`setsid`-Daemon ist mit dem Container weg). Nur der Runner spricht mit der Docker-API; die Anwendung spricht nur mit dem Runner,
über einen Unix-Socket auf einem gemeinsamen Volume. Der Runner baut jede Container-Definition selbst aus Konstanten; eine
Anfrage wählt nur Sprache, Code, Kontext, Secrets, Limits innerhalb fester Obergrenzen, Netz ja/nein innerhalb der
Betreiber-Freigabe und einen Workspace aus der Betreiber-Liste.

### E — gVisor, Kata oder MicroVMs

Stärkste Grenze gegen Kernel-Exploits. Auf dem Zielsystem nicht verfügbar (`docker info`: nur `runc`), für Selbst-Hoster schwer
einzurichten, für das Bedrohungsmodell (Abschnitt 2) nicht erforderlich. Mit D kombinierbar: Der Runner kann später eine andere
OCI-Runtime für Job-Container setzen, ohne dass sich an Anwendung oder Protokoll etwas ändert.

## 5. Bewertung

| Kriterium | A | B | C | D | E |
|---|---|---|---|---|---|
| G2 Anwendung/Code | nein | ja | ja | ja | ja |
| G3 Job/Job | nein | nein | ja | ja | ja |
| G4 Lebensdauer | nein | nein | ja (PID-NS) | ja (Container-Ende) | ja |
| G5 Workspace | nein | teilweise | ja | ja (Bind-Mount aus Betreiber-Liste) | ja |
| Ressourcen pro Job | rlimit pro Benutzer | rlimit | nur mit cgroup-Delegation | cgroup pro Job | ja |
| Neue privilegierte Komponente | — | — | Worker mit `CAP_SYS_ADMIN` oder User-NS | Runner mit Docker-Socket | Runtime auf dem Host |
| Abhängigkeit vom Host | — | — | AppArmor/Seccomp des Hosts | Docker (ohnehin vorausgesetzt) | gVisor/Kata installiert |
| Startlatenz | ~10 ms | ~10 ms | ~20 ms | ~0,4 s (gemessen) | 0,5–2 s |
| Komplexität | gering | mittel | hoch (eigene Sandbox-Konfiguration) | mittel | hoch |
| Wartbarkeit | — | mittel | gering (sicherheitskritische Eigenkonfiguration) | gut (Standard-Docker-Optionen) | mittel |

## 6. Entscheidung

**Option D.** Eine Runtime-Abstraktion in der Anwendung, eine zentrale Policy, ein Runner-Dienst und ein Container pro Job.

### 6.1 Schichten

| Schicht | Wo | Aufgabe |
|---|---|---|
| Policy (`runtime/policy.py`) | Anwendung | `policy_for(kind, config, settings)` → `ExecutionPolicy`: Profil (Sprache), Timeout, Speicher, Prozesse, CPU, Dateigröße, offene Dateien, Output-Limit, Netz, Workspace, Secret-Namen. Hängt von Knotentyp **und** Konfiguration **und** Betreiber-Freigaben ab |
| Credential Broker | Anwendung (unverändert `SecretStore.resolve`) | löst nur die Namen der Policy auf, unmittelbar vor dem Job; maskiert das Ergebnis |
| Runtime (`runtime/base.py`, `runtime/sandbox.py`, `engine/code_runner.py`) | Anwendung | `ExecutionRuntime.run(job) -> JobOutcome`; austauschbar. `SandboxRuntime` spricht mit dem Runner, `LocalRuntime` ist der bisherige Kindprozess (er bleibt im Code-Runner, dessen Bestandstests ihn weiter prüfen) |
| Auswertung (`engine/code_runner.py`) | Anwendung | dieselbe Auswertung für jede Runtime: Exit-Code, Ergebnisprotokoll, Fehlerarten, Variablen |
| Runner (`runtime/runner.py`) | eigener Dienst | prüft die Anfrage, klemmt sie auf Obergrenzen, baut den Container, liefert Exit-Code und gekappte Ausgabe; räumt auf |
| Job-Einstieg (`runtime/job_entry.py`) | im Job-Container | liest die Job-Daten von stdin, schreibt Skript und `context.json` in das private tmpfs, setzt nur die Umgebung des Jobs, startet den Code |

Execute Command, Execute Command Tool und die künftige Code Node benutzen alle `policy_for` und `ExecutionRuntime`; sie
unterscheiden sich nur im Profil (Sprache, Defaults). Keine Knotenart hat einen eigenen Sicherheitsmechanismus.

### 6.2 Der Job-Container (vom Runner festgelegt, nie von der Anfrage)

- Image: das in der Runner-Konfiguration genannte (in Compose dasselbe wie die Anwendung); Einstieg `python -I -m openartifact.runtime.job_entry`.
- Benutzer: zufällige UID/GID aus `200000–299999` pro Job; mit einem Workspace dessen konfigurierte UID.
- `ReadonlyRootfs`, `CapDrop: ALL`, `no-new-privileges`, Init-Prozess, `IpcMode: private`, PID-, Mount-, UTS-Namespace des Containers.
- `/job`: tmpfs, Modus `0700`, Eigentümer der Job-UID, begrenzte Größe; `/tmp`: tmpfs `noexec`, begrenzt.
- cgroup: `Memory` = `MemorySwap` (kein Swap), `PidsLimit`, `NanoCpus`; Ulimits für offene Dateien, Dateigröße, CPU-Zeit, keine Core-Dumps.
- Netz: `NetworkMode: none` und `NetworkDisabled`. Mit Freigabe des Betreibers **und** Anforderung des Knotens das vom Betreiber benannte Docker-Netz, nie das der Anwendung.
- Logging: `LogConfig: none`; die Ausgabe läuft nur über die Attach-Verbindung zum Runner.
- Workspace: ein Bind-Mount nach `/workspace`, Quelle und höchster Modus aus der Runner-Konfiguration; die Anfrage nennt nur den Namen und `read`/`write`.
- Secrets und Kontext: nur über stdin, nie in der Container-Definition (sie stünde sonst in `docker inspect`).
- Labels: Job-ID, Runner-Instanz, Frist. Damit räumt der Runner auch Container auf, die er selbst nicht mehr verfolgt.

### 6.3 Protokoll Anwendung ↔ Runner

Eine Unix-Socket-Verbindung pro Job. Die Anwendung sendet eine JSON-Zeile (Größe begrenzt), der Runner antwortet mit genau einer
JSON-Zeile (Ergebnis oder Fehler). **Die Lebensdauer des Jobs hängt an der Verbindung:** Schließt die Anwendung sie (Abbruch,
Timeout, Absturz der Anwendung), entfernt der Runner den Container sofort. Eine kaputte oder zu große Anfrage wird abgelehnt,
ohne dass ein Container entsteht. Die Anwendung behandelt jede Antwort des Runners als nicht vertrauenswürdige Daten (Größen
geprüft, Typen geprüft).

### 6.4 Workspaces

| Art | Ort | Wer sieht es |
|---|---|---|
| Application Data | `/data` (Volume der Anwendung) | nur die Anwendung; kein Job |
| Temporäres Job-Verzeichnis | `/job` im Job-Container (tmpfs) | nur dieser Job; verschwindet mit ihm |
| Execution Workspace (freigegebenes Projektverzeichnis) | vom Betreiber im Runner benannt: `NAME=/host/pfad:ro` oder `:rw` (optional `:uid=N`) | nur Jobs, deren Knoten diesen Namen nennt, unter `/workspace`, höchstens im freigegebenen Modus |

Ein Knoten kann keinen Pfad nennen, nur einen Namen. Der Runner löst den Namen auf; ein unbekannter Name oder ein höherer
Modus als freigegeben wird abgelehnt. Damit können Jobs später lokale Git-Repositories bearbeiten, ohne dass ein Job oder die
Anwendung einen Host-Pfad bestimmt.

### 6.5 Ohne Runner

`OPENARTIFACT_CODE_RUNTIME=sandbox` ist der Default. Ist der Runner nicht erreichbar, schlägt der Knoten mit einer klaren
Meldung fehl (fail closed, `error_kind = unavailable`). `OPENARTIFACT_CODE_RUNTIME=unsandboxed` wählt den bisherigen
Kindprozess; die Anwendung warnt beim Start, Netz- und Workspace-Freigaben lehnt er ab. Dieser Modus ist für Entwicklung und
Tests gedacht und als bewusstes Restrisiko dokumentiert; er erfüllt keines der Ziele G2 bis G5. Die Tests der Engine und die
Browser-Tests laufen in diesem Modus, weil sie Knotenverhalten prüfen; die Grenzen prüfen die Tests in `tests/sandbox`.

## 7. Begründung

D ist die einfachste Lösung, die alle fünf Grenzen mit Standardmechanismen erreicht, die Docker im vorausgesetzten Deployment
ohnehin bereitstellt. Die sicherheitskritische Konfiguration besteht aus wenigen Docker-Optionen in einer Funktion, die sich
vollständig testen lässt, statt aus einer eigenen Namespace-Sandbox (C). Die Anwendung behält ihre Härtung ohne Lockerung.
Die Latenz von rund 0,4 s pro Job ist für Workflow-Automatisierung tragbar.

## 8. Sicherheitsgrenzen und was sie nicht leisten

- **Der Runner ist die privilegierte Komponente.** Wer ihn steuert, steuert die Docker-API und damit den Host. Deshalb: kein
  Netz (`network_mode: none`), Read-only, keine Capabilities, erreichbar nur über den Socket im Volume, das nur Anwendung und
  Runner mounten; jede Container-Definition entsteht aus Konstanten, Anfragewerte werden geklemmt oder gegen Listen geprüft.
  Eine übernommene Anwendung kann über den Runner nur weitere Jobs mit denselben Grenzen starten.
- **Ein Job mit Netz-Freigabe** erreicht, was das benannte Docker-Netz erreicht (Internet, andere Container dieses Netzes, auf
  allen Adressen lauschende Dienste des Hosts). Das ist Sache der Betreiber-Freigabe; der Default ist kein Netz.
- **Ein Job mit Schreib-Workspace** verändert diesen Workspace dauerhaft, auch für spätere Jobs. Das ist der Zweck eines
  Workspace; zwei Jobs mit demselben Workspace sind über ihn nicht voneinander isoliert.
- **Secrets im Job** kann der Job selbst ausgeben oder versenden (mit Netz). Die Maskierung erkennt nur bekannte Formen.
- **Kernel-Exploits** gegen die Container-Grenze sind nicht abgedeckt (Option E ist die Erweiterung).

## 9. Failure Modes

| Fall | Verhalten |
|---|---|
| Runner nicht erreichbar | Knoten scheitert sofort, `error_kind = unavailable`; kein Rückfall auf den Kindprozess |
| Runner stürzt während eines Jobs ab | Verbindung bricht ab, Knoten scheitert; der neu startende Runner entfernt alle Job-Container mit Label |
| Anwendung stürzt ab oder bricht ab | Runner sieht das Ende der Verbindung und entfernt den Container |
| Timeout | Runner tötet und entfernt den Container nach `timeout`; die Anwendung bricht zusätzlich nach `timeout + Reserve` ab |
| Job füllt Speicher oder Prozesse | cgroup begrenzt; OOM wird als Grund gemeldet |
| Zu viele parallele Jobs | Runner wartet auf einen freien Platz bis zum Timeout des Jobs, dann scheitert der Knoten |
| Kaputte Antwort des Runners | Knoten scheitert mit `unknown`, nichts davon wird ausgewertet |
| Image fehlt | Runner lehnt ab (er lädt nichts nach) |
| Runner verliert Jobs aus dem Blick (Neustart, Docker-Fehler) | Aufräumen beim Start und periodisch nach der Frist im Label |

## 10. Konsequenzen

- Compose bekommt einen zweiten Dienst (`runner`) mit dem Docker-Socket und ein Volume für den Socket.
- Ein nativer Start ohne Runner hat kein Execute Command, außer im ausdrücklichen unsicheren Modus; der Runner lässt sich auch
  nativ starten (`python -m openartifact.runtime.runner`), dann mit dem Docker der Maschine.
- Code im Job sieht keine Dateien der Anwendung; Skripte, die bisher `/data` oder das Home-Verzeichnis lasen, brechen. Das ist
  beabsichtigt.
- Skripte mit Netzbedarf brauchen zwei Freigaben (Betreiber und Knoten).
- Neue Sprachen der Code Node kommen als Profil dazu; das Image muss den Interpreter enthalten (heute: `sh`, `python`).

## 11. Migrationsstrategie

1. Runtime-Abstraktion und zentrale Policy; der bisherige Kindprozess wird `LocalRuntime`, das Verhalten der Knoten bleibt.
2. Runner und Job-Container; `SandboxRuntime`.
3. Execute Command und Execute Command Tool laufen über die Policy; Default `sandbox`.
4. Compose und Doku; Tests der Grenzen in der CI mit dem gebauten Image.

Gespeicherte Knoten bleiben gültig; die neuen Einstellungen (Netz, Workspace) haben sichere Defaults.

## 12. Abnahmekriterien

Jedes Kriterium ist ein Test gegen echte Job-Container (`tests/sandbox/`), der aus dem richtigen Grund scheitert:

1. Ein Job sieht weder `/data` noch die Datenbank noch den Docker-Socket.
2. Ein Job sieht keine Prozesse außerhalb seines Containers und kann die Anwendung nicht signalisieren.
3. Ein Job erreicht ohne Freigabe kein Netz (auch nicht Loopback-Dienste des Hosts oder die Anwendung).
4. Zwei gleichzeitige Jobs mit unterschiedlichen Secrets: keiner liest Umgebung, Dateien oder Prozesse des anderen.
5. Ein `setsid`-Daemon lebt nach regulärem Ende, nach Timeout und nach Abbruch nicht weiter.
6. Nach Absturz des Runners entfernt der nächste Start die verwaisten Job-Container.
7. Speicher- und Prozessgrenze wirken pro Job.
8. Ein Workspace wird nur unter seinem Namen und höchstens im freigegebenen Modus eingebunden; ein unbekannter Name, ein Pfad
   oder `..` werden abgelehnt.
9. Secrets erscheinen nicht in der Container-Definition und nicht im Log des Runners.
10. Eine fehlerhafte oder zu große Anfrage erzeugt keinen Container.

## Update (2026-12-19): Den Abbruch durch den Speicher zählt der Einstieg selbst

Abschnitt 9 verspricht: Füllt ein Job den Speicher, wird OOM als Grund gemeldet. Der Runner las dafür nur Dockers
`State.OOMKilled`, gleich nachdem `wait` zurückkam. Im CI-Lauf von PR #43 am 2026-12-19
([50449922187](https://github.com/MichaOro/openArtifact/actions/runs/50449922187), Versuch 1) endete
`tests/sandbox/test_script_jobs.py::test_the_memory_limit_ends_the_script_and_says_so` deshalb mit Exit 137 und Signal 9, ohne
Timeout, aber mit `out_of_memory=False`. Das Skript kann kein Signal senden, und der Runner tötet nur beim Timeout: Es bleibt nur
der OOM-Killer. In 122 Docker-Jobs seit 2026-11-29 war das der einzige solche Fall; derselbe Commit war im Push-Lauf und im
vollen Lauf grün.

Warum Docker es nicht wusste (in den Quellen geprüft):

- Docker setzt `OOMKilled` bei einem eigenen Ereignis von containerd, getrennt vom Ende des Containers, auf das `wait` wartet
  ([moby `daemon/monitor.go`, docker-v29.4.2](https://github.com/moby/moby/blob/docker-v29.4.2/daemon/monitor.go#L190-L208)).
- containerd liest für dieses Ereignis `memory.events` der cgroup des Containers. Ist die cgroup schon entfernt, geht es ohne
  Fehler verloren ([`internal/oom/watcher.go`, v2.4.3](https://github.com/containerd/containerd/blob/v2.4.3/internal/oom/watcher.go#L102-L151)).
  Mit dem systemd-Treiber (so auf dem CI-Runner und lokal) kann systemd die cgroup der Scope-Unit vorher entfernen; containerd
  überspringt deshalb seinen eigenen OOMKilled-Test für diesen Treiber ([containerd PR #12714](https://github.com/containerd/containerd/pull/12714),
  [Issue #8893](https://github.com/containerd/containerd/issues/8893)). Der Einstieg beendet den Container gleich nach dem Ende
  des Jobs; das Fenster ist also kurz, aber da.
- Lokal (Docker 29.9.2, containerd 2.4.2) kam Dockers Ereignis `oom` in 300 von 300 Läufen 31 bis 85 ms vor `die`; auf dem
  CI-Runner (Docker 29.4.2, containerd 2.4.3, Kernel 7.0) einmal gar nicht rechtzeitig.

Entscheidung:

- **Der Einstieg zählt mit.** Er liest vor und nach dem Prozess des Jobs `oom_kill` aus `memory.events` seiner eigenen cgroup
  (cgroup v2, der Pfad aus `/proc/self/cgroup`). Der Kernel zählt einen Kill, bevor er das Signal sendet
  ([`mm/oom_kill.c`, v7.0](https://github.com/torvalds/linux/blob/v7.0/mm/oom_kill.c#L950-L959)): Nach dem `wait` auf den Prozess
  ist dessen Kill gezählt, und die cgroup besteht, solange der Einstieg läuft. Ist die Zahl gestiegen, schreibt er die Zeile
  `OPENARTIFACT_OOM_KILLS: n` vor die Signalmarke, die die letzte Zeile bleibt.
- **Der Runner** nimmt diese Zeile wie die Signalmarke von stderr und meldet `out_of_memory`, wenn Docker es sagt **oder** der
  Einstieg gezählt hat. Die Bedeutung bleibt die von Docker: ein OOM-Kill im Container, auch eines Programms, das der Job gestartet hat.
- Ohne cgroup v2 (nichts zu lesen) zählt der Einstieg nichts, und Dockers Feld gilt allein, wie bisher.
- Die Zeile kann ein Code- oder Agent-Job auch selbst schreiben, wie schon die Signalmarke: Er teilt stderr mit dem Einstieg. Er
  ändert damit nur den Grund seines eigenen Endes (bei einem Agent-Job den Satz, warum kein Ergebnis kam); keine Grenze, kein Recht
  und kein anderer Job hängen an `out_of_memory`. Ein Skript schreibt nicht in den Kanal des Einstiegs: sein stderr geht nach stdout,
  und den Umweg über `/proc` verwehrt der Skript-Host (er öffnet nur Dateien im Arbeitsverzeichnis). Beide Marken fälschungssicher
  zu machen (etwa mit einer Kennung pro Job auf stdin) wäre eine eigene Änderung des Protokolls.
- Tests: `tests/sandbox/` prüft das Ende durch den Speicher eines Skripts, eines Codes und eines gestarteten Programms mit einem
  Docker, das `OOMKilled` nie setzt (Fixture `no_oom_flag`); mit dem alten Einstieg scheitern alle drei mit der Meldung des
  CI-Laufs. `tests/test_runtime_flow.py` prüft die Zählung, die Zeile und ihre Reihenfolge.
