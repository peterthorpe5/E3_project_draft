"""Labelled RNA-seq coverage and within-study tissue plots."""

from __future__ import annotations

from html import escape

import pandas as pd
import plotly.graph_objects as go

from e3app.errors import AppError

COVERAGE_LABELS = {
    "species": "Species",
    "recorded_proteins": "Recorded proteins",
    "uniquely_mapped": "Uniquely mapped",
    "measured_proteins": "With measurements",
    "without_measurements": "Without measurements",
    "broad_support": "Broad support",
}


def coverage_figure(*, counts: pd.DataFrame) -> go.Figure:
    """Plot distinct members and the subset with measurement evidence.

    Args:
        counts: One row per recorded species in the exact lookup.

    Returns:
        Grouped horizontal bars with count units on the horizontal axis.

    Raises:
        AppError: If the input lacks the required coverage fields.
    """
    fields = ("recorded_proteins", "measured_proteins")
    if counts.empty or not {"species", *fields}.issubset(counts):
        raise AppError("A species and both protein counts are required to plot coverage.")
    labels = counts["species"].fillna("").astype(str).str.strip().replace("", "Unassigned")
    figure = go.Figure()
    for field, colour in zip(fields, ("#5079AE", "#068475"), strict=True):
        name = COVERAGE_LABELS[field]
        figure.add_bar(
            name=name,
            x=counts[field].tolist(),
            y=labels.tolist(),
            orientation="h",
            marker_color=colour,
            hovertemplate="%{y}<br>" + name + " · %{x:,d}<extra></extra>",
        )
    figure.update_layout(
        barmode="group",
        height=max(260, 135 + 46 * len(counts)),
        margin=dict(l=8, r=18, t=16, b=12),
        legend=dict(orientation="h", y=1.03, yanchor="bottom"),
        xaxis=dict(
            title="Number of distinct proteins",
            rangemode="tozero",
            tickformat=",d",
            dtick=1 if counts["recorded_proteins"].max() <= 10 else None,
            automargin=True,
        ),
        yaxis=dict(
            type="category",
            autorange="reversed",
            automargin=True,
            tickmode="array",
            tickvals=labels.tolist(),
            ticktext=labels.str.replace("_", " ", regex=False).tolist(),
        ),
    )
    return figure


def tissue_figure(*, profile: pd.DataFrame, unit: str) -> go.Figure:
    """Show the median of recorded observations for each tissue in one study.

    Args:
        profile: Tissue medians and their denominators from one study selection.
        unit: Recorded expression unit, if available.

    Returns:
        Horizontal bars with tissue names and explicit measurement units.

    Raises:
        AppError: If medians or their denominators are unavailable.
    """
    fields = {"tissue", "median_of_recorded_values", "proteins", "observations"}
    if profile.empty or not fields.issubset(profile):
        raise AppError("Tissue medians require protein and observation counts.")
    axis = f"Median expression ({escape(unit.strip()) or 'unit unreported'})"
    figure = go.Figure()
    figure.add_bar(
        name=axis,
        x=profile["median_of_recorded_values"].tolist(),
        y=profile["tissue"].tolist(),
        orientation="h",
        marker_color="#068475",
        customdata=profile[["proteins", "observations"]].values.tolist(),
        hovertemplate=(
            "%{y}<br>" + axis + " · %{x:.5g}<br>Proteins · %{customdata[0]:,d}"
            "<br>Observations · %{customdata[1]:,d}<extra></extra>"
        ),
    )
    figure.update_layout(
        height=max(210, 92 + 32 * len(profile)),
        margin=dict(l=8, r=18, t=12, b=12),
        showlegend=False,
        xaxis=dict(title=axis, rangemode="tozero", automargin=True),
        yaxis=dict(type="category", autorange="reversed", automargin=True),
    )
    return figure
