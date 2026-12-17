"""Run an explicit, read-only RNA-seq gap lookup from the E3 application."""

from __future__ import annotations

from hashlib import sha256
from io import BytesIO
import json
import logging
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

import duckdb
import pandas as pd
import streamlit as st

from e3app.config import AppConfig
from e3app.tpm_overlay import FOCUS, STAMP, STATE, attach_recoveries, recovery_rows

LOG = logging.getLogger(__name__)
FILES = ("recovery.tsv", "members.tsv", "contexts.tsv", "sources_used.tsv", "run.json")


class OfflineCacheError(ValueError):
    """A verified offline input is missing. A user may authorise a single download."""


def downloader_directory() -> Path:
    """Find the trusted sibling downloader or the operator's configured installation."""
    default = Path(__file__).resolve().parents[3] / "expression_downloader" / "inst" / "python"
    return Path(os.getenv("E3_TPM_DOWNLOADER") or default).expanduser().resolve()


def cache_directory() -> Path:
    """Return the cache path displayed to the user and passed to the child interpreter."""
    return Path(os.getenv("E3_TPM_CACHE") or "~/.cache/e3/tpm").expanduser().resolve()


def study_table(*, sources: pd.DataFrame, contexts: pd.DataFrame | None = None) -> pd.DataFrame:
    """List expression studies and count the measurements actually retrieved when available.

    Args:
        sources: Configured catalogue or the run's verified resource manifest.
        contexts: One row per measured gene and context, including measured zeros.

    Returns:
        One row per expression matrix, excluding design files and peptide references.
        Counts use unique genes within a study, avoiding double-counting protein isoforms.

    Raises:
        ValueError: A study is duplicated, unsupported or missing from the manifest.
    """
    studies = sources.loc[~sources["kind"].isin(["groups", "protein_reference"])].copy()
    kinds = {
        "atlas": "EMBL-EBI Expression Atlas",
        "leaf": "NCBI GEO",
        "root": "NCBI GEO",
        "seed": "NCBI GEO",
        "moss": "NCBI GEO",
    }
    keys = ["species", "study"]
    studies["TPM source"] = studies["kind"].map(kinds)
    valid = studies["url"].str.startswith(
        ("https://ftp.ebi.ac.uk/", "https://ftp.ncbi.nlm.nih.gov/")
    )
    if studies["TPM source"].isna().any() or studies.duplicated(keys).any() or not valid.all():
        raise ValueError("Unexpected TPM source or duplicate study.")
    columns = ["Plant", "TPM source", "Study", "Matrix"]
    if contexts is not None:
        counts = contexts.groupby(keys, sort=False).agg(
            Genes=("gene", "nunique"), Measurements=("gene", "size")
        )
        if not counts.index.isin(studies.set_index(keys).index).all():
            raise ValueError("A measurement has no matching TPM study.")
        studies = studies.join(counts, on=keys)
        for column in ("Genes", "Measurements"):
            studies[column] = studies[column].fillna(0).astype(int)
            columns.insert(-1, column)
    studies["Plant"] = studies["species"].str.replace("_", " ", regex=False)
    studies = studies.rename(columns={"study": "Study", "url": "Matrix"})
    return studies[columns].sort_values(["Plant", "Study"], ignore_index=True)


def show_studies(*, archive: bytes | None = None) -> None:
    """Show the catalogue before a lookup or the measured study evidence afterwards.

    Args:
        archive: The current result ZIP, or None to read the active catalogue.
    """
    options = dict(sep="\t", dtype=str, keep_default_na=False)
    try:
        if archive is None:
            path = downloader_directory().parent / "extdata" / "baseline_tpm.tsv"
            sources = pd.read_csv(path, **options)
            table = study_table(sources=sources)
            st.caption(
                f"{len(table)} studies cover {table['Plant'].nunique()} plants. "
                "This is a selected catalogue. A lookup uses only relevant studies."
            )
        else:
            with ZipFile(BytesIO(archive)) as bundle:
                sources = pd.read_csv(BytesIO(bundle.read("sources_used.tsv")), **options)
                contexts = pd.read_csv(BytesIO(bundle.read("contexts.tsv")), **options)
            table = study_table(sources=sources, contexts=contexts)
            if table.empty:
                st.info("No TPM matrix was scanned. Check the mapping status above.")
                return
            st.markdown("**Studies checked for this HOG**")
            st.caption(
                f"{int((table['Measurements'] > 0).sum())} of {len(table)} studies contributed "
                f"{len(contexts):,} gene-by-context measurements, including measured zeros. "
                "A study with no matching measurements supplies no expression call."
            )
        st.dataframe(
            table,
            hide_index=True,
            column_config={"Matrix": st.column_config.LinkColumn(display_text="Open file")},
        )
        references = sources.loc[sources["kind"] == "protein_reference"]
        if not references.empty:
            names = [
                f"{r.species.replace('_', ' ')} ({r.study})" for r in references.itertuples()
            ]
            st.caption("Ensembl Plants peptide references for gene matching · " + ", ".join(names))
    except (BadZipFile, OSError, ValueError, KeyError) as exc:
        LOG.warning("Cannot display TPM study information. %s", exc)
        st.warning("Study details are unavailable. Check the downloader and its catalogue.")


