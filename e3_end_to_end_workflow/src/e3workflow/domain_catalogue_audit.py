"""Compare a proposed E3 catalogue with the recorded Stage 06 domain evidence."""

from __future__ import annotations

import argparse
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Sequence

import duckdb

from e3workflow.config import WorkflowConfig, load_config
from e3workflow.errors import WorkflowError
from e3workflow.io_utils import sha256_file, write_tsv
from e3workflow.production import load_domain_catalogue
from e3workflow.tabular import quote_literal

LOGGER = logging.getLogger(__name__)
MEMBER_KEY = "cluster_id, primary_group_type, primary_group_id, species_column, raw_identifier"
GROUP_KEY = "cluster_id, primary_group_type, primary_group_id"
NO_HIT = "ANNOTATED_NO_CATALOGUED_E3_DOMAIN"
UNKNOWN = "ANNOTATION_UNAVAILABLE"

MATCHES = f"""
    CREATE TEMP TABLE matches AS
    SELECT {MEMBER_KEY}, count(*) AS hit_count,
           count(*) FILTER (WHERE CAST(h.catalogue_match AS BOOLEAN)) AS old_hits,
           count(coalesce(d.id, i.id)) AS new_hits,
           string_agg(DISTINCT coalesce(d.id, i.id), '|' ORDER BY coalesce(d.id, i.id))
               AS matched_accessions
    FROM hits h
    JOIN targets USING (species_column)
    LEFT JOIN catalogue d ON d.id = split_part(h.entry_accession, '.', 1)
    LEFT JOIN catalogue i ON i.id = split_part(h.integrated_interpro_accession, '.', 1)
    GROUP BY {MEMBER_KEY}
"""
MEMBERS = f"""
    CREATE TEMP TABLE members AS
    SELECT {MEMBER_KEY}, s.member_accession, s.interpro_version,
           s.domain_support_status AS recorded,
           CASE WHEN m.new_hits > 0 THEN 'SUPPORTED'
                WHEN s.domain_support_status = '{UNKNOWN}' THEN '{UNKNOWN}'
                ELSE '{NO_HIT}' END AS proposed,
           s.e3_domain_accessions AS recorded_entries, m.matched_accessions,
           s.domain_hit_count, s.e3_domain_hit_count,
           coalesce(m.hit_count, 0) AS observed_hits, coalesce(m.old_hits, 0) AS observed_old
    FROM (SELECT * FROM summary JOIN targets USING (species_column)) s
    FULL OUTER JOIN matches m USING ({MEMBER_KEY})
"""
SPECIES = f"""
    CREATE TEMP TABLE species_support AS
    SELECT {GROUP_KEY}, species_column,
           count(*) AS members, count(*) FILTER (WHERE recorded != '{UNKNOWN}') AS assessed_members,
           bool_or(recorded = 'SUPPORTED') AS recorded_support,
           bool_or(proposed = 'SUPPORTED') AS proposed_support
    FROM members GROUP BY {GROUP_KEY}, species_column
"""
GROUPS = f"""
    WITH counts AS (
        SELECT {GROUP_KEY}, count(*) AS present_species,
               count(*) FILTER (WHERE assessed_members > 0) AS assessed_species,
               count(*) FILTER (WHERE recorded_support) AS recorded_supported_species,
               count(*) FILTER (WHERE proposed_support) AS proposed_supported_species
        FROM species_support GROUP BY {GROUP_KEY}
    ), fractions AS (
        SELECT *, recorded_supported_species / nullif(assessed_species, 0) AS recorded_fraction,
               proposed_supported_species / nullif(assessed_species, 0) AS proposed_fraction
        FROM counts
    )
    SELECT *, recorded_fraction >= ? AS recorded_domain_gate_pass,
           proposed_fraction >= ? AS proposed_domain_gate_pass,
           (coalesce(proposed_fraction, 0.5) - coalesce(recorded_fraction, 0.5)) * ?
               AS delta_weighted_prestructure_domain
    FROM fractions ORDER BY {GROUP_KEY}
"""


