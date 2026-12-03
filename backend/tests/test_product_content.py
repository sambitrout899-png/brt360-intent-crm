"""A product's features and pictures - kept on the product, shown in its picture (catalog, modeller)."""

import base64

from app.crm_core import product_content

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 64
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


def _launch(client, name="Home Fiber 300"):
    out = client.post("/api/intents", json={"text": f"Launch a new bundle. name: {name}, composition: Fiber500, segment: B2C, channel: B2C, price: 999, discount: 0"}).json()
    assert out["status"] == "executed", out
    return name


def _picture(client, name):
    r = client.get(f"/api/catalog/products/{name}")
    assert r.status_code == 200, r.text
    return r.json()


def test_features_are_kept_in_order_and_replaced_as_a_list(client):
    name = _launch(client)
    assert _picture(client, name)["features"] == []

    saved = client.put(f"/api/admin/product-model/{name}/features", json={"features": [
        {"title": "300 Mbps unlimited", "detail": "No data cap, no speed drop"},
        {"title": "Free installation"},
        {"title": "", "detail": ""},  # an empty row left on the form is ignored
    ]})
    assert saved.status_code == 200, saved.text
    assert [f["title"] for f in saved.json()] == ["300 Mbps unlimited", "Free installation"]
    picture = _picture(client, name)
    assert picture["features"][0]["detail"] == "No data cap, no speed drop"
    listed = next(p for p in client.get("/api/catalog/products").json() if p["name"] == name)
    assert [f["title"] for f in listed["features"]] == ["300 Mbps unlimited", "Free installation"]

    # saving again replaces the list (reordered, one removed)
    client.put(f"/api/admin/product-model/{name}/features", json={"features": [{"title": "Free installation"}]})
    assert [f["title"] for f in _picture(client, name)["features"]] == ["Free installation"]

    bad = client.put(f"/api/admin/product-model/{name}/features", json={"features": [{"title": "A"}, {"title": "a"}]})
    assert bad.status_code == 400 and "listed twice" in bad.text
    bad = client.put(f"/api/admin/product-model/{name}/features", json={"features": [{"detail": "no title"}]})
    assert bad.status_code == 400 and "needs a title" in bad.text
    assert client.put("/api/admin/product-model/No Such Product/features", json={"features": []}).status_code == 404


def test_features_carry_over_to_a_new_catalog_version(client):
    name = _launch(client, "Fiber Carry")
    client.put(f"/api/admin/product-model/{name}/features", json={"features": [{"title": "Static IP"}]})
    out = client.post("/api/intents", json={"text": "", "structured": {"intent_type": "INT-02", "entities": {"offering_name": name, "price": 1099}}}).json()
    assert out["status"] == "executed", out
    picture = _picture(client, name)
    assert picture["catalog_version"] == 2 and [f["title"] for f in picture["features"]] == ["Static IP"]


def test_pictures_upload_primary_caption_and_delete(client):
    name = _launch(client, "Fiber Pics")
    first = client.post(f"/api/admin/product-model/{name}/images", json={"file_name": "router.png", "content_base64": _b64(PNG), "caption": "The router"})
    assert first.status_code == 200, first.text
    first = first.json()
    assert first["is_primary"] and first["content_type"] == "image/png" and first["brt_id"].startswith("PIM")
    # a data: URL from the browser works too; the type comes from the bytes, not the file name
    second = client.post(f"/api/admin/product-model/{name}/images",
                         json={"file_name": "box.png", "content_base64": "data:image/png;base64," + _b64(JPEG)}).json()
    assert second["content_type"] == "image/jpeg" and not second["is_primary"]

    served = client.get(f"/api/catalog/products/{name}/images/{first['id']}")
    assert served.status_code == 200 and served.content == PNG and served.headers["content-type"] == "image/png"
    assert served.headers["x-content-type-options"] == "nosniff"
    assert client.get(f"/api/catalog/products/Other/images/{first['id']}").status_code == 404  # only under its own product

    # the primary one is first everywhere
    client.patch(f"/api/admin/product-model/{name}/images/{second['id']}", json={"is_primary": True, "caption": "Front"})
    images = _picture(client, name)["images"]
    assert [i["id"] for i in images] == [second["id"], first["id"]] and images[0]["caption"] == "Front"
    assert [i["is_primary"] for i in images] == [True, False]
    listed = next(p for p in client.get("/api/catalog/products").json() if p["name"] == name)
    assert listed["images"][0]["id"] == second["id"] and "content" not in listed["images"][0]

    # removing the primary picture makes the next one primary
    assert client.delete(f"/api/admin/product-model/{name}/images/{second['id']}").status_code == 204
    images = _picture(client, name)["images"]
    assert [(i["id"], i["is_primary"]) for i in images] == [(first["id"], True)]


def test_only_real_pictures_within_the_limits(client):
    name = _launch(client, "Fiber Limits")
    url = f"/api/admin/product-model/{name}/images"
    for raw in (SVG, b"%PDF-1.4 not a picture", b"hello"):
        r = client.post(url, json={"file_name": "x.png", "content_base64": _b64(raw)})
        assert r.status_code == 400 and "PNG, JPEG, GIF or WebP" in r.text, raw
    assert client.post(url, json={"file_name": "w.webp", "content_base64": _b64(WEBP)}).json()["content_type"] == "image/webp"
    big = b"\x89PNG\r\n\x1a\n" + b"\x00" * (product_content.MAX_IMAGE_BYTES + 1)
    r = client.post(url, json={"file_name": "big.png", "content_base64": _b64(big)})
    assert r.status_code in (400, 422)
    for i in range(product_content.MAX_IMAGES - 1):
        assert client.post(url, json={"file_name": f"{i}.png", "content_base64": _b64(PNG)}).status_code == 200
    r = client.post(url, json={"file_name": "one-too-many.png", "content_base64": _b64(PNG)})
    assert r.status_code == 400 and "up to 10 pictures" in r.text


def test_only_admins_change_them_everyone_sees_them(client):
    name = _launch(client, "Fiber Roles")
    client.put(f"/api/admin/product-model/{name}/features", json={"features": [{"title": "Wi-Fi 6 router"}]})
    img = client.post(f"/api/admin/product-model/{name}/images", json={"file_name": "r.png", "content_base64": _b64(PNG)}).json()

    created = client.post("/api/admin/users", json={"email": "seller@default.local", "name": "Sam Seller", "password": "Str0ng-Passw0rd!", "role": "agent"})
    assert created.status_code == 201, created.text
    seller = {"X-Test-User-Id": str(created.json()["id"])}
    assert [f["title"] for f in client.get(f"/api/catalog/products/{name}", headers=seller).json()["features"]] == ["Wi-Fi 6 router"]
    assert client.get(f"/api/catalog/products/{name}/images/{img['id']}", headers=seller).status_code == 200
    assert client.put(f"/api/admin/product-model/{name}/features", json={"features": []}, headers=seller).status_code == 403
    assert client.post(f"/api/admin/product-model/{name}/images", json={"content_base64": _b64(PNG)}, headers=seller).status_code == 403
    assert client.delete(f"/api/admin/product-model/{name}/images/{img['id']}", headers=seller).status_code == 403
