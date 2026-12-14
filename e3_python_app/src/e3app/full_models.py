"""Full native coordinate display and identity-checked portable review confidence."""

from __future__ import annotations

from hashlib import sha256
from io import StringIO
import json
import logging
import math

from Bio.PDB import MMCIFParser, PDBParser
from Bio.PDB.PDBExceptions import PDBConstructionException
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from e3app.errors import AppError
from e3app.pocket_review import _embedded_json_script
from e3app.whatres import MAX_COORDINATE_BYTES

LOGGER = logging.getLogger(__name__)
QUALITY_COLOURS = ("#d6632b", "#e2bc35", "#5bc0df", "#164ca1")
ATOM_FIELDS = ("chain", "number", "residue", "atom", "element", "x", "y", "z", "plddt", "polymer")


@st.cache_data(max_entries=6, show_spinner=False)
def full_model_atoms(*, content: bytes, filename: str) -> pd.DataFrame:
    """Read the first coordinate model with native residue labels and finite coordinates.

    Args:
        content: Original PDB or mmCIF bytes.
        filename: Model filename including its format suffix.

    Returns:
        Atom table. The Cα B factor is available for use with declared pLDDT sources.

    Raises:
        AppError: If the coordinate input is empty, invalid or too large.
    """
    if not content or len(content) > MAX_COORDINATE_BYTES:
        raise AppError("Choose a coordinate file between one byte and 20 MB.")
    cif = filename.lower().endswith((".cif", ".mmcif"))
    parser = (
        MMCIFParser(QUIET=True, auth_chains=True, auth_residues=True)
        if cif
        else PDBParser(QUIET=True, PERMISSIVE=False)
    )
    records = []
    try:
        model = next(parser.get_structure("model", StringIO(content.decode())).get_models())
        for chain in model:
            for residue in chain:
                hetero, number, insertion = residue.id
                label = f"{number}{insertion.strip()}"
                ca = residue.child_dict.get("CA")
                score = float(ca.bfactor) if ca is not None and not hetero.strip() else math.nan
                score = score if 0 <= score <= 100 else math.nan
                for atom in residue.get_unpacked_list():
                    coords = tuple(float(value) for value in atom.coord)
                    if not all(map(math.isfinite, coords)):
                        raise ValueError("Non-finite atom coordinates")
                    records.append(
                        (
                            chain.id.strip(),
                            label,
                            residue.resname,
                            atom.name,
                            atom.element,
                            *coords,
                            score,
                            not bool(hetero.strip()),
                        )
                    )
    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        StopIteration,
        AssertionError,
        OSError,
        PDBConstructionException,
    ) as exc:
        LOGGER.info("Could not parse coordinates in %s: %s", filename, exc)
        raise AppError("Could not read a complete coordinate model.") from exc
    if not records:
        raise AppError("The file contains no displayable atoms.")
    return pd.DataFrame.from_records(records, columns=ATOM_FIELDS)


def terminal_bounds(*, scores: list[float], threshold: float, minimum: int) -> tuple[int, int]:
    """Return sustained low-confidence terminal runs while retaining one residue.

    Args:
        scores: Ordered residue confidence, including NaN for unknown values.
        threshold: Strict low-confidence threshold.
        minimum: Minimum consecutive run at a terminus.

    Returns:
        Numbers of residues to hide at the N and C termini.
    """
    ends = []
    for ordered in (scores, reversed(scores)):
        length = 0
        for value in ordered:
            if not math.isfinite(value) or value >= threshold:
                break
            length += 1
        ends.append(length if length >= minimum else 0)
    n = min(ends[0], max(0, len(scores) - 1))
    return n, min(ends[1], max(0, len(scores) - n - 1))


def atom_figure(*, atoms: pd.DataFrame, confidence: bool) -> go.Figure:
    """Plot the native atoms with element or residue confidence colours.

    Args:
        atoms: Selected whole-model or visually trimmed atom rows.
        confidence: Use the declared pLDDT scale.

    Returns:
        Rotatable three-dimensional atom and backbone traces.
    """
    colours = atoms.element.map(
        {"C": "#758695", "O": "#c94f48", "N": "#385fb4", "S": "#b79620", "P": "#9e6420"}
    ).fillna("#9b91a5")
    if confidence:
        colours = (
            pd.cut(atoms.plddt, [-1, 50, 70, 90, 101], right=False, labels=QUALITY_COLOURS)
            .astype(object)
            .fillna("#999999")
        )
    records = atoms.loc[:, ["chain", "residue", "number", "atom"]].copy()
    records["quality"] = atoms.plddt.round(2).astype(str) if confidence else "unassigned"
    fig = go.Figure(
        go.Scatter3d(
            x=atoms.x,
            y=atoms.y,
            z=atoms.z,
            mode="markers",
            marker={"size": 2.3, "color": colours},
            name="Atoms",
            customdata=records.to_numpy(),
            hovertemplate="%{customdata[0]} %{customdata[1]}%{customdata[2]} · "
            "%{customdata[3]}<br>pLDDT %{customdata[4]}<extra></extra>",
        )
    )
    for chain, group in atoms.loc[atoms.polymer & atoms.atom.eq("CA")].groupby("chain"):
        backbone = group.drop_duplicates("number")
        fig.add_scatter3d(
            x=backbone.x,
            y=backbone.y,
            z=backbone.z,
            mode="lines",
            line={"color": "#999999", "width": 2},
            name=f"Chain {chain or 'blank'}",
        )
    fig.update_layout(
        height=480,
        scene={"aspectmode": "data", **{f"{axis}axis": {"visible": False} for axis in "xyz"}},
        showlegend=False,
        margin={"l": 0, "r": 0, "b": 0, "t": 0},
    )
    return fig


