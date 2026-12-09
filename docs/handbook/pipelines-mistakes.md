---
id: pipelines-mistakes
title: Pipeline messages and limits
summary: One table of the messages that pipelines, publishing and starting show, with the cure for each, and one table of the limits that apply to pipelines.
order: 580
since: 0.1.0
tags: [errors, messages, limits, troubleshooting, refused, failed]
---

# Pipeline messages and limits

This page gathers, in one place, what the application says when a pipeline cannot be built, published, started or finished, and what to do. Each message is explained where it belongs; follow the link in the right column when the cure needs more than a line.

## Messages when you build

| Message | Cure | Page |
|---------|------|------|
| `The trigger of a pipeline stays` / `The complete of a pipeline stays` | The Trigger and the Complete cannot be deleted. | [The nodes of a pipeline](pipelines-nodes.md) |
| A pipeline cannot call itself, not even through other pipelines | Choose another pipeline in **Calls**. | [The nodes of a pipeline](pipelines-nodes.md) |

## Messages when you publish

| Message | Cure | Page |
|---------|------|------|
| `Nothing changed since version N: there is nothing new to publish` | Only positions or sizes changed. Nothing to do. | [Draft, versions and publishing](pipelines-versions.md) |
| `${card.NAME}: the artifact has no field 'NAME'` | Define the card field or correct the name. | [Draft, versions and publishing](pipelines-versions.md) |
| `${(NAME).output}: no node is named 'NAME'` | The reference names a node that is not there. Choose it again from the list. | [Draft, versions and publishing](pipelines-versions.md) |
| `'NAME' needs the input 'x' (required) and it has no value here; give it one on this node` | Fill **Inputs** of the action or of the Pipeline node. | [The nodes of a pipeline](pipelines-nodes.md) |
| A secret is written in plain text | Move it into **Settings, Credentials**. | [Draft, versions and publishing](pipelines-versions.md) |
| `'NAME' is not part of the pipeline: no line from the trigger leads to it` (a warning) | Connect the stage or the Pipeline node to the line, or delete it. | [The way through a pipeline](pipelines-order.md) |
| `'NAME' is led to from 'A', 'B'` (a warning) | Two ways lead to the same node. It runs once; give each way its own node if a later reference reads the result of one way only. | [The way through a pipeline](pipelines-order.md) |
| `the port 'PORT' of 'NAME' has no connection` (a warning) | A run that leaves by this output ends as failed. Connect it. | [The way through a pipeline](pipelines-order.md) |
| `'NAME' is not reached` (a warning) | An If or a Switch that no line leads to never runs. | [The way through a pipeline](pipelines-order.md) |
| `Nothing is published yet: there is no version to go back to` | **Discard draft** needs a published version. | [Draft, versions and publishing](pipelines-versions.md) |

## Messages when you start

| Message | Cure | Page |
|---------|------|------|
| `Choose a pipeline first` | Choose a pipeline in the card window. | [Starting a pipeline](pipelines-starting.md) |
| `That stage is not part of the pipeline` | Connect the stage to the line or choose another. | [Starting a pipeline](pipelines-starting.md) |
| `The pipeline has no stages from its trigger on` | Connect the Trigger to a stage. | [Starting a pipeline](pipelines-starting.md) |
| `The artifact is already being processed` | Wait for the run, or stop it. | [Starting a pipeline](pipelines-starting.md) |
| The emergency stop is on | Switch it off. | [Starting a pipeline](pipelines-starting.md) |
| `Observation of the pipeline 'NAME' has ended: ...` | **Release** or **Observe again**. | [Dry run and observe mode](pipelines-dry-run.md) |

## Messages when a run fails

| Message on the failed step or run | Cure | Page |
|-----------------------------------|------|------|
| `"NAME" has no On Pass connection` | Connect On Pass of the action. | [The way through a pipeline](pipelines-order.md) |
| `"NAME": the port "PORT" has no connection` | An If or a Switch left by an output that leads nowhere. Connect the output (to a stage, a Pipeline node or the Complete between the stages; to an action or the End inside a stage). | [The way through a pipeline](pipelines-order.md) |
| `"NAME" failed: REASON` | Read the reason of the step; correct the node, or set **If the action fails**. | [The way through a pipeline](pipelines-order.md) |
| `"NAME" has no pipeline chosen` | Choose a pipeline in **Calls**. | [The nodes of a pipeline](pipelines-nodes.md) |
| `The pipeline does not come to an end: more than N steps (Settings > Personal > Execution)` | A loop without exit, or raise the limit. | [The way through a pipeline](pipelines-order.md) |

## Limits

| What | Limit |
|------|-------|
| Name of a pipeline | 1 to 255 characters |
| Description | 1,000 characters |
| Tags | 20, each 32 characters |
| Inputs of a Trigger | 30; a name has at most 32 characters |
| Pipelines that call each other | a chain of 5, the outer one included |
| Steps of one execution | 1,000 by default, 10 to 100,000 in **Settings > Personal > Execution** |
| Time of one execution | no limit by default, set in the same place |
| Observe mode | 1 to 365 days, 1 to 100,000 runs |
| Runs of one card at the same time | 1 |
| Executions of the instance at the same time | set by the operator and by the user's setting; further starts are queued |

## Related pages

- [Pipelines and the pipeline editor](pipelines.md)
