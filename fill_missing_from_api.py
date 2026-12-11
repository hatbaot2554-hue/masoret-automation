"""Fill source products whose page is unavailable, using the public store API by id."""
import html
import json
from datetime import datetime
from pathlib import Path

import requests

from scrape_products import BASE_URL, HEADERS, calc_our_price, normalize_url, stable_product_merge

PRODUCTS = Path('products.json')
MISSING = Path('missing-source-products.json')
API = BASE_URL + '/wp-json/wc/store/v1/products/'

FIELDS = (
    'name', 'original_price', 'regular_price', 'price', 'regular_our_price',
    'image', 'images', 'in_stock', 'categories', 'category',
    'parent_category', 'child_category', 'last_updated',
)


def load(path, default):
    if path.exists():
        return json.loads(path.read_text(encoding='utf-8'))
    return default


def save(path, data):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(path)


def amount(prices, key):
    minor = int(prices.get('currency_minor_unit', 2) or 0)
    try:
        return float(prices.get(key, 0)) / (10 ** minor)
    except (TypeError, ValueError):
        return 0.0


def build(source, wanted_url):
    prices = source.get('prices') or {}
    price = amount(prices, 'price')
    regular = amount(prices, 'regular_price') or price
    name = html.unescape(source.get('name', '') or '').strip()
    if not name or price <= 0:
        return None
    images = [img.get('src', '') for img in source.get('images', []) if img.get('src')]
    names = [html.unescape(cat.get('name', '')) for cat in source.get('categories', [])]
    names = [value for value in names if value]
    parent = names[-2] if len(names) > 1 else (names[0] if names else '')
    child = names[-1] if len(names) > 1 else ''
    return {
        'url': normalize_url(wanted_url or source.get('permalink', '')),
        'product_id': str(source.get('id', '')),
        'sku': str(source.get('sku') or ''),
        'name': name,
        'original_price': round(price, 2),
        'regular_price': round(regular, 2),
        'price': calc_our_price(price),
        'regular_our_price': calc_our_price(regular),
        'description': '',
        'full_description': '',
        'image': images[0] if images else '',
        'images': images,
        'category': child or parent,
        'parent_category': parent,
        'child_category': child,
        'categories': names,
        'tags': [],
        'in_stock': bool(source.get('is_in_stock', True)),
        'stock_text': '',
        'variations': [],
        'attribute_labels': {},
        'attribute_options': {},
        'last_updated': datetime.now().isoformat(),
    }


def build_unavailable(source, wanted_url):
    name = html.unescape(source.get('name', '') or '').strip()
    if not name:
        return None
    images = [img.get('src', '') for img in source.get('images', []) if img.get('src')]
    names = [html.unescape(cat.get('name', '')) for cat in source.get('categories', [])]
    names = [value for value in names if value]
    parent = names[-2] if len(names) > 1 else (names[0] if names else '')
    child = names[-1] if len(names) > 1 else ''
    return {
        'url': normalize_url(wanted_url or source.get('permalink', '')),
        'product_id': str(source.get('id', '')),
        'sku': str(source.get('sku') or ''),
        'name': name,
        'original_price': 0,
        'regular_price': 0,
        'price': 0,
        'regular_our_price': 0,
        'description': '',
        'full_description': '',
        'image': images[0] if images else '',
        'images': images,
        'category': child or parent,
        'parent_category': parent,
        'child_category': child,
        'categories': names,
        'tags': [],
        'in_stock': False,
        'stock_text': '׳׳–׳',
        'variations': [],
        'attribute_labels': {},
        'attribute_options': {},
        'last_updated': datetime.now().isoformat(),
    }


def read_source(product_id):
    try:
        response = requests.get(API + str(product_id), headers=HEADERS, timeout=20)
    except Exception as exc:
        print(f'  API ERROR {product_id}: {exc}', flush=True)
        return None
    if not response.ok:
        print(f'  API SKIP [{response.status_code}] {product_id}', flush=True)
        return None
    try:
        return response.json()
    except ValueError:
        return None


def fill_missing(products):
    missing = load(MISSING, [])
    print(f'missing listed: {len(missing)}', flush=True)
    filled = []
    for item in missing:
        product_id = item.get('id')
        if not product_id:
            continue
        source = read_source(product_id)
        if not source:
            continue
        entry = build(source, item.get('url', ''))
        if not entry:
            entry = build_unavailable(source, item.get('url', ''))
        if not entry:
            print(f'  API EMPTY {product_id}', flush=True)
            continue
        filled.append(entry)
        print(f'  FILL {product_id}: {entry["name"]} {entry["price"]}', flush=True)
    if not filled:
        print('nothing to fill', flush=True)
        return products
    return stable_product_merge(products, filled)


def clear_pending(products):
    changed = 0
    for product in products:
        if not product.get('needs_revalidation') or product.get('source_catalog_missing'):
            continue
        product_id = product.get('product_id') or product.get('source_product_id')
        if not product_id:
            continue
        source = read_source(product_id)
        if not source:
            continue
        entry = build(source, product.get('url', ''))
        if not entry:
            entry = build_unavailable(source, product.get('url', ''))
        if not entry:
            print(f'  PENDING EMPTY {product_id}', flush=True)
            continue
        for field in FIELDS:
            product[field] = entry[field]
        for field in ('needs_revalidation', 'revalidation_attempts', 'revalidation_checked_at'):
            product.pop(field, None)
        changed += 1
        print(f'  PENDING FILL {product_id}: {product["name"]}', flush=True)
    return changed


def main():
    products = fill_missing(load(PRODUCTS, []))
    changed = clear_pending(products)
    if changed:
        print(f'cleared {changed} pending products', flush=True)
    save(PRODUCTS, products)


if __name__ == '__main__':
    main()