def fetch_gaps(*, database: Path, hog: str, online: bool) -> tuple[pd.DataFrame, bytes]:
    """Run the sibling downloader once using only operator-configured local paths.

    Args:
        database: Published DuckDB opened read-only in a separate process.
        hog: Exact root HOG identifier.
        online: Permit public accession and study requests for this lookup.

    Returns:
        Accession-level recovery report and verified evidence for later import.

    Raises:
        ValueError: On invalid input, failed lookup or inconsistent output.
    """
    if not re.fullmatch(r"N0\.HOG[0-9]+", hog):
        raise ValueError("Select an exact root HOG such as N0.HOG0006943.")
    script = downloader_directory() / "recover_missing_tpm.py"
    if not script.is_file():
        raise ValueError("Set E3_TPM_DOWNLOADER to the updated expression_downloader/inst/python.")
    cache = cache_directory()
    with TemporaryDirectory(prefix="e3_tpm_") as scratch:
        output = Path(scratch) / "result"
        command = [
            sys.executable,
            str(script),
            "--database",
            str(database.resolve()),
            "--hog",
            hog,
            "--cache-dir",
            str(cache),
            "--output-dir",
            str(output),
            "--max-accessions",
            "1000",
        ]
        if online:
            command.append("--fetch-public")
        proc = subprocess.run(command, text=True, capture_output=True, timeout=1800, check=False)
        if proc.returncode:
            if proc.returncode == 3 and not online:
                lines = proc.stderr.strip().splitlines()
                LOG.info("Incomplete offline cache for %s in %s", hog, cache)
                raise OfflineCacheError(lines[-1][:400] if lines else "Offline data missing.")
            LOG.warning("TPM lookup failed for %s: %s", hog, proc.stderr[-1200:])
            raise ValueError(
                proc.stderr.strip().splitlines()[-1][:400]
                if proc.stderr.strip()
                else "The expression downloader failed. See the server log."
            )
        run = json.loads((output / "run.json").read_bytes())
        if run.get("status") != "complete" or run.get("hog") != hog:
            raise ValueError("The downloader did not return this group.")
        report = pd.read_csv(output / "recovery.tsv", sep="\t", keep_default_na=False)
        buffer = BytesIO()
        with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
            for name in FILES:
                archive.write(output / name, arcname=name)
        return report, buffer.getvalue()


def reset_filters() -> None:
    """Discard only expression controls affected by a change in measured data."""
    for prefix in ("visual", "expression_section"):
        for field in ("candidates", "species", "context", "unit", "rows"):
            st.session_state.pop(f"{prefix}_heatmap_{field}", None)
    for field in ("columns", "species", "tissue", "metadata_status", "positive", "search"):
        st.session_state.pop(f"expression_context_{field}", None)
    st.session_state.pop("expression_exact_export_prepared", None)


def remember_recovery(*, identity: str, hog: str, archive: bytes) -> None:
    """Accept a successful result and refresh the linked tables on a fresh connection.

    Args:
        identity: Release fingerprint at the time of the lookup.
        hog: Exact group from the submitted form.
        archive: Locally generated verified TPM evidence.
    """
    try:
        result = recovery_rows(hog=hog, archive=archive)
    except (ValueError, KeyError, OSError, BadZipFile) as exc:
        LOG.warning("Cannot add recovered TPM for %s. %s", hog, exc)
        st.session_state.pop("e3_recovery_result", None)
        st.error(f"The tables were left unchanged. {exc}")
        return
    previous, records = st.session_state.get(STATE, (identity, {}))
    records = dict(records) if identity == previous else {}
    records.pop(hog, None)
    records[hog] = result
    st.session_state[STATE] = (identity, records)
    reset_filters()
    st.rerun()


def show_session(*, connection: duckdb.DuckDBPyConnection, config: AppConfig) -> None:
    """Apply current-session measurements to RNA-seq tables and both expression heatmaps.

    Args:
        connection: The current page's fresh, read-only DuckDB connection.
        config: Active release, fingerprinted independently of widget state.
    """
    from e3app.resource_browser import source_identity

    st.session_state.pop(FOCUS, None)
    st.session_state.pop(STAMP, None)
    if STATE not in st.session_state:
        return
    identity, records = st.session_state[STATE]
    same = identity == source_identity(config=config)
    if same and not st.button("Clear recovered TPM", key="e3_clear_tpm"):
        try:
            attach_recoveries(connection=connection, items=list(records.values()))
        except (duckdb.Error, ValueError) as exc:
            LOG.exception("TPM session could not be displayed")
            st.error(f"Showing original release data only. {exc}")
        else:
            st.session_state[FOCUS] = next(reversed(records))
            st.session_state[STAMP] = sha256(
                "".join(r.digest for r in records.values()).encode()
            ).hexdigest()
            st.info(
                "Tables, exports and heatmaps include recovered TPM in this session for "
                + ", ".join(records)
                + ". The tpm_origin column distinguishes recovered and release data. "
                "Saved rankings and the original DuckDB are unchanged."
            )
            return
    st.session_state.pop(STATE, None)
    st.session_state.pop("e3_recovery_result", None)
    reset_filters()


