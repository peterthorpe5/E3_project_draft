# Plant E3 domain catalogue review

**Implementation update.** Workflow v0.17.3 adopted all 27 additions listed here. The [Dundee replacement instructions](DUNDEE_DOMAINS37.md) list every added accession and describe how to verify its use in the new production run. The historical pilot below records the evidence behind that decision.

3 December 2026 · All-1972 workflow · Catalogue at `f8dc30f`, also checked on `main` at `49c5052`

**Recommendation. Expand the catalogue and rerun the domain evidence and ranking. First compare the two catalogues on the completed December Stage 06.** That comparison uses the downloaded annotations already on Dundee. The strongest control is the Arabidopsis auxin receptor TIR1. Its F-box is visible in both the project archive and the public annotation, but its Pfam signature is absent from the scoring list. In the historical Pfam comparison, its HOG gains evidence in all 12 target species. [Pinned catalogue](https://github.com/peterthorpe5/E3_project_draft/blob/f8dc30fff62c1bb4061fc245f1a399b922c3cdf6/e3_end_to_end_workflow/data/e3_domain_catalogue.tsv) · [TIR1 protein](https://www.uniprot.org/uniprotkb/Q570C0/entry) · [TIR1 domain annotations](https://plantgarden.jp/en/list/t3702/genome/t3702.G001/AT3G62980.1)

### What happened, in plain English

A plant protein can enter the search because it resembles a known ubiquitin-system protein. At a later step the workflow checks the existing InterPro and Pfam records of proteins in its evolutionary group. Each target species can earn one vote for a recognised E3-related domain. We had included the most familiar F-box and RING signatures, but several plant proteins use other well-characterised variants. Those proteins could therefore be in the dataset, have the relevant domain annotated, and still receive no domain credit. The same issue previously affected cereblon. Its CULT domain is already included in the catalogue examined here. [Workflow domain matching](https://github.com/peterthorpe5/E3_project_draft/blob/f8dc30fff62c1bb4061fc245f1a399b922c3cdf6/e3_end_to_end_workflow/src/e3workflow/production.py#L590-L678) · [Cereblon case report](https://github.com/peterthorpe5/E3_project_draft/blob/49c5052d33d2548d3d81659bef65cec83eda0303/e3_python_app/docs/Q5E916.md)

## Evidence in the project data

I joined sequence-level Pfam observations in the **September All-1972 signature archive** to its level-N0 OrthoFinder memberships and selected the 12 configured target plants. Each table cell counts distinct proteins, species or HOGs. One protein may carry several signatures and one HOG may contain many proteins. These rows overlap.

| Unlisted Pfam signature | What it detects | Target plant proteins | Target species | N0 HOGs |
| --- | --- | ---: | ---: | ---: |
| PF13639 | RING finger | 4,103 | 12 | 186 |
| PF12937 | F-box-like | 2,004 | 12 | 278 |
| PF13920 | C3HC4 RING finger | 855 | 12 | 34 |
| PF01485 | IBR region of an RBR architecture | 411 | 12 | 12 |
| PF18511 | F-box variant carried by TIR1 | 156 | 12 | 7 |
| PF12678 | RING-H2 signature carried by RBX1a | 65 | 12 | 12 |
| PF12861 | APC11 RING-H2 region | 21 | 11 | 1 |
| PF11793 | FANCL C-terminal region | 12 | 10 | 1 |

Applying **only the Pfam rows** of the original and proposed lists to these observations gives 1,853 additional species–HOG combinations in **428** of the 2,328 archived N0 HOGs with target-plant memberships. Of these, 327 had no observed baseline Pfam match. The archive includes groups beyond the selected production ranking. The counts measure recovered annotations and do not give the number of production ranks that move.

| Arabidopsis control | HOG in the archive | Target species present | With a baseline Pfam match | With a pilot Pfam match | Interpretation |
| --- | --- | ---: | ---: | ---: | --- |
| TIR1, Q570C0 | N0.HOG0001278 | 12 | 0 | 12 | PF18511 accounts for every gained species in this HOG. TIR1 recognises substrates in an SCF complex. |
| RBX1a, Q940X7 | N0.HOG0001079 | 12 | 0 | 12 | Q940X7 carries PF12678. Additional group members also carry APC11 or other RING profiles. The shared HOG does not give every member the identity RBX1a. |
| Cereblon, Q5E916 | N0.HOG0003902 | 11 | 0 | 0 | Its diagnostic CULT entry is InterPro IPR034750. A Pfam-only comparison cannot measure the corrected cereblon score. |

The bundle includes the 2,328-row HOG comparison, the per-accession counts and each accession decision. The complete December hit and summary Parquets are on Dundee. Only those files can establish the actual change from that run’s recorded scores. [TIR1](https://www.uniprot.org/uniprotkb/Q570C0/entry) · [RBX1a](https://www.uniprot.org/uniprotkb/Q940X7/entry) · [Cereblon in the September release](https://github.com/peterthorpe5/E3_project_draft/blob/49c5052d33d2548d3d81659bef65cec83eda0303/e3_python_app/docs/Q5E916.md)

## What the ten existing accessions recognise

| Existing exact entries | Role supported | Main limitation |
| --- | --- | --- |
| PF00097 | RING architecture, usually recruits a ubiquitin-loaded E2 | Many established plant RING profiles use other accessions. A motif alone gives no assay of enzyme activity. |
| PF00632 | HECT catalytic domain | Sound definition. An InterPro-only HECT record also merits credit. A functional catalytic cysteine is needed for transfer. |
| PF04564 | U-box architecture, E2 recruitment | An InterPro-only U-box record can be missed. Some U-box proteins act as ubiquitin-chain elongation factors. |
| PF00646 | F-box substrate receptor in an SCF complex | Omits four F-box Pfam profiles in the plant reference catalogue. |
| PF22605 | IBR-like region, including a parkin-like profile | Covers only part of RBR diversity. An isolated IBR region gives weaker evidence than the full RBR architecture. |
| PF00888, PF10557 | Cullin scaffold regions | Valid evidence of complex membership. A scaffold hit alone gives no information about which pocket recognises a substrate or ligand. |
| PF07525, PF17211 | SOCS-box or VHL-box complex assembly | Keep as separately labelled assembly evidence, particularly for human comparison. Human VHL normally recruits a CUL2 complex. |
| IPR034750 | Cereblon-type CULT domain | Retain the exact InterPro entry. Review the full cereblon-type architecture and ligand evidence separately. A generic Yippee/Mis18 or Lon-like match is insufficient. |

Sources for interpreting the classes include Hua’s published plant Pfam inventory, the Arabidopsis RING-family characterisation and the project’s catalogue. [Hua, 2023, Table 1](https://academic.oup.com/view-large/427077121) · [Stone et al., 2005](https://pubmed.ncbi.nlm.nih.gov/15644464/) · [Pinned catalogue](https://github.com/peterthorpe5/E3_project_draft/blob/f8dc30fff62c1bb4061fc245f1a399b922c3cdf6/e3_end_to_end_workflow/data/e3_domain_catalogue.tsv)

## Which additions should receive a vote?

The opt-in pilot contains **37 exact accessions**. It retains all ten published rows and adds 11 Pfam and 16 InterPro entries. An explicit InterPro entry matters when the cache contains an integrated or direct InterPro assignment without the corresponding Pfam hit. A Pfam line and its integrated InterPro line may describe the very same region.

| Evidence | Entries added to the pilot | Interpretation |
| --- | --- | --- |
| SCF substrate receptors | PF12937, PF13013, PF15966, PF18511, IPR001810, IPR041567 | Direct F-box or F-box-like profiles. The last InterPro entry is the COI1-type F-box. PF13013 and PF15966 have literature support even though neither was observed in the archived subset. |
| Additional RING signatures | PF13639, PF13920, PF13923, PF14634, PF12678, IPR018957 | E2-recruiting family evidence under the workflow’s existing RING policy. PF12678 gives a RING-H2 match. Assigning RBX identity requires more evidence. |
| Named RING subunits and families | IPR051031 for RBX, PF12861 and IPR024991 for APC11, PF11793 and IPR026850 for FANCL, IPR044286 and IPR049548 for SINA/SINAT | More specific than a generic zinc finger. APC11 is the RING subunit of APC/C. FANCL supplies the RING in the Fanconi complex. Arabidopsis SINAT5 has experimental evidence for ubiquitination. |
| RBR architecture | IPR044066 | The TRIAD supradomain describes RING1, IBR and Rcat (also called RING2). RING1 binds the E2 and the Rcat cysteine accepts ubiquitin. |
| Other catalytic or scaffold annotations | IPR000569 for HECT, IPR003613 for U-box, IPR001373 and IPR019559 for cullin | Covers specific integrated entries consistent with the existing biological definitions. |
| Named plant-relevant substrate adaptors | IPR045005 for BPM1–6, IPR033270 for DCAF1, IPR033312 for DDB2 | BPM proteins can recruit substrates to CUL3. DCAF1 and DDB2 have evidence for participation in plant CUL4–DDB1 complexes. These entries identify families. Ligand binding and substrate specificity need their own evidence. |

Family and role decisions draw on the plant reference inventory and experimental studies. [Plant Pfam inventory](https://doi.org/10.1093/jxb/erad354) · [TRIAD domain](https://prosite.expasy.org/PDOC51873) · [SINAT5](https://pubmed.ncbi.nlm.nih.gov/12226665/) · [BPM and CUL3](https://pubmed.ncbi.nlm.nih.gov/15618422/) · [DCAF1](https://pubmed.ncbi.nlm.nih.gov/18552200/) · [DDB2 and CUL4](https://doi.org/10.1111/j.1365-313X.2006.02810.x)

## Where a flat accession list falls short

| Evidence to inspect | Decision |
| --- | --- |
| Canonical IBR PF01485 or IPR002867, and the additional IBR profile PF22191 | Flag for architecture review. Look for RING1–IBR–Rcat on the **same protein**, or a curated RBR family or composite TRIAD call. Test the current policy of awarding PF22605 alone alongside the other IBR profiles. PF01485 occurred in 411 target proteins, whereas PF22605 occurred in 19. |
| Additional RING-like profiles PF12906, PF14570, PF17123 and PF13445, or the broad IPR001841 | Compare additional promotions against reviewed plant RINGs and non-ubiquitin controls. PF13445 appears in the U-box row of an older inventory and carries a RING-type description in the checked registry. Assigning a specific PUB identity from it alone would overstate the evidence. |
| BTB/POZ, MATH, BACK, Kelch or NPH3 | A characterised CUL3-binding family or corroborated multidomain arrangement can support a receptor. Individual folds are shared across unrelated families. NPH3 itself has experimental evidence as a CRL3 adaptor. |
| WD40 repeats and DWD/WDxR motifs | Require DDB1-binding family or architecture evidence and an independent orthology or functional assignment. PRL1 is a useful plant positive control. Plain WD40 is widespread. APC/C coactivators such as CDC20 and CCS52 also require their own family assignment. |
| SKP1/ASK, DDB1 and other core complex members | Report adaptor or scaffold participation separately in a recruiter shortlist. The paired SKP1 profiles PF01466 and PF03931 describe an SCF adaptor. The F-box subunit supplies substrate recognition. |
| F-box-associated LRRs or propellers, generic ARM/TPR, PHD/B-box, ubiquitin-binding or E2 domains | Keep as context. Look for diagnostic ligase or receptor evidence elsewhere on the protein. Broad RING/FYVE/PHD superfamily IPR013083 is particularly unsuitable for unconditional credit. For modifier specificity, Arabidopsis SIZ1 is a useful SUMO-pathway control. |
| Atypical plant ligases and N-degron machinery | Keep a curated exception list. Arabidopsis BIG and human UBR4 illustrate the limits of canonical RING/HECT scans. Human hemiRING-module biochemistry and plant genetic evidence should be labelled separately. |

An architecture rule cannot be implemented by putting its individual domains on separate positive rows. The present classifier awards support for **any** matching accession, regardless of the text in `evidence_role`. The pilot therefore keeps these conditional rules outside the active TSV. For a future ligand-recruitment shortlist, expose catalytic, substrate-receptor and scaffold evidence separately so a cullin-only hit is interpretable. [RBR architecture](https://prosite.expasy.org/PDOC51873) · [Plant DWD proteins](https://pmc.ncbi.nlm.nih.gov/articles/PMC2254929/) · [NPH3](https://pubmed.ncbi.nlm.nih.gov/21990941/) · [SIZ1](https://pmc.ncbi.nlm.nih.gov/articles/PMC6954211/) · [Plant BIG](https://doi.org/10.1093/plcell/koae117) · [Human UBR4](https://doi.org/10.1038/s41594-023-01192-4)

## What to rerun

1. **Replay the completed December Stage 06 first.** Use the command in `APPLY_AND_RUN.md`. It reads `domain_hits.parquet` and `domain_summary.parquet`, uses the original labels as the baseline, and applies the pilot to the same raw hits. It writes the changed members with triggering accessions, every species vote, the domain fraction and threshold crossing per discovery cluster and primary group, plus input checksums. This comparison can run while expression is processing.
2. **Inspect both controls and newly promoted groups.** Start with TIR1, RBX1a and Q5E916, then review the largest RING-family gains and groups crossing the 0.80 domain threshold. Inspect the actual triggering proteins in mixed HOGs. In this configuration the domain term contributes 0.20 of the pre-structure score. A change from 0/12 to 12/12 would add 0.20 with all other terms fixed. Multiple hits or paralogues in one species still give one vote. Missing annotations are excluded from the assessed denominator. Zero assessed species leaves the gate unknown and uses the workflow’s neutral 0.5 in the weighted score. Final rank also depends on expression, structure and the other groups.
3. **Use a fresh, named build for the accepted list.** Re-derive Stage 06, then Stage 08, the dependent structural selection and outputs, and Stages 10–11 for publication. The catalogue does not change Stage 07’s RNA-seq inputs. The standard full-release launcher re-derives Stage 07 in the sibling run. Keep the December expression recovery on its own configuration. Reuse established upstream discovery and orthology according to the source configuration. Proteins originally absent from the discovery and selected orthology groups would require a separate seed-coverage assessment.

[Production scoring](https://github.com/peterthorpe5/E3_project_draft/blob/49c5052d33d2548d3d81659bef65cec83eda0303/e3_end_to_end_workflow/src/e3workflow/prioritisation.py#L758-L877) · [Dundee full-release procedure](https://github.com/peterthorpe5/E3_project_draft/blob/49c5052d33d2548d3d81659bef65cec83eda0303/e3_end_to_end_workflow/docs/FULL_RELEASE_DUNDEE.md)

## Audit trail and scope

The pinned file and the inspected `main` file have the same Git blob, `323db7b160dfa7fda1e7803deaf6b131d9e9e4b4`. The protein reference panel used here centres on the 12 plant species in the All-1972 configuration. Human comparisons, pathogen effector ligases and ubiquitin-like modifier systems require their own scope. The pilot is a curated first revision. It cannot establish completeness of the plant ubiquitin ligase repertoire or biochemical activity for every matched protein.

The accession review records official entry names, entry types and parent mappings from the EMBL-EBI reference metadata that could be audited locally. The metadata file shipped in the 5.78–109.0 source tag identifies **its own subset as InterPro 108.0 / Pfam 38.1**. The published 109.0 release uses Pfam 38.2. The December comparison uses the actual accessions and integrated entries in each retained protein annotation, with the recorded InterPro version in the member output. [Reference metadata](https://github.com/ebi-pf-team/interproscan/tree/23bbe3929ce384c14f12bb3b88ccb10bfc3355dc/core/jms-implementation/support-mini-x86-32/work/kvs/idb) · [109.0 release notes](https://interproscan-docs.readthedocs.io/en/v5/ReleaseNotes.html)

The historical inputs are from `e3_all1972_evidence_provisional_complete_review_20260918.tar.gz`. The signature analysis masked label-defining domains. I recovered directly cited Pfam hits from `label_evidence_audit.tsv` (required or supporting domain from `domains.tsv`), combined them with `ASSESSED_WITH_HIT` rows in `domains.for_signature_analysis.tsv`, and removed duplicate protein–accession pairs. I used observed sequence hits regardless of the downstream training label and excluded evidence propagated by orthology. Species and HOG counts use only level N0 target-plant memberships. A zero in the historical sheets means that no qualifying Pfam hit was observed in those two sources. The original per-protein InterPro records are required to evaluate integrated-only support such as CULT.

| Historical input | SHA-256 |
| --- | --- |
| `label_evidence_audit.tsv` | `ae32d9d2fd592dec9c1a598aa00db139dd7c29a3a20b98694ef76d9c48bbc369` |
| `domains.for_signature_analysis.tsv` | `206149fae2136b108a57bfb9c4568c0c1ed08d4e93c69a23fb4d55d4ed303269` |
| `orthofinder_memberships.tsv` | `8aa02b714c3366c6bb28f7634c710b6f301908924048e89047ce1ba5f7c2b09b` |
