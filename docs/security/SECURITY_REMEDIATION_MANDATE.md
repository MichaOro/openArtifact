# SECURITY REMEDIATION MANDATE
## OpenArtifact – Comprehensive Security Remediation & Architecture Improvement

**Repository:** MichaOro/openArtifact  
**Language:** Deutsch für Kommunikation, Dokumentation, ADRs und Abschlussberichte  
**Arbeitsmodus:** Autonomous Engineering – Goal Driven  
**Ziel:** Nachweislich sichererer, stabilerer und wartbarer Repository-Zustand mit abschließendem Pull Request.

---

# 1. Mission

Du erhältst den Auftrag, die Sicherheitsprobleme, Architekturdefizite und technischen Schwächen aus zwei bestehenden unabhängigen Security-Berichten systematisch zu beheben.

Die maßgeblichen Dokumente befinden sich im Repository:

1. `docs/security/SECURITY_AUDIT_2026-11-28.md`
2. `docs/security/SECURITY_AUDIT_REVIEW_2026-11-28.md`

Der erste Bericht enthält den ursprünglichen Security Audit.

Der zweite Bericht ist ein unabhängiges Red-Team-Review, das die Aussagen des ersten Audits hinterfragt, selbst überprüft und zusätzliche Schwachstellen identifiziert hat.

**Beide Dokumente bilden gemeinsam die Ausgangsbasis dieses Auftrags.**

Deine Aufgabe ist ausdrücklich nicht, lediglich die Empfehlungen der Berichte abzuarbeiten.

Du musst die Findings, ihre Ursachen, die vorgeschlagenen Maßnahmen und die zugrunde liegende Architektur selbstständig hinterfragen.

Du bist verantwortlich dafür, OpenArtifact in einen technisch sauberen, sicheren, getesteten und nachvollziehbar verbesserten Zustand zu bringen.

Das Ziel ist erst erreicht, wenn die relevanten Sicherheitsziele durch Implementierung und technische Evidenz nachgewiesen sind.

Ein fertig geschriebener Plan, eine Dokumentationsänderung oder eine hohe Test-Coverage allein gelten nicht als Erfüllung des Auftrags.

---

# 2. Grundprinzip: Challenge the Goal

Du arbeitest nach dem Prinzip:

**Challenge → Analyze → Design → Decompose → Implement → Test → Verify → Challenge Again**

Behandle jedes Sicherheitsziel als überprüfbare Anforderung.

Hinterfrage kontinuierlich:

- Ist das identifizierte Problem tatsächlich behoben?
- Ist nur das Symptom oder auch die Ursache beseitigt?
- Entsteht durch die Lösung eine neue Angriffsfläche?
- Ist die Sicherheitsgrenze tatsächlich wirksam oder nur konzeptionell vorhanden?
- Sind alle relevanten Fehler- und Angriffswege berücksichtigt?
- Funktioniert die Lösung auch bei parallelen Ausführungen?
- Funktioniert sie bei Timeouts, Abbrüchen und Prozessabstürzen?
- Sind die Berechtigungen minimal?
- Ist die Lösung mit der bestehenden Architektur vereinbar?
- Ist sie langfristig wartbar?
- Ist die Lösung ausreichend getestet?
- Gibt es noch offene Findings, die das Gesamtziel verhindern?

Akzeptiere keine eigene Implementierung ungeprüft.

Du musst deine eigenen Lösungen mit derselben kritischen Haltung untersuchen, mit der du die ursprünglichen Audits geprüft hast.

**Du darfst den Auftrag nicht vorzeitig als abgeschlossen erklären, nur weil alle ursprünglich geplanten Work Packages implementiert wurden.**

---

# 3. Repository- und Branch-Grundlage

Vor Beginn der Arbeit musst du den tatsächlichen Entwicklungsstand ermitteln.

Prüfe:

- aktuellen Branch,
- aktuellen HEAD-Commit,
- Working Tree,
- lokale Branches,
- Remote-Branches,
- Commit-Abstände,
- vorhandene uncommitted Änderungen,
- vorhandene offene Work Packages und ADRs.

Wichtig:

Die Security-Berichte wurden auf Commit `a7ad995d8e387a72362f21874b4435819fafc556` erstellt.

Der darin genannte Remote-`main`-Stand war `0a5a9a8`.

Dieser Stand kann inzwischen veraltet sein. Der Auftraggeber arbeitet lokal mit einem deutlich weiterentwickelten Repository-Stand, der mehr als 100 Commits vor dem Remote-Stand liegen kann.

