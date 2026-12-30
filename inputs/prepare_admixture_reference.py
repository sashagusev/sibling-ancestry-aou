"""Reference genotypes for ADMIXTURE, for upload to the All of Us workspace. Used by notebooks/01_samples_and_ancestry.ipynb.

Wang et al. 2026 (Nature 659:133) fitted ADMIXTURE with K = 4 to 1000 Genomes and HGDP individuals (765 African, 727 East
Asian, 658 European, 408 "Indigenous American", the last being the 1000 Genomes admixed American samples plus the HGDP
American ones) together with 1,000 unrelated cohort members. This script builds the same kind of panel from public data:

  aadr_download/v66.p1_1240K.aadr.{patch.PUB.ind, patch.PUB.snp, PUB.anno}
        the Allen Ancient DNA Resource, version 66.p1, 1240K set (Reich Lab Dataverse, doi:10.7910/DVN/FFIDCW, CC0). Besides
        ancient individuals it holds present-day ones with diploid genotypes, among them the 1000 Genomes and HGDP samples.
  aadr_download/admixture_reference_records.bin, admixture_reference_records.tsv
        the chosen individuals' records, cut out of the resource's genotype file by byte range (one fixed-size record per
        individual after a 48-byte header; two bits per SNP: copies of the first allele, 3 = missing):
            python3 prepare_admixture_reference.py --fetch
        About 0.3 MB per individual, so about 750 MB.
        It can be stopped and started again; records already on disk are kept.
  liftover_download/hg19ToHg38.over.chain.gz     UCSC chain file, GRCh37 to GRCh38 (the resource's positions are GRCh37).

Individuals: present-day, assessed as passing, diploid genotypes, one record per person (the best covered), in the groups of
GROUPS below. Counts in this resource against Wang et al.'s: see the printout (the 1000 Genomes samples are fewer here,
most of all the Europeans; the HGDP ones match).

SNPs kept: autosomal, two alleles among A, C, G, T that are not a strand-ambiguous pair (A/T or C/G), lifted to GRCh38 on
the same chromosome at a position no other kept SNP has, called in at least 95% of the individuals, and with a minor
allele frequency of at least MIN_MAF over the individuals pooled. The cohort's array will hold only part of them.

Output (public data, no participants):
  admixture_reference_hg38.bed / .bim / .fam    PLINK files; .bim positions are GRCh38, variant names are rs numbers,
                                                 allele 1 is the resource's first allele; .fam family and individual
                                                 names are both the sample name
  admixture_reference_populations.tsv            sample, population, superpopulation (AFR, EUR, EAS, IAM), source
Run: python3 prepare_admixture_reference.py [--fetch]
"""
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
AADR = HERE / "aadr_download"
PREFIX = "v66.p1_1240K.aadr"
GENO_URL = "https://dataverse.harvard.edu/api/access/datafile/13994829"        # v66.p1_1240K.aadr.patch.PUB.geno, 7,117,276,654 bytes
RECORDS, INDEX = AADR / "admixture_reference_records.bin", AADR / "admixture_reference_records.tsv"
OUT = HERE / "admixture_reference_hg38"
MIN_SNPS, MIN_CALLED, MIN_MAF = 500_000, 0.95, 0.01
GROUPS = {          # superpopulation label -> (1000 Genomes populations, HGDP populations as named in the resource)
    "AFR": (["YRI", "ESN", "GWD", "MSL", "LWK", "ACB", "ASW"],
            ["Biaka", "Mandenka", "Yoruba", "Mbuti", "MbutiPygmy", "BantuKenya", "BantuSA", "BantuSA_Ovambo", "Ju_hoan_North", "Namibia_Bantu_Herero"]),
    "EUR": (["CEU", "GBR", "IBS", "TSI", "FIN"], ["French", "Sardinian", "Russian", "Basque", "Italian_North", "Adygei", "Orcadian"]),
    "EAS": (["CHB", "JPT", "CHS", "CDX", "KHV"],
            ["Han", "Japanese", "Yakut", "Yakut_1", "Yakut_2", "Yi", "Miao", "She", "Tu", "Cambodian", "Tujia", "Oroqen", "Daur", "Mongola", "Hezhen", "Xibo", "Dai",
             "China_Lahu", "Naxi"]),
    "IAM": (["PEL", "MXL", "CLM", "PUR"], ["Mayan", "Pima", "Karitiana", "Surui", "Piapoco"]),
}
WANG = {"AFR": 765, "EAS": 727, "EUR": 658, "IAM": 408}

