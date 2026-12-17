"""Verify identifier recovery, safety, restart and Stage 07 hand-off."""

from __future__ import annotations

from contextlib import redirect_stderr
from io import BytesIO, StringIO
import importlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import duckdb
import pyarrow.parquet as pq

SOURCE = Path(__file__).resolve().parents[2] / "inst" / "python"
sys.path.insert(0, str(SOURCE))
genes = importlib.import_module("protein_gene_links")
app = importlib.import_module("supplement_expression")


class RecoveryTests(unittest.TestCase):
    """Exercise the actual scripts against local release-shaped resources."""

    def setUp(self) -> None:
        """Create an isolated experiment and a release with an omitted species."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.db = self.root / "test release.duckdb"
        with duckdb.connect(str(self.db)) as db:
            db.execute("""
                CREATE TABLE hierarchical_membership AS SELECT 'N0.HOG1' group_id,
                    'Zea_mays' species, * FROM (VALUES ('P12345'),('P12345'),('Q12345'),
                    ('P99999'),('P88888')) a(parsed_accession);
                CREATE TABLE candidate_expression_summary AS SELECT 'N0.HOG1' primary_group_id,
                    'Zea_mays' species_column,* FROM (VALUES ('P12345','NOT_MAPPED'),
                    ('P99999','AMBIGUOUS'), ('P88888','MAPPED_UNIQUE')) a(member_accession,
                    mapping_status);
            """)
        self.out = self.root / "with spaces"
        self.cache = self.root / "cache"
        self.evidence = self.root / "original"
        self.species = "Zea_mays"
        self.entry = {
            "primaryAccession": "P12345",
            "organism": {"scientificName": "Zea mays"},
            "sequence": {"value": "MKL"},
            "uniProtKBCrossReferences": [
                {
                    "database": "EnsemblPlants",
                    "properties": [
                        {"key": "GeneId", "value": "g1"},
                        {"key": "ProteinId", "value": "discard"},
                    ],
                }
            ],
        }
        self.members = [
            dict(
                origin="Public lookup",
                species=self.species,
                accession="P12345",
                gene="g1",
                match="exact",
                reference="R1",
            )
        ]
        self.sources = [
            dict(
                kind="atlas",
                species=self.species,
                study="E-TEST-1",
                url="https://example.org/atlas",
                sha256="a" * 64,
            )
        ]
        self.contexts = [
            dict(
                origin="Public lookup",
                species=self.species,
                study="E-TEST-1",
                gene="g1",
                group="g1",
                context="leaf",
                median_tpm="0.0",
                assays="test",
                n_assays="1",
            )
        ]
        self.fasta = self.root / "peptides.fa"
        self.fasta.write_text(">x gene:g1\nMKL*\n>y gene:g2\nMNP\n")
        self.refs = self.root / "refs.tsv"

    def write_evidence(self) -> None:
        """Generate a verified test recovery run."""
        hashes = {}
        for name, rows in [
            ("members.tsv", self.members),
            ("sources_used.tsv", self.sources),
            ("contexts.tsv", self.contexts),
        ]:
            path = self.evidence / name
            app.write_tsv(path=path, rows=rows, fields=list(rows[0]))
            hashes[name] = app.sha256_file(path)
        (self.evidence / "run.json").write_text(json.dumps({"status": "complete", "files": hashes}))

    def test_missing_and_protected(self) -> None:
        """Include unlisted members without revisiting mapped or ambiguous records."""
        for group in ("N0.HOG1", None):
            self.assertEqual(
                genes.unresolved(database=self.db, hog=group),
                {(self.species, "P12345"), (self.species, "Q12345")},
            )
        self.assertFalse(genes.unresolved(database=self.db, hog="x' OR true --"))

    def test_batch_cache_retries_and_damage(self) -> None:
        """Retry transient errors, reject damaged cache and disallow query injection."""
        args = dict(accessions=["P12345"], cache=self.cache)
        for invalid in ([], ["P12345 OR x"]):
            with self.assertRaises(ValueError):
                genes.lookup_batch(accessions=invalid, cache=self.cache, offline=False)
        response = BytesIO(json.dumps({"results": [self.entry]}).encode())
        response.headers = {}
        with (
            patch.object(genes, "urlopen", side_effect=[OSError("offline"), response]),
            patch.object(genes.time, "sleep") as wait,
        ):
            records, digest = genes.lookup_batch(**args, offline=False)
            wait.assert_called_once()
        self.assertEqual(records["P12345"], self.entry)
        self.assertEqual((records, digest), genes.lookup_batch(**args, offline=True))
        next(self.cache.glob("*.json")).write_bytes(b"corrupt")
        with self.assertRaisesRegex(ValueError, "damaged"):
            genes.lookup_batch(**args, offline=True)
        for body, headers in [([self.entry] * 2, {}), ([], {"Link": 'rel="next"'})]:
            bad = BytesIO(json.dumps({"results": body}).encode())
            bad.headers = headers
            with patch.object(genes, "urlopen", return_value=bad), self.assertRaises(ValueError):
                genes.lookup_batch(**args, offline=False)
        error = HTTPError("https://example.org", 404, "absent", {}, None)
        with patch.object(genes, "urlopen", side_effect=error), self.assertRaises(HTTPError):
            genes.lookup_batch(**args, offline=False)

    def test_reference_and_identity(self) -> None:
        """Respect namespaces, ambiguity, complete sequences and exact taxa."""
        self.assertEqual(
            genes.reference_matches(path=self.fasta, targets={"MNP", "MKL"}),
            {"MKL": {"g1"}, "MNP": {"g2"}},
        )
        for bad in ("", ">incomplete\nMKL\n"):
            path = self.root / "bad.fa"
            path.write_text(bad)
            with self.assertRaises(ValueError):
                genes.reference_matches(path=path, targets=set())
        entry2 = dict(self.entry, uniProtKBCrossReferences=[])
        entry3 = dict(
            self.entry,
            uniProtKBCrossReferences=[
                {
                    "database": "EnsemblPlants",
                    "properties": [
                        {"key": "GeneId", "value": "a"},
                        {"key": "GeneId", "value": "b"},
                    ],
                }
            ],
        )
        batch = {"P12345": self.entry, "P22222": entry2, "P33333": entry3}
        keys = {(self.species, a) for a in [*batch, "P44444", "bad"]} | {("Other", "P12345")}
        with patch.object(genes, "lookup_batch", return_value=(batch, "digest")):
            result = genes.identify(keys=keys, cache=self.cache, offline=True)
            self.assertEqual(result[self.species, "P12345"][0], "g1")
            self.assertEqual(
                {row[1] for row in result.values() if not row[0]},
                {
                    "no_exact_record",
                    "taxon_mismatch",
                    "unsupported_identifier",
                    "no_gene_id",
                    "ambiguous_gene",
                },
            )
            for extra, expected in [
                ("", "Exact full peptide"),
                (">z gene:g3\nMKL\n", "ambiguous_peptide"),
            ]:
                self.fasta.write_text(">x gene:g1\nMKL\n" + extra)
                self.refs.write_text(
                    "species\tpath\tsha256\nZea_mays\tpeptides.fa\t"
                    + app.sha256_file(self.fasta)
                    + "\n"
                )
                r = genes.identify(keys=keys, cache=self.cache, offline=True, references=self.refs)
                self.assertEqual(r[self.species, "P12345"][1], expected)
            self.refs.write_text(
                self.refs.read_text() + self.refs.read_text().splitlines(keepends=True)[1]
            )
            with self.assertRaises(ValueError):
                genes.load_references(manifest=self.refs)

    def test_import_validation(self) -> None:
        """Reject changes, negative values, duplicates, counts and discordant annotations."""
        self.evidence.mkdir()
        (self.evidence / "run.json").write_text('{"status":"partial"}')
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            app.import_evidence(directory=self.evidence, existing=set())
        self.write_evidence()
        path = self.evidence / "members.tsv"
        path.write_text("a\tb\nc\n")
        with self.assertRaisesRegex(ValueError, "Changed"):
            app.import_evidence(directory=self.evidence, existing=set())
        with self.assertRaisesRegex(ValueError, "malformed"):
            app.read_rows(path=path)
        for arr, updates in [
            (self.members, dict(gene="x")),
            (self.sources, {}),
            (self.contexts, dict(median_tpm="nan")),
            (self.contexts, {}),
        ]:
            arr.append(dict(arr[0], **updates))
            self.write_evidence()
            with self.assertRaises(ValueError):
                app.import_evidence(directory=self.evidence, existing=set())
            arr.pop()
        self.members.append(dict(self.members[0], gene="g2", accession="Q12345"))
        self.contexts.append(dict(self.contexts[0], gene="g2", assays="different"))
        self.write_evidence()
        with self.assertRaisesRegex(ValueError, "Inconsistent"):
            app.import_evidence(directory=self.evidence, existing=set())
        self.sources[0]["kind"] = "counts"
        self.write_evidence()
        with self.assertRaisesRegex(ValueError, "Unverified"):
            app.import_evidence(directory=self.evidence, existing=set())

    def test_publish_and_rebase(self) -> None:
        """Keep existing resources, preserve true zeros and reject duplicate studies."""
        self.contexts.append(dict(self.contexts[0], origin="Workbook"))
        self.write_evidence()
        links, groups = app.import_evidence(directory=self.evidence, existing=set())
        app.publish(output=self.out, resources=[], links=links, groups=groups)
        with self.assertRaises(FileExistsError):
            app.publish(output=self.out, resources=[], links={}, groups={})
        manifest = self.out / "expression_manifest.tsv"
        resources, studies = app.base_resources(manifest=manifest)
        self.assertEqual(len(resources), 3)
        self.assertEqual(studies, {(self.species, "E-TEST-1")})
        table = next(row for row in resources if row["resource_type"] == app.TPM)
        self.assertEqual(
            pq.ParquetFile(table["path"]).read()["expression_value"].to_pylist(), [0.0]
        )
        self.assertFalse(app.import_evidence(directory=self.evidence, existing=studies)[1])
        for bad in [links, {("../x", "Q"): ("g", "m", "e")}, {("s", "Q"): ("g;x", "m", "e")}]:
            with self.assertRaises(ValueError):
                app.publish(output=self.root / "invalid", resources=resources, links=bad, groups={})
        self.assertFalse((self.root / "invalid").exists())
        for include in ("false", "true"):
            row = dict(resources[0], sha256="wrong", include=include)
            app.write_tsv(path=manifest, rows=[row], fields=app.RESOURCE)
            if include == "false":
                self.assertEqual(len(app.base_resources(manifest=manifest)[0]), 1)
            else:
                with self.assertRaises(ValueError):
                    app.base_resources(manifest=manifest)
        app.write_tsv(path=manifest, rows=[row, row], fields=["resource_id"])
        with self.assertRaises(ValueError):
            app.base_resources(manifest=manifest)

    def test_cli_end_to_end(self) -> None:
        """Exercise the installed file entry point and a second offline database run."""
        self.write_evidence()
        args = ["--output-dir", str(self.out), "--evidence-dir", str(self.evidence)]
        subprocess.run(
            [sys.executable, str(SOURCE / "supplement_expression.py"), *args], check=True
        )
        self.assertTrue((self.out / "expression_manifest.tsv").is_file())
        with redirect_stderr(StringIO()):
            for bad in (
                args,
                args[:2],
                args + ["--database", str(self.db)],
                args + ["--hog", "test"],
            ):
                with self.assertRaises(SystemExit):
                    app.main(argv=bad)
        args[1] = str(self.root / "combined")
        with patch.object(genes, "lookup_batch", return_value=({}, "hash")):
            app.main(argv=args + ["--database", str(self.db), "--cache-dir", str(self.cache)])
        rows = app.read_rows(path=Path(args[1]) / "mapping_audit.tsv")
        self.assertEqual([r["status"] for r in rows], ["LINKED", "UNRESOLVED"])