def compare_catalogue(
    *, config: WorkflowConfig, catalogue_path: Path, output_dir: Path
) -> None:
    """Replay an alternative catalogue on a completed Stage 06 and publish audit TSVs.

    Args:
        config: Configuration for the run that supplied the two Parquets.
        catalogue_path: Proposed exact-match Pfam and InterPro catalogue.
        output_dir: New directory for the audit, outside the workflow run.

    Raises:
        ValueError: If the summary and raw hit tables disagree or lack target members.
        OSError: If a file is missing or the destination is already in use.
        WorkflowError: If the catalogue or a workflow input cannot be read.
        duckdb.Error: If Stage 06 lacks the required schema.
    """
    run = config.run_root.resolve()
    output = output_dir.expanduser().resolve()
    if output.is_relative_to(run):
        raise ValueError("Choose an output directory outside the source workflow run.")
    if output.exists():
        raise FileExistsError(output)
    tables = run / "06_domains" / "tables"
    paths = {
        "domain_hits": (tables / "domain_hits.parquet").resolve(strict=True),
        "domain_summary": (tables / "domain_summary.parquet").resolve(strict=True),
        "proposed_catalogue": catalogue_path.resolve(strict=True),
        "run_configuration": config.source_path.resolve(strict=True),
    }
    settings = config.analysis.prioritisation
    catalogue = load_domain_catalogue(path=paths["proposed_catalogue"])
    LOGGER.info("Comparing %d catalogue entries against %s", len(catalogue), tables)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as tmp, duckdb.connect() as db:
        staged = Path(tmp) / "audit"
        staged.mkdir()
        db.execute("SET threads = 2")
        db.read_parquet(str(paths["domain_hits"])).create_view("hits")
        db.read_parquet(str(paths["domain_summary"])).create_view("summary")
        db.execute("CREATE TEMP TABLE targets (species_column VARCHAR PRIMARY KEY)")
        db.executemany("INSERT INTO targets VALUES (?)", [(x,) for x in settings.target_species])
        db.execute("CREATE TEMP TABLE catalogue (id VARCHAR PRIMARY KEY)")
        db.executemany("INSERT INTO catalogue VALUES (?)", [(x,) for x in catalogue])
        db.execute(MATCHES)
        db.execute(MEMBERS)
        bad = db.execute(
            f"SELECT count(*) FROM members WHERE recorded IS NULL OR "
            f"recorded NOT IN ('SUPPORTED', '{NO_HIT}', '{UNKNOWN}') OR "
            "CAST(domain_hit_count AS BIGINT) IS DISTINCT FROM observed_hits OR "
            "CAST(e3_domain_hit_count AS BIGINT) IS DISTINCT FROM observed_old OR "
            "(recorded = 'SUPPORTED') != (observed_old > 0) OR "
            f"(recorded = '{UNKNOWN}' AND observed_hits > 0)"
        ).fetchone()[0]
        duplicate = db.execute(
            f"SELECT 1 FROM members GROUP BY {MEMBER_KEY} HAVING count(*) > 1 LIMIT 1"
        ).fetchone()
        if bad or duplicate or not db.execute("SELECT 1 FROM members LIMIT 1").fetchone():
            raise ValueError("Incomplete or inconsistent Stage 06 hit and member tables.")
        db.execute(SPECIES)
        db.execute(
            "CREATE TEMP TABLE group_support AS " + GROUPS,
            [settings.minimum_domain_species_fraction] * 2 + [settings.domain_weight],
        )
        exports = {
            "member_changes": (
                f"SELECT {MEMBER_KEY}, member_accession, interpro_version, recorded, proposed, "
                "recorded_entries, matched_accessions FROM members WHERE recorded != proposed "
                f"ORDER BY {MEMBER_KEY}"
            ),
            "species_support": (
                f"SELECT * FROM species_support ORDER BY {GROUP_KEY}, species_column"
            ),
            "group_support": f"SELECT * FROM group_support ORDER BY {GROUP_KEY}",
        }
        for name, query in exports.items():
            path = quote_literal(value=staged / f"{name}.tsv")
            db.execute(f"COPY ({query}) TO {path} (FORMAT CSV, DELIMITER '\t', HEADER TRUE)")
        write_tsv(
            path=staged / "inputs.tsv",
            columns=("input", "path", "sha256"),
            rows=({"input": key, "path": str(path), "sha256": sha256_file(path=path)}
                  for key, path in paths.items()),
        )
        staged.rename(output)
    LOGGER.info("Published the catalogue comparison to %s", output)


def main(*, argv: Sequence[str] | None = None) -> int:
    """Compare a candidate catalogue with the results from one configured run.

    Args:
        argv: Named command-line options, or the process arguments when omitted.

    Returns:
        Zero on completion and one on an input or publication error.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--catalogue", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        compare_catalogue(
            config=load_config(path=args.config), catalogue_path=args.catalogue,
            output_dir=args.output_dir,
        )
    except (OSError, ValueError, WorkflowError, duckdb.Error) as exc:
        LOGGER.error("Domain catalogue comparison failed. %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
