from sqlalchemy import and_, select
from sqlalchemy.orm import Session, aliased, joinedload

from .models import Category, Inventory, Product, ProductImage, Shop
from .schemas import CategorySummary, ProductCollection, ProductDetail, ProductSummary, ShopSummary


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


def list_products(
    session: Session, *, category: str | None, limit: int, offset: int
) -> ProductCollection | None:
    statement = (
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

    if category is not None:
        category_id = session.scalar(select(Category.id).where(Category.slug == category))
        if category_id is None:
            return None
        descendants = select(Category.id).where(Category.id == category_id).cte(recursive=True)
        descendants = descendants.union(
            select(Category.id).join(descendants, Category.parent_id == descendants.c.id)
        )
        statement = statement.where(Product.category_id.in_(select(descendants.c.id)))

    rows = session.execute(statement.order_by(Product.id).offset(offset).limit(limit + 1)).all()
    return ProductCollection(
        items=[product_summary(*row) for row in rows[:limit]],
        next_offset=offset + limit if len(rows) > limit else None,
    )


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
    return ProductDetail(
        **summary.model_dump(),
        category_name=product.category.name,
        description=product.description,
        image_urls=[image.url for image in product.images],
    )