**Der tatsächlich aktuelle lokale Entwicklungsstand ist die maßgebliche Arbeitsgrundlage.**

Verwende nicht automatisch `origin/main` als Grundlage.

Führe keinen Reset, Rebase, Checkout oder Branch-Wechsel durch, der vorhandene Entwicklungsarbeit gefährdet.

Untersuche die Änderungen zwischen dem Audit-Commit und dem aktuellen HEAD.

Bewerte für jedes Finding:

- weiterhin vorhanden,
- bereits behoben,
- teilweise behoben,
- durch neue Implementierungen verändert,
- durch neue Implementierungen verschärft,
- nicht mehr relevant,
- erneut eingeführt.

Eine bereits implementierte Lösung darf nicht noch einmal parallel gebaut werden.

Falls ein Finding bereits vollständig behoben ist, musst du dies anhand des aktuellen Codes und geeigneter Tests belegen.

Falls die bestehende Implementierung zwar funktioniert, aber die Sicherheitsziele nicht vollständig erfüllt, musst du die verbleibenden Defizite beheben.

---

# 4. Verbindliche Sicherheitsziele

Die folgenden Ziele bilden den übergeordneten Scope.

## 4.1 Execution Security und Sandbox

Dies ist das wichtigste Architekturthema dieses Auftrags.

OpenArtifact besitzt eine Execution Node für Shell- und Systembefehle.

Zusätzlich soll eine Code Node nach dem Vorbild von n8n möglich sein, über die Python-, JavaScript- oder vergleichbarer Custom Code ausgeführt werden kann.

Beide Node-Typen müssen langfristig eine gemeinsame, sichere Execution-Infrastruktur verwenden.

Die heutige Execution Node ist als WIP-Implementierung zu betrachten. Sie muss nicht zwangsläufig vollständig ersetzt werden, aber ihre Ausführung muss hinter eine geeignete, austauschbare Runtime-Abstraktion gebracht werden.

### Verbindliche Sicherheitsziele

Die folgenden Sicherheitsgrenzen müssen unabhängig voneinander gewährleistet werden:

1. Host gegenüber Container.
2. Anwendung gegenüber ausgeführtem Code.
3. Job gegenüber Job.
4. Job gegenüber seiner eigenen Lebensdauer.
5. Workspace gegenüber Workspace.

Eine Docker-Container-Isolation allein ist kein Nachweis für die Isolation einzelner Jobs.

### Anwendung gegenüber Code

Ein ausgeführter Code-Prozess darf ohne explizite Freigabe:

- nicht auf `/data` zugreifen,
- nicht auf die SQLite-Datenbank zugreifen,
- keine Credentials aus dem Credential Store auslesen,
- keine Anwendungs-Secrets oder internen Umgebungsvariablen auslesen,
- keine internen Anwendungsprozesse signalisieren,
- nicht auf den Docker-Socket zugreifen,
- keine internen Dienste erreichen,
- nicht auf beliebige Host-Verzeichnisse zugreifen.

### Job gegenüber Job

Parallele Ausführungen müssen vollständig voneinander isoliert sein.

Ein Job darf insbesondere nicht auf Folgendes eines anderen Jobs zugreifen:

- Secrets,
- Skripte,
- Kontextdaten,
- Umgebungsvariablen,
- temporäre Dateien,
- Prozessinformationen,
- Arbeitsverzeichnisse,
- Ausführungsartefakte.

Eine gemeinsame UID und ein gemeinsames Arbeitsverzeichnis für alle Jobs sind keine ausreichende Isolation.

### Job gegenüber Lebensdauer

Timeout, Cancellation und reguläres Ende müssen den vollständigen Prozessbaum eines Jobs beenden.

Dies gilt auch für:

- `setsid`,
- neue Prozessgruppen,
- Daemon-Prozesse,
- Grandchild-Prozesse,
- abgelöste Hintergrundprozesse,
- Prozesse, die nach dem Ende des ursprünglichen Nodes weiterlaufen.

Ein Prozess darf keine späteren Jobs überleben und deren Daten oder Secrets lesen können.

### Runtime-Architektur

Untersuche und vergleiche geeignete Architekturen.

Mögliche Ansätze sind:

- kurzlebiger Container pro Job,
- Worker mit eigener Namespace-Isolation pro Job,
- zusätzliche Isolation mit seccomp oder AppArmor,
- andere geeignete Runtime-Mechanismen.

Bewerte die Lösungen anhand:

- Sicherheitswirkung,
- Komplexität,
- Ressourcenverbrauch,
- Startup-Latenz,
- Parallelität,
- Fehlerbehandlung,
- Deployment,
- Wartbarkeit,
- Erweiterbarkeit.

