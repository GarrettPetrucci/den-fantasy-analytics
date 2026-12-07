# AI and deterministic analytics

The Rankings Analyst explains the evidence behind a saved consensus rank. It consumes verified scoring, usage, identities and peer comparisons. The consensus inputs still supply rank and projection. The analysis uses exact observed game windows, keeps denominators explicit, and falls back to factual context when a claim lacks evidence.

## Implementation in this repository

| Path | What it demonstrates |
| --- | --- |
| [Evidence assembly](../weekly_consensus_rankings/analyst_evidence.py) | Staged Python evidence rules over explicitly supplied qualified datasets. The rules bind identities and observed weeks, reconcile metric denominators to usage and scoring, and select same-position peers with identical observed weeks. |
| [Deterministic Analyst](../weekly_consensus_rankings/python_analyst.py) | Staged Python rules build an evidence catalog, select and validate PROS, CONS and OVERALL OUTLOOK, and fall back to saved ranking facts for unqualified evidence. |
| [Historical V7 arguments](../weekly_consensus_rankings/historical_v7_arguments.py) and [writer](../weekly_consensus_rankings/historical_v7_writer.py) | The original argument catalog, structured model request, validation against permitted sentence variants and source facts, and a deterministic factual fallback. The tests use fictional evidence and require no inference. |
| [Dashboard fixture adapter](../product_demo/rankings.py) | The offline UI continues to use its existing fixture evidence, teammate and NFL comparison panels, and defense-vs-position matchup summary. Matchup aggregation is inspectable in [the defense pipeline](../data_pipelines/defense_vs_position/calculations.py). The extracted Analyst keeps the private stage's existing evidence scope. |

The staged Analyst has no dashboard or Airflow dispatch in this repository. The private input archive discovery, acceptance manifests, historical athlete cards and model exchanges remain outside this release.

## Rankings experiments

| Workstream | Evidence and disposition |
| --- | --- |
| **Historical V7 narrative generation** | A private replay covered 528 ranked entries. Validation admitted 386 model-selected arguments and routed 142 entries to factual fallbacks. An evidence catalog constrained the model's selections, and all final outputs were replayed against their saved inputs. These are ranking entries, including unresolved and alias contexts. V7 supplied the historical comparison baseline. |
| **Gemma writing experiments** | A later two-case test added early-versus-recent comparisons and tried longer locally generated outlooks. Both drafts passed formatting and failed factual or writing admission. Examples included confusing red-zone and goal-line measures, using the wrong denominator and making unsupported efficiency claims. The verified V7 wording was retained for those cases. |
| **GPT-OSS and Qwen comparison** | A small 11-case historical pilot compared local GPT-OSS 20B and Qwen 3.5 9B with V7 and a deterministic Python baseline. Mean rubric scores out of ten were 7.3 for GPT-OSS, 8.1 for Qwen, 7.8 for V7 and 8.1 for Python. Qwen won some head-to-head cases. GPT-OSS had a first-request timeout. Both models added inference latency. These results describe the sample and local setup. |
| **Deterministic Python Analyst** | Position-specific rules select supported role, risk and peer comparisons from qualified evidence. A 377-entry shadow produced 315 validated deterministic cards and 62 factual fallbacks. Subsequent isolated Airflow replay checked 377 archived entries, sampled 24 cards across display tiers and exercised the independent Injuries view. The normal Rankings workflow continues to use its existing path. Fresh-period rehearsal and production adoption remain pending. |

Python became the proposed default because the benchmark found no average gain over it from the strongest local challenger. Its decisions can be reproduced from the same evidence and validated before rendering. Limits include repeated advice, generic outlooks in thin samples, and reliance on the quality of upstream identity and usage joins. The renderer consumes admitted card text and the associated evidence receipt.

## Injury Intelligence

The injury workstream has an optional Ollama path for extracting and auditing claims from bounded, trusted sources. Deterministic checks validate the named player, game or reporting phase, literal source support and source precedence. Official status and observed participation control availability. Narrative claims can provide context, and conflicting or unsupported claims retain uncertainty or are withheld.

The factual workflow can run without inference. The recent installed return-path correction was accepted in an isolated replay that denied provider network and model calls. Optional research and model use remain subject to their own reviewed mode. The public demo has no inference dependency.

## Future direction

Use a deterministic Analyst as the comparison baseline for selective local model challenges. A future local agent could propose evidence-backed explanations for specific decision types, with the same claim validation and fallback rules. Start/sit recommendations remain planned.
