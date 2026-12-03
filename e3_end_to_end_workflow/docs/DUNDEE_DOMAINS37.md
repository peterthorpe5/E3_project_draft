# Rebuild All-1972 with the expanded plant E3 catalogue

Workflow v0.17.3 makes all 27 reviewed additions active in `data/e3_domain_catalogue.tsv`. The production file contains 37 distinct accessions. This Dundee build starts a new All-1972 run and pins that file in its configuration. The existing E3 Python app can open the resulting release.

## What now earns domain support?

Stage 06 checks the accession on each downloaded domain annotation and its integrated InterPro accession. A matching plant protein supplies domain evidence for its species within its group. Several matching domains or paralogues in the same species still contribute a single species vote. The ranking combines this evidence with the other recorded terms.

| Evidence | Newly credited accessions |
| --- | --- |
| F-box substrate receptors, including the TIR1 F-box | PF12937, PF13013, PF15966, **PF18511**, IPR001810, IPR041567 |
| RING and RBX | PF13639, PF13920, PF13923, PF14634, PF12678, IPR018957, IPR051031 |
| APC11 and FANCL | PF12861, IPR024991, PF11793, IPR026850 |
| RBR TRIAD architecture | IPR044066 |
| HECT and U-box | IPR000569, IPR003613 |
| Cullin scaffolds | IPR001373, IPR019559 |
| Plant SINA/SINAT | IPR044286, IPR049548 |
| Named BPM, DCAF1 and DDB2 substrate receptors | IPR045005, IPR033270, IPR033312 |

The ten earlier entries are retained. These include cereblon's CULT domain, IPR034750, relevant to Arabidopsis Q5E916 in N0.HOG0003902. Catalogue matches retain their distinct annotations for catalysis, recruitment, scaffolds, receptors and architecture. An isolated historical IBR signature (PF01485, PF22191 or IPR002867) warrants inspection for the wider RBR architecture. Its occurrences are exported separately. Generic WD40 repeats, BTB and other shared domains also require additional evidence before assigning an E3 role. See the [scientific review](DOMAIN_CATALOGUE_REVIEW_20261203.md) and the [accession decisions and sources](domain_catalogue_decisions_20261203.tsv).

## Start the new Dundee build

Copy `E3_workflow_v0.17.3_domains37_Dundee_20261203.zip` to the project directory below using your usual Dundee transfer method. Run this on the **Dundee login node**. The ZIP supplies the catalogue and replacement code directly and uses the project's installed v0.17.2 or v0.17.3 workflow. The app and workflow use separate Conda environments.

```bash
cd /gpfs/uod-scale-01/cluster/gjb_lab/pthorpe001/2026_E3_protac &&
  unzip -o E3_workflow_v0.17.3_domains37_Dundee_20261203.zip &&
  cd E3_workflow_v0.17.3_domains37_Dundee_20261203 &&
  sha256sum --check SHA256SUMS &&
  bash DUNDEE_BUILD.sh replace
```

After the v0.17.3 patch is installed on Dundee, the equivalent repository command is `bash e3_end_to_end_workflow/scripts/replace_all1972_dundee.sh replace` from the repository root. Use the same checkout and Conda environment for the lifetime of a controller. The Mac instructions in the ZIP cover applying, testing, committing and pushing the workflow change to `main`.

### What the replacement does

1. It reads the existing `grant_aligned_all1972_cult_rnaseq_20261202.yaml` and writes the new sibling `grant_aligned_all1972_domains37_rnaseq_20261203.yaml`. Relative paths retain their original base. A receipt in the adjacent `.inputs` directory records the source configuration, job resources, RNA-seq decision and catalogue checksum. Running `bash DUNDEE_BUILD.sh prepare` on its own performs just this step.
2. The file used by Stage 06 is the snapshot `grant_aligned_all1972_domains37_rnaseq_20261203.inputs/catalogue.tsv`. The required SHA-256 is `8b07aeab006e4846c5d4c12f63802fe1de2f14be1e761f15984dbd7dca11454f`. The launcher checks this before it can cancel a job.
3. It checks the identity of controller **634817** against the previous run's receipt and live queue. It cancels that controller and identifiable workers belonging to its Snakemake run, waits for them to drain, then unlocks Snakemake. Other jobs sharing the checkout block the unlock and are reported for inspection. The recent worker IDs in the supplied log are queried for accounting only.
4. It performs the Slurm dry run and submits one replacement controller, using the **barton** account and partition. The default is up to **150 concurrent jobs**. If Stage 07 needs to derive expression again, it requests **8 threads, 256,000 MB and 24 hours**. To choose a different site allocation, set `E3_MAX_JOBS`, `E3_EXPRESSION_THREADS`, `E3_EXPRESSION_MEMORY_MB` and `E3_EXPRESSION_RUNTIME_MINUTES` before the first preparation and keep those values for the run. Slurm controls how many workers start.
5. Completed 2 December RNA-seq can be reused when the old configuration matches its manifest, each required output matches its checksum and the tissue table contains measured, mapped values. Genuine measured zeroes qualify. Otherwise Stage 07 derives the tables from the Atlas manifest named in the December configuration. Stage 06 classification, shortlist and ranks, structure analyses, integration, app resource and the configured plant and human/plant review bundles run for the new release.
6. After new submission is recorded, incomplete ligandability and alignment shard directories move to the old run's `workflow_control/retired_shards_634817/`. The completed September baseline is used for release verification. To reclaim space from those two retired directories, use `bash DUNDEE_BUILD.sh purge-retired-shards`. Keep the previous run and shared parent resources available for provenance.

## Confirm what the scientists will see

From the extracted directory, use the following commands at the indicated times.

| When | Command | What it reports |
| --- | --- | --- |
| After submission | `bash DUNDEE_BUILD.sh status` | New controller, job state and logs |
| After Stage 06 publishes | `bash DUNDEE_BUILD.sh domains` | Verifies every observed hit's match, family and role against the frozen 37 entries. Writes counts for all 37 accessions and an IBR review with residue coordinates. Zero counts are reported. |
| After a failed or interrupted replacement controller | `bash DUNDEE_BUILD.sh resume` | Checks the new run's locks and resumes the existing replacement. |
| After the entire workflow and both reviews complete | `bash DUNDEE_BUILD.sh verify` | Rechecks the domain hits, audits the DuckDB against the completed baseline, and checks both portable reviews. |

The run directory is `analysis/e3_end_to_end_runs/grant_aligned_all1972_domains37_rnaseq_20261203/` under the project. Inspect `qc/expanded_domain_catalogue.tsv`, `qc/rbr_architecture_review.tsv`, `qc/full_release_comparison.tsv` and `qc/full_release_rank_changes.tsv` there. The app's primary resource is `10_integrated_resource/duckdb/e3_integrated_resource.duckdb`. In the app, set **Data source paths** to the new database and the two review folders printed by `verify`. A useful control is TIR1 (Q570C0, N0.HOG0001278). Use the released rank comparison to evaluate how its HOG and cereblon's HOG actually moved.