def show_full_model(*, content: bytes, filename: str, predicted: bool, key: str) -> bool:
    """Display the loaded native atoms and reversible per-chain terminal trims.

    Args:
        content: Native model bytes.
        filename: Coordinate filename.
        predicted: Source explicitly declares that Cα B factors contain pLDDT.
        key: Widget namespace.

    Returns:
        Whether the user or model provider identified pLDDT in this file.
    """
    digest = sha256(content).hexdigest()
    scope = f"{key}_{digest[:16]}"
    with st.expander("Full-atom 3D model, quality and trimming", expanded=True):
        st.download_button(
            "Download full coordinate file",
            data=content,
            file_name=filename,
            key=f"{scope}_atoms_download",
            on_click="ignore",
        )
        try:
            atoms = full_model_atoms(content=content, filename=filename)
        except AppError as exc:
            st.info(str(exc))
            return False
        quality = predicted or st.checkbox(
            "This model stores pLDDT in its Cα B factors",
            key=f"{scope}_is_plddt",
            help="For an original prediction confirm how confidence was stored. Experimental "
            "B factors measure displacement and have a different interpretation.",
        )
        colour = quality and st.checkbox(
            "Colour atoms by pLDDT", value=True, key=f"{scope}_colour",
            help=(
                "pLDDT estimates local confidence in a prediction. Grey positions have no "
                "available score."
            ),
        )
        st.caption(f"{len(atoms):,} atoms · SHA-256 {digest}")
        if atoms.atom.eq("CA").all():
            st.info("This file contains a Cα trace. Full coordinates include backbone and "
                    "side-chain atoms.")
        if quality:
            residues = atoms.loc[atoms.polymer].drop_duplicates(["chain", "number"])
            values = residues.plddt.dropna()
            if not values.empty:
                st.caption(f"Median residue pLDDT {values.median():.1f} · "
                           f"{len(values):,} of {len(residues):,} polymer residues assessed")
        if colour:
            st.caption(
                "pLDDT · orange <50 · yellow 50–<70 · light blue 70–<90 · "
                "dark blue ≥90 · grey unavailable"
            )
        chains = list(atoms.loc[atoms.polymer, "chain"].unique())
        if chains:
            chain = st.selectbox(
                "Chain to trim",
                options=chains,
                key=f"{scope}_chain",
                format_func=lambda value: value or "(blank chain)",
                help=(
                    "Choose which chain to crop for this view. Other chains keep their current "
                    "extent."
                ),
            )
            residues = atoms.loc[atoms.polymer & atoms.chain.eq(chain)].drop_duplicates("number")
            n, c = terminal_bounds(scores=residues.plddt.tolist(), threshold=70, minimum=10)
            options = ["Full chain", "Manual trim"]
            if quality and residues.plddt.notna().any():
                options.append("Suggested pLDDT trim")
            mode = st.radio(
                "Terminal display",
                options,
                horizontal=True,
                key=f"{scope}_trim",
                help="Suggested trimming hides runs of at least 10 terminal residues "
                "below pLDDT 70. It changes only the displayed atoms.",
            )
            if mode == "Manual trim" and len(residues) > 1:
                begin, end = st.slider(
                    "Visible residue interval (chain order)",
                    1,
                    len(residues),
                    (1, len(residues)),
                    key=f"{scope}_{chain}_interval",
                    help=(
                        "Select the first and last positions to keep in chain order. This only "
                        "changes the display."
                    ),
                )
            elif mode == "Suggested pLDDT trim":
                begin, end = n + 1, len(residues) - c
                st.caption(f"Chain {chain} · {n} N-terminal and {c} C-terminal residues hidden.")
            else:
                begin, end = 1, len(residues)
            visible = residues.number.iloc[begin - 1:end]
            atoms = atoms.loc[
                ~atoms.polymer | ~atoms.chain.eq(chain) | atoms.number.isin(visible)
            ]
        st.plotly_chart(atom_figure(atoms=atoms, confidence=bool(colour)), key=f"{scope}_plot")
    return quality


