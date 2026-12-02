"""Regression tests for exact HOG resolution and RNA-seq interrogation."""

from pathlib import Path

import duckdb
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from e3app.evidence_inspector import (
    CONTEXT,
    MAPPING,
    SUMMARY,
    atlas_context_query,
    expression_distribution,
    member_rank_evidence,
    ranking_evidence,
    scoped_expression,
    tissue_profile,
)
from e3app.protein_dossier import resolve_search_groups
from e3app.result_queries import build_search_queries, resource_schema
from test_resource_browser import _open_page, _submit_search


@pytest.fixture
def cereblon_release(resource_db: Path) -> Path:
    """Add a real-case-shaped membership collision and an accession-linked domain."""
    with duckdb.connect(str(resource_db)) as conn:
        conn.execute("ALTER TABLE hierarchical_membership ADD COLUMN parsed_accession VARCHAR")
        conn.execute(
            "INSERT INTO hierarchical_membership VALUES "
            "('N0.HOG0003902','Arabidopsis_thaliana','sp|Q5E916|CRBN_ARATH','Q5E916'), "
            "('N0.HOG0000000','Glycine_max','sp|P12345|OTHER','P12345')"
        )
        conn.execute(
            "INSERT INTO candidate_group_member_sequences BY NAME SELECT "
            "'N0.HOG0000000' AS group_id, 'Glycine_max' AS species, 'P12345' AS parsed_accession, "
            "'Q5E916' AS candidate_accessions_for_cluster"
        )
        conn.execute(
            "CREATE TABLE final_evolutionary_candidate_prioritisation AS SELECT "
            "'N0.HOG0003902' AS primary_group_id, 416 AS final_evolutionary_rank"
        )
        conn.execute(
            "CREATE TABLE domain_hits AS SELECT 'N0.HOG0003902' AS primary_group_id, "
            "'Q5E916' AS member_accession, 'IPR034750' AS entry_accession, false AS catalogue_match"
        )
    return resource_db


def test_exact_member_and_its_group_win_over_colisted_seed(cereblon_release: Path) -> None:
    """An accession co-listed in a different group cannot change the first result."""
    with duckdb.connect(str(cereblon_release)) as conn:
        schema = resource_schema(connection=conn)
        queries = build_search_queries(connection=conn, terms=("Q5E916", "P12345"), mode="exact")
        assert resolve_search_groups(connection=conn, queries=queries, schema=schema) == (
            "N0.HOG0003902",
            "N0.HOG0000000",
        )
        frames = ranking_evidence(connection=conn, schema=schema, group_id="n0.hog0003902")
        assert (
            frames["final_evolutionary_candidate_prioritisation"].final_evolutionary_rank[0]
            == 416
        )
        assert not ranking_evidence(connection=conn, schema={}, group_id="unknown")
        member = member_rank_evidence(
            connection=conn, schema=schema, group_id="N0.HOG0003902", accession="q5e916"
        )
        assert member["domain_hits"].entry_accession.tolist() == ["IPR034750"]
        assert not member_rank_evidence(
            connection=conn, schema=schema, group_id="N0.HOG0000000", accession="Q5E916"
        )


def test_resubmitted_search_opens_matching_dossier_and_member(cereblon_release, monkeypatch):
    """Exercise search, changed input, selection reset and evidence controls in Streamlit."""
    app = _open_page(
        resource_db=cereblon_release, monkeypatch=monkeypatch, page="Protein & HOG search"
    )
    _submit_search(app=app, text="P12345")
    assert app.selectbox(key="search_dossier_group").value == "N0.HOG0000000"
    _submit_search(app=app, text="Q5E916")
    assert app.selectbox(key="search_dossier_group").value == "N0.HOG0003902"
    app.button(key="rank_reasons_N0.HOG0003902").click().run()
    assert not app.exception
    assert any("Q5E916" in item.value for item in app.markdown)
    assert any(
        "entry_accession" in item.value and "IPR034750" in item.value.entry_accession.tolist()
        for item in app.dataframe
    )