ind = pd.read_csv(AADR / f"{PREFIX}.patch.PUB.ind", sep=r"\s+", header=None, names=["gid", "sex", "group"])
anno = pd.read_csv(AADR / f"{PREFIX}.PUB.anno", sep="\t", low_memory=False)
cols = list(anno.columns)
assert cols[0].startswith("Genetic ID") and cols[14] == "Group ID" and cols[47] == "ASSESSMENT" and "1240k" in cols[26] and cols[21] == "Data type", \
    "the annotation file's columns are not where expected"
anno = anno.rename(columns={cols[0]: "gid", cols[2]: "person", cols[10]: "date_bp", cols[14]: "group", cols[21]: "data_type", cols[26]: "snps", cols[47]: "assessment"})
assert len(anno) == len(ind) and (anno.gid.to_numpy() == ind.gid.to_numpy()).all(), "the annotation and individual files are not in the same order"
anno["row"] = np.arange(len(anno))
anno["snps"], anno["date_bp"] = pd.to_numeric(anno.snps, errors="coerce"), pd.to_numeric(anno.date_bp, errors="coerce")
n_ind = len(ind)
n_snp = sum(1 for _ in open(AADR / f"{PREFIX}.patch.PUB.snp"))
record, HEADER = max(48, math.ceil(n_snp / 4)), 48

usable = anno[(anno.date_bp == 0) & (anno.data_type == "Shotgun.diploid") & anno.assessment.astype(str).str.upper().str.contains("PASS") & (anno.snps >= MIN_SNPS)]
is_hgdp = usable.gid.astype(str).str.startswith("HGDP")
parts = []
for label, (kg, hgdp) in GROUPS.items():
    parts.append(usable[~is_hgdp & usable.group.isin(kg)].assign(superpopulation=label, source="1000 Genomes"))
    parts.append(usable[is_hgdp & usable.group.isin(hgdp)].assign(superpopulation=label, source="HGDP"))
chosen = pd.concat(parts).sort_values("snps", ascending=False).drop_duplicates("person").sort_values("row").reset_index(drop=True)
print(f"{n_ind:,} individuals and {n_snp:,} SNPs in the resource. Reference individuals chosen: {len(chosen):,}")
counts = chosen.groupby(["superpopulation", "source"]).size().unstack(fill_value=0)
for label in GROUPS:
    print(f"  {label}: {int(counts.loc[label].sum()):>4} here ({int(counts.loc[label].get('1000 Genomes', 0))} from 1000 Genomes, {int(counts.loc[label].get('HGDP', 0))} from HGDP); "
          f"Wang et al. had {WANG[label]}")
assert len(chosen) > 2000 and counts.min().min() > 50, "the choice of individuals has gone wrong"


def fetch():
    """Cut the chosen individuals' records out of the genotype file on the Dataverse, by byte range. Rows next to each other in
    the file are asked for in one request (at most CHUNK records at a time). Records already on disk are kept."""
    CHUNK = 40
    def piece(first, last):
        res = subprocess.run(["curl", "-sS", "-L", "--fail", "--retry", "3", "-r", f"{first}-{last}", GENO_URL], capture_output=True)
        assert res.returncode == 0, res.stderr.decode(errors="replace")[-400:]
        assert len(res.stdout) == last - first + 1, (f"asked for {last - first + 1:,} bytes and got {len(res.stdout):,}: the server did not honour the byte range. "
                                                     "Nothing of this piece was kept; the whole file would be 7.1 GB.")
        return res.stdout
    header = piece(0, HEADER - 1).split()
    assert header[0] == b"TGENO" and int(header[1]) == n_ind and int(header[2]) == n_snp, header
    rows = chosen.row.to_numpy()
    have = RECORDS.stat().st_size // record if RECORDS.exists() else 0
    if RECORDS.exists() and RECORDS.stat().st_size % record:                  # a piece cut short by an interruption
        with open(RECORDS, "r+b") as fh:
            fh.truncate(have * record)
    print(f"records on disk: {have:,} of {len(rows):,}", flush=True)
    with open(RECORDS, "ab") as out:
        k = have
        while k < len(rows):
            j = k
            while j + 1 < len(rows) and rows[j + 1] == rows[j] + 1 and j + 1 - k < CHUNK:
                j += 1
            out.write(piece(HEADER + record * int(rows[k]), HEADER + record * (int(rows[j]) + 1) - 1))
            out.flush()
            if (j + 1) // 100 != k // 100 or j + 1 == len(rows):
                print(f"  fetched {j + 1:,} of {len(rows):,} records", flush=True)
            k = j + 1
    chosen[["row", "gid", "group", "superpopulation", "source"]].to_csv(INDEX, sep="\t", index=False)
    print(f"wrote {RECORDS.name} ({RECORDS.stat().st_size / 1e6:.0f} MB) and {INDEX.name}", flush=True)


