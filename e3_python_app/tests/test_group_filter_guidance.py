"""Verify the species filters and missing evidence cases described in the HOG controls."""

from unittest.mock import Mock

import duckdb
import pandas as pd
import pytest

from e3app import human_hogs as hogs
from e3app import taxonomy
from e3app.errors import AppError
from test_taxonomy import _nodes, _species_taxonomy


@pytest.mark.parametrize("field", [
    "required_exact_taxon_ids", "include_clade_taxon_ids", "only_clade_taxon_ids",
    "excluded_exact_taxon_ids", "excluded_clade_taxon_ids",
])
def test_absent_species_is_not_a_zero_count(field):
    """A known taxon absent from the queried data must be identified as unavailable."""
    filters = taxonomy.taxonomy_filters(**{field: (201,)})
    with pytest.raises(AppError, match="201 is not represented"):
        taxonomy.compile_taxonomy_filters(
            filters=filters, species_taxonomy=_species_taxonomy(), taxonomy_nodes=_nodes(),
            available_species=("grass_one",),
        )


@pytest.mark.parametrize("only,excluded,reason", [
    ((10, 20), (), "in common"),
    ((10,), (10,), "fully excluded"),
])
def test_impossible_species_selections_are_explained(only, excluded, reason):
    """Reject mutually exclusive filters before a user can mistake them for no hits."""
    filters = taxonomy.taxonomy_filters(
        only_clade_taxon_ids=only, excluded_clade_taxon_ids=excluded,
    )
    with pytest.raises(AppError, match=reason):
        taxonomy.compile_taxonomy_filters(
            filters=filters, species_taxonomy=_species_taxonomy(), taxonomy_nodes=_nodes(),
            available_species=("grass_one", "grass_two", "potato"),
        )


def test_species_identifiers_must_be_unambiguous():
    """Reject ambiguous input and malformed source fields while allowing empty separators."""
    for token in ("001", "0", "-1"):
        with pytest.raises(AppError, match="positive integers"):
            taxonomy.taxonomy_filters(required_exact_taxon_ids=(token,))
    assert taxonomy._lineage_ids(value="1;;10;") == {1, 10}
    with pytest.raises(AppError, match="malformed lineage"):
        taxonomy._lineage_ids(value="1;0")
    with pytest.raises(AppError, match="invalid taxon ID"):
        taxonomy.compile_taxonomy_filters(
            filters=taxonomy.taxonomy_filters(), taxonomy_nodes=_nodes(),
            species_taxonomy=_species_taxonomy().assign(taxon_id="unknown"),
            available_species=("potato",),
        )


@pytest.mark.parametrize("filename,loader", [
    ("taxonomy_nodes.tsv", taxonomy.load_taxonomy_nodes),
    ("species_taxonomy.tsv", taxonomy._load_packaged_species_taxonomy),
])
def test_missing_or_damaged_species_authority(tmp_path, monkeypatch, filename, loader):
    """The packaged labels cannot be used when their source file is missing or malformed."""
    monkeypatch.setattr(taxonomy, "files", Mock(return_value=tmp_path))
    path = tmp_path / "resources" / filename
    path.parent.mkdir()
    with pytest.raises(AppError, match="unavailable"):
        loader()
    path.write_text("name\nexample\n", encoding="utf-8")
    with pytest.raises(AppError, match="missing columns"):
        loader()
    if filename == "taxonomy_nodes.tsv":
        _nodes().assign(taxon_id=0).to_csv(path_or_buf=path, sep="\t", index=False)
        with pytest.raises(AppError, match="invalid taxon IDs"):
            loader()


def test_human_members_remain_accessible_without_optional_evidence(monkeypatch):
    """A minimal HOG still has members even if sequences, aliases or ranks are missing."""
    with duckdb.connect() as connection:
        collect = hogs.collect_human_hog_members
        with pytest.raises(AppError, match="scope"):
            collect(connection=connection, member_scope="other")
        with pytest.raises(AppError, match="between"):
            collect(connection=connection, maximum_rows=0)
        with pytest.raises(AppError, match="unavailable"):
            collect(connection=connection)
        connection.execute("CREATE TABLE hierarchical_membership(group_id VARCHAR)")
        with pytest.raises(AppError, match="required columns"):
            hogs._membership_cte(connection=connection)
        connection.execute("ALTER TABLE hierarchical_membership ADD COLUMN species VARCHAR")
        connection.execute("ALTER TABLE hierarchical_membership ADD COLUMN raw_identifier VARCHAR")
        connection.execute(
            "INSERT INTO hierarchical_membership VALUES ('N0.HOG1','Homo_sapiens','P1')"
        )
        connection.execute("CREATE TABLE prestructure_ranking(primary_group_id VARCHAR)")
        members = collect(connection=connection)
        assert members["ranking_availability"].tolist() == ["NOT_IN_CANDIDATE_RANKING"]
        assert members["ranking_position"].isna().all()
        connection.execute("ALTER TABLE prestructure_ranking ADD COLUMN final_rank INTEGER")
        connection.execute("INSERT INTO prestructure_ranking VALUES ('N0.HOG1', 2)")
        connection.execute("CREATE TABLE candidate_identifier_aliases(identifier_value VARCHAR)")
        connection.execute("CREATE TABLE candidate_group_member_sequences(group_id VARCHAR)")
        members = collect(connection=connection)
        assert members["ranking_position"].tolist() == [2]
        assert pd.isna(members.iloc[0]["final_score"])
        assert pd.isna(members.iloc[0]["final_pass"])
        assert pd.isna(members.iloc[0]["prestructure_pass"])
        connection.execute(
            "ALTER TABLE prestructure_ranking ADD COLUMN grant_aligned_final_pass BOOLEAN"
        )
        connection.execute("UPDATE prestructure_ranking SET grant_aligned_final_pass=FALSE")
        connection.execute(
            "CREATE OR REPLACE TABLE candidate_group_member_sequences AS "
            "SELECT * FROM hierarchical_membership"
        )
        members = collect(connection=connection)
        assert pd.isna(members.iloc[0]["is_input_candidate"])
        assert not bool(members.iloc[0]["final_pass"])
        connection.execute("INSERT INTO prestructure_ranking VALUES ('N0.HOG1', 3, TRUE)")
        summary = hogs.collect_human_hog_summary(connection=connection)
        assert bool(summary.iloc[0]["final_pass"])
        assert summary.iloc[0]["ranking_position"] == 2
        monkeypatch.setattr(hogs, "target_plant_species", Mock(return_value=()))
        with pytest.raises(AppError, match="no target plants"):
            collect(connection=connection)
