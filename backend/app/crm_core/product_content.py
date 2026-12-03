"""A product's features (selling points) and pictures - models/product_content.py.

Administrators keep them on the product (Catalog / Product Modeller); everyone
signed in sees them in the product picture (product_hub.summary). Pictures are
PNG / JPEG / GIF / WebP, checked by their bytes, not the name they came with -
no SVG, which can carry script.
"""

from __future__ import annotations

import base64
import binascii
from typing import Any

from sqlalchemy.orm import Session, defer

from app.models.product_content import ProductFeature, ProductImage

MAX_FEATURES = 30
MAX_IMAGES = 10
MAX_IMAGE_BYTES = 2 * 1024 * 1024
MAX_TITLE = 200
MAX_DETAIL = 1000
MAX_CAPTION = 300

_SIGNATURES = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)


def image_type(content: bytes) -> str | None:
    for magic, kind in _SIGNATURES:
        if content.startswith(magic):
            return kind
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"
    return None


# ---------------------------------------------------------------- features

def feature_out(f: ProductFeature) -> dict[str, Any]:
    return {"id": f.id, "title": f.title, "detail": f.detail or ""}


def features(db: Session, tenant_id: int, name: str) -> list[ProductFeature]:
    return (db.query(ProductFeature).filter(ProductFeature.tenant_id == tenant_id, ProductFeature.product_name.ilike(name))
            .order_by(ProductFeature.sort_order, ProductFeature.id).all())


def set_features(db: Session, tenant_id: int, name: str, items: list[dict[str, Any]]) -> list[ProductFeature]:
    """The product's features become exactly this list, in this order."""
    clean: list[tuple[str, str]] = []
    for i, item in enumerate(items, 1):
        title = str(item.get("title") or "").strip()
        detail = str(item.get("detail") or "").strip()
        if not title and not detail:
            continue  # an empty row left on the form
        if not title:
            raise ValueError(f"Feature {i} needs a title")
        if len(title) > MAX_TITLE:
            raise ValueError(f"Feature {i}: the title is longer than {MAX_TITLE} characters")
        if len(detail) > MAX_DETAIL:
            raise ValueError(f"Feature {i}: the description is longer than {MAX_DETAIL} characters")
        if any(t.lower() == title.lower() for t, _ in clean):
            raise ValueError(f"'{title}' is listed twice")
        clean.append((title, detail))
    if len(clean) > MAX_FEATURES:
        raise ValueError(f"A product can have up to {MAX_FEATURES} features")
    for old in features(db, tenant_id, name):
        db.delete(old)
    db.flush()
    for order, (title, detail) in enumerate(clean):
        db.add(ProductFeature(tenant_id=tenant_id, product_name=name, title=title, detail=detail, sort_order=order))
    db.flush()
    return features(db, tenant_id, name)


# ---------------------------------------------------------------- images

def image_out(img: ProductImage) -> dict[str, Any]:
    return {"id": img.id, "brt_id": img.brt_id, "file_name": img.file_name, "content_type": img.content_type, "size": img.size,
            "caption": img.caption or "", "is_primary": bool(img.is_primary)}


def _images_query(db: Session, tenant_id: int):
    return db.query(ProductImage).options(defer(ProductImage.content)).filter(ProductImage.tenant_id == tenant_id)


def images(db: Session, tenant_id: int, name: str) -> list[ProductImage]:
    return (_images_query(db, tenant_id).filter(ProductImage.product_name.ilike(name))
            .order_by(ProductImage.is_primary.desc(), ProductImage.sort_order, ProductImage.id).all())


def image(db: Session, tenant_id: int, name: str, image_id: int) -> ProductImage | None:
    img = db.get(ProductImage, image_id)
    if img is None or img.tenant_id != tenant_id or img.product_name.lower() != name.lower():
        return None
    return img


def add_image(db: Session, tenant_id: int, name: str, file_name: str, content_base64: str, caption: str = "",
              user_id: int | None = None) -> ProductImage:
    raw = str(content_base64 or "")
    if raw.startswith("data:"):
        raw = raw.partition(",")[2]
    try:
        content = base64.b64decode(raw, validate=False)
    except (binascii.Error, ValueError):
        raise ValueError("The picture could not be read") from None
    if not content:
        raise ValueError("The picture is empty")
    if len(content) > MAX_IMAGE_BYTES:
        raise ValueError(f"The picture is {len(content) // 1024} KB - the limit is {MAX_IMAGE_BYTES // (1024 * 1024)} MB")
    kind = image_type(content)
    if kind is None:
        raise ValueError("Only PNG, JPEG, GIF or WebP pictures can be added")
    caption = (caption or "").strip()
    if len(caption) > MAX_CAPTION:
        raise ValueError(f"The caption is longer than {MAX_CAPTION} characters")
    existing = images(db, tenant_id, name)
    if len(existing) >= MAX_IMAGES:
        raise ValueError(f"A product can have up to {MAX_IMAGES} pictures - remove one first")
    img = ProductImage(tenant_id=tenant_id, product_name=name, file_name=(file_name or "picture").strip()[:200] or "picture",
                       content_type=kind, content=content, size=len(content), caption=caption,
                       is_primary=not existing,  # the first picture is the one on the catalog list
                       sort_order=max((i.sort_order for i in existing), default=-1) + 1, created_by_user_id=user_id)
    db.add(img)
    db.flush()
    return img


def update_image(db: Session, tenant_id: int, name: str, img: ProductImage, caption: str | None = None,
                 is_primary: bool | None = None) -> ProductImage:
    if caption is not None:
        caption = caption.strip()
        if len(caption) > MAX_CAPTION:
            raise ValueError(f"The caption is longer than {MAX_CAPTION} characters")
        img.caption = caption
    if is_primary:
        for other in images(db, tenant_id, name):
            other.is_primary = other.id == img.id
    db.flush()
    return img


def delete_image(db: Session, tenant_id: int, name: str, img: ProductImage) -> None:
    was_primary = img.is_primary
    db.delete(img)
    db.flush()
    if was_primary:
        rest = images(db, tenant_id, name)
        if rest:
            rest[0].is_primary = True
            db.flush()


# ---------------------------------------------------------------- the product picture

def content_of(db: Session, tenant_id: int, name: str) -> dict[str, Any]:
    return {"features": [feature_out(f) for f in features(db, tenant_id, name)],
            "images": [image_out(i) for i in images(db, tenant_id, name)]}


def content_many(db: Session, tenant_id: int) -> dict[str, dict[str, Any]]:
    """Every product's features and pictures in two reads - for the catalog list (keyed by lower-case name)."""
    out: dict[str, dict[str, Any]] = {}
    blank = lambda: {"features": [], "images": []}  # noqa: E731
    for f in (db.query(ProductFeature).filter(ProductFeature.tenant_id == tenant_id)
              .order_by(ProductFeature.sort_order, ProductFeature.id)):
        out.setdefault(f.product_name.lower(), blank())["features"].append(feature_out(f))
    for i in (_images_query(db, tenant_id).order_by(ProductImage.is_primary.desc(), ProductImage.sort_order, ProductImage.id)):
        out.setdefault(i.product_name.lower(), blank())["images"].append(image_out(i))
    return out
