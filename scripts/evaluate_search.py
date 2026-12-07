"""Generate blind relevance pools or score the frozen E-Market search fixture."""

import argparse
import hashlib
import json
import math
import os
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from statistics import mean, median, quantiles
from time import perf_counter

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from backend.app.database import get_session_factory
from backend.commerce.catalog.models import Category, Product, Shop
from backend.commerce.catalog.queries import search_candidate_ids
from backend.discovery.search.bm25 import CANDIDATE_LIMIT, tokenize
from backend.discovery.search.embeddings import MODEL_VERSION, MiniLMEncoder
from backend.discovery.search.index import load_snapshot
from backend.discovery.search.models import SearchDocument
from backend.discovery.search.ranking import reciprocal_rank_fusion
from backend.discovery.search.schemas import SearchParameters

FIXTURE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "search_relevance.json"
METHODS = ("Rules", "BM25", "MiniLM", "Hybrid")
POOL_DEPTH = 10
RANK_CUTOFF = 5


@dataclass(frozen=True)
class ProductForReview:
    source_id: str
    title: str
    category: str
    brand: str | None
    description: str
    price_vnd: int
    province_code: str


def rule_rank(query: str, products: dict[int, tuple[str, ...]], eligible_ids: set[int]) -> list[int]:
    term = " ".join(tokenize(query))
    if not term:
        return []
    tiers: list[list[int]] = [[], [], []]
    for product_id in sorted(eligible_ids):
        title, category, brand, description = products[product_id]
        if term == title:
            tiers[0].append(product_id)
        elif any(term in field for field in (title, category, brand)):
            tiers[1].append(product_id)
        elif term in description:
            tiers[2].append(product_id)
    return [product_id for tier in tiers for product_id in tier][:CANDIDATE_LIMIT]


def ndcg_at_5(ranked: list[str], grades: dict[str, int]) -> float | None:
    def dcg(relevance: list[int]) -> float:
        return sum((2 ** grade - 1) / math.log2(position + 2)
                   for position, grade in enumerate(relevance[:RANK_CUTOFF]))

    ideal = dcg(sorted(grades.values(), reverse=True))
    return dcg([grades[product_id] for product_id in ranked[:RANK_CUTOFF]]) / ideal if ideal else None


def blind_pool(case_id: str, rankings: dict[str, list[str]]) -> list[str]:
    source_ids = {product_id for ranked in rankings.values() for product_id in ranked[:POOL_DEPTH]}
    return sorted(source_ids, key=lambda product_id: hashlib.sha256(f"{case_id}:{product_id}".encode()).digest())


def validate_judgments(case: dict, rankings: dict[str, list[str]], grades: dict[str, int]) -> None:
    pool = set(blind_pool(case["id"], rankings))
    if set(grades) != pool:
        raise ValueError(
            f"{case['id']}: judgments do not match the retrieved pool "
            f"({len(pool - grades.keys())} missing, {len(grades.keys() - pool)} extra)."
        )
    if any(type(grade) is not int or not 0 <= grade <= 3 for grade in grades.values()):
        raise ValueError(f"{case['id']}: grades must be integers from 0 to 3.")
    if case["slice"] == "no match" and any(grades.values()):
        raise ValueError(f"{case['id']}: a query marked 'no match' has a relevant result.")


def read_catalog(session: Session, fixture: dict):
    loaded = load_snapshot(session)
    rows = session.execute(select(
        Product.id, Product.source, Product.source_product_id, Product.name, Category.name,
        Product.brand, Product.description, Product.unit_price, Shop.province_code,
    ).join(Product.category).join(Product.shop).where(Product.status == "active")).all()
    if (loaded is None or len(rows) != fixture["product_count"]
            or any(source != fixture["catalog"] or not source_id for _, source, source_id, *_ in rows)):
        raise ValueError("Build the search index for the 3,000-product demo catalog before evaluating.")
    generation, snapshot = loaded
    products = {product_id: ProductForReview(source_id, *fields) for product_id, _, source_id, *fields in rows}
    stale = session.scalar(select(SearchDocument.product_id).join(Product, Product.id == SearchDocument.product_id)
        .join(Product.category).where(SearchDocument.active, or_(
            SearchDocument.product_version != Product.version,
            SearchDocument.category_version != Category.version,
            SearchDocument.title != Product.name,
            SearchDocument.category_name != Category.name,
            SearchDocument.brand.is_distinct_from(Product.brand),
            SearchDocument.description != Product.description,
        )).limit(1))
    if stale is not None or set(products) != snapshot.keyword.lengths.keys() or set(products) != set(snapshot.semantic_ids):
        raise ValueError("The catalog and index differ, or some MiniLM vectors are missing. Rebuild with --embeddings.")

    cases = []
    for case in fixture["queries"]:
        params = SearchParameters(q=case["q"], **case.get("filters", {}))
        eligible = search_candidate_ids(session, params.catalog_filters())
        if eligible is None:
            raise ValueError(f"{case['id']}: unknown category.")
        cases.append((case, params.q, set(eligible)))
    return generation, snapshot, products, cases


