"""Exercise public TPM parsers and an offline DuckDB-to-Stage-07 recovery."""

from contextlib import redirect_stderr
from dataclasses import asdict, replace
import gzip
import hashlib
import importlib
from io import BytesIO, StringIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import duckdb
from openpyxl import Workbook

SOURCE = Path(__file__).resolve().parents[2] / "inst" / "python"
sys.path.insert(0, str(SOURCE))
api = importlib.import_module("recover_missing_tpm")
public = importlib.import_module("public_tpm")
genes = importlib.import_module("protein_gene_links")
helper = importlib.import_module("supplement_expression")
HOG = "N0.HOG0000001"
SP = "Arabidopsis_thaliana"
STUDY = "E-TEST"
TEMPLATE = public.Source(
    species=SP,
    study=STUDY,
    kind="atlas",
    file="atlas.tsv",
    url="https://ftp.ebi.ac.uk/atlas.tsv",
    sha256="1" * 64,
)


class PublicStudyTests(unittest.TestCase):
    """Exercise verification, parsing and ambiguity handling using small files."""

    def setUp(self):
        """Provide a local reference and study catalogue without public network access."""
        tmp = tempfile.TemporaryDirectory(prefix="recovery with spaces ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.matrix = self.root / "atlas.tsv"
        self.xml = self.root / "design.xml"
        self.matrix.write_text(
            "GeneID\tGene Name\tg1\tg2\nAT2G12345\tA\t0,0,0,0,0\t0,0,0.5,1,2\n"
            "OTHER\tB\t1,1,1,1,1\t1,1,1,1,1\n"
        )
        self.xml.write_text(
            '<configuration experimentType="rnaseq_mrna_baseline">'
            '<assay_group id="g1" label="leaf"><assay>1</assay></assay_group>'
            '<assay_group id="g2" label="root"><assay>2</assay></assay_group>'
            "</configuration>"
        )
        self.src = replace(TEMPLATE, sha256=api.sha256_file(self.matrix))
        self.design = replace(
            TEMPLATE,
            file="design.xml",
            kind="groups",
            sha256=api.sha256_file(self.xml),
        )
        self.catalogue = self.root / "catalogue.tsv"
        api.write_tsv(
            path=self.catalogue,
            rows=[asdict(self.src), asdict(self.design)],
            fields=tuple(asdict(TEMPLATE)),
        )
        self.db = self.root / "source.duckdb"
        with duckdb.connect(str(self.db)) as con:
            con.execute(
                """CREATE TABLE hierarchical_membership AS SELECT * FROM (VALUES
                ('N0.HOG0000001','Arabidopsis_thaliana','Q12345'),
                ('N0.HOG0000001','Arabidopsis_thaliana','Q12345'),
                ('N0.HOG0000001','Arabidopsis_thaliana','Q22222'),
                ('N0.HOG0000001','Arabidopsis_thaliana','Q33333'),
                ('N0.HOG0000001','Arabidopsis_thaliana','Q44444'),
                ('N0.HOG0000001','Arabidopsis_thaliana','Q55555'),
                ('N0.HOG0000001','Arabidopsis_thaliana','scaffold-1'),
                ('N0.HOG0000002','Arabidopsis_thaliana','Q66666'))
                t(group_id,species,parsed_accession);
                CREATE TABLE candidate_expression_summary AS SELECT 'N0.HOG0000001'
                primary_group_id, 'Arabidopsis_thaliana' species_column, * FROM (VALUES
                ('Q12345','NOT_MAPPED',NULL,NULL,NULL),
                ('Q22222','AMBIGUOUS',NULL,NULL,NULL),
                ('Q33333','MAPPED_UNIQUE','already','TPM',1),
                ('Q44444','MAPPED_UNIQUE','AT2G12345','FPKM',1),
                ('Q55555','MAPPED_UNIQUE','one','TPM',0),
                ('Q55555','MAPPED_UNIQUE','two','TPM',0))
                t(member_accession,mapping_status,gene_id,selected_expression_units,context_count);
                CREATE TABLE final_evolutionary_candidate_prioritisation AS
                SELECT 'N0.HOG0000002' primary_group_id;"""
            )

    def test_gap_scope(self):
        """Respect missing summary rows, old schemas, repeats, protected genes and real zeros."""
        result = api.gap_inventory(database=self.db, hog=HOG)
        self.assertEqual(
            result, {(SP, "Q12345"): "", (SP, "Q44444"): "AT2G12345", (SP, "SCAFFOLD-1"): ""}
        )
        self.assertIn((SP, "Q66666"), api.gap_inventory(database=self.db, hog=None))
        for bad in ("x", "N0.HOG789"):
            with self.assertRaises(ValueError):
                api.gap_inventory(database=self.db, hog=bad)
        with duckdb.connect(str(self.db)) as con:
            con.execute("ALTER TABLE candidate_expression_summary ADD COLUMN tpm_context_count INT")
            con.execute("UPDATE candidate_expression_summary SET tpm_context_count=1")
        self.assertNotIn((SP, "Q44444"), api.gap_inventory(database=self.db, hog=HOG))
        with duckdb.connect(str(self.db)) as con:
            con.execute("DROP TABLE candidate_expression_summary")
            con.execute("DROP TABLE final_evolutionary_candidate_prioritisation")
        with self.assertRaises(ValueError):
            api.gap_inventory(database=self.db, hog=None)
        self.assertEqual(len(api.gap_inventory(database=self.db, hog=HOG)), 6)

    def test_checked_download(self):
        """Test verified reuse, transport retries, bad hashes, length checks and path escapes."""
        options = dict(cache=self.root, offline=True)
        self.assertEqual(public.fetch(source=self.src, **options), self.matrix)
        for bad in (replace(TEMPLATE, file="../x"), replace(TEMPLATE, sha256="bad")):
            with self.assertRaises(ValueError):
                public.fetch(source=bad, **options)
        with self.assertRaises(FileNotFoundError):
            public.fetch(source=TEMPLATE, **options)
        original = self.matrix.read_bytes()
        self.matrix.unlink()
        short = BytesIO(b"x")
        short.headers = {"Content-Length": "99"}
        good = BytesIO(original)
        good.headers = {}
        with patch("urllib.request.urlopen", side_effect=[short, good]), patch("time.sleep"):
            public.fetch(source=self.src, cache=self.root, offline=False)
        self.assertEqual(self.matrix.read_bytes(), original)
        corrupt = BytesIO(b"x")
        corrupt.headers = {}
        with patch("urllib.request.urlopen", return_value=corrupt), self.assertRaises(ValueError):
            public.fetch(source=TEMPLATE, cache=self.root, offline=False)
        with patch("urllib.request.urlopen", side_effect=OSError("failed")), patch("time.sleep"):
            with self.assertRaises(OSError):
                public.fetch(source=TEMPLATE, cache=self.root, offline=False)
        self.assertEqual(self.matrix.read_bytes(), original)

    def test_offline_study_errors(self):
        """Identify the missing or damaged resource and its role without network access."""
        for kind, label in [
            ("atlas", "Expression Atlas TPM"),
            ("protein_reference", "Ensembl Plants peptide"),
            ("groups", "Expression Atlas study design"),
            ("leaf", "GEO TPM"),
        ]:
            src = replace(self.src, kind=kind, file="absent.dat")
            with self.assertRaisesRegex(public.MissingStudyFile, label) as caught:
                public.fetch(source=src, cache=self.root, offline=True)
            self.assertIn("Arabidopsis thaliana", str(caught.exception))
            self.assertIn("is missing", str(caught.exception))
            self.assertIn(STUDY, str(caught.exception))
        with self.assertRaisesRegex(public.MissingStudyFile, "failed its SHA-256"):
            public.fetch(source=TEMPLATE, cache=self.root, offline=True)

    def test_offline_exit_and_remediation(self):
        """Keep CLI usage errors distinct from incomplete UniProtKB or reference caches."""
        output = self.root / "missing_results"
        args = [
            "--database", str(self.db),
            "--cache-dir", str(self.root / "offline"),
            "--output-dir", str(output),
            "--hog", HOG,
            "--catalogue", str(self.catalogue),
        ]
        for label in ["UniProtKB", "Ensembl Plants"]:
            message = StringIO()
            with self.assertRaises(SystemExit) as caught, redirect_stderr(message):
                api.main(argv=args)
            self.assertEqual(caught.exception.code, 3)
            self.assertIn("--fetch-public", message.getvalue())
            self.assertNotIn("usage:", message.getvalue())
            self.assertIn(label, message.getvalue().strip().splitlines()[-1])
            self.assertFalse(output.exists())
            self.assertFalse((self.root / "offline").exists())
            ref = replace(self.src, kind="protein_reference", study="v1", file="ref/test.fa")
            api.write_tsv(
                path=self.catalogue,
                rows=[asdict(ref), asdict(self.src), asdict(self.design)],
                fields=tuple(asdict(TEMPLATE)),
            )

    def test_uniprot_bad_digest(self):
        """A broken digest is a recoverable offline issue, even with invalid text bytes."""
        response = BytesIO(b'{"results":[]}')
        response.headers = {}
        options = dict(accessions=["P12345"], cache=self.root / "batches")
        with patch.object(genes, "urlopen", return_value=response):
            genes.lookup_batch(**options, offline=False)
        digest = next(options["cache"].glob("*.sha256"))
        digest.write_bytes(b"\xff")
        with self.assertRaisesRegex(genes.MissingBatch, "UniProtKB"):
            genes.lookup_batch(**options, offline=True)
        self.assertEqual(digest.read_bytes(), b"\xff")

    def test_catalogue(self):
        """Reject ambiguous design, duplicated files and count-only resources."""
        self.assertFalse(api.catalogue(path=self.catalogue, species={"Other"}))
        for group in ([self.src], [self.src, self.src], [replace(self.src, kind="counts")]):
            api.write_tsv(
                path=self.catalogue, rows=[asdict(r) for r in group], fields=tuple(asdict(TEMPLATE))
            )
            with self.assertRaises(ValueError):
                api.catalogue(path=self.catalogue, species={SP})
        sources = api.catalogue(
            path=api.DATA / "baseline_tpm.tsv",
            species={r["species"] for r in api.read_rows(path=api.DATA / "baseline_tpm.tsv")},
        )
        self.assertEqual(len({r.species for r in sources}), 13)
        self.assertEqual(sum(r.kind not in {"groups", "protein_reference"} for r in sources), 15)

    def test_atlas_integrity(self):
        """Reject malformed groups, statistics or assay sets, excluding non-TPM cells."""
        for value in (-1, "nan", "inf", True, None):
            with self.assertRaises(ValueError):
                public.value(raw=value)
        args = dict(source=self.src, matrix=self.matrix, xml=self.xml, genes={"AT2G12345"})
        rows = list(public.atlas(**args))
        self.assertEqual([r["median_tpm"] for r in rows], [0, 0.5])
        with self.assertRaises(ValueError):
            public.unique(rows=rows * 2)
        good = self.matrix.read_text()
        for malformed in [good.replace("g1", "g9"), good.replace("0,0,0,0,0", "1,0,0,0,0")]:
            self.matrix.write_text(malformed)
            with self.assertRaises(ValueError):
                list(public.atlas(**args))
        xml = self.xml.read_text()
        for bad in [xml.replace("rnaseq_mrna_baseline", "other"), xml.replace("g1", "g2")]:
            self.xml.write_text(bad)
            with self.assertRaises(ValueError):
                list(public.atlas(**args))

    def test_geo_seed_moss_and_roots(self):
        """Validate every supported GEO dialect, replicate names and observed zeros."""
        row = {"geneID": "gene"}
        for label in ["Dry"] + [f"DoG{i}" for i in range(6)]:
            row.update({f"{label}_{c}": 0 for c in "ABC"})
        self.assertEqual(len(list(public.geo_groups(kind="seed", row=row))), 7)
        with self.assertRaises(ValueError):
            list(public.geo_groups(kind="counts", row=row))
        path = self.root / "root.xlsx"
        book = Workbook()
        sheet = book.active
        sheet.title = "Expression Browser"
        sheet.append(
            ["Name"]
            + [f"{key}-{i}_1 (paired) (GE) - TPM" for key in ("EV", "DEX-128") for i in range(1, 4)]
        )
        sheet.append(["gene", 0, 0.5, 4, 2, 3, 4])
        sheet.append(["other", 1, 1, 1, 1, 1, 1])
        book.save(path)
        rows = list(public.geo(source=replace(TEMPLATE, kind="root"), matrix=path, genes={"gene"}))
        self.assertEqual([r["median_tpm"] for r in rows], [0.5, 3])
        sheet["A1"] = "BAD"
        book.save(path)
        book.close()
        with self.assertRaises(ValueError):
            list(public.selected_rows(path=path, kind="root", genes={"gene"}))
        matrix = self.root / "moss.tsv.gz"
        matrix.write_bytes(
            gzip.compress(b"Allgenes\tTPM_Pp_1\tTPM_Pp_2\tTPM_Pp_3\tTPM_Pp_4\ngene\t0\t1\t2\t7\n")
        )
        s = replace(TEMPLATE, kind="moss")
        self.assertEqual(
            list(public.geo(source=s, matrix=matrix, genes={"gene"}))[0]["median_tpm"], 1.5
        )
        matrix.write_bytes(gzip.compress(b"Allgenes\tAllgenes\n"))
        with self.assertRaises(ValueError):
            list(public.selected_rows(path=matrix, kind="moss", genes={"gene"}))

    def test_geo_leaves(self):
        """Require the actual six ordered conditions with three replicates each."""
        path = self.root / "a.gz"
        src = replace(TEMPLATE, kind="leaf")
        sample = "gene,condition,time,replicate,TPM\n"
        rows = [
            f"gene,{day},{time},{i},{i}\n"
            for day in ("SD", "LD")
            for time in ("0", "2", "4")
            for i in range(1, 4)
        ]
        links = {(SP, "Q12345"): ("gene", "known", "ref")}
        for invalid in [rows[:2], rows + rows[:1], rows[:3]]:
            path.write_bytes(gzip.compress((sample + "".join(invalid)).encode()))
            with self.assertRaises(ValueError):
                api.scan(links=links, paths={src: path})
        path.write_bytes(gzip.compress((sample + "".join(rows)).encode()))
        good = api.scan(links=links, paths={src: path})
        self.assertEqual(len(good), 6)
        self.assertTrue(all(r["median_tpm"] == 2 for r in good))
        self.assertFalse(api.scan(links={}, paths={src: path}))

    def test_namespace_fallbacks_and_revision_pin(self):
        """Keep wheat cultivar records separate and accept revisions only by the full pin."""

        def entry(name, ref):
            """Construct a minimal UniProt response with explicit taxon and sequence."""
            return dict(
                organism={"scientificName": name},
                uniProtKBCrossReferences=ref,
                sequence={"value": "AAA"},
            )

        def gene(namespace, locus):
            """Build a single database-specific gene identifier."""
            return dict(database=namespace, properties=[{"key": "GeneId", "value": locus}])

        batch = {
            "Q12345": entry("Arabidopsis thaliana", [{"database": "TAIR", "id": "AT2G12345"}]),
            "Q54321": entry(
                "Triticum aestivum", [gene("Gramene", "other"), gene("EnsemblPlants", "target")]
            ),
            "Q99999": entry("Oryza sativa", [gene("Gramene", "rice")]),
        }
        opts = dict(
            offline=True,
            cache=self.root,
            keys={(SP, "Q12345"), ("Triticum_aestivum", "Q54321"), ("Oryza_sativa", "Q99999")},
        )
        with patch.object(genes, "lookup_batch", return_value=(batch, "digest")):
            got = genes.identify(**opts)
            self.assertEqual({r[0] for r in got.values()}, {"rice", "AT2G12345", "target"})
            ref = self.root / "ref.fa"
            ref.write_text(">alt gene:other\nGAA\n")
            key = (SP, "Q12345", hashlib.sha256(b"AAA").hexdigest(), api.sha256_file(ref))
            reviewed = self.root / "reviewed.tsv"
            header = "species\taccession\tsequence_sha256\treference_sha256\tgene\tevidence\n"
            line = "\t".join(key) + "\tgene\tevidence\n"
            reviewed.write_text(header + line)
            kwargs = dict(
                inventory={(SP, "Q12345"): ""},
                cache=self.root,
                work=self.root,
                paths={replace(TEMPLATE, kind="protein_reference", sha256=key[3]): ref},
                offline=True,
                reviewed=reviewed,
            )
            self.assertEqual(api.resolve_links(**kwargs)[SP, "Q12345"][0], "gene")
            batch["Q12345"]["sequence"]["value"] = "MAG"
            self.assertEqual(api.resolve_links(**kwargs)[SP, "Q12345"][0], "")
            batch["Q12345"]["sequence"]["value"] = ""
            with self.assertRaises(ValueError):
                api.resolve_links(**kwargs)
            reviewed.write_text(header + line + line)
            with self.assertRaises(ValueError):
                api.resolve_links(**kwargs)

    def test_statuses(self):
        """Unknown TPM stays blank even where a gene ID is available."""
        links = {
            (SP, "Q00001"): ("missing", "x", "x"),
            (SP, "Q00002"): ("", "x", "x"),
            ("Other", "Q11111"): ("", "x", "x"),
            (SP, "scaffold"): ("", "x", "x"),
        }
        rows = api.summarise(links=links, rows=[], plants={SP})
        self.assertEqual(
            {r["status"] for r in rows}, {"UNRESOLVED", "GENE_ABSENT", "NO_STUDY", "UNSUPPORTED_ID"}
        )
        self.assertTrue(all(r["broadly_expressed"] == "" for r in rows))

    def test_cli_to_manifest(self):
        """Exercise a real child interpreter offline and check atomic, immutable publication."""
        record = dict(
            primaryAccession="Q12345",
            organism={"scientificName": "Arabidopsis thaliana"},
            uniProtKBCrossReferences=[{"database": "TAIR", "id": "AT2G12345"}],
        )
        reply = BytesIO(json.dumps({"results": [record]}).encode())
        reply.headers = {}
        with patch.object(genes, "urlopen", return_value=reply):
            genes.lookup_batch(accessions=["Q12345"], cache=self.root / "uniprot", offline=False)
        target = self.root / "output"
        base = self.root / "base.tsv"
        excluded = dict(zip(helper.RESOURCE, ["base", helper.TPM, SP, "x", "n/a", "", "false"]))
        api.write_tsv(path=base, rows=[excluded], fields=helper.RESOURCE)
        args = [
            "--database",
            str(self.db),
            "--cache-dir",
            str(self.root),
            "--hog",
            HOG,
            "--output-dir",
            str(target),
            "--catalogue",
            str(self.catalogue),
            "--input-manifest",
            str(base),
        ]
        old = api.sha256_file(self.db)
        with self.assertRaises(SystemExit), redirect_stderr(StringIO()):
            api.main(argv=[*args, "--max-accessions", "1"])
        self.assertFalse(target.exists())
        api.main(argv=args)
        self.assertEqual(json.loads((target / "run.json").read_text())["measured"], 2)
        self.assertEqual(len(api.read_rows(path=target / "contexts.tsv")), 2)
        data = api.read_rows(path=target / "recovery.tsv")
        self.assertEqual(data[0]["broadly_expressed"], "True")
        self.assertEqual(data[0]["positive_contexts"], "1")
        self.assertTrue((target / "supplement" / "expression_manifest.tsv").is_file())
        with self.assertRaises(SystemExit), redirect_stderr(StringIO()):
            api.main(argv=args)
        second = self.root / "another result"
        args[args.index(str(target))] = str(second)
        subprocess.run([sys.executable, str(SOURCE / "recover_missing_tpm.py"), *args], check=True)
        self.assertEqual(
            (target / "recovery.tsv").read_bytes(), (second / "recovery.tsv").read_bytes()
        )
        self.assertEqual(old, api.sha256_file(self.db))