Übernimm die Worker-Architektur aus dem ursprünglichen Audit nicht ungeprüft.

Das unabhängige Review hat ausdrücklich gezeigt, dass ein langlebiger Worker mit gemeinsamem UID- und Prozesskontext die Isolation zwischen Jobs nicht gewährleistet.

Eine gemeinsame Runtime für Execution Node und Code Node ist das Ziel.

Die Ausführungsumgebung muss jedoch pro Job eine wirksame Sicherheitsgrenze herstellen.

### Secrets

Der Credential Broker bleibt grundsätzlich innerhalb der Anwendung.

Der Worker erhält ausschließlich die explizit für den jeweiligen Job freigegebenen Secrets.

Der Worker darf niemals direkten Zugriff auf den Credential Store oder dessen Verschlüsselungsschlüssel besitzen.

Secrets müssen:

- jobbezogen zugewiesen werden,
- nur für die notwendige Dauer verfügbar sein,
- nicht in Logs oder unmaskierten Outputs erscheinen,
- nach Ende des Jobs verworfen werden,
- für andere Jobs nicht lesbar sein.

### Workspace

Entwickle ein explizites Workspace-Konzept.

Unterscheide zwischen:

- Application Data,
- Execution Workspace,
- temporärem Job-Verzeichnis,
- optional freigegebenen Projektverzeichnissen.

OpenArtifact muss langfristig auch lokale Git-Repositories außerhalb des eigenen Datenverzeichnisses bearbeiten können.

Diese Möglichkeit darf nicht durch unkontrollierte Mounts umgesetzt werden.

Workspace-Zugriff muss explizit, begrenzt und nachvollziehbar freigegeben werden.

Berücksichtige Read-only- und Read-write-Berechtigungen.

### Execution Policy

Entwickle eine zentrale Policy für die Ausführung.

Sie muss mindestens folgende Aspekte berücksichtigen:

- Node-Typ,
- ausführbare Runtime,
- Workspace,
- Read-only / Read-write,
- Netzwerkzugriff,
- freigegebene Secrets,
- Timeout,
- CPU-Limits,
- Memory-Limits,
- Prozesslimits,
- Output-Limits.

Die Policy darf nicht allein vom Node-Typ abhängen.

Sie muss auch die tatsächliche Berechtigung und Konfiguration des jeweiligen Jobs berücksichtigen.

---

## 4.2 Credential- und Token-Sicherheit

Behebe die Findings zu verwalteten API-Tokens und Credential-Verwaltung.

Insbesondere:

- Ein normales verwaltetes API-Token darf nicht automatisch uneingeschränkte Administratorrechte besitzen.
- Credential-Erstellung, Änderung, Rotation, Aktivierung, Deaktivierung und Löschung müssen angemessen autorisiert werden.
- Änderungen an Credential-Adressen müssen hinsichtlich der gespeicherten Werte sicher behandelt werden.
- Ein Token darf keine fremden Credentials unautorisiert verwalten.
- Credential-Aktionen müssen einem Actor zugeordnet werden können.
- Die Credential-Historie darf keine Secrets enthalten.

Berücksichtige die Findings SA-02, N-03 und N-04.

Prüfe auch, ob bereits implementierte Berechtigungsmodelle auf dem aktuellen Branch diese Ziele vollständig erfüllen.

---

## 4.3 Open Mode und Host Security

Behebe den DNS-Rebinding-Befund SA-04.

Open Mode darf nicht über manipulierte Host- oder Origin-Header missbraucht werden können.

Die Default-Konfiguration muss sicher sein.

Prüfe insbesondere:

- `ALLOWED_HOSTS`,
- Loopback-Hosts,
- Host-Header,
- Origin-Header,
- DNS-Rebinding,
- Portvarianten,
- IPv4 und IPv6,
- Proxy-Verhalten.

Die Tests müssen den ursprünglichen reproduzierten Angriffsfall abdecken.

---

## 4.4 Prozess- und Container-Härtung

Behebe die Findings rund um:

- verwaiste Prozesse,
- Zombies,
- fehlende Init-Prozesse,
- Prozesskontrolle,
- temporäre Dateisysteme,
- `/tmp`,
- `noexec`,
- Container-Signale,
- Ressourcenlimits.

Berücksichtige SA-11, SA-13 und N-01.

Die Prozessbereinigung muss auch dann funktionieren, wenn ein Job versucht, seine Prozessgruppe zu verlassen.