def evaluate(snapshot, products: dict[int, ProductForReview], cases):
    encoder = MiniLMEncoder()
    encoder.encode(["Catalog search warmup"])
    normalized = {product_id: tuple(" ".join(tokenize(field or "")) for field in (
        product.title, product.category, product.brand, product.description,
    )) for product_id, product in products.items()}
    rankings = {}
    latency_ms: dict[str, list[float]] = defaultdict(list)
    for case, query, eligible in cases:
        start = perf_counter()
        rules = rule_rank(query, normalized, eligible)
        rules_time = perf_counter() - start

        start = perf_counter()
        lexical = snapshot.keyword.rank(query, eligible)
        lexical_time = perf_counter() - start

        start = perf_counter()
        semantic = snapshot.semantic_rank(encoder.encode([query])[0], eligible) if eligible and tokenize(query) else []
        semantic_time = perf_counter() - start

        start = perf_counter()
        hybrid = reciprocal_rank_fusion(lexical, semantic)
        hybrid_time = perf_counter() - start + lexical_time + semantic_time

        rankings[case["id"]] = {method: [products[product_id].source_id for product_id in ranked]
                                for method, ranked in zip(METHODS, (rules, lexical, semantic, hybrid), strict=True)}
        for method, latency in zip(METHODS, (rules_time, lexical_time, semantic_time, hybrid_time), strict=True):
            latency_ms[method].append(latency * 1000)
    return rankings, latency_ms


def write_pool(path: Path, fixture: dict, rankings: dict, products: dict[int, ProductForReview]) -> None:
    by_source = {product.source_id: product for product in products.values()}
    output = []
    for case in fixture["queries"]:
        candidates = []
        for product_id in blind_pool(case["id"], rankings[case["id"]]):
            product = asdict(by_source[product_id])
            product["description"] = " ".join(product["description"].split())
            candidates.append(product)
        output.append({**case, "candidates": candidates})
    path.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def score(fixture: dict, rankings: dict) -> list[dict]:
    details = []
    for case in fixture["queries"]:
        case_id = case["id"]
        grades = fixture["judgments"].get(case_id, {})
        ranked = rankings[case_id]
        validate_judgments(case, ranked, grades)
        details.append({**case, "result": {
            method: {
                "ndcg": ndcg_at_5(ranked[method], grades),
                "top5": [{"source_id": product_id, "grade": grades[product_id]}
                         for product_id in ranked[method][:RANK_CUTOFF]],
            } for method in METHODS
        }})
    return details


def print_report(details: list[dict], latency_ms: dict[str, list[float]]) -> None:
    print("| Method | Mean NDCG@5 | No-match queries with results | Warm p50 (ms) | Warm p95 (ms) |")
    print("| --- | ---: | ---: | ---: | ---: |")
    misses = [entry for entry in details if entry["slice"] == "no match"]
    for method in METHODS:
        scores = [entry["result"][method]["ndcg"] for entry in details]
        latency = latency_ms[method]
        print(f"| {method} | {mean(score for score in scores if score is not None):.3f} | "
              f"{sum(bool(entry['result'][method]['top5']) for entry in misses)}/{len(misses)} | "
              f"{median(latency):.2f} | {quantiles(latency, n=20, method='inclusive')[18]:.2f} |")

    print("\n| Slice | With a relevant pooled result | Rules | BM25 | MiniLM | Hybrid |")
    print("| --- | ---: | ---: | ---: | ---: | ---: |")
    for label in dict.fromkeys(entry["slice"] for entry in details if entry["slice"] != "no match"):
        relevant = [entry for entry in details if entry["slice"] == label and entry["result"]["Rules"]["ndcg"] is not None]
        means = [f"{mean(entry['result'][method]['ndcg'] for entry in relevant):.3f}" for method in METHODS] if relevant else ["—"] * 4
        print(f"| {label} | {len(relevant)} | {' | '.join(means)} |")

    extra = [entry["id"] for entry in details if entry["slice"] != "no match" and entry["result"]["Rules"]["ndcg"] is None]
    if extra:
        print("\nOther queries without a relevant pooled result:", ", ".join(extra))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=FIXTURE)
    parser.add_argument("--pool", type=Path, help="Write unranked candidates for blind grading instead of scores")
    parser.add_argument("--details", type=Path, help="Save the per-query metrics and top-five results")
    args = parser.parse_args()
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        parser.error("Set DATABASE_URL to a seeded and indexed E-Market database.")
    fixture = json.loads(args.fixture.read_text(encoding="utf-8"))
    sessions = get_session_factory(database_url)
    try:
        engine = sessions.kw["bind"]
        with engine.connect().execution_options(isolation_level="REPEATABLE READ") as connection, Session(connection) as session:
            generation, snapshot, products, cases = read_catalog(session, fixture)
        rankings, latency = evaluate(snapshot, products, cases)
        if args.pool:
            write_pool(args.pool, fixture, rankings, products)
        else:
            details = score(fixture, rankings)
            print(f"{len(cases)} queries, {sum(map(len, fixture['judgments'].values()))} judgments, "
                  f"search generation {generation}, model {MODEL_VERSION}")
            print_report(details, latency)
            if args.details:
                by_source = {product.source_id: product.title for product in products.values()}
                for entry in details:
                    for result in entry["result"].values():
                        for match in result["top5"]:
                            match["title"] = by_source[match["source_id"]]
                args.details.write_text(json.dumps(details, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except ValueError as exc:
        parser.exit(1, f"{exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
