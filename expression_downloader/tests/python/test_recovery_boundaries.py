"""Regression tests for the input paths upstream of accession mapping."""

from __future__ import annotations

import gzip
import importlib
from io import BytesIO
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

import duckdb

import test_build_expression_duckdb as fixtures
import test_prepare_existing_atlas_downloads as legacy

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "inst" / "python"))
atlas = importlib.import_module("discover_and_download_atlas")
snap = importlib.import_module("snapshot_expression_evidence")
meta = importlib.import_module("import_sample_metadata_to_parquet")
expr = importlib.import_module("import_expression_to_parquet")
prep = legacy.MODULE
builder = fixtures.builder
URL = "https://example.org/test"


class Boundaries(unittest.TestCase):
    """Cover error paths without an external FTP server or a real cluster."""

    def setUp(self) -> None:
        """Create one isolated output directory per test."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.source = self.root / "input.tsv"

    def test_metadata_resolution(self) -> None:
        """Exercise missing and duplicate assay groups and incomplete inputs."""
        job = meta.MetadataJob(
            metadata_tsv=self.source, experiment_accession="E-TEST-1", species_column="Zea_mays"
        )
        self.assertFalse(meta.write_partitioned_metadata(job, self.root, False).success)
        self.source.touch()
        self.assertEqual(meta.read_metadata_records(job), ([], [], 0, 0))
        self.source.write_text("Gene ID\tg1\tg1\n")
        with self.assertRaisesRegex(ValueError, "duplicate"):
            meta.read_expression_group_labels(self.source)
        self.assertEqual(meta.parquet_row_count(self.source), 0)
        self.assertFalse(meta.parquet_has_current_schema(self.source, meta.wide_schema()))
        self.assertEqual(
            meta.merge_wide_record({}, {"assay_count": 2, "source_file": "x"}),
            {"assay_count": 2, "source_file": "x"},
        )
        matrix = self.root / "matrix.tsv"
        matrix.write_text("Gene ID\tg1\n")
        cfg = self.root / "cfg.xml"
        cfg.write_text(
            '<configuration><assay_group id="g1" label="leaf">'
            "<assay>ERR2</assay></assay_group></configuration>"
        )
        row = ["E-TEST-1", "", "ERR1", "factor", "part", "root"]
        for invalid in ([row[0]], ["other", *row[1:]]):
            with self.assertRaises(ValueError):
                meta.parse_vertical_condensed_metadata(job, invalid, [])
        for path in (None, cfg):
            configured = meta.MetadataJob(
                metadata_tsv=self.source,
                experiment_accession="E-TEST-1",
                species_column="Zea_mays",
                expression_tsv=matrix,
                configuration_xml=path,
            )
            with self.assertRaisesRegex(ValueError, "authoritative|absent"):
                meta.parse_vertical_condensed_metadata(configured, row, [[], row[:-1] + [""]])
        self.assertEqual(meta.parse_vertical_condensed_metadata(job, row, [])[2], 1)
        self.source.write_text("Assay Group\tpart\n\ng1\tleaf\ng1\t\n")
        first = meta.write_partitioned_metadata(job, self.root, False)
        self.assertTrue(first.success, first.message)
        self.assertEqual(
            meta.write_partitioned_metadata(job, self.root, False).action,
            "skipped_existing_non_empty_parquet",
        )

    def test_job_selection(self) -> None:
        """Reject conflicting versions and select TPM in a mixed manifest."""
        matrix, sample = legacy.legacy_rows()
        cfg = dict(matrix, file_type="configuration_xml", local_path="cfg.xml")
        rows = [
            dict(matrix, success="false"),
            dict(sample, species_column=""),
            dict(matrix, file_type="fpkms"),
            matrix,
            sample,
            cfg,
        ]
        for source in (matrix, cfg):
            other = dict(source, local_path="another.tsv")
            legacy.write_legacy_manifest(self.source, rows + [other])
            with self.assertRaisesRegex(ValueError, "conflicting|multiple"):
                meta.build_jobs(self.source)
        legacy.write_legacy_manifest(self.source, rows)
        jobs = meta.build_jobs(self.source)
        self.assertEqual(jobs[0].expression_tsv, Path(matrix["local_path"]))
        self.assertFalse(expr.parquet_has_current_schema(self.root / "absent"))
        self.assertTrue(expr.parse_bool(None, default=True))
        for module in (expr, meta):
            with patch.object(module, "pa", None), self.assertRaises(SystemExit):
                module.require_pyarrow()
            args = [
                "--output_dir",
                str(self.root),
                "--downloaded_files_tsv",
                str(self.root / "none"),
            ]
            with self.assertRaises(SystemExit):
                module.main(argv=args)
            legacy.write_legacy_manifest(self.source, [dict(sample, success="false")])
            args[-1] = str(self.source)
            with self.assertRaises(SystemExit):
                module.main(argv=args)

    def test_legacy(self) -> None:
        """Prefer original SDRF and preserve a verified local configuration."""
        with self.assertRaises(ValueError):
            prep.read_manifest(self.source)
        with self.assertRaises(ValueError):
            prep.row_file_name({"file_name": "b\\x"})
        for name, score in [("x.condensed-sdrf.tsv", 0), ("x.sdrf.txt", 1), ("x.bak", 9), ("x", 5)]:
            self.assertEqual(prep.metadata_priority({"file_name": name})[0], score)
        with (
            patch.object(prep.urllib.request, "urlopen", return_value=BytesIO(b"")),
            self.assertRaises(ValueError),
        ):
            prep.download_atomic(url=URL, destination=self.source, timeout_seconds=1, retries=0)
        matrix, sample = legacy.legacy_rows()
        cfg = dict(matrix, file_type="configuration_xml", file_name="cfg.xml")
        folder = self.root / "downloads" / "Zea_mays" / "E-TEST-1"
        folder.mkdir(parents=True)
        for row in (matrix, sample, cfg):
            (folder / row["file_name"]).write_text("abc")
        rows = [
            matrix,
            sample,
            cfg,
            dict(sample, file_name="bad.bak"),
            dict(sample, species_column="Other"),
            dict(cfg, species_column="Other"),
        ]
        params = dict(
            source_manifest=self.source,
            raw_root=self.root,
            supplement_root=self.root,
            download_missing_configuration=False,
            timeout_seconds=1,
            retries=0,
        )
        legacy.write_legacy_manifest(self.source, rows)
        self.assertEqual(len(prep.prepare_existing_sources(**params)), 3)
        for broken in ([matrix, cfg], rows + [dict(matrix, url="conflict")]):
            legacy.write_legacy_manifest(self.source, broken)
            with self.assertRaises(ValueError):
                prep.prepare_existing_sources(**params)
        with self.assertRaises(OSError), patch.object(Path, "replace", side_effect=OSError()):
            prep.write_manifest_atomic(path=self.root / "broken", sources=[])

    def test_snapshot(self) -> None:
        """Test bounded gzip previews, optional roots, invalid settings and cleanup."""
        archive = self.root / "out.tar.gz"
        args = dict(
            expression_root=self.root / "source",
            workflow_run_root=None,
            output_archive=archive,
            fetch_pages=True,
            preview_rows=2,
            timeout_seconds=1,
            retries=0,
            delay_seconds=0,
            overwrite=False,
        )
        for change in (
            {},
            {"expression_root": self.root, "workflow_run_root": self.source},
            {"expression_root": self.root, "output_archive": self.source},
            {"expression_root": self.root, "preview_rows": 0},
        ):
            with self.assertRaises((ValueError, FileNotFoundError)):
                snap.build_snapshot(**{**args, **change})
        args["expression_root"].mkdir()
        archive.with_name("out.tar.gz.partial").touch()
        self.assertEqual(snap.build_snapshot(**args), archive)
        with self.assertRaises(FileExistsError):
            snap.build_snapshot(**args)
        with patch.object(snap.os, "replace", side_effect=OSError()), self.assertRaises(OSError):
            snap.create_archive(args["expression_root"], archive)
        self.assertFalse(archive.with_name("out.tar.gz.partial").exists())
        path = self.root / "matrix.tsv.gz"
        with gzip.open(path, "wt") as handle:
            handle.write("# test\nheader\nvalue\n")
        snap.write_matrix_preview(path, self.source, 3)
        self.assertEqual(self.source.read_text(), "# test\nheader\nvalue\n")
        for directory in ("manifests", "downloads", "00_plan", "07_expression/tables"):
            (self.root / directory / "inner").mkdir(parents=True)
            (self.root / directory / "ignored.bin").touch()
        with (self.root / "manifests" / "big.tsv").open("wb") as handle:
            handle.truncate(51 * 1024 * 1024)
        self.assertFalse(snap.discover_accessions(self.root))
        (self.root / "manifests" / "big.tsv").unlink()
        entries = snap.collect_local_evidence(
            expression_root=self.root,
            workflow_run_root=self.root,
            snapshot_root=self.root / "dest",
            preview_rows=1,
        )
        self.assertEqual(len(entries), 1)

    def test_retries(self) -> None:
        """Handle unsupported HEAD, transient failures and corrupt short downloads."""
        with patch.object(snap.urllib.request, "urlopen") as call:
            response = call.return_value.__enter__.return_value
            response.read.return_value = b"ok"
            response.headers.get_content_type.return_value = "text/plain"
            self.assertEqual(snap.fetch_url(URL, 1), (b"ok", "text/plain"))
        with patch.object(snap.time, "sleep"):
            records, requests = snap.retrieve_remote_pages(
                accessions=["E-MTAB-1"],
                snapshot_root=self.root,
                timeout_seconds=1,
                retries=1,
                delay_seconds=0.01,
                fetcher=MagicMock(side_effect=OSError("temporary")),
            )
            self.assertFalse(records)
            self.assertEqual(requests[0]["attempts"], 2)
        with patch.object(Path, "exists", side_effect=OSError()):
            self.assertFalse(atlas.local_file_is_usable(self.source))
        method = HTTPError(URL, 405, "unsupported", {}, None)
        missing = HTTPError(URL, 404, "absent", {}, None)
        result = BytesIO(b"x")
        result.status = 206
        for outcomes, expected in [
            ([method, result], "GET_RANGE"),
            ([OSError(), missing], "GET_RANGE"),
            ([method, OSError()], "GET_RANGE_FAILED"),
        ]:
            with patch.object(atlas.urllib.request, "urlopen", side_effect=outcomes):
                self.assertEqual(atlas.check_remote_file(URL, 1)[-1], expected)
        response = BytesIO()
        response.status = 500
        response.headers = {}
        with patch.object(atlas.urllib.request, "urlopen", return_value=response):
            self.assertEqual(atlas.check_remote_file(URL, 1)[2], 500)
        remote = atlas.RemoteFile(
            "Zea_mays", "Zea mays", "E-TEST-1", "tpms", "input.tsv", URL, self.source
        )
        self.source.write_bytes(b"previous")
        for length in ("0", "20"):
            response = BytesIO()
            response.headers = {"Content-Length": length}
            with patch.object(atlas.urllib.request, "urlopen", return_value=response):
                self.assertFalse(atlas.download_file(remote, True, 1, 0, 1)[0])
            self.assertEqual(self.source.read_bytes(), b"previous")

    def test_experiment_metadata(self) -> None:
        """Distinguish gene TPM from other Atlas resources and cap species scanning."""
        examples = {
            "sdrf": "sample_metadata",
            "analysis-method": "analysis_methods",
            "atlasexperimentsummary.Rdata": "r_object",
            "heatmap.pdf": "heatmap_pdf",
            "transcript-tpm.tsv": "transcript_tpms",
        }
        for label, stem in [
            ("marker", "markers"),
            ("coexpression", "coexpressions"),
            (".bedgraph", "bedgraph"),
        ]:
            for unit in ("fpkm", "tpm", ""):
                examples[unit + label] = unit + "s_" + stem if unit else None
        for name, kind in examples.items():
            self.assertEqual(atlas.detect_atlas_file_type(name), kind)
        self.assertEqual(
            atlas.extract_species_from_sdrf_text(
                "X\tOrganism\nY\nA\tZea mays\n" + "A\tZea mays\n" * 5000
            ),
            ["Zea mays"],
        )
        species = atlas.SpeciesRecord("Zea_mays", "Zea mays", "Zea mays")
        with (
            patch.object(atlas, "request_text", side_effect=OSError()),
            patch.object(atlas.time, "sleep"),
        ):
            self.assertFalse(atlas.search_species_accessions(species, ("leaf",), 1, 1, None))
        with patch.object(atlas, "fetch_optional_text", return_value=""):
            self.assertFalse(atlas.list_experiment_ftp_files("E-TEST-1", URL, 1, 0))
            with (
                patch.object(atlas, "list_ftp_accessions", return_value=["E-TEST-1", "E-TEST-2"]),
                patch.object(atlas, "list_experiment_ftp_files", return_value={"tpms": ["x"]}),
            ):
                self.assertFalse(
                    atlas.discover_candidates_by_ftp_scan(
                        [species], self.root, URL, ("tpms",), 1, 0, 0, 1, None
                    )
                )

    def test_duckdb_contracts(self) -> None:
        """Validate empty inputs, unit coverage and expression/metadata joins."""
        with patch.object(builder, "duckdb", None), self.assertRaises(SystemExit):
            builder.require_duckdb()
        with self.assertRaises(ValueError):
            builder.parquet_relation([])
        with duckdb.connect() as con:
            with self.assertRaises(ValueError):
                builder.scalar_int(con, "SELECT 1 WHERE FALSE")
            con.execute("CREATE TABLE atlas_expression_long (empty VARCHAR)")
            with self.assertRaisesRegex(ValueError, "zero rows"):
                builder.validate_expression(con)
        for fn, counts in [
            (builder.validate_expression, [1, 0, 0, 0, 0, 0]),
            (builder.validate_metadata_join, [1, 0, 0, 0, 2, 3]),
        ]:
            with (
                patch.object(builder, "scalar_int", side_effect=counts),
                self.assertRaises(ValueError),
            ):
                fn(None)
        for i in range(3):
            root = self.root / str(i)
            rows = [fixtures.expression_record()]
            if i == 1:
                rows.append(
                    dict(fixtures.expression_record(gene_id="A"), source_file_sha256="b" * 64)
                )
            if i == 2:
                fixtures.write_dataset_file(
                    root,
                    "atlas_sample_metadata_wide",
                    [dict(fixtures.metadata_record(), source_file_sha256="")],
                )
            fixtures.write_dataset_file(root, "atlas_expression_long", rows)
            with self.assertRaisesRegex(ValueError, ["No sample", "source/hash", "provenance"][i]):
                builder.build_database(root, root / "invalid.duckdb")