def test_rnaseq_units_duplicates_unmeasured_species_and_legacy(resource_db: Path) -> None:
    """Follow actual membership through HOG, OG and Atlas gene queries with distinct rows."""
    with duckdb.connect(str(resource_db)) as conn:
        conn.execute(
            f"INSERT INTO {CONTEXT} SELECT * REPLACE ('other' AS cluster_id) FROM {CONTEXT}"
        )
        conn.execute(
            f"UPDATE {CONTEXT} SET expression_value=0 WHERE experiment_accession='E-MTAB-1'"
        )
        schema = resource_schema(connection=conn)
        query = scoped_expression(schema=schema, scope="HOG / OG", term="n0.hog0001")
        rows = expression_distribution(connection=conn, queries=query, schema=schema).set_index(
            "species"
        )
        assert rows.loc["Arabidopsis_thaliana", "measured_proteins"] == 1
        assert rows.loc["Oryza_sativa", "without_measurements"] == 1
        context = query[CONTEXT]
        assert conn.execute(context.sql, context.parameters).fetchdf().shape[0] == 2
        gene = scoped_expression(schema=schema, scope="Atlas gene", term="at1g31090")[CONTEXT]
        assert len(conn.execute(gene.sql, gene.parameters).fetchall()) == 2
        og = scoped_expression(schema=schema, scope="HOG / OG", term="OG0001686")[CONTEXT]
        assert len(conn.execute(og.sql, og.parameters).fetchall()) == 2
        studies = tissue_profile(connection=conn, query=context)
        assert len(studies) == 2
        tissue = tissue_profile(connection=conn, query=context, study=tuple(studies.iloc[0]))
        assert tissue.tissue.tolist() == ["leaf"]
        assert tissue.median_of_recorded_values.tolist() == [0]
        assert tissue.observations.tolist() == [1]
        assert scoped_expression(schema=schema, scope="unknown", term="1") == {}
        assert scoped_expression(schema=schema, scope="Protein", term=" ") == {}
        legacy = {SUMMARY: schema[SUMMARY]}
        queries = scoped_expression(schema=legacy, scope="Protein", term="Q9SA03")
        assert (
            expression_distribution(
                connection=conn, queries=queries, schema=legacy
            ).broad_support[0]
            == 1
        )
        assert expression_distribution(connection=conn, queries={}, schema={}).empty


def test_scoped_atlas_sidecar_joins_species_and_gene_once() -> None:
    """A repeated cluster and shared gene spelling cannot import another species."""
    genes = pd.DataFrame(
        [("arabidopsis", "Q5E916", "G1")] * 2,
        columns=["species_column", "member_accession", "gene_id"],
    )
    with duckdb.connect() as conn:
        conn.execute(
            "CREATE TABLE atlas_expression_with_sample_metadata AS "
            "SELECT * FROM (VALUES ('Arabidopsis','g1',0),('Rice','g1',22)) "
            "t(species_column,gene_id,expression_value)"
        )
        query = atlas_context_query(connection=conn, mappings=genes)
        assert conn.execute(query.sql).fetchall() == [("Q5E916", "Arabidopsis", "g1", 0)]


def test_expression_page_reads_raw_and_integrated_contexts(resource_db, tmp_path, monkeypatch):
    """Follow a HOG through the running app and prepare the separate Atlas download."""
    atlas = tmp_path / "atlas.duckdb"
    with duckdb.connect(str(atlas)) as conn:
        conn.execute(
            "CREATE TABLE atlas_expression_with_sample_metadata AS "
            "SELECT 'Arabidopsis_thaliana' AS species_column, 'AT1G31090' AS gene_id, "
            "'leaf' AS organism_part, 0 AS expression_value"
        )
    with duckdb.connect(str(resource_db)) as conn:
        conn.execute(
            f"CREATE TABLE {MAPPING} AS SELECT DISTINCT species_column, member_accession, "
            f"gene_id AS matched_gene_ids, 'MAPPED_UNIQUE' AS mapping_status FROM {CONTEXT}"
        )
    monkeypatch.setenv("E3_RESOURCE_DUCKDB", str(resource_db))
    monkeypatch.setenv("E3_EXPRESSION_DUCKDB", str(atlas))
    script = Path(__file__).resolve().parents[1] / "src/e3app/streamlit_app.py"
    app = AppTest.from_file(str(script), default_timeout=30).run()
    section = "🟢 2 · Candidate discovery"
    app.radio(key="e3_navigation_stage").set_value(section).run()
    app.radio(key=f"e3_navigation_page_{section}").set_value("Expression").run()
    next(box for box in app.radio if box.label == "Look up by").set_value("HOG / OG")
    next(box for box in app.text_input if box.label.startswith("Exact accession")).set_value(
        "N0.HOG0001"
    )
    next(button for button in app.button if button.label == "Find RNA-seq evidence").click().run()
    assert not app.exception
    assert any("without_measurements" in frame.value for frame in app.dataframe)
    assert any("median_of_recorded_values" in frame.value for frame in app.dataframe)
    app.checkbox(key="expression_raw_query").check().run()
    app.button(key="expression_raw_export_prepare").click().run()
    assert not app.exception
    assert app.session_state["expression_raw_export_prepared"][1]


def test_legacy_identifier_members_and_empty_or_ambiguous_expression():
    """Support protein records with only a UniProt FASTA identifier and partial schemas."""
    with duckdb.connect() as conn:
        conn.execute(
            "CREATE TABLE hierarchical_membership AS SELECT * FROM (VALUES "
            "('H','a','sp|Q5E916|CRBN'),('H','b','local')) "
            "t(group_id,species,raw_identifier)"
        )
        conn.execute(
            f"CREATE TABLE {MAPPING} AS SELECT * FROM (VALUES "
            "('a','Q5E916','AMBIGUOUS','G1;G2')) "
            "t(species_column,member_accession,mapping_status,matched_gene_ids)"
        )
        schema = resource_schema(connection=conn)
        query = scoped_expression(schema=schema, scope="Atlas gene", term="g2")[MAPPING]
        assert conn.execute(query.sql, query.parameters).fetchone()[1] == "Q5E916"
        result = scoped_expression(schema=schema, scope="HOG / OG", term="H")
        data = expression_distribution(connection=conn, queries=result, schema=schema)
        assert data.measured_proteins.tolist() == [0, 0]
        assert data.uniquely_mapped.tolist() == [0, 0]
        members = result["members"]
        assert {r[1] for r in conn.execute(members.sql, members.parameters).fetchall()} == {
            "Q5E916",
            "local",
        }
        assert not scoped_expression(
            schema={SUMMARY: ("species_column", "member_accession")}, scope="Atlas gene", term="g"
        )