Ein `init: true` kann eine sinnvolle zusätzliche Maßnahme sein, ersetzt aber keine Job-Isolation.

---

## 4.5 API- und Web-Security

Prüfe und behebe die Findings:

- SA-03 Session Management,
- SA-08 Security Headers,
- SA-09 API Contract,
- SA-10 Rate Limiting,
- SA-12 SSRF,
- SA-17 OIDC Claims.

Ergänze bei Bedarf weitere Findings aus der eigenen Untersuchung.

Achte darauf, keine unnötige Komplexität einzuführen.

Nicht jede theoretische Verbesserung ist automatisch erforderlich.

Die Sicherheitswirkung muss zum tatsächlichen Bedrohungsmodell passen.

---

## 4.6 Security Logging und Audit Trail

Behebe SA-05 in einem angemessenen Umfang.

Security-relevante Vorgänge müssen nachvollziehbar sein.

Dazu gehören insbesondere:

- Login und fehlgeschlagene Logins,
- Token-Erstellung und Token-Widerruf,
- Credential-Erstellung und Änderungen,
- Credential-Löschung,
- administrative Konfigurationsänderungen,
- sicherheitsrelevante Execution-Ereignisse.

Secrets, Tokens und sensible Credential-Werte dürfen nicht in den Events landen.

Der Actor muss nachvollziehbar sein, sofern das verwendete Authentifizierungsmodell eine solche Identität bereitstellt.

Berücksichtige, dass ein Audit Trail, der ausschließlich in einer Datenbank liegt, durch einen Prozess mit direktem Datenbankzugriff manipuliert werden kann.

Die Vertrauensgrenze muss dokumentiert werden.

---

## 4.7 Supply Chain und CI/CD

Prüfe und verbessere SA-06.

Ziel ist ein reproduzierbarer und kontrollierter Build- und Release-Prozess.

Berücksichtige:

- Dependency Pinning,
- Lockfile-Integrität,
- `pip-audit`,
- Dependabot,
- GitHub Actions,
- SHA-Pinning,
- CI-Gates,
- Docker Build,
- Docker Smoke Tests,
- Branch Protection bzw. Repository Rulesets,
- SBOM,
- Image-Signaturen,
- Provenance.

Berücksichtige den tatsächlichen Entwicklungs- und Release-Status des Projekts.

Baue keine unverhältnismäßig komplexe Release-Infrastruktur, bevor die grundlegenden CI- und Security-Gates stabil sind.

Ein grüner CI-Lauf muss tatsächlich die für den aktuellen Branch relevanten Prüfungen umfassen.

---

## 4.8 Backup, Recovery und weitere Findings

Prüfe außerdem:

- SA-07 Key Rotation,
- SA-14 Dokumentationsabweichungen,
- SA-15 Backup und Restore,
- SA-16 Agent- und MCP-Sicherheit,
- N-05 HTTP-Pfadparameter.

Alle Findings müssen gegen den aktuellen Repository-Stand geprüft werden.

Bereits gelöste Findings müssen nicht erneut implementiert werden.

Nicht verifizierte Findings dürfen nicht ohne weitere Untersuchung als behoben markiert werden.

---

# 5. Eigenständige technische Prüfung

Bevor du Maßnahmen implementierst, musst du beide Berichte vollständig lesen.

Erstelle eine interne Finding-Matrix.

Sie muss mindestens enthalten:

- Finding-ID,
- Beschreibung,
- betroffene Komponente,
- ursprüngliche Evidenz,
- aktueller Status,
- aktuelle Code-Referenz,
- Sicherheitswirkung,
- notwendige Maßnahme,
- Abnahmekriterien,
- Abhängigkeiten.

Berücksichtige alle Findings aus beiden Berichten:

- SA-01 bis SA-17,
- N-01 bis N-05,
- zusätzliche Erkenntnisse aus der eigenen Prüfung.

Die Finding-Matrix ist deine Arbeitsgrundlage für die Work Packages.

Übernimm keine alten Zeilennummern ungeprüft.

Verwende die tatsächlichen aktuellen Codepfade.

---

# 6. Architekturarbeit und ADRs

Bei größeren Architekturentscheidungen musst du zuerst die Zielarchitektur erarbeiten.

Insbesondere für die gemeinsame Execution Runtime ist eine Architekturentscheidung erforderlich.

Erstelle ein ADR, bevor du eine größere Implementierung beginnst.

Das ADR muss mindestens enthalten:

1. Kontext und Problemstellung.
2. Bedrohungsmodell.
3. Sicherheitsziele.
4. Betrachtete Alternativen.
5. Bewertung der Alternativen.
6. Gewählte Architektur.
7. Begründung.
8. Sicherheitsgrenzen.
9. Failure Modes.
10. Konsequenzen.
11. Migrationsstrategie.
12. Abnahmekriterien.

Prüfe bestehende ADR-Konventionen und verwende die nächste freie ADR-Nummer.

Überschreibe keine bestehenden Architekturentscheidungen.

Ein ADR ist kein Ersatz für die Implementierung.

---

# 7. Work-Package-basierte Umsetzung

Die Umsetzung muss in klar abgegrenzte Work Packages zerlegt werden.

Du darfst nicht versuchen, sämtliche Findings in einem einzigen großen Implementierungsschritt zu beheben.

Erstelle zunächst eine Roadmap mit:

- WP-ID,
- Titel,
- Ziel,
- betroffene Findings,
- betroffene Komponenten,
- technische Maßnahmen,
- Abhängigkeiten,
- Risiken,
- Tests,
- Abnahmekriterien,
- geschätzter Komplexität.

Berücksichtige insbesondere:

- Sicherheitswirkung,
- Abhängigkeiten,
- Architekturentscheidungen,
- Impact versus Effort,
- Regressionsrisiko.

Die Work Packages sollen unabhängig überprüfbare Ergebnisse liefern.

### Erwartete Struktur

Die konkrete Einteilung ist von dir zu entwickeln.

Als Orientierung:

- WP-01: Sofortige Sicherheitskorrekturen und sichere Defaults.
- WP-02: Credential- und Token-Autorisierung.
- WP-03: Execution Runtime und Sandbox-Architektur.
- WP-04: Job-Isolation und Prozess-Lifecycle.
- WP-05: Gemeinsame Runtime für Execution Node und Code Node.
- WP-06: API-, Session- und Web-Security.
- WP-07: Security Logging und Auditability.
- WP-08: Supply Chain und CI/CD.
- WP-09: Backup, Recovery und weitere Härtung.
- WP-10: Dokumentation, Integration und abschließender Security Audit.

Diese Liste ist nicht verbindlich.

Fasse Work Packages zusammen oder teile sie auf, wenn dies technisch sinnvoller ist.

---

# 8. Ausführungszyklus für jedes Work Package

Jedes WP muss einen vollständigen Engineering-Zyklus durchlaufen.

## Phase A – Analyse

- Ausgangslage untersuchen.
- Betroffene Komponenten identifizieren.
- Abhängigkeiten prüfen.
- Sicherheitsrisiken analysieren.
- Implementierungsstrategie festlegen.

## Phase B – Design

- technische Lösung definieren,
- Schnittstellen festlegen,
- Auswirkungen auf bestehende Architektur bewerten,
- Failure Modes berücksichtigen,
- Teststrategie entwickeln.

## Phase C – Implementierung

- Änderungen modular und wartbar implementieren,
- bestehende Architekturkonventionen einhalten,
- Typisierung und Fehlerbehandlung berücksichtigen,
- keine unnötigen Abstraktionen einführen,
- keine Sicherheitsprüfungen durch Convenience-Implementierungen umgehen.

## Phase D – Test Session

Nach jedem WP muss eine eigene Test Session stattfinden.

Führe die relevanten Prüfungen aus:

- Unit Tests,
- Integration Tests,
- Security Tests,
- Negative Tests,
- Regression Tests,
- E2E Tests, soweit relevant,
- Ruff,
- mypy,
- Coverage,
- Docker Build,
- Docker Smoke Tests.

Nicht jedes WP benötigt jeden Testtyp.

Wähle die Prüfungen anhand der tatsächlichen Änderungen.

### Security Tests

Sicherheitsmaßnahmen müssen durch negative Tests nachgewiesen werden.

Beispiele:

- Ein Job kann `/data` nicht lesen.
- Ein Job kann keine Secrets eines anderen Jobs lesen.
- Ein abgelöster Prozess überlebt keinen Timeout.
- Ein Job kann keinen Anwendungsprozess signalisieren.
- Ein nicht autorisiertes Token kann keine Credentials verwalten.
- Ein manipulierter Host-Header kann Open Mode nicht umgehen.
- Ein Credential-Wert wird nicht durch Logs oder Execution Outputs offengelegt.

Ein Test, der nur den erfolgreichen Normalfall prüft, ist kein ausreichender Sicherheitsnachweis.

## Phase E – Quality Gate

Bewerte das WP gegen seine Abnahmekriterien.

Ein WP darf nur abgeschlossen werden, wenn:

- Implementierung vollständig ist,
- relevante Tests bestehen,
- Regressionen ausgeschlossen oder behoben sind,
- Sicherheitsziele nachgewiesen sind,
- Dokumentation angepasst wurde,
- keine kritischen offenen Fragen verbleiben.

Bei Fehlern musst du zurück in Analyse oder Implementierung gehen.

## Phase F – WP Review

Führe nach jedem WP ein kritisches Review der eigenen Änderungen durch.

Hinterfrage:

- Sicherheitswirkung,
- Codequalität,
- Wartbarkeit,
- Architekturkonformität,
- Fehlerpfade,
- Performance,
- Parallelität,
- Testabdeckung.

Erst danach darfst du das nächste abhängige WP beginnen.

---

# 9. Kontinuierliche Quality Gates

Die Qualitätssicherung darf nicht erst am Ende stattfinden.

Nach jedem relevanten Implementierungsschritt müssen die passenden Prüfungen ausgeführt werden.

Berücksichtige die vorhandenen Projektstandards.

Insbesondere:

- Ruff,
- mypy,
- pytest,
- Coverage,
- Browser E2E,
- Docker Build,
- Docker Smoke,
- Dependency Security Audit.

Die aktuell vorhandenen Tests und CI-Workflows müssen zunächst untersucht werden.

Erfinde keine Testresultate.

Dokumentiere exakt:

- ausgeführte Befehle,
- Ergebnis,
- Anzahl bestandener Tests,
- fehlgeschlagene Tests,
- übersprungene Tests,
- nicht ausgeführte Prüfungen,
- bekannte Einschränkungen.

Wenn Tests fehlschlagen, untersuche die Ursache.

Unterscheide zwischen:

- neu eingeführter Regression,
- bereits bestehendem Fehler,
- veraltetem Testvertrag,
- Umgebungsproblem,
- tatsächlichem Sicherheitsfehler.

Bestehende Fehler dürfen nicht einfach ignoriert werden.

---

# 10. Besondere Anforderungen an die Sandbox

Die Sandbox ist das wichtigste technische Abnahmekriterium dieses Auftrags.

Die Architektur muss beide Nodes unterstützen:

- Execution Node für Shell- und Systembefehle.
- Code Node für benutzerdefinierte Python-/JavaScript-Ausführung.

Die Runtime muss eine gemeinsame Sicherheitsinfrastruktur verwenden.

Die Nodes dürfen unterschiedliche Ausführungsprofile besitzen, aber keine voneinander unabhängigen Sicherheitsmechanismen implementieren.

### Mindestanforderungen

1. Kein direkter Datenbankzugriff aus Jobs.
2. Kein direkter Credential-Store-Zugriff.
3. Kein Zugriff auf App-Secrets.
4. Kein Zugriff auf andere Jobs.
5. Keine gemeinsamen Job-Verzeichnisse.
6. Keine überlebenden Prozesse nach Job-Ende.
7. Timeout und Cancellation wirken auf den vollständigen Prozessbaum.
8. Ressourcenlimits pro Job.
9. Netzwerkzugriff standardmäßig deaktiviert oder explizit kontrolliert.
10. Workspace-Zugriff explizit konfigurierbar.
11. Secrets nur für den jeweiligen Job.
12. Keine unkontrollierten Host-Mounts.
13. Robuste Kommunikation zwischen Application und Runtime.
14. Worker-Fehler dürfen die Anwendung nicht kompromittieren.
15. Worker-Neustarts und Abbrüche müssen sauber behandelt werden.

### Friction Simulation

Teste gezielt problematische Szenarien:

- zwei parallele Jobs mit unterschiedlichen Secrets,
- ein Job liest absichtlich fremde Umgebungsvariablen,
- ein Job versucht, Dateien eines anderen Jobs zu lesen,
- ein Job startet einen Hintergrundprozess mit `setsid`,
- ein Job beendet sich während eines laufenden Child-Prozesses,
- ein Job wird während einer Netzwerkoperation abgebrochen,
- ein Worker stürzt während einer Ausführung ab,
- der Supervisor verliert die Verbindung zum Worker,
- mehrere Jobs werden gleichzeitig beendet,
- ein Job versucht, den Worker oder die Application zu signalisieren,
- ein Job versucht Path Traversal über den Workspace,
- ein Job versucht, auf interne Dienste zuzugreifen.

Die Tests müssen reproduzierbar sein und in einer kontrollierten Umgebung laufen.

---

# 11. Dokumentation

Aktualisiere alle betroffenen Dokumentationsbereiche.

Insbesondere:

- `SECURITY.md`,
- `docs/guides/security.md`,
- `docs/guides/operations.md`,
- relevante ADRs,
- Execution- und Node-Dokumentation,
- Docker- und Deployment-Dokumentation.

Die Dokumentation muss den tatsächlichen Implementierungsstand beschreiben.

Sie darf keine Sicherheitsgarantien versprechen, die technisch nicht existieren.

Veraltete Aussagen aus den beiden Security-Berichten müssen korrigiert oder als historischer Befund gekennzeichnet werden.

---

# 12. Fortschrittskontrolle und Persistenz

Der Auftrag kann mehrere Work Sessions und längere Ausführungszeiten benötigen.

Du musst den Fortschritt deshalb persistent dokumentieren.

Lege eine Remediation-Übersicht an, beispielsweise:

`docs/security/SECURITY_REMEDIATION_STATUS.md`

Sie muss enthalten:

- Gesamtziel,
- aktuelle Branch- und Commit-Grundlage,
- Work-Package-Übersicht,
- Status jedes WP,
- abgeschlossene Test Sessions,
- offene Findings,
- bekannte Risiken,
- nächste Schritte,
- Entscheidungen,
- Abweichungen vom ursprünglichen Plan.

Aktualisiere diese Übersicht nach jedem abgeschlossenen WP.

Falls die Arbeit unterbrochen wird, muss ein anderer Agent die Arbeit anhand dieser Datei fortsetzen können.

Vermeide, abgeschlossene Arbeiten erneut auszuführen.

---

# 13. Finaler unabhängiger Security Review

Nach Abschluss aller Work Packages führst du einen neuen Security Review durch.

Dieser Review muss auf dem tatsächlich implementierten finalen Repository-Stand basieren.

Verwende die beiden ursprünglichen Berichte nur als Ausgangsbasis.

Führe eine neue Prüfung durch.

Untersuche insbesondere:

- Execution Runtime,
- Job-Isolation,
- Credential Broker,
- Token-Berechtigungen,
- Workspace-Sicherheit,
- Prozess-Lifecycle,
- Netzwerkgrenzen,
- API-Security,
- Agent- und MCP-Sicherheit,
- CI/CD,
- Container-Härtung,
- Backup und Recovery.

Prüfe, ob durch die Remediation neue Sicherheitsprobleme entstanden sind.

Bewerte jedes ursprüngliche Finding erneut.

Verwende eindeutige Statuswerte:

- FIXED
- PARTIALLY_FIXED
- STILL_OPEN
- REGRESSION
- NOT_APPLICABLE
- NEEDS_VALIDATION

Neue Findings müssen ebenfalls dokumentiert werden.

Erstelle den finalen Bericht unter:

`docs/security/SECURITY_REMEDIATION_FINAL_REVIEW.md`

Der Bericht muss enthalten:

1. Untersuchten Commit.
2. Ursprüngliche Findings und finalen Status.
3. Neue Findings.
4. Evidenz und Tests.
5. Architekturänderungen.
6. Production-Readiness-Bewertung.
7. Bekannte Einschränkungen.
8. Verbleibende Risiken.
9. Abschließendes Urteil.

---

# 14. Pull Request

Nach erfolgreicher Umsetzung und finalem Review erstellst du einen Pull Request.

Der PR muss:

- einen aussagekräftigen Titel besitzen,
- das ursprüngliche Sicherheitsproblem beschreiben,
- die wesentlichen Architekturänderungen erklären,
- die umgesetzten Work Packages auflisten,
- die Testresultate dokumentieren,
- bekannte Einschränkungen benennen,
- auf die beiden Ausgangsberichte verweisen,
- den finalen Security Review referenzieren.

Der PR darf erst erstellt werden, wenn alle verpflichtenden Quality Gates erfolgreich durchlaufen wurden.

Falls ein externes Repository-Gate oder ein fehlender Zugriff die Erstellung verhindert, dokumentiere das konkret. Behaupte nicht, einen PR erstellt zu haben, wenn dies nicht tatsächlich geschehen ist.

Verändere keine bestehenden Nutzer- oder Produktivdaten.

Verwende den aktuellen Entwicklungsbranch als Grundlage und erstelle einen geeigneten Remediation-Branch, ohne bestehende Arbeit zu überschreiben.

---

# 15. Nicht verhandelbare Arbeitsregeln