if "--fetch" in sys.argv:
    fetch()
if not (RECORDS.exists() and INDEX.exists()):
    raise SystemExit(f"{RECORDS.name} is not complete. It is cut from the resource's genotype file by `--fetch` (a download of about "
                     f"{len(chosen) * record / 1e6:.0f} MB).")
index = pd.read_csv(INDEX, sep="\t")
assert list(index.row) == list(chosen.row) and RECORDS.stat().st_size == record * len(index), "the records on disk are not those of the individuals chosen: fetch again"

# --- SNPs: autosomal, unambiguous, lifted to GRCh38 ---------------------------------------------------------------
from pyliftover import LiftOver       # noqa: E402  (only needed from here on)

snp = pd.read_csv(AADR / f"{PREFIX}.patch.PUB.snp", sep=r"\s+", header=None, names=["rsid", "chr", "cm", "pos37", "a1", "a2"], dtype={"chr": str})
assert len(snp) == n_snp
pair = snp.a1.str.upper() + snp.a2.str.upper()
ok = snp.chr.isin([str(c) for c in range(1, 23)]) & snp.a1.str.upper().isin(list("ACGT")) & snp.a2.str.upper().isin(list("ACGT")) & ~pair.isin(["AT", "TA", "CG", "GC"]) \
    & (snp.a1.str.upper() != snp.a2.str.upper())
print(f"SNPs: {n_snp:,} in the resource; autosomal with two unambiguous alleles: {int(ok.sum()):,}")
lift = LiftOver(str(HERE / "liftover_download" / "hg19ToHg38.over.chain.gz"))
pos38 = np.full(n_snp, -1, dtype=np.int64)
for i in np.flatnonzero(ok.to_numpy()):
    hit = lift.convert_coordinate("chr" + snp.chr.iat[i], int(snp.pos37.iat[i]) - 1)
    if hit and len(hit) == 1 and hit[0][0] == "chr" + snp.chr.iat[i] and hit[0][2] == "+":
        pos38[i] = hit[0][1] + 1
snp["pos"] = pos38
ok &= snp.pos > 0
ok &= ~snp.assign(ok=ok)[ok].duplicated(["chr", "pos"], keep=False).reindex(snp.index, fill_value=False)
print(f"  lifted to GRCh38 on the same chromosome and strand, at a position of their own: {int(ok.sum()):,}")

# --- Genotypes: decode each individual, then keep the SNPs that are called and vary --------------------------------
shifts = np.array([6, 4, 2, 0], dtype=np.uint8)
cols_kept = np.flatnonzero(ok.to_numpy())
G = np.empty((len(index), len(cols_kept)), dtype=np.uint8)            # copies of the first allele; 3 = missing
with open(RECORDS, "rb") as fh:
    for k in range(len(index)):
        packed = np.frombuffer(fh.read(record), dtype=np.uint8)
        G[k] = ((packed[:, None] >> shifts) & 3).reshape(-1)[:n_snp][cols_kept]
called = (G != 3).mean(axis=0)
freq = np.where(G == 3, 0, G).sum(axis=0) / np.maximum(2 * (G != 3).sum(axis=0), 1)
keep = (called >= MIN_CALLED) & (np.minimum(freq, 1 - freq) >= MIN_MAF)
G, kept = G[:, keep], snp.iloc[cols_kept[keep]].reset_index(drop=True)
order = np.lexsort((kept.pos.to_numpy(), kept.chr.astype(int).to_numpy()))
G, kept = G[:, order], kept.iloc[order].reset_index(drop=True)
print(f"  called in at least {MIN_CALLED:.0%} of the individuals with a minor allele frequency of at least {MIN_MAF}: {len(kept):,}")
person_called = (G != 3).mean(axis=1)
print(f"individuals' share of these SNPs called: lowest {person_called.min():.3f}, median {np.median(person_called):.4f}")

# Check of decoding and labels: allele frequencies of each superpopulation's unadmixed part should be closer to one another
# than to the others'. FST-like distance between the 1000 Genomes Yoruba, CEU and Han, and the HGDP Karitiana.
def frequency(mask):
    g = G[mask]
    return np.where(g == 3, 0, g).sum(axis=0) / np.maximum(2 * (g != 3).sum(axis=0), 1)
f = {name: frequency((index.group == name).to_numpy()) for name in ("YRI", "ESN", "CEU", "GBR", "CHB", "JPT", "Karitiana", "Surui", "PEL")}
dist = lambda a, b: float(np.mean((f[a] - f[b]) ** 2) / np.mean(f[a] * (1 - f[b]) + f[b] * (1 - f[a])))
print("check: distance between populations (0 = same frequencies): " + "; ".join(f"{a}-{b} {dist(a, b):.3f}" for a, b in
      [("YRI", "ESN"), ("CEU", "GBR"), ("CHB", "JPT"), ("Karitiana", "Surui"), ("YRI", "CEU"), ("CEU", "CHB"), ("CHB", "Karitiana"), ("PEL", "Karitiana"), ("PEL", "CEU")]))
assert dist("YRI", "ESN") < 0.02 and dist("CEU", "GBR") < 0.02 and dist("CHB", "JPT") < 0.03 and dist("YRI", "CEU") > 0.1 and dist("CEU", "CHB") > 0.07
assert dist("PEL", "Karitiana") < dist("PEL", "YRI") if "PEL" in f else True

# --- PLINK files ----------------------------------------------------------------------------------------------------
# .bed: SNP-major, two bits per individual from the low bits up: 00 = two copies of allele 1, 10 = one, 11 = none, 01 = missing.
code = np.array([3, 2, 0, 1], dtype=np.uint8)               # copies of allele 1 (0, 1, 2) and missing (3) -> PLINK's two bits
n = len(index)
pad = (-n) % 4
with open(str(OUT) + ".bed", "wb") as out:
    out.write(bytes([0x6C, 0x1B, 0x01]))
    for start in range(0, G.shape[1], 20000):
        block = code[G[:, start:start + 20000]].T                                   # SNPs x individuals
        if pad:
            block = np.concatenate([block, np.zeros((block.shape[0], pad), dtype=np.uint8)], axis=1)
        block = block.reshape(block.shape[0], -1, 4)
        out.write((block[:, :, 0] | (block[:, :, 1] << 2) | (block[:, :, 2] << 4) | (block[:, :, 3] << 6)).astype(np.uint8).tobytes())
names = index.gid.astype(str).str.replace(r"\.(DG|SG)$", "", regex=True)
assert names.is_unique
sex = ind.sex.reindex(index.row).map({"M": 1, "F": 2}).fillna(0).astype(int).to_numpy()
pd.DataFrame({"fid": names, "iid": names, "father": 0, "mother": 0, "sex": sex, "pheno": -9}).to_csv(str(OUT) + ".fam", sep=" ", header=False, index=False)
pd.DataFrame({"chr": kept.chr, "rsid": kept.rsid, "cm": 0, "pos": kept.pos, "a1": kept.a1.str.upper(), "a2": kept.a2.str.upper()}).to_csv(
    str(OUT) + ".bim", sep="\t", header=False, index=False)
pd.DataFrame({"sample": names, "population": index.group, "superpopulation": index.superpopulation, "source": index.source}).to_csv(
    HERE / "admixture_reference_populations.tsv", sep="\t", index=False)
size = Path(str(OUT) + ".bed").stat().st_size
assert size == 3 + G.shape[1] * math.ceil(n / 4)
print(f"written: {OUT.name}.bed ({size / 1e6:.0f} MB), .bim ({len(kept):,} SNPs), .fam ({n:,} individuals), and admixture_reference_populations.tsv")