def test_rank_explainer_shows_missing_protein_reasons_and_multiple_contributors(
    cereblon_release, monkeypatch
):
    """Display the recorded gate reasons, multiple cluster rows and an unmatched member."""
    with duckdb.connect(str(cereblon_release)) as conn:
        conn.execute(
            "ALTER TABLE final_evolutionary_candidate_prioritisation "
            "ADD COLUMN exclusion_reasons VARCHAR DEFAULT 'domain_below;potato_missing'"
        )
        conn.execute(
            "CREATE TABLE prestructure_ranking AS SELECT * FROM (VALUES "
            "('N0.HOG0003902','c1',0.5),('N0.HOG0003902','c2',0.6)) "
            "t(primary_group_id,cluster_id,prestructure_score)"
        )
    app = _open_page(
        resource_db=cereblon_release, monkeypatch=monkeypatch, page="Protein & HOG search"
    )
    _submit_search(app=app, text="Q5E916")
    next(box for box in app.text_input if "within this HOG" in box.label).set_value("absent")
    app.button(key="rank_reasons_N0.HOG0003902").click().run()
    assert not app.exception
    assert any("No linked records" in el.value for el in app.info)
    assert any("potato missing" in el.value for el in app.markdown)
    assert any("Contributing clusters" in el.value for el in app.markdown)
    _submit_search(app=app, text="P12345")
    app.button(key="rank_reasons_N0.HOG0000000").click().run()
    assert any("no recorded scoring components" in el.value for el in app.info)


def test_empty_and_inaccessible_atlas_are_explained(resource_db, tmp_path, monkeypatch):
    """Empty tissue relations, unmapped proteins and inaccessible raw data give distinct states."""
    atlas = tmp_path / "raw.duckdb"
    with duckdb.connect(str(atlas)) as conn:
        conn.execute("CREATE TABLE unrelated(x INTEGER)")
    with duckdb.connect(str(resource_db)) as conn:
        conn.execute(f"DELETE FROM {CONTEXT}")
        conn.execute(f"ALTER TABLE {SUMMARY} ADD COLUMN gene_id VARCHAR DEFAULT 'g1'")
        conn.execute(f"ALTER TABLE {SUMMARY} ADD COLUMN context_count INTEGER DEFAULT 0")
        conn.execute(
            f"INSERT INTO {SUMMARY} BY NAME SELECT 'RICE1' AS member_accession, "
            "'Oryza_sativa' AS species_column, 'NOT_MAPPED' AS mapping_status"
        )
    monkeypatch.setenv("E3_RESOURCE_DUCKDB", str(resource_db))
    monkeypatch.setenv("E3_EXPRESSION_DUCKDB", str(atlas))
    script = Path(__file__).resolve().parents[1] / "src/e3app/streamlit_app.py"
    app = AppTest.from_file(str(script), default_timeout=30).run()
    section = "🟢 2 · Candidate discovery"
    app.radio(key="e3_navigation_stage").set_value(section).run()
    app.radio(key=f"e3_navigation_page_{section}").set_value("Expression").run()
    for term in ("ABSENT", "RICE1", "Q9SA03"):
        next(box for box in app.text_input if box.label.startswith("Exact accession")).set_value(
            term
        )
        next(btn for btn in app.button if btn.label == "Find RNA-seq evidence").click().run()
        if term == "ABSENT":
            assert any("No matching expression" in item.value for item in app.info)
        elif term == "RICE1":
            app.checkbox(key="expression_raw_query").check().run()
            assert any("No uniquely mapped" in item.value for item in app.info)
        else:
            assert any(
                "Could not read the configured Atlas" in item.value for item in app.warning
            )
        assert not app.exception


def test_group_rank_cannot_be_borrowed_from_secondary_membership():
    """Only the primary group owns a published group rank."""
    from e3app.protein_dossier import canonical_group_ranks, group_ranking_query

    with duckdb.connect() as conn:
        conn.execute(
            "CREATE TABLE final_evolutionary_candidate_prioritisation AS SELECT * FROM "
            "(VALUES ('N0.HOG1','N0.HOG1;N0.HOG2',1),('N0.HOG2','N0.HOG2',416)) "
            "t(primary_group_id,orthofinder_hierarchical_group_ids,final_evolutionary_rank)"
        )
        query = group_ranking_query(connection=conn, group_id="N0.HOG2", canonical_only=True)
        rank = canonical_group_ranks(connection=conn, query=query)
        assert rank.recorded_rank.tolist() == ["416"]