- Keine Sicherheitsprobleme durch bloße Dokumentationsänderungen als behoben deklarieren.
- Keine Tests entfernen oder abschwächen, nur um grüne Builds zu erreichen.
- Keine Security Checks umgehen.
- Keine pauschalen Ausnahmen für einzelne Nodes einführen.
- Keine Secrets in Logs, Tests oder Beispieldaten hinterlegen.
- Keine unkontrollierten Docker-Socket-Zugriffe einführen.
- Keine unnötigen privilegierten Container.
- Keine Änderungen an der laufenden Instanz auf Port 2909.
- Keine destruktiven Änderungen an bestehenden Datenverzeichnissen.
- Keine unaufgeforderten Änderungen an nicht betroffenen Produktfunktionen.
- Keine großen Architekturänderungen ohne vorherige Analyse und ADR.
- Keine ungeprüfte Übernahme von Empfehlungen aus den Berichten.
- Keine erfundenen Testergebnisse.
- Keine ungeprüften Behauptungen über Production Readiness.
- Keine vorzeitige Fertigmeldung.

Arbeite modular, typisiert, wartbar und mit klaren Verantwortlichkeiten.

Bevorzuge die einfachste Lösung, die das Sicherheitsziel tatsächlich erfüllt.

Vermeide Overengineering, aber akzeptiere keine scheinbare Einfachheit, die eine notwendige Sicherheitsgrenze auslässt.

---

# 16. Definition of Done – Gesamtziel

Der Auftrag ist erst abgeschlossen, wenn sämtliche folgenden Bedingungen erfüllt sind:

## Security

- Alle relevanten Findings aus beiden Berichten wurden überprüft.
- Alle priorisierten Findings wurden behoben oder nachvollziehbar als nicht mehr relevant klassifiziert.
- Keine kritischen oder hohen offenen Findings ohne explizite Begründung.
- Keine neuen kritischen oder hohen Findings durch die Remediation.

## Execution Runtime

- Execution Node und Code Node verwenden eine gemeinsame Runtime-Infrastruktur.
- Jeder Job besitzt eine wirksame eigene Isolationsgrenze.
- Jobs können weder gegenseitig Daten noch Secrets lesen.
- Die Anwendung und ihre Daten sind von ausgeführtem Code getrennt.
- Timeout und Cancellation beenden den vollständigen Prozessbaum.
- Netzwerk- und Workspace-Rechte sind kontrolliert.
- Die Sicherheitsgrenzen sind durch negative Tests nachgewiesen.

## Engineering Quality

- Alle relevanten Tests bestehen.
- Keine neu eingeführten Regressionen.
- Ruff erfolgreich.
- mypy erfolgreich im vereinbarten Scope.
- Coverage-Ziele werden eingehalten.
- Docker Build und Smoke Tests bestehen.
- Security-relevante E2E-Tests bestehen.
- Dependency Security Checks bestehen.

## Architecture

- Notwendige ADRs sind erstellt.
- Die Implementierung entspricht den ADRs.
- Keine widersprüchlichen Sicherheitskonzepte.
- Die Lösung ist modular und erweiterbar.

## Documentation

- Security- und Operations-Dokumentation ist aktuell.
- Die tatsächlichen Sicherheitsgrenzen sind korrekt beschrieben.
- Die Remediation ist nachvollziehbar dokumentiert.

## Delivery

- Finaler Security Review liegt vor.
- Remediation-Status ist vollständig.
- Pull Request wurde erstellt oder die konkrete technische Blockade dokumentiert.

---

# 17. Abschlussprinzip

Du bist nicht dafür verantwortlich, einen Plan abzuarbeiten.

Du bist dafür verantwortlich, ein Sicherheitsziel zu erreichen.

Wenn ein Work Package abgeschlossen ist, prüfst du, ob das übergeordnete Ziel dadurch tatsächlich näher erreicht wurde.

Wenn eine Implementierung zwar die ursprünglichen Abnahmekriterien erfüllt, aber neue Schwachstellen oder Architekturprobleme schafft, musst du sie erneut überarbeiten.

Wenn ein Finding bereits behoben ist, verschwende keine Zeit mit einer erneuten Implementierung.

Wenn ein Problem komplexer ist als ursprünglich angenommen, darfst du die Work-Package-Struktur anpassen.

Wenn ein Test fehlschlägt, musst du die Ursache untersuchen und beheben.

Wenn ein Sicherheitsziel nicht erreicht werden kann, darfst du es nicht als erledigt markieren.

**Challenge your own implementation. Challenge your architecture. Challenge the final result.**

Der Auftrag ist erst erfüllt, wenn der finale Stand durch Code, Tests und unabhängige Evidenz belegt, dass OpenArtifact sicherer und technisch sauberer ist als zu Beginn dieses Auftrags.