def review_model_quality(
    *, document: str, accession: str, species: str, digest: str, atoms: pd.DataFrame,
    allow_equivalent_trace: bool = False,
) -> str:
    """Add verified local pLDDT to a saved native trace without moving its atoms.

    Args:
        document: Portable group HTML.
        accession: Selected review accession.
        species: Recorded species.
        digest: SHA-256 of the full model.
        atoms: Native atom table from that same file.
        allow_equivalent_trace: Accept a fully identical Cα model in a different file format.

    Returns:
        HTML with pLDDT attached only to an unambiguously matched complete trace.
    """
    match = _embedded_json_script(document=document, element_id="reviewData")
    if match is None:
        return document
    try:
        payload = json.loads(match.group("payload"))
    except ValueError:
        return document
    if not isinstance(payload, dict) or not isinstance(payload.get("proteins"), list):
        return document
    proteins = [
        p
        for p in payload["proteins"]
        if isinstance(p, dict)
        and p.get("accession") == accession
        and p.get("species", species) == species
        and (p.get("model_sha256") == digest or allow_equivalent_trace)
    ]
    if len(proteins) != 1 or not isinstance(proteins[0].get("atoms"), list):
        return document
    # The review uses mmCIF label numbering; a native file can use different author IDs.
    # The file digest, amino acid and unique native coordinate identify the same Cα.
    by_point = {}
    for row in atoms.loc[atoms.polymer & atoms.atom.eq("CA")].itertuples():
        locator = (row.residue, round(row.x, 3), round(row.y, 3), round(row.z, 3))
        by_point[locator] = row.plddt if locator not in by_point else math.nan
    exact_file = bool(digest and proteins[0].get("model_sha256") == digest)
    if not exact_file and (len(by_point) != len(proteins[0]["atoms"]) or len(by_point) < 2):
        return document
    quality = []
    seen = set()
    for point in proteins[0]["atoms"]:
        try:
            locator = (point["resn"], *(round(float(point[axis]), 3) for axis in "xyz"))
        except (KeyError, TypeError, ValueError):
            return document
        if locator not in by_point or locator in seen:
            return document
        seen.add(locator)
        quality.append(by_point[locator])
    if not any(map(math.isfinite, quality)):
        return document
    proteins[0]["plddt_model_sha256"] = digest
    proteins[0]["plddt_match"] = "original file" if exact_file else "complete native Cα trace"
    for point, value in zip(proteins[0]["atoms"], quality, strict=True):
        if math.isfinite(value):
            point["plddt"] = value
    encoded = json.dumps(payload, separators=(",", ":")).replace("</", "<\\/")
    start, end = match.span("payload")
    return document[:start] + encoded + document[end:]


def reviewed_document(*, document: str, group_id: str) -> str:
    """Apply loaded, checksum-matched models to this group's portable HTML.

    Args:
        document: Native group review, used directly or as the source for a pair.
        group_id: Exact published group.

    Returns:
        Display document retaining all archived evidence and model coordinates.
    """
    for identity, stored in st.session_state.get("verified_review_models", {}).items():
        group, accession, species, digest = identity
        if group == group_id:
            filename, content, *equivalent = stored
            try:
                atoms = full_model_atoms(content=content, filename=filename)
            except AppError:
                continue
            document = review_model_quality(
                document=document,
                accession=accession,
                species=species,
                digest=digest,
                atoms=atoms,
                allow_equivalent_trace=bool(equivalent and equivalent[0]),
            )
    return document


def review_inventory(
    *, document: str, inventory: pd.DataFrame, rank: int, group_id: str
) -> pd.DataFrame:
    """Recover displayed member choices from older reviews with an incomplete inventory.

    Args:
        document: Selected portable group page.
        inventory: Recorded model index.
        rank: Group's review rank.
        group_id: Group identity from the review index.

    Returns:
        Inventory extended only for displayed accession/species pairs absent from the index.
    """
    match = _embedded_json_script(document=document, element_id="reviewData")
    if match is None:
        return inventory
    try:
        payload = json.loads(match.group("payload"))
    except ValueError:
        return inventory
    if not isinstance(payload, dict) or not isinstance(payload.get("proteins"), list):
        return inventory
    subset = inventory
    known = set()
    required = {"review_rank", "primary_group_id", "candidate_accession", "species_column"}
    if required.issubset(inventory):
        subset = inventory.loc[
            inventory.review_rank.eq(rank) & inventory.primary_group_id.eq(group_id)
        ]
        known = set(zip(subset.candidate_accession, subset.species_column))
    extras = []
    for item in payload["proteins"]:
        if not isinstance(item, dict) or not item.get("atoms"):
            continue
        accession, species = str(item.get("accession") or ""), str(item.get("species") or "")
        if accession and (accession, species) not in known:
            known.add((accession, species))
            extras.append(
                dict(
                    candidate_accession=accession,
                    species_column=species,
                    model_sha256=str(item.get("model_sha256") or ""),
                    review_rank=rank,
                    primary_group_id=group_id,
                )
            )
    return (
        pd.concat([inventory, pd.DataFrame(extras)], ignore_index=True) if extras else inventory
    )
