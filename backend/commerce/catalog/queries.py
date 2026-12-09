from dataclasses import dataclass

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session, aliased, joinedload

from backend.commerce.reviews.models import Review
from backend.discovery.homepage.models import ProductPopularityRank, ProductPopularityRanking

from .models import Category, Inventory, Product, ProductImage, Shop
from .schemas import (
    CatalogProductCollection, CatalogProductSummary, CatalogSort, CategorySummary, ProductDetail, ProductSummary,
    ShopSummary,
)


def list_categories(session: Session) -> list[CategorySummary]:
    parent = aliased(Category)
    statement = (
        select(Category.slug, Category.name, parent.slug.label("parent_slug"))
        .outerjoin(parent, Category.parent_id == parent.id)
        .order_by(Category.name, Category.slug)
    )
    return [CategorySummary.model_validate(row) for row in session.execute(statement).mappings()]


def product_summary(
    product: Product,
    category_slug: str,
    shop: Shop,
    quantity: int | None,
    primary_image_url: str | None,
) -> ProductSummary:
    return ProductSummary(
        id=str(product.id),
        name=product.name,
        brand=product.brand,
        category_slug=category_slug,
        shop=ShopSummary(name=shop.name, province_code=shop.province_code),
        unit_price_vnd=str(product.unit_price),
        in_stock=(quantity or 0) > 0,
        primary_image_url=primary_image_url,
    )


def product_summary_query():
    return (
        select(Product, Category.slug, Shop, Inventory.quantity, ProductImage.url)
        .join(Product.category)
        .join(Product.shop)
        .outerjoin(Product.inventory)
        .outerjoin(
            ProductImage,
            and_(ProductImage.product_id == Product.id, ProductImage.position == 0),
        )
        .where(Product.status == "active")
    )


def category_scope(session: Session, slug: str):
    category_id = session.scalar(select(Category.id).where(Category.slug == slug))
    if category_id is None:
        return None
    descendants = select(Category.id).where(Category.id == category_id).cte(recursive=True)
    descendants = descendants.union(
        select(Category.id).join(descendants, Category.parent_id == descendants.c.id)
    )
    return Product.category_id.in_(select(descendants.c.id))


def list_products(
    session: Session, *, category: str | None, limit: int, offset: int, sort: CatalogSort = "featured",
) -> CatalogProductCollection | None:
    statement = product_summary_query()
    count_statement = select(func.count(Product.id)).where(Product.status == "active")
    if category is not None:
        scope = category_scope(session, category)
        if scope is None:
            return None
        statement = statement.where(scope)
        count_statement = count_statement.where(scope)

    ratings = (
        select(Review.product_id, func.avg(Review.rating).label("average"), func.count().label("count"))
        .where(Review.status == "published")
        .group_by(Review.product_id)
        .subquery()
    )
    statement = statement.outerjoin(ratings, ratings.c.product_id == Product.id).add_columns(
        ratings.c.average, ratings.c.count,
    )
    if sort == "rating":
        statement = statement.order_by(ratings.c.average.desc().nulls_last(), ratings.c.count.desc().nulls_last())
    elif sort == "popular":
        latest_ranking = (
            select(ProductPopularityRanking.id).order_by(ProductPopularityRanking.scheduled_for.desc()).limit(1)
            .scalar_subquery()
        )
        statement = statement.outerjoin(
            ProductPopularityRank,
            and_(ProductPopularityRank.product_id == Product.id, ProductPopularityRank.ranking_id == latest_ranking),
        ).order_by(ProductPopularityRank.position.asc().nulls_last())
    elif sort == "price-low":
        statement = statement.order_by(Product.unit_price.asc())

    rows = session.execute(statement.order_by(Product.id).offset(offset).limit(limit + 1)).all()
    return CatalogProductCollection(
        items=[
            CatalogProductSummary(
                **product_summary(*row[:-2]).model_dump(),
                rating_average=f"{row[-2]:.2f}" if row[-2] is not None else None,
                rating_count=row[-1] or 0,
            )
            for row in rows[:limit]
        ],
        next_offset=offset + limit if len(rows) > limit else None,
        total_count=session.scalar(count_statement) or 0,
    )


@dataclass(frozen=True)
class SearchFilters:
    category: str | None = None
    min_price: int | None = None
    max_price: int | None = None
    brand: str | None = None
    province_code: str | None = None
    min_rating: int | None = None

    def conditions(self, session: Session):
        clauses = []
        if self.category is not None:
            scope = category_scope(session, self.category)
            if scope is None:
                return None
            clauses.append(scope)
        if self.min_price is not None:
            clauses.append(Product.unit_price >= self.min_price)
        if self.max_price is not None:
            clauses.append(Product.unit_price <= self.max_price)
        if self.brand is not None:
            clauses.append(func.lower(func.btrim(Product.brand)) == func.lower(self.brand))
        if self.province_code is not None:
            clauses.append(Shop.province_code == self.province_code)
        if self.min_rating is not None:
            # Decision (defer.md, SPEC-20): unrated products are excluded when a minimum rating is selected.
            clauses.append(Product.id.in_(
                select(Review.product_id).where(Review.status == "published").group_by(Review.product_id)
                .having(func.avg(Review.rating) >= self.min_rating)
            ))
        return clauses


def search_candidate_ids(session: Session, filters: SearchFilters) -> list[int] | None:
    conditions = filters.conditions(session)
    if conditions is None:
        return None
    statement = select(Product.id).join(Product.shop).where(Product.status == "active", *conditions)
    return list(session.scalars(statement))


def search_product_summaries(
    session: Session, ranked_ids: list[int], filters: SearchFilters
) -> list[ProductSummary]:
    if not ranked_ids:
        return []
    conditions = filters.conditions(session)
    if conditions is None:
        return []
    records = session.execute(
        product_summary_query().where(Product.id.in_(ranked_ids), *conditions)
    )
    by_id = {row[0].id: product_summary(*row) for row in records}
    return [by_id[product_id] for product_id in ranked_ids if product_id in by_id]


def get_product(session: Session, product_id: int) -> ProductDetail | None:
    statement = (
        select(Product)
        .where(Product.id == product_id, Product.status == "active")
        .options(
            joinedload(Product.category),
            joinedload(Product.shop),
            joinedload(Product.inventory),
            joinedload(Product.images),
        )
    )
    product = session.scalars(statement).unique().one_or_none()
    if product is None:
        return None

    summary = product_summary(
        product,
        product.category.slug,
        product.shop,
        product.inventory.quantity if product.inventory is not None else None,
        next((image.url for image in product.images if image.position == 0), None),
    )
    count, average = session.execute(
        select(func.count(), func.avg(Review.rating))
        .where(Review.product_id == product.id, Review.status == "published")
    ).one()
    return ProductDetail(
        **summary.model_dump(),
        category_name=product.category.name,
        description=product.description,
        image_urls=[image.url for image in product.images],
        rating_average=f"{average:.2f}" if count else None,
        rating_count=count,
    )