def show_recovery(*, config: AppConfig, hog: str, identity: str) -> bytes | None:
    """Present separate exploratory evidence with explicit network consent and scoped caching.

    Args:
        config: Current read-only release configuration.
        hog: Submitted group ID.
        identity: Fingerprint for the active release.

    Returns:
        The newly fetched archive for integration once, or None on subsequent reruns.
    """
    if not config.resource_duckdb or not re.fullmatch(r"N0\.HOG[0-9]+", hog):
        return
    with st.expander("Find missing TPM for this HOG"):
        st.markdown(
            "**TPM measurements** come from EMBL-EBI Expression Atlas baseline matrices "
            "and NCBI Gene Expression Omnibus (GEO) study files. Atlas values use the "
            "reported context median. GEO values use the median across replicates."
        )
        with st.popover("Which studies and gene references are available?"):
            st.write(
                "The lookup reuses unique gene IDs where possible. UniProtKB cross-references "
                "to Ensembl Plants, TAIR and Gramene help link protein accessions to genes. "
                "For some plants, we match the full peptide to the Ensembl Plants release "
                "used by the study. These resources supply identifiers and sequences only."
            )
            show_studies()
        st.caption(
            "All HOG members are checked for gaps. The lookup leaves this release and its "
            "ranks unchanged. No matching measurement means unknown expression."
        )
        online = st.checkbox(
            "Allow public downloads for this lookup",
            key=f"tpm_online_{identity}_{hog}",
            help="Sends public protein accessions to UniProtKB. Downloads checked RNA-seq "
            "and reference files from EBI and NCBI as needed. The database stays local. "
            "Leave unticked to use only the verified cache.",
        )
        cache = cache_directory()
        if online:
            st.caption("Verified local files will be reused. Missing files can be downloaded.")
        else:
            st.caption("Offline mode. Only verified local files will be used.")
            if not cache.is_dir():
                st.info(
                    "No local cache folder found. Allow public downloads above or install "
                    "the supplied offline cache before searching."
                )
        st.caption(f"TPM cache on the machine running E3 · {cache}")
        key = "e3_recovery_result"
        scope = (identity, hog)
        retry = st.session_state.pop("e3_retry_once", None) == scope
        fetched = False
        if st.button("Find missing TPM", key=f"tpm_lookup_{identity}_{hog}") or retry:
            st.session_state.pop(key, None)
            try:
                with st.spinner("Checking accession matches and measured contexts…"):
                    frame, archive = fetch_gaps(
                        database=config.resource_duckdb,
                        hog=hog,
                        online=online or retry,
                    )
                st.session_state[key] = (identity, hog, frame, archive)
                fetched = True
            except OfflineCacheError as exc:
                st.warning(f"Offline lookup stopped. {exc}")
                st.write(
                    "To stay offline, install the verified cache in the folder shown above "
                    "or set E3_TPM_CACHE before starting E3. To retry online once, the app "
                    "may send public accessions to UniProtKB and download files from EBI "
                    "and NCBI. Your DuckDB stays local."
                )
                st.button(
                    "Download missing files and retry once",
                    key=f"tpm_retry_{identity}_{hog}",
                    on_click=st.session_state.update,
                    kwargs={"e3_retry_once": scope},
                )
            except (ValueError, OSError, subprocess.SubprocessError) as exc:
                LOG.warning("Recovery unavailable for %s: %s", hog, exc)
                st.warning(f"Could not complete the TPM lookup. {exc}")
        cached = st.session_state.get(key)
        if not cached or cached[:2] != (identity, hog):
            return
        frame, archive = cached[2:]
        if frame.empty:
            st.info("No eligible missing TPM records were found for this group.")
            return
        measured = int((frame["status"] == "MEASURED").sum())
        st.success(f"Measured TPM for {measured} of {len(frame)} records checked")
        st.caption(
            "Broad expression requires ≥0.5 TPM in at least half the measured contexts. "
            "This preview uses the recovery studies only. Zero is measured. Blank is unknown."
        )
        st.dataframe(frame, hide_index=True)
        show_studies(archive=archive)
        st.download_button(
            "Download recovery evidence and study records (ZIP)",
            data=archive,
            file_name=f"{hog}_TPM_recovery.zip",
            mime="application/zip",
            on_click="ignore",
        )
        return archive if fetched and measured else None
