# ADR-183: Externe Agenten nutzen die gepflegten Provider der Anwendung (Weiterleitung durch die Anwendung)

**Status:** Proposed (Konzept beauftragt vom Owner am 2026-12-13; die sechs Entscheidungen in §8 sind Sache des Owners)  
**Date:** 2026-12-14  
**Supersedes:** —  
**Superseded by:** —  
**Amends:** [ADR-113](113-execution-runtime-with-a-container-per-job.md) (§6.2: das Netz eines Jobs ist nie das der Anwendung — hier sitzt die Anwendung auf dem Job-Netz, nur für den Modell-Proxy; §8: was ein Job mit Netz erreicht), [ADR-116](116-external-coding-agents-through-the-runner.md) (§3: der Modellschlüssel muss nicht mehr im Job liegen; §4, Eigenschaft 2; §5: die Grenze der vertrauenswürdigen Repositories)  
**Amended by:** —  
**Relates to:** [ADR-024](024-credential-store.md), [ADR-037](037-agent-harness.md), [ADR-042](042-provider-addresses.md), [ADR-102](102-secrets-only-through-credentials.md)  
**Implemented in:** — (documentation only; die Pakete von §7 tragen die Umsetzung)  
**Affected chapters:** Leitfäden [security](../../guides/security.md), [agents](../../guides/agents.md), [operations](../../guides/operations.md), [configuration](../../guides/configuration.md) und [deploy/README.md](../../../deploy/README.md) — je nach Bau der Pakete

Sprache: Deutsch, wie ADR-113 und ADR-116 (die Familie aus Runner und externen Agenten). Grundlage ist der Auftrag des
Owners vom 2026-12-13 und die Evidenz des Repositorys: ADR-113 und ADR-116 samt ihren Nachträgen, ADR-037, ADR-042,
ADR-024 und ADR-102, der Code (`agents/providers.py`, `agents/client.py`, `agents/external/`,
`engine/external_runner.py`, `runtime/runner.py`, `deploy/`) und die Sandbox-Versuche (`tests/sandbox/`, S0 vom
2026-11-29, Nachtrag 4 vom 2026-12-06).

## 1. Title

Wie externe Coding-Agenten (Claude Code, OpenCode) die in der Anwendung gepflegten Provider — Adresse, Schlüssel,
Modelle — über die Anwendung nutzen: der Job spricht mit der Anwendung, die Anwendung mit dem Provider; der Schlüssel
verlässt die Anwendung nicht; kein Eingriff in die Infrastruktur des Hosts.

## 2. Context

Der Auftrag des Owners vom 2026-12-13, wörtlich:

> Keine Eingriffe in die Infrastruktur des Hosts. Externe Agenten (Claude Code, OpenCode) nutzen die in der Anwendung
> gepflegten Provider (Adresse, Schlüssel, Modelle) – generisch, für jede Adresse und jeden Port.

Der Bestand, auf dem das Konzept steht:

- **Externe Agenten heute (ADR-116).** Ein Agent-CLI läuft in einem Job des Runners. Der Modellschlüssel steht in der
  Umgebung des CLI-Prozesses: die CLI **und alle ihre Werkzeuge** können ihn lesen und mit Netz senden (ADR-116 §3).
  Dagegen ist das Ziel dort schon notiert: „ein Modell-Proxy, der Schlüssel gar nicht im Job (Karte #221, S4)". Das
  optionale Egress-Profil (ADR-116, Nachtrag 4) schließt das Internet auf eine Positivliste ein
  (`deploy/egress/allow.txt`), lässt den Schlüssel aber im Job, und jedes gelistete Ziel bleibt ein Ausgang. Die Grenze
  von ADR-116 §5 (nur vertrauenswürdige Repositories) gilt „bis ein Netzfilter oder Modell-Proxy besteht".
- **Provider sind gepflegt — für die interne Runtime (ADR-037, ADR-042).** *Settings › LLM providers*
  (`/settings/providers`): eine Adresse (jede, jeder Port; `http` nur mit Bestätigung), der **Name** eines Geheimnisses
  mit dem API-Schlüssel (nie der Schlüssel selbst, ADR-102), Modelle aus `/models` oder von Hand (nur ein
  eingeschaltetes Modell ist wählbar), ein Verbindungstest vor dem Speichern (die Adresse muss in der OpenAI-Form
  antworten), und alle späteren Anfragen laufen durch den bewachten Pfad (`agents/client.py` über
  `engine/http_runner.guarded_exchange`: keine Cloud-Metadata-Adressen, keine Weiterleitungen, die Verbindung ist auf
  die geprüfte Adresse gepinnt, Größengrenzen).
- **Externe Agenten nutzen diese Provider nicht.** Ihre Definition trägt einen festen Anbieterkatalog
  (`ext_provider`: Claude Code `anthropic`; OpenCode `opencode`, `openrouter`, `anthropic`, `openai`), ein eigenes
  Geheimnis (`ext_secret`, der Name) und eine beliebige Gateway-Adresse (`ext_gateway`). Der Schlüssel ist ein
  Credential, das in den Job geht. Eigene OpenAI-kompatible Anbieter für OpenCode sind bewusst nicht gebaut
  (ADR-116, Nachtrag 2: „ungeprüft: OpenCode könnte zur Laufzeit ein Paket holen müssen").
- **Die Werkzeuge sprechen verschiedene Schnittstellen.** OpenCode ist OpenAI-kompatibel (und kann Anthropic);
  Claude Code spricht die Anthropic Messages API. Die Sandbox-Attrappe (S0) hat belegt, was Claude Code aufruft:
  `POST /v1/messages` (als Stream und als JSON), `POST /v1/messages/count_tokens` und ein `GET` in der Form einer
  Modellliste. Ein gepflegter Provider ist heute immer OpenAI-kompatibel — der Verbindungstest verlangt es.
- **Das Netz der Jobs.** Das offene Netz `agents` hat `enable_icc: false` — es sperrt nachweislich auch Job ↔ Container
  im selben Netz (ADR-116, Nachtrag 4.1). Das Netz des Egress-Profils (`agents-egress`: `internal`,
  `gateway_mode_ipv4: isolated`, `enable_icc: true`) trägt Job ↔ Proxy; Docker löst in einem internen Netz nur
  Containernamen auf (Nachtrag 4.3). Der Runner setzt `NO_PROXY` auf Loopback allein (`runtime/runner.py`).

## 3. Decision Drivers

- **Der Schlüssel verlässt die Anwendung nicht** — das Ziel von ADR-116 §3; ein gestohlener Jobschlüssel soll nichts
  kosten außer dem Budget des Laufs.
- **Kein Eingriff in die Host-Infrastruktur** (Auftrag): nur Compose-Dateien und Anwendungscode; keine Firewall-Regeln,
  keine Host-Dienste, keine neuen privilegierten Komponenten. Die Host-Regeln aus security 5d bleiben, was sie waren:
  optional, Sache des Betreibers.
- **Die Abschottung des Job-Netzes bleibt** (ADR-113 G2/G3, ADR-116 §4): kein Weg zum Host, kein Weg ins Internet außer
  der Positivliste — und der Modell-Endpunkt der Anwendung ist der eine Modell-Weg.
- **Generisch** (Auftrag): jeder gepflegte Provider, jede Adresse, jeder Port; ein Ort für Provider und Schlüssel
  (*Settings › LLM providers*), nicht je Agent ein Geheimnis und eine Gateway-Adresse.
- **Beide CLIs bleiben benutzbar** mit ihren echten Schnittstellen: Streaming und Werkzeuge gehören dazu (ein Coding-
  Agent ohne Streaming ist unbrauchbar).
- **Kleine Pakete**, jedes einzeln testbar und einzeln abschaltbar; was eine Abwägung bleibt, steht dem Owner vor (§8).

## 4. Considered Options

### Frage 1: Wer legt den Modell-Verkehr um?

**A — Die Anwendung selbst.** Ihr HTTP-Dienst bietet die Modell-Endpunkte an; der Schlüssel wird im Moment der
Weiterleitung aus dem Secret Store aufgelöst. Wörtlich „Weiterleitung durch die Anwendung"; kein neuer Dienst; der
bewachte Pfad, der Secret Store und die Ereignisse der Anwendung stehen schon. Preis: die Anwendung sitzt im Job-Netz
und ist für den Job sichtbar (§5.3; Eigenschaft 2 von ADR-116 §4 ändert sich).

**B — Ein dünner Weiterleiter als eigener Container** auf dem Job-Netz, der die Anfrage 1:1 an die Anwendung
weiterleitet (das Image der Anwendung, ein anderer Einstieg; kein Schlüsselwissen, der Run-Token geht unverändert
durch). Das Job-Netz enthält keinen Anwendungs-Container (Eigenschaft 2 bleibt); die Angriffsfläche des Jobs ist der
dünne Weiterleiter. Preis: ein weiterer Container (wie `egress-proxy`), ein Hop, eine weitere Route in der
Compose-Datei.

**C — Ein Unix-Socket mit einem Weiterleiter im Job** (die Anwendung lauscht auf einem Socket in einem gemeinsamen
Volume; ein kleiner Weiterleiter im Job klemmt `localhost` an den Socket; der Modell-Verkehr braucht kein Netz).
Stärkste Trennung; aber Git braucht ohnehin Netz (Klonen, Pushen über die Positivliste), der Weiterleiter wäre neue
Programmierung im Job, der Runner müsste Socket und Volume je Job anlegen und aufräumen (`docker_api.py` hat dafür
heute keinen Aufruf), und der Weg ist nicht erprobt (ADR-116, Nachtrag 4: „nicht versucht"). Kein Teil dieses
Konzepts; späterer Härtungsschritt, eigene Entscheidung.

### Frage 2: Wie erreicht der Job die Anwendung?

- **Das offene Netz `agents`** scheidet aus: `enable_icc: false` sperrt Job ↔ Container im selben Netz (gemessen,
  Nachtrag 4.1 — dieselbe Messung trägt die Entscheidung für das Egress-Netz). Eine Änderung der Netz-Optionen in der
  ausgelieferten Datei würde das Netz bei jedem Update neu anlegen (ADR-116, Nachtrag 4.5).
- **Das Egress-Netz** (`agents-egress`): intern, ohne Host-Adresse, `icc` an. Der Job erreicht dort die Anwendung und
  den Proxy und sonst nichts. Die Anwendung bekommt einen Anschluss an dieses Netz — als **Opt-in-Datei** nach dem
  Vorbild von `deploy/docker-compose.agents-bridge.example.yml`; die ausgelieferte `docker-compose.yml` bleibt
  unverändert („ohne das Profil ändert sich nichts"). Der Job erreicht die Anwendung unter ihrem Namen (Docker DNS löst
  in einem internen Netz Container- und Service-Namen auf, Nachtrag 4.3); die Adresse ist eine Einstellung wie
  `OPENARTIFACT_AGENT_PROXY`.
- **Netze je Job** (der Folgeschritt aus Nachtrag 4.1, der die Job-Job-Trennung wiederherstellt) bräuchten den Umbau
  des Runners (Netz-Aufrufe in `docker_api.py`); sie sind nicht Teil dieses Konzepts und bleiben der spätere Schritt.

### Frage 3: Claude Code und Provider, die nicht Anthropic sprechen

- **Nur Durchleitung** (Claude Code braucht dann einen Provider mit der Schnittstelle `anthropic`; OpenRouter & Co.
  erst später): einfach und verlustfrei, aber Claude Code läuft zuerst nur mit direkt gepflegten Anthropic-Endpunkten.
- **Übersetzung Anthropic → OpenAI in der Anwendung** (Messages API ↔ Chat Completions, inklusive Werkzeuge und
  Streaming): Claude Code kann auch Provider mit der Schnittstelle `openai` nutzen (OpenRouter, LiteLLM, vLLM …).
  Deutlich mehr Arbeit und an den Rändern verlustbehaftet (Felder, die die andere Seite nicht kennt); der Kern ist ein
  bekanntes Muster (LiteLLM macht es).
- Eine Übersetzung im Adapter oder ein zweites CLI kommt nicht in Frage: die CLIs haben keinen anderen Schalter, und
  die Adapter bauen nur Job und Auftrag (ADR-116 §2.7).

## 5. Decision

### 5.1 Auswahl eines gepflegten Providers und Modells im externen Agenten

- **Die Agent-Definition wählt einen gepflegten Provider und ein Modell daraus** — wie die interne Runtime
  (`provider_id` oder der Default-Provider; das Modell aus den eingeschalteten Modellen des Providers). Der Editor
  bietet die Modelle des Providers an (wie beim internen Agenten), der Knoten darf überschreiben. Der Schlüssel kommt
  aus dem Provider; `ext_secret` und `ext_gateway` verlieren auf dem Proxy-Pfad ihre Rolle (ihr Schicksal:
  Entscheidung O3). Nur API-Schlüssel bleiben zulässig; die Claude-Subscription ist keine Produktfunktion
  (ADR-116 §5).
- **Ein Provider gibt seine Schnittstelle an** — ein neues Feld (z. B. `api`) mit zwei Werten:
  - `openai` (Vorgabe; jeder heute gepflegte Provider — der Verbindungstest verlangt die OpenAI-Form, wie er es tut),
  - `anthropic`: die Anwendung leitet Anthropic-Anfragen **unverändert** durch (`anthropic-version`, `anthropic-beta`
    und die Anfrage-Felder bleiben, wie sie sind — die Regel von ADR-116 §5 für Gateways); die Modellliste kommt aus
    `/v1/models`.

  Verbindungstest, Modellliste und Oberfläche folgen der Schnittstelle. Wer einen Provider pflegt, sagt damit, mit
  welcher Schnittstelle er spricht.
- **Wer zu welchem Werkzeug passt** (eine Tabelle im Code, wie sie `agents/runtimes.py` heute führt):

  | Werkzeug | Front der Anwendung | Provider, die passen |
  |---|---|---|
  | OpenCode | OpenAI (`/v1/chat/completions`, `/v1/models`) | jeder Provider mit `api: openai` |
  | Claude Code | Anthropic (`/v1/messages`, `/v1/messages/count_tokens`, `/v1/models`) | `api: anthropic` (Durchleitung); `api: openai` erst mit Übersetzung (Paket P5) |

  OpenCode kann auch Anthropic, aber das Konzept lässt **ein Front je Werkzeug**: OpenCode nutzt das OpenAI-Front, damit
  nur eine Richtung übersetzt werden muss (Anthropic → OpenAI) und die Anthropic-Front ausschließlich Claude Code
  gehört.
- **Die Modell-Prüfung bleibt fail closed:** wählbar ist nur ein eingeschaltetes Modell des Providers; ein Lauf, der
  ein anderes Modell verlangt als der Token trägt, wird abgelehnt (§5.2).
- **Das kostenlose Modell ohne Schlüssel** (`opencode/...-free`) bleibt, wie es ist: ein eigener Weg ohne Provider und
  ohne Schlüssel (es gibt keinen Schlüssel, der leiden könnte). Ob es neben dem Proxy-Pfad bleibt, entscheidet der
  Owner (O5).

### 5.2 Weiterleitung: der Modell-Proxy der Anwendung

- **Die Anwendung bietet Modell-Endpunkte an — nichts sonst.** Eine eigene Route-Familie (ihre genaue Form ist
  Paket-Detail, festgelegt an dem, was die CLIs wirklich aufrufen — die Inventur beginnt bei der S0-Attrappe:
  `POST /v1/messages` (Stream und JSON), `POST /v1/messages/count_tokens`, `GET` in der Form einer Modellliste; für
  OpenCode die OpenAI-Form). Der Run-Token öffnet **nur** diese Endpunkte; er öffnet keine andere Route der Anwendung,
  und Operator-Token, Sitzungen und `/api/v1` nehmen den Run-Token nicht an.
- **Token pro Lauf.** Beim Start eines externen Knoten-Laufs gibt die Anwendung einen Zufallswert (256 Bit) aus und
  hält ihn **im Speicher** — gebunden an Lauf, Knoten, **Provider und Modell** (und ihre Schnittstelle), mit Ablauf
  (die Zeitgrenze des Jobs plus Marge). Kein Credential des Stores, keine Migration: der Token wird pro Lauf ausgegeben,
  lebt im Speicher und stirbt mit dem Job — ein Anwendungs-Neustart beendet die Jobs ohnehin (ADR-113 §6.3: die
  Lebensdauer hängt an der Verbindung). Am Ende des Jobs (Rückkehr von `ExternalAgents.run`) wird er widerrufen; der
  Ablauf ist die Rückfallsicherung. Ob Tokens eine Tabelle für Audit oder Neustart brauchen, entscheidet der Owner (O6).
- **Der Token läuft wie der Schlüssel heute:** über stdin in den Job, in die Umgebung des CLI-Prozesses unter dem Namen,
  den die CLI liest (`ANTHROPIC_API_KEY` bzw. die Variable des Anbieters bei OpenCode); die vorhandene Maskierung
  (`ExternalAgents` maskiert jedes Geheimnis des Jobs in Antwort, Grund und Log) deckt ihn ab. Die CLI sendet ihn als
  ihren API-Schlüssel. **Der echte Schlüssel verlässt die Anwendung zu keinem Zeitpunkt:** er wird erst im Moment der
  Weiterleitung aus dem Secret Store aufgelöst (wie die interne Runtime) und steht nur in der Anfrage an den Provider.
- **Weiterleitung über den bewachten Pfad:** die Anwendung prüft den Token (Provider- und Modell-Bindung: ein anderes
  Provider oder Modell — Ablehnung, fail closed), löst den Schlüssel auf und schickt die Anfrage über denselben
  bewachten Pfad wie jeder Provider-Aufruf heute (`agents/client.py`, `guarded_exchange`: keine Cloud-Metadata, keine
  Weiterleitung, Pin auf die geprüfte Adresse, die `allow_http`-Regel des Providers, Größengrenzen). **Ziel ist immer
  der gepflegte Provider — nie eine Adresse aus der Anfrage:** weil es keine frei wählbare Zielangabe gibt, ist ein
  SSRF per Bauweise ausgeschlossen.
- **Streaming geht durch** (SSE, mit Größen- und Zeit-Grenzen; der Event-Loop der Anwendung darf nicht blockieren),
  **Werkzeuge** (Tool-Calls in beiden Formen) gehören dazu — sonst wäre ein Coding-Agent unbrauchbar. **Nutzungen**
  (Tokens, Kosten, soweit der Provider sie nennt) werden aufgezeichnet wie heute im Schritt; die Prompts wie gesendet
  bleiben aufbewahrt wie heute (wie viel Verkehr zusätzlich protokolliert wird, entscheidet der Owner, O4).
  **Wiederholungen macht der Proxy nicht:** ein Fehler geht an die CLI zurück (die Retry-Logik der internen Runtime
  passt nicht in einen gestreamten Antwort-Strom und würde Kosten multiplizieren).
- **Grenzen:** Größe der Anfrage und der Antwort, Zeit pro Anfrage, Parallelität pro Lauf und insgesamt; die Limits des
  Jobs (Zeit, Speicher, Prozesse) bleiben die des Runners (ADR-113, ADR-138).
- **Sicherheits-Ereignisse** für Ausgabe, Widerruf und Ablehnung eines Run-Tokens (die Listen von `api/audit.py` und
  `security_events` wie sie sind); der Token selbst erscheint nirgends: weder in Logs noch in der Historie.

### 5.3 Wie der Job die Anwendung erreicht, ohne die Abschottung aufzugeben

- **Die Anwendung bekommt einen Anschluss an das Job-Netz — nur auf dem Egress-Netz** (Profil `egress`), als
  **Opt-in-Override-Datei** nach dem Vorbild von `deploy/docker-compose.agents-bridge.example.yml` (die neue Datei
  nennt für den Dienst `openartifact` die Netze `default` und `agents-egress`; die ausgelieferte `docker-compose.yml`
  ändert sich nicht). Die Aktivierungsschritte des
  Egress-Profils bekommen damit eine Datei mehr; wer sie nicht einkopiert, bekommt auf dem Proxy-Pfad einen klaren
  Fehler (unten), keinen stillen Ausfall. Das Einkopieren ändert die Container-Konfiguration der Anwendung: das nächste
  `up` baut den Anwendungs-Container einmal neu (kurze Pause; laufende Jobs enden mit ihm — ADR-113 §6.3).
- **Die Abschottung bleibt, wie sie ist:** das Netz bleibt `internal` und ohne Host-Adresse (`gateway_mode_ipv4:
  isolated`); die Ausgänge eines Jobs bleiben die Anwendung (nur Modell-Endpunkte) und der Egress-Proxy (Positivliste:
  Git-Host, Installation der CLIs). **Der Modellserver fällt aus `allow.txt` weg:** der Job braucht ihn nicht mehr; der
  Modell-Weg ist die Anwendung, und die Anwendung erreicht nur die gepflegten, getesteten Provider-Adressen über ihren
  eigenen (bewachten) Weg. Die Positivliste wird kleiner; der Modell-Ausgang ist eine gepflegte Liste statt eine
  Host-Liste.
- **Der Verkehr zur Anwendung läuft nicht über den Egress-Proxy** (sonst wäre der Proxy gezwungen, die Anwendung auf die
  Liste zu setzen, und die Liste würde aufweichen): die Adresse der Anwendung kommt in die `NO_PROXY`-Liste des Jobs
  (heute Loopback allein); der Runner oder das Job-Programm setzt sie — Paket-Detail.
- **Fehlt der Anschluss, scheitert der Lauf mit Grund, nicht mit einer Zeitüberschreitung:** ein Prüfschritt im
  Job-Programm (Konstante, wie `version_argv`) erreicht die Adresse der Anwendung vor dem CLI-Start nicht, sagt
  „the application is not reachable on the agent network (model proxy)" und verweist auf die Aktivierung. Fail closed,
  wie die Netz-Prüfung des Runners heute (`check_agent_network`).
- **Eigenschaft 2 von ADR-116 §4 ändert sich damit bewusst:** im Agenten-Netz steht die Anwendung. Der Job sieht die
  gehärtete, token-geschützte HTTP-Fläche der Anwendung (Seiten, Browser-API, `/api/v1`, `/mcp`) — aber nur die
  Modell-Endpunkte nehmen den Run-Token an; alles andere verlangt das Operator-Token (das ein Agent-Lauf nie besitzt:
  ohne es laufen Credential-Store und Runner schon gar nicht) oder eine Sitzung. **Das Restrisiko:** eine nicht
  authentifizierte Route oder ein Parse-Fehler in der Anwendungsoberfläche wäre für den Job eine Fläche, die er heute
  nicht hat. Dieses Risiko ist der Preis von „die Anwendung leitet weiter" in Variante A; Variante B (dünner
  Weiterleiter) nimmt es — die Entscheidung steht dem Owner (§8, O1).

### 5.4 Grenzen und Restrisiken

Was das Konzept **nicht** schließt — jede Zeile ehrlich benannt:

| Grenze | Stand |
|---|---|
| Das Git-Token liegt weiter im Job (Klonen, Pushen) | unverändert; der Auftrag betrifft den Modellschlüssel, nicht das Git-Token (ADR-116 §3 bleibt) |
| Der Run-Token ist im Job lesbar (Umgebung der CLI) | wertlos nach dem Lauf (Widerruf + Ablauf); er öffnet nur die Modell-Endpunkte eines Providers und Modells; Schlimmster Fall: das Budget des Laufs und die im Lauf versendeten Prompts |
| Die Anwendung ist dem Job sichtbar (Variante A) | gehärtet (ADR-017) und token-geschützt; nur die Modell-Endpunkte nehmen den Run-Token; Variante B (dünner Weiterleiter) nimmt die Fläche — O1 |
| Prompt Injection steuert den Job weiter | die Ausgänge werden enger (Modell: ein Provider + Modell, befristet; Netz: Positivliste), nicht geschlossen; die Grenze von ADR-116 §5 (vertrauenswürdige Repositories) wird gelockert, nicht aufgehoben: Git-Token und Workspace-Inhalt bleiben Risiko |
| Die Anwendung sieht den ganzen Modell-Verkehr (sie leitet ihn weiter) | die Protokollierungs-Policy ist O4 |
| Die Übersetzung Anthropic → OpenAI (P5) ist an den Rändern verlustbehaftet | das Paket inventarisiert, was gemappt und was abgelehnt wird; Streaming und Werkzeuge müssen laufen, sonst ist P5 nicht „fertig" |
| Ein Anwendungs-Neustart beendet Tokens und Jobs | wie heute (ADR-113 §6.3); kein persistierter Token (O6) |
| Kein Eingriff in die Host-Infrastruktur | Invariante: alles ist Compose-Datei und Anwendungscode; die Host-Regeln von security 5d bleiben optional und unverändert |
| Echte Modell-Aufrufe | die Tests belegen sie nicht (wie ADR-116 §7); Live-Tests nur mit eigener Freischaltung (`OA_LIVE_*`) |

## 6. Consequences

- **Der Modellschlüssel verlässt den Job nicht mehr** — ADR-116 §3 (Zeile 1) ist erfüllt, seine Ziel-Zeile („Modell-
  Proxy, der Schlüssel gar nicht im Job") ist gebaut; §5 (Grenze der vertrauenswürdigen Repositories) wird gelockert:
  ein abgezogener Jobschlüssel kostet nicht mehr den Provider-Schlüssel.
- **Ein Ort für Provider:** externe Agenten nutzen *Settings › LLM providers* — getestete Adresse, eingeschaltete
  Modelle, ein Schlüssel-Name; `allow.txt` verliert die Modell-Einträge. Wer einen Provider pflegt, pflegt ihn für
  interne und externe Agenten.
- **Die externen Agent-Definitionen ändern sich** (Provider + Modell aus der gepflegten Liste; das Schicksal von
  `ext_secret`/`ext_gateway` ist O3); die Adapter-Verdrahtung bleibt fast unverändert (`key_env` trägt den Run-Token
  statt des Schlüssels, `base_url` ist die Adresse der Anwendung — beides kennt der Adapter schon).
- **Neu in der Anwendung:** die Modell-Endpunkte mit eigener Gate (der Run-Token), die Ausgabe, Prüfung und der
  Widerruf der Tokens im Speicher, die Streaming-Weiterleitung, die Sicherheits-Ereignisse; das Provider-Feld `api`
  bringt eine Migration (P4). Die interne Runtime bleibt unverändert (sie hält den Schlüssel; kein Job ist im Spiel).
- **Die Auslieferung ändert sich nur als Opt-in:** die Override-Datei für den Netz-Anschluss, eine Einstellung für die
  Adresse der Anwendung im Job-Netz, die `NO_PROXY`-Erweiterung; die Leitfäden (security 5c/5e, agents, operations,
  configuration, deploy/README) bekommen einen Abschnitt, **wenn** die Pakete gebaut sind — das Konzept ist Doku
  allein und beschreibt keine gebaute Funktion.

## 7. Zuschnitt in kleine Pakete

Jedes Paket ist einzeln testbar (Unit plus Sandbox wie `tests/sandbox/`), einzeln abschaltbar und bricht nichts
Bestehendes; die Reihenfolge liefert zuerst OpenCode, dann Claude Code per Durchleitung, dann Claude Code über
OpenRouter & Co.

- **P1 — Der Modell-Proxy, OpenAI-Front, mit Run-Tokens und Weiterleitung.** Die Route-Familie (OpenAI-Form), der
  Token-Ausgeber, die Prüfung und der Widerruf im Speicher, die Weiterleitung über den bewachten Pfad (alle heute
  gepflegten Provider sind OpenAI-kompatibel — kein Provider-Feld nötig), Streaming, Limits, Nutzungsaufzeichnung,
  Sicherheits-Ereignisse. Tests gegen eine Attrappe des Providers (das Muster von `tests/sandbox/model_mock.py`); noch
  ohne Verdrahtung.
- **P2 — OpenCode verdrahtet.** Die Definition wählt den gepflegten Provider + das Modell (Editor, Prüfung
  `runtime_problems`, Veröffentlichungs-Check); `engine/external_runner.py` gibt den Token aus, setzt `base_url` auf
  die Adresse der Anwendung und `model_key` auf den Token (die Adapter-Verdrahtung bleibt); ein fehlender Pfad führt
  zu einem klaren Fehler (fail closed). **Die offene Frage aus ADR-116, Nachtrag 2** (eigene OpenAI-kompatible Anbieter
  in OpenCode; „OpenCode könnte zur Laufzeit ein Paket holen müssen") wird hier mit Evidenz beantwortet (echter Lauf in
  der Sandbox): die Provider-Konfiguration von OpenCode gegen das OpenAI-Front. Sandbox-Abnahme: ein echter OpenCode-Job
  läuft durch den Proxy der Anwendung zur Attrappe; der Schlüssel steht in keiner Ausgabe (wie `test_agent_jobs.py` es
  heute prüft — das Geheimnis ist jetzt der Token).
- **P3 — Netz und Aktivierung.** Die Override-Beispiel-Datei (Anwendung auf dem Egress-Netz), die Einstellung für die
  Adresse der Anwendung im Job-Netz, der Prüfschritt im Job-Programm, die `NO_PROXY`-Erweiterung, die
  Aktivierungsschritte in deploy/README und security 5e (einschließlich: die Modell-Einträge in `allow.txt` entfallen),
  die Leitfäden-Abschnitte. Abnahme: `tests/sandbox/test_egress.py` bleibt grün (Host und Internet bleiben zu, die
  Positivliste wirkt ohne die Modell-Einträge); ein Sandbox-Lauf über den echten Netz-Pfad.
- **P4 — Die Schnittstelle `anthropic` und Claude Code per Durchleitung.** Das Provider-Feld `api` (Migration,
  Anthropic-Client, Verbindungstest, Modellliste, Oberfläche — die Header-Regel aus ADR-116 §5), das Anthropic-Front
  des Proxy (Durchleitung, keine Übersetzung) und die Claude-Code-Verdrahtung. Sandbox-Abnahme: ein echter
  Claude-Code-Job gegen das Anthropic-Front der Anwendung plus Attrappe; kein Schlüssel im Job.
- **P5 — Übersetzung Anthropic → OpenAI.** Claude Code nutzt auch Provider mit `api: openai` (OpenRouter, LiteLLM,
  vLLM …): Messages API ↔ Chat Completions inklusive Werkzeuge und SSE-Streaming; die Inventur, was gemappt und was
  abgelehnt wird, steht im Paket und in den Leitfäden. Sandbox-Abnahme: ein echter Claude-Code-Job gegen die Anwendung
  mit einem OpenAI-kompatiblen Provider (Attrappe) unter der Haube.
- **P6 — Später, nach Owner-Entscheidung (O1/O5):** die Härtungsoptionen (B dünner Weiterleiter, C Socket mit
  Weiterleiter im Job), Netze je Job (Job-Job-Trennung, ADR-116, Nachtrag 4.1), die Protokollierungs-Policy über O4
  hinaus, das Schicksal der kostenlosen OpenCode-Modelle.

## 8. Entscheidungen für den Owner

1. **O1 — Der Weg vom Job zur Anwendung:** A (die Anwendung im Job-Netz; wenige bewegte Teile, das Restrisiko aus
   §5.3 ist dokumentiert) oder B (dünner Weiterleiter-Container; die Anwendung bleibt für den Job unsichtbar, ein
   weiterer Container) — oder erst A, B als Härtungsschritt? Empfehlung: **A zuerst, B wenn das Restrisiko aus §5.3 für
   fremde Repositories nicht genug ist**; C erst mit den Netzen je Job.
2. **O2 — Claude Code zuerst:** per Durchleitung auf `anthropic`-Provider (P4; verlustfrei, aber OpenRouter & Co. erst
   mit P5) oder erst die Übersetzung bauen (P5 vor P4; Claude Code läuft dann auch mit OpenRouter)? Empfehlung:
   **P4 zuerst** (einfach, verlustfrei); wer Claude Code am schnellsten mit OpenRouter brauchen will, vertauscht.
3. **O3 — Der direkte Pfad** (`ext_provider`/`ext_secret`/`ext_gateway`, der Schlüssel im Job): bleibt als Legacy
   neben dem Proxy-Pfad (beide Wege; die Doku sagt, welcher welcher ist), oder tritt er zurück (der Proxy-Pfad ersetzt
   ihn; alte Definitionen werden beim Veröffentlichen und Lauf mit klarer Ansage abgelehnt: „auf einen gepflegten
   Provider umstellen")? Empfehlung: **zurücktreten** (Pre-Release 0.1.x; ein Weg; der unsichere Weg verschwindet) —
   eine automatische Umstellung ist nicht machbar (aus Adresse + Geheimnis-Name wird kein Provider; den muss der Owner
   pflegen).
4. **O4 — Was der Proxy aufzeichnet:** nur Zähler (Tokens, Kosten, Status) plus die Prompts wie gesendet (Empfehlung;
   wie heute), oder der ganze Modell-Verkehr im Schritt (mehr Audit, mehr Speicher, Datenschutz-Frage)?
5. **O5 — Die kostenlosen OpenCode-Modelle ohne Schlüssel** (`opencode/...-free`): bleiben (eigener Weg, kein
   Schlüssel; ihr Ausgang braucht einen Eintrag in `allow.txt`), oder fallen sie mit dem Proxy-Pfad weg? Empfehlung:
   **bleiben, unverändert.**
6. **O6 — Ort der Run-Tokens:** im Speicher (Empfehlung; ein Neustart beendet die Jobs ohnehin) oder in einer Tabelle
   (Audit, Überleben eines Neustarts — aber der Job überlebt den Neustart der Anwendung nicht, ADR-113 §6.3)?

## 9. Abnahme (was die Tests der Pakete belegen müssen)

Jedes Kriterium hat einen Test, der aus dem richtigen Grund scheitert (das Muster von ADR-113 §12):

1. **Der Providerschlüssel steht in keiner Ausgabe des Jobs, in keiner Umgebung des CLI-Prozesses** (dort steht nur der
   Run-Token), **keinem Runner-Log, keiner Container-Definition und keinem Ausführungsdetail** — Sandbox-Test wie
   `test_agent_jobs.py` es heute prüft, für den Token-Pfad.
2. **Der Run-Token öffnet nur die Modell-Endpunkte seines Laufs:** ein anderes Provider oder Modell — Ablehnung; nach
   Widerruf oder Ablauf — Ablehnung; Operator-Token und Sitzungen bleiben unberührt.
3. **Der Job erreicht über das Egress-Netz nur die Anwendung und den Proxy:** die Host-Adresse und das Internet bleiben
   zu (`tests/sandbox/test_egress.py` bleibt grün), die Positivliste wirkt ohne die Modell-Einträge.
4. **Ein echter Claude-Code- und OpenCode-Job läuft durch den Proxy der Anwendung** zur Provider-Attrappe und liefert
   das Urteil wie heute (Streaming, Tool-Calls); die Nutzung steht im Schritt.
5. **Ein fehlender Netz-Anschluss scheitert mit Grund** („the application is not reachable …"), nicht mit einer
   Zeitüberschreitung.
6. **Kein Eingriff in die Host-Infrastruktur:** die ausgelieferte `docker-compose.yml` ist unverändert (der
   Netz-Anschluss ist eine Opt-in-Datei), kein neuer privilegierter Dienst, keine Host-Regel nötig.
7. **Die Dokumentations-Prüfungen sind grün:** `python tools/check_adr_links.py` und `python tools/check_arc42.py`.

Nicht belegt — und es wird auch nicht beansprucht: ein echter Modell-Aufruf gegen einen echten Provider (Live-Tests nur
mit eigener Freischaltung, wie `OA_LIVE_OPENCODE=1`), OpenCode gegen einen HTTPS-Provider, andere CLI-Versionen
(ADR-116, Nachtrag 4.5).