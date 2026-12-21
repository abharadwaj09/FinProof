"""Page-bounded sparse retrieval, optional dense fusion, and lexical extraction."""

import re
from collections import Counter
from math import log
from statistics import mean

import pymupdf

from .check import PDF

NUMBER = r"\(?-?\d[\d,]*(?:\.\d+)?\)?"
ROW = re.compile(rf"^(.+?)\s+({NUMBER}(?:\s+{NUMBER}){{1,2}})$")
STOP = {
    "what",
    "were",
    "was",
    "the",
    "is",
    "in",
    "a",
    "as",
    "for",
    "from",
    "of",
    "to",
    "give",
    "and",
    "i",
    "who",
    "fy",
}


def tokens(text):
    return [w for w in re.findall(r"[a-z]+|\d+", text.lower()) if w not in STOP]


def serialize(lines):
    years = []
    for line in lines:
        if re.fullmatch(r"20\d\d(?: 20\d\d){1,2}", line):
            years = line.split()
        row = ROW.fullmatch(line)
        if row and years and len(row[2].split()) == len(years):
            yield (
                row[1]
                + " | "
                + " | ".join(f"FY{y}: {v}" for y, v in zip(years, row[2].split()))
            )
        else:
            yield line


def chunks(table):
    with pymupdf.open(PDF) as doc:
        for page in doc:
            lines = [
                " ".join(line.replace("$", " ").split())
                for line in page.get_text(sort=True).splitlines()
                if line.strip()
            ]
            footer = re.search(r"Form 10-K \| (\d+)", " ".join(lines[-3:]))
            printed = int(footer[1]) if footer else None
            text = "\n".join(serialize(lines) if table else lines)
            words = list(re.finditer(r"\S+", text))
            for start in range(0, len(words), 450):
                end = min(len(words), start + 500)
                yield {
                    "page": printed,
                    "index": page.number,
                    "text": text[words[start].start() : words[end - 1].end()],
                }
                if end == len(words):
                    break


class Index:
    def __init__(self, table, model=None):
        self.docs = list(chunks(table))
        self.counts = [Counter(tokens(d["text"])) for d in self.docs]
        self.avg = mean(c.total() for c in self.counts)
        df = Counter(w for c in self.counts for w in c)
        self.idf = {
            w: log(1 + (len(self.docs) - n + 0.5) / (n + 0.5)) for w, n in df.items()
        }
        self.model = model
        if model:
            self.vectors = model.encode(
                [d["text"] for d in self.docs], normalize_embeddings=True
            )

    def top(self, question):
        terms = set(tokens(question)) & self.idf.keys()

        def bm25(c):
            length = 1.5 * (0.25 + 0.75 * c.total() / self.avg)
            return sum(
                self.idf[w] * c[w] * 2.5 / (c[w] + length) for w in sorted(terms)
            )

        order = sorted(
            range(len(self.docs)), key=lambda i: bm25(self.counts[i]), reverse=True
        )
        if self.model:
            dense = self.vectors @ self.model.encode(
                question, normalize_embeddings=True
            )
            scores = Counter()
            for ranking in (order, (-dense).argsort()):
                for rank, i in enumerate(ranking):
                    scores[i] += 1 / (61 + rank)
            order = sorted(order, key=scores.get, reverse=True)
        return [self.docs[i] for i in order[:4]]


def extract(question, docs):
    doc = docs[0]
    query = {word for word in tokens(question) if word.isalpha()}
    years = re.findall(r"20\d\d", question)
    best = 0
    result = {"answer": "No matching row in top chunk.", "refused": True}
    for line in doc["text"].splitlines():
        tagged = re.findall(rf"FY(20\d\d): ({NUMBER})", line)
        row = ROW.fullmatch(line)
        if tagged:
            label = line.split(" | ")[0]
            value = dict(tagged).get(years[0]) if years else tagged[0][1]
        elif row:
            label = row[1]
            value = row[2].split()[0]
        else:
            continue
        terms = {word for word in tokens(label) if word.isalpha()}
        score = len(terms & query) / max(1, len(terms | query))
        if value and score > best:
            best = score
            unit = "USD per share" if "." in value else "USD millions"
            result = {
                "answer": f"{value} {unit}",
                "number": value,
                "unit": unit,
                "refused": False,
                "pages": [doc["page"]],
                "source": line,
            }
    return result
