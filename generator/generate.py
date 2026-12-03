"""Generate and validate one complete dataset without connecting to a database.

Run from the project root: python -m generator.generate
Writes MySQL CSV files, MongoDB JSONL files, Redis session inputs, and a manifest.
No database drivers are required.
"""

import argparse
import ast
from collections import Counter, defaultdict
import calendar
import csv
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import random
import re


PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = PROJECT_ROOT / "data"
HEADERS = {
    "users": "user_id name email created_at",
    "categories": "category_id name",
    "shipping_options": "shipping_option_id name fee_cents dispatch_days transit_days is_enabled",
    "products": "product_id category_id name return_window_days restocking_fee_cents",
    "product_variants": "variant_id product_id sku unit_price_cents stock_qty",
    "carts": "cart_id user_id status created_at updated_at last_device item_count version",
    "cart_items": "cart_id variant_id quantity",
    "orders": "order_id cart_id shipping_option_id shipping_name_snapshot status placed_at subtotal_cents tax_cents shipping_fee_cents total_cents estimated_ship_at estimated_delivery_at shipped_at delivered_at",
    "order_items": "order_item_id order_id variant_id quantity product_name_snapshot unit_price_cents return_window_days restocking_fee_cents",
    "payments": "payment_id order_id method provider_token amount_cents approved_at",
    "returns": "return_id order_item_id quantity resolution status reason requested_at updated_at return_shipping_method return_label_ref return_tracking_code estimated_resolution_at",
    "return_refunds": "return_id refund_amount_cents restocking_fee_cents",
    "return_exchanges": "return_id exchange_variant_id shipped_at",
}
DEVICES = ("tablet", "laptop", "phone", "desktop")


def format_utc(value):
    return value.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def generate_dataset(seed=42, output_dir=OUTPUT_DIR):
    """Overwrite generated files with one full batch and validate before completion."""
    output_dir = Path(output_dir)
    # Remove the old completion marker before overwriting this batch's files.
    (output_dir / "manifest.json").unlink(missing_ok=True)
    rng = random.Random(seed)
    generated_at = datetime.now(timezone.utc)
    generated_at = generated_at.replace(microsecond=generated_at.microsecond // 1000 * 1000)
    day = min(generated_at.day, calendar.monthrange(generated_at.year - 1, generated_at.month)[1])
    start_at = generated_at.replace(year=generated_at.year - 1, day=day)
    rows = {table: [] for table in HEADERS}
    categories = [(1, "fashion"), (2, "headphones"), (3, "home_decor"), (4, "accessories")]
    rows["categories"] = [dict(zip(HEADERS["categories"].split(), row)) for row in categories]
    rows["shipping_options"] = [
        dict(zip(HEADERS["shipping_options"].split(), row))
        for row in ((1, "Standard", 500, 1, 4, 1), (2, "Express", 1500, 1, 2, 1), (3, "Overnight", 2500, 0, 1, 1))
    ]
    for user_id in range(1, 10001):
        rows["users"].append({
            "user_id": user_id, "name": "Sarah" if user_id == 1 else f"User {user_id}",
            "email": f"user{user_id}@example.test",
            "created_at": start_at if user_id == 1 else start_at + timedelta(seconds=rng.randint(0, 45 * 86400)),
        })

    catalog = []
    product_variants = {}
    for product_id in range(1, 5001):
        category_id, category_name = categories[(product_id - 1) % len(categories)]
        if category_name == "fashion":
            name, base_price = "Summer Dress", rng.randrange(2500, 15000, 100)
            attributes = {"material": rng.choice(("cotton", "linen", "polyester"))}
            specifications = [{"color": color, "size_code": size} for color in ("blue", "aqua-blue", "black") for size in ("M", "L")]
        elif category_name == "headphones":
            name, base_price = "Wireless Headphones", rng.randrange(6000, 40000, 100)
            attributes = {"battery_minutes": rng.choice((600, 1200, 1800)), "connectivity": ["Bluetooth", "USB-C"], "weight_g": rng.randint(180, 320)}
            specifications = [{"color": color} for color in ("black", "white", "silver")]
        elif category_name == "home_decor":
            name, base_price = "Ceramic Vase", rng.randrange(2000, 15000, 100)
            attributes = {"ceramic_type": rng.choice(("porcelain", "stoneware")), "care_instructions": "Hand wash", "weight_g": rng.randint(400, 2000)}
            specifications = [{"width_mm": 120, "height_mm": height, "depth_mm": 120} for height in (180, 260)]
        else:
            name, base_price = "Headphone Case", rng.randrange(1000, 5000, 100)
            attributes = {"material": rng.choice(("nylon", "leather")), "compatibility": "over-ear headphones"}
            specifications = [{"color": color} for color in ("black", "navy")]
        product = {"product_id": product_id, "category_id": category_id, "name": f"{name} {product_id}", "return_window_days": 30, "restocking_fee_cents": rng.choice((0, 300, 500))}
        rows["products"].append(product)
        product_variants[product_id] = []
        document_variants = []
        for index, specification in enumerate(specifications):
            variant_id = len(rows["product_variants"]) + 1
            stock = rng.randint(5, 150) if rng.random() < 0.8 else rng.randint(0, 4)
            variant = {"variant_id": variant_id, "product_id": product_id, "sku": f"SKU-{product_id}-{index + 1}", "unit_price_cents": base_price + index * 100, "stock_qty": stock}
            rows["product_variants"].append(variant)
            product_variants[product_id].append(variant)
            document_variants.append({"variant_id": str(variant_id), "attributes": specification})
        catalog.append({"product_id": str(product_id), "name": product["name"], "category_name": category_name, "attributes": attributes, "variants": document_variants})
    for variant, stock in zip(rows["product_variants"], (0, 4, 5)):
        variant["stock_qty"] = stock

    products = {row["product_id"]: row for row in rows["products"]}
    users = {row["user_id"]: row for row in rows["users"]}
    variants = rows["product_variants"]
    # A hot subset and occasional headphone bundles create realistic popularity skew.
    popular_variants = variants[:650]
    headphone_variants = product_variants[2]
    for order_id in range(1, 100001):
        if order_id <= 8:
            user_id = 1
            placed_at = generated_at - timedelta(days=(350, 260, 170, 80, 25, 12, 3, 1)[order_id - 1], hours=1)
        else:
            # Leave 100 registered users without orders for Q13.
            user_id = rng.randint(2, 9900)
            earliest = users[user_id]["created_at"] + timedelta(hours=1)
            placed_at = earliest + timedelta(seconds=rng.randrange(int((generated_at - earliest).total_seconds()) - 120))
        option = rng.choice(rows["shipping_options"])
        ship_at = placed_at + timedelta(days=option["dispatch_days"])
        delivery_at = ship_at + timedelta(days=option["transit_days"])
        if order_id == 7 or (order_id > 8 and rng.random() < 0.05):
            status = "CANCELLED"
        elif delivery_at <= generated_at:
            status = "DELIVERED"
        elif ship_at <= generated_at:
            status = "SHIPPED"
        else:
            status = "CONFIRMED"
        if order_id == 1:
            chosen = [headphone_variants[0], product_variants[1][0], product_variants[3][0], product_variants[4][0]]
        else:
            pool = popular_variants if rng.random() < 0.6 else variants
            chosen = rng.sample(pool, rng.randint(1, 5))
            if rng.random() < 0.2 and not any(products[v["product_id"]]["category_id"] == 2 for v in chosen):
                chosen.append(rng.choice(headphone_variants))
        item_rows = []
        for variant in chosen:
            product = products[variant["product_id"]]
            quantity = rng.choices((1, 2, 3), weights=(80, 15, 5), k=1)[0]
            # Purchase snapshots can differ from current prices and names.
            price = max(1, variant["unit_price_cents"] - (100 if order_id % 7 == 0 else 0))
            item = {"order_item_id": len(rows["order_items"]) + 1, "order_id": order_id, "variant_id": variant["variant_id"], "quantity": quantity, "product_name_snapshot": product["name"], "unit_price_cents": price, "return_window_days": product["return_window_days"], "restocking_fee_cents": product["restocking_fee_cents"]}
            rows["order_items"].append(item)
            item_rows.append(item)
            rows["cart_items"].append({"cart_id": order_id, "variant_id": item["variant_id"], "quantity": quantity})
        created_at = max(users[user_id]["created_at"], placed_at - timedelta(hours=rng.randint(1, 24)))
        rows["carts"].append({"cart_id": order_id, "user_id": user_id, "status": "CONVERTED", "created_at": created_at, "updated_at": placed_at, "last_device": DEVICES[order_id % 4], "item_count": sum(item["quantity"] for item in item_rows), "version": 1})
        subtotal = sum(item["unit_price_cents"] * item["quantity"] for item in item_rows)
        tax = subtotal * 8 // 100
        total = subtotal + tax + option["fee_cents"]
        rows["orders"].append({"order_id": order_id, "cart_id": order_id, "shipping_option_id": option["shipping_option_id"], "shipping_name_snapshot": option["name"], "status": status, "placed_at": placed_at, "subtotal_cents": subtotal, "tax_cents": tax, "shipping_fee_cents": option["fee_cents"], "total_cents": total, "estimated_ship_at": ship_at, "estimated_delivery_at": delivery_at, "shipped_at": ship_at if status in ("SHIPPED", "DELIVERED") else None, "delivered_at": delivery_at if status == "DELIVERED" else None})
        if status != "CANCELLED" or (order_id != 7 and rng.random() < 0.5):
            rows["payments"].append({"payment_id": order_id, "order_id": order_id, "method": rng.choice(("CARD", "BANK_ACCOUNT")), "provider_token": f"tok_synthetic_{order_id}", "amount_cents": total, "approved_at": placed_at})
        if status == "DELIVERED" and delivery_at <= generated_at - timedelta(days=10) and (order_id in (1, 2, 3) or rng.random() < 0.04):
            # A request refers to one purchased item and has exactly one subtype row.
            item = item_rows[0]
            request_at = delivery_at + timedelta(days=rng.randint(1, 5))
            completed_at = request_at + timedelta(days=3)
            return_id = len(rows["returns"]) + 1
            resolution = "EXCHANGE" if order_id == 2 or (order_id != 1 and rng.random() < 0.3) else "REFUND"
            return_status = "REQUESTED" if order_id == 3 else rng.choice(("COMPLETED", "COMPLETED", "REQUESTED", "IN_TRANSIT", "RECEIVED", "REJECTED"))
            if order_id in (1, 2):
                return_status = "COMPLETED"
            updated_at = request_at if return_status in ("REQUESTED", "REJECTED") else completed_at
            dispatched = return_status in ("IN_TRANSIT", "RECEIVED", "COMPLETED")
            rows["returns"].append({"return_id": return_id, "order_item_id": item["order_item_id"], "quantity": 1, "resolution": resolution, "status": return_status, "reason": "Different size needed" if resolution == "EXCHANGE" else "Not suitable", "requested_at": request_at, "updated_at": updated_at, "return_shipping_method": "Standard" if dispatched else None, "return_label_ref": f"local-label-{return_id}" if dispatched else None, "return_tracking_code": f"LOCAL-{return_id}" if dispatched else None, "estimated_resolution_at": completed_at if return_status != "REJECTED" else None})
            if resolution == "REFUND":
                fee = min(item["restocking_fee_cents"], item["unit_price_cents"]) if return_status == "COMPLETED" else 0
                amount = item["unit_price_cents"] - fee if return_status == "COMPLETED" else None
                rows["return_refunds"].append({"return_id": return_id, "refund_amount_cents": amount, "restocking_fee_cents": fee})
            else:
                alternatives = [v for v in product_variants[variants[item["variant_id"] - 1]["product_id"]] if v["variant_id"] != item["variant_id"]]
                rows["return_exchanges"].append({"return_id": return_id, "exchange_variant_id": rng.choice(alternatives)["variant_id"], "shipped_at": completed_at if return_status == "COMPLETED" else None})

    # Add active and abandoned carts, including empty carts and cross-device Sarah history.
    for user_id in range(1, 10001):
        status = "ACTIVE" if user_id == 1 or rng.random() < 0.6 else "ABANDONED"
        cart_id = len(rows["carts"]) + 1
        earliest = max(users[user_id]["created_at"], generated_at - timedelta(days=60))
        created_at = earliest + timedelta(seconds=rng.randrange(int((generated_at - earliest).total_seconds()) - 120))
        updated_at = min(generated_at - timedelta(minutes=1), created_at + timedelta(hours=2))
        chosen = [product_variants[1][1], headphone_variants[1]] if user_id == 1 else rng.sample(popular_variants, rng.randint(0, 4))
        if user_id == 1:
            created_at, updated_at = generated_at - timedelta(days=3), generated_at - timedelta(minutes=1)
        items = [{"cart_id": cart_id, "variant_id": variant["variant_id"], "quantity": rng.randint(1, 3)} for variant in chosen]
        rows["cart_items"].extend(items)
        rows["carts"].append({"cart_id": cart_id, "user_id": user_id, "status": status, "created_at": created_at, "updated_at": updated_at, "last_device": "laptop" if user_id == 1 else rng.choice(DEVICES) if items else None, "item_count": sum(item["quantity"] for item in items), "version": 2 if user_id == 1 else 1})

    counts = {}
    (output_dir / "mysql").mkdir(parents=True, exist_ok=True)
    (output_dir / "mongo").mkdir(parents=True, exist_ok=True)
    (output_dir / "redis").mkdir(parents=True, exist_ok=True)
    for table, records in rows.items():
        with (output_dir / "mysql" / f"{table}.csv").open("w", encoding="utf-8", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=HEADERS[table].split())
            writer.writeheader()
            for record in records:
                writer.writerow({key: value.strftime("%Y-%m-%d %H:%M:%S.%f") if isinstance(value, datetime) else value for key, value in record.items()})
        counts[f"mysql/{table}.csv"] = len(records)
    with (output_dir / "mongo" / "catalog.jsonl").open("w", encoding="utf-8") as file:
        for document in catalog:
            file.write(json.dumps(document, ensure_ascii=False) + "\n")
    counts["mongo/catalog.jsonl"] = len(catalog)
    print("Generated SQL tables and catalog; writing 500,000 events...", flush=True)
    counts.update(write_events(output_dir, rng, generated_at, start_at, rows["users"], variants, rows["carts"], rows["cart_items"]))
    manifest = {"seed": seed, "generated_at": format_utc(generated_at), "sarah_user_id": "1", "counts": counts}
    print("Validating generated data...", flush=True)
    validate_dataset(output_dir, manifest)
    # Write the completion marker only after every validation check passes.
    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def write_events(output_dir, rng, generated_at, start_at, users, variants, carts, cart_items):
    """Write exactly 500,000 events and return counts relative to the data root.

    Inputs use integer IDs and aware UTC datetimes. Sarah is user 1; the supplied
    catalog needs eight products and Sarah needs a nonempty active cart.
    The caller supplies the batch's random generator and twelve-month start.
    """
    output_dir = Path(output_dir)
    if generated_at.utcoffset() is None or start_at.utcoffset() is None:
        raise ValueError("Batch times must include a timezone.")
    generated_at = generated_at.astimezone(timezone.utc)
    start_at = start_at.astimezone(timezone.utc)
    if start_at > generated_at:
        raise ValueError("The batch start cannot follow its generation time.")

    user_by_id = {user["user_id"]: user for user in users}
    variant_by_id = {variant["variant_id"]: variant for variant in variants}
    cart_by_id = {cart["cart_id"]: cart for cart in carts}
    product_ids = list(dict.fromkeys(variant["product_id"] for variant in variants))
    if 1 not in user_by_id or len(product_ids) < 8:
        raise ValueError("The dataset needs Sarah (user 1) and eight distinct products.")

    # Cart actions use actual cart-item pairs and stay within the cart's lifetime.
    cart_choices = []
    for item in cart_items:
        cart = cart_by_id[item["cart_id"]]
        variant = variant_by_id[item["variant_id"]]
        user = user_by_id[cart["user_id"]]
        low = max(start_at, cart["created_at"], user["created_at"])
        high = min(generated_at, cart["updated_at"])
        if low <= high:
            cart_choices.append((cart, variant, low, high))
    if not cart_choices:
        raise ValueError("At least one valid cart-item lifetime is required.")

    devices = ("tablet", "laptop", "phone", "desktop")
    terms = ("wireless headphones", "blue dress", "ceramic vase", "summer dress",
             "bluetooth headphones", "home decor", "cotton dress")
    hot_variants = variants[:min(100, len(variants))]
    event_path = output_dir / "mongo" / "events.jsonl"
    event_path.parent.mkdir(parents=True, exist_ok=True)
    prefix = f"{rng.getrandbits(32):08x}"
    count = 0

    def random_time(low, high):
        milliseconds = int((high - low).total_seconds() * 1000)
        return low + timedelta(milliseconds=rng.randint(0, milliseconds))

    with event_path.open("w", encoding="utf-8") as file:
        def emit(event_type, user_id, occurred_at, device, **details):
            nonlocal count
            event = {
                "_id": f"{prefix}{count:016x}",
                "user_id": user_id,
                "event_type": event_type,
                "occurred_at": occurred_at.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                "device": device,
                **details,
            }
            if event_type == "VIEW":
                remaining = int((generated_at - occurred_at).total_seconds() * 1000)
                event["duration_ms"] = rng.randint(min(1000, remaining), min(180000, remaining))
            for field in ("user_id", "product_id", "cart_id", "variant_id"):
                if field in event:
                    event[field] = str(event[field])
            file.write(json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n")
            count += 1

        # Guarantee Sarah's distinct recent views, including an event on generation day.
        month_index = generated_at.year * 12 + generated_at.month - 1 - 6
        year, month = divmod(month_index, 12)
        month += 1
        six_months_ago = generated_at.replace(
            year=year, month=month,
            day=min(generated_at.day, calendar.monthrange(year, month)[1]),
        )
        sarah_start = max(start_at, six_months_ago, user_by_id[1]["created_at"])
        for index, product_id in enumerate(product_ids[:8]):
            at = generated_at - timedelta(seconds=1) if index == 7 else random_time(sarah_start, generated_at)
            emit("VIEW", 1, at, devices[index % 2], product_id=product_id)

        # Repeated terms cover all four UTC periods within the past thirty days.
        for index, hour in enumerate((1, 7, 13, 19)):
            for repeat, term in enumerate(terms[:2]):
                at = (generated_at - timedelta(days=1 + index * 2 + repeat)).replace(
                    hour=hour, minute=15, second=0, microsecond=0,
                )
                if at < max(start_at, user_by_id[1]["created_at"]):
                    raise ValueError("Sarah must exist before her recent search history.")
                emit("SEARCH", 1, at, devices[repeat], search_term=term)

        emit("CLICK", 1, generated_at - timedelta(seconds=1), "tablet", product_id=product_ids[0])
        sarah_cart = next((choice for choice in cart_choices
                           if choice[0]["user_id"] == 1 and choice[0]["status"] == "ACTIVE"), None)
        if sarah_cart is None:
            raise ValueError("Sarah needs a nonempty active cart for both devices.")
        cart, variant, low, high = sarah_cart
        for action, at, device in (("ADD", low, "tablet"), ("SET_QUANTITY", high, "laptop")):
            emit("CART_ACTION", 1, at, device, product_id=variant["product_id"],
                 cart_id=cart["cart_id"], variant_id=variant["variant_id"], cart_action=action)

        while count < 500000:
            # Views dominate; a small popular subset attracts most product interactions.
            event_type = rng.choices(("VIEW", "CLICK", "SEARCH", "CART_ACTION"), (60, 15, 15, 10))[0]
            if event_type == "CART_ACTION":
                cart, variant, low, high = rng.choice(cart_choices)
                emit(event_type, cart["user_id"], random_time(low, high),
                     cart["last_device"] or rng.choice(devices),
                     product_id=variant["product_id"], cart_id=cart["cart_id"],
                     variant_id=variant["variant_id"], cart_action=rng.choice(("ADD", "SET_QUANTITY")))
                continue
            user = rng.choice(users)
            at = random_time(max(start_at, user["created_at"]), generated_at)
            device = rng.choice(devices)
            if event_type == "SEARCH":
                term = rng.choices(terms, (30, 25, 15, 10, 10, 5, 5))[0]
                emit(event_type, user["user_id"], at, device, search_term=term)
            else:
                variant = rng.choice(hot_variants if rng.random() < 0.7 else variants)
                emit(event_type, user["user_id"], at, device, product_id=variant["product_id"])

    sessions = {(1, "tablet"), (1, "laptop")}
    for cart in carts:
        if cart["status"] == "ACTIVE":
            sessions.add((cart["user_id"], cart["last_device"] or "phone"))
    session_path = output_dir / "redis" / "sessions.jsonl"
    session_path.parent.mkdir(parents=True, exist_ok=True)
    with session_path.open("w", encoding="utf-8") as file:
        for user_id, device in sorted(sessions):
            file.write(json.dumps({"user_id": str(user_id), "device": device}) + "\n")
    return {"mongo/events.jsonl": count, "redis/sessions.jsonl": len(sessions)}


def validate_dataset(output_dir, manifest):
    """Check all generated files against the schemas and batch manifest."""
    REPO = PROJECT_ROOT
    ROOT = Path(output_dir)
    UTC = timezone.utc
    DEVICES = {'tablet', 'laptop', 'phone', 'desktop'}
    counts = {}


    def check(condition, message):
        if not condition:
            raise ValueError(message)


    def months_before(value, months):
        year, month = divmod(value.year * 12 + value.month - 1 - months, 12)
        return value.replace(year=year, month=month + 1, day=min(value.day, calendar.monthrange(year, month + 1)[1]))


    end = datetime.fromisoformat(manifest['generated_at'].replace('Z', '+00:00'))
    check(end.utcoffset() == timedelta(0) and end.microsecond % 1000 == 0, 'Invalid generated_at')
    check(end <= datetime.now(UTC), 'generated_at is in the future')
    start = months_before(end, 12)


    def moment(value, sql=False, estimated=False):
        if sql:
            parsed = datetime.strptime(value, '%Y-%m-%d %H:%M:%S.%f').replace(tzinfo=UTC)
            formatted = parsed.strftime('%Y-%m-%d %H:%M:%S.%f')
        else:
            parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
            formatted = parsed.isoformat(timespec='milliseconds').replace('+00:00', 'Z')
        check(formatted == value and parsed.utcoffset() == timedelta(0) and parsed.microsecond % 1000 == 0, f'Invalid UTC millisecond timestamp: {value}')
        check(start <= parsed and (estimated or parsed <= end), f'Timestamp outside batch window: {value}')
        return parsed


    def json_ids(value):
        if isinstance(value, list):
            return [json_ids(item) for item in value]
        if not isinstance(value, dict):
            return value
        result = {}
        for key, item in value.items():
            if key.endswith('_id') and key != '_id':
                check(isinstance(item, str) and re.fullmatch('[1-9][0-9]*', item) and int(item) <= 2**63 - 1, f'Invalid JSON ID: {key}={item}')
                item = int(item)
            result[key] = json_ids(item)
        return result


    def json_rows(relative):
        count = 0
        with (ROOT / relative).open(encoding='utf-8') as file:
            for count, line in enumerate(file, 1):
                row = json.loads(line)
                check(isinstance(row, dict), f'{relative}:{count}: expected an object')
                yield json_ids(row)
        counts[relative] = count


    tables, foreign_keys = {}, {}
    sql = (REPO / 'mysql/schema.sql').read_text()
    for table, body in re.findall(r'CREATE TABLE IF NOT EXISTS (\w+) \((.*?)\) ENGINE', sql, re.S):
        columns = {}
        for name, kind, suffix in re.findall(r'    (\w+) (BIGINT|SMALLINT|INT|BOOLEAN|VARCHAR\(\d+\)|DATETIME\(6\)|ENUM\([^\n]+\))([^\n]*)', body):
            if 'GENERATED' not in suffix:
                columns[name] = (kind, 'NOT NULL' in suffix)
        records = {}
        with (ROOT / f'mysql/{table}.csv').open(encoding='utf-8-sig', newline='') as file:
            reader = csv.DictReader(file)
            check(reader.fieldnames and len(reader.fieldnames) == len(columns) and set(reader.fieldnames) == set(columns), f'{table}: bad CSV header')
            for line, raw in enumerate(reader, 2):
                check(None not in raw and all(value is not None for value in raw.values()), f'{table}:{line}: bad row width')
                row = {}
                for name, (kind, required) in columns.items():
                    value = raw[name]
                    if value == '':
                        check(not required, f'{table}:{line}: empty {name}')
                        row[name] = None
                        continue
                    if kind.startswith('DATETIME'):
                        value = moment(value, sql=True, estimated=name.startswith('estimated_'))
                    elif kind.startswith('VARCHAR'):
                        check(len(value) <= int(re.search(r'\d+', kind)[0]), f'{table}:{line}: long {name}')
                    elif kind.startswith('ENUM'):
                        check(value in re.findall("'([^']*)'", kind), f'{table}:{line}: invalid {name}')
                    else:
                        check(value.isascii() and value.isdecimal(), f'{table}:{line}: noninteger {name}')
                        value = int(value)
                        check(value <= {'BIGINT': 2**63 - 1, 'INT': 2**31 - 1, 'SMALLINT': 32767, 'BOOLEAN': 1}[kind], f'{table}:{line}: overflow {name}')
                        check(not name.endswith('_id') or 1 <= value <= 2**63 - 1, f'{table}:{line}: invalid ID')
                        check(name not in ('quantity', 'version') or value > 0, f'{table}:{line}: nonpositive {name}')
                    row[name] = value
                key = (row['cart_id'], row['variant_id']) if table == 'cart_items' else row[next(iter(columns))]
                check(key not in records, f'{table}:{line}: duplicate primary key {key}')
                records[key] = row
        tables[table] = records
        foreign_keys[table] = re.findall(r'FOREIGN KEY \((\w+)\)\s+REFERENCES (\w+) \((\w+)\)', body)
        counts[f'mysql/{table}.csv'] = len(records)
    check(len(tables) == 13, 'Expected 13 CSV tables')
    for table, references in foreign_keys.items():
        for row in tables[table].values():
            for column, parent, _ in references:
                check(row[column] in tables[parent], f'{table}: missing {parent} for {column}={row[column]}')
    for table, names in {'users': ('email',), 'categories': ('name',), 'product_variants': ('sku',), 'orders': ('cart_id',), 'order_items': ('order_id', 'variant_id'), 'payments': ('order_id',), 'returns': ('order_item_id',)}.items():
        keys = [tuple(row[name] for name in names) for row in tables[table].values()]
        check(len(keys) == len(set(keys)), f'{table}: duplicate unique key {names}')
    users, products, variants, carts, orders, items = [tables[name] for name in ('users', 'products', 'product_variants', 'carts', 'orders', 'order_items')]
    for table, minimum in {'users': 10000, 'products': 5000, 'orders': 100000}.items():
        check(len(tables[table]) >= minimum, f'{table}: fewer than {minimum}')
    categories = {key: row['name'] for key, row in tables['categories'].items()}
    check({'fashion', 'headphones', 'home_decor'} <= set(categories.values()), 'Missing required categories')
    cart_units, order_amounts, variants_by_product, items_by_order = Counter(), Counter(), defaultdict(set), defaultdict(list)
    for row in variants.values():
        variants_by_product[row['product_id']].add(row['variant_id'])
    for row in tables['cart_items'].values():
        cart_units[row['cart_id']] += row['quantity']
    for row in items.values():
        order_amounts[row['order_id']] += row['quantity'] * row['unit_price_cents']
        items_by_order[row['order_id']].append(row)
    active_users = []
    for key, row in carts.items():
        check(users[row['user_id']]['created_at'] <= row['created_at'] <= row['updated_at'] <= end, f'Cart {key}: timeline')
        check(row['item_count'] == cart_units[key], f'Cart {key}: item_count')
        if row['status'] == 'ACTIVE':
            active_users.append(row['user_id'])
    check(len(active_users) == len(set(active_users)), 'Multiple active carts for a user')
    payments = {row['order_id']: row for row in tables['payments'].values()}
    for key, row in orders.items():
        cart = carts[row['cart_id']]
        check(cart['status'] == 'CONVERTED' and cart['created_at'] <= row['placed_at'] <= cart['updated_at'], f'Order {key}: cart timeline/state')
        check(items_by_order[key] and row['subtotal_cents'] == order_amounts[key], f'Order {key}: item subtotal')
        check(row['total_cents'] == row['subtotal_cents'] + row['tax_cents'] + row['shipping_fee_cents'], f'Order {key}: total')
        check(row['placed_at'] <= row['estimated_ship_at'] <= row['estimated_delivery_at'], f'Order {key}: estimate timeline')
        check(row['status'] == 'CANCELLED' or key in payments, f'Order {key}: missing approved payment')
        if key in payments:
            payment = payments[key]
            check(payment['amount_cents'] == row['total_cents'] and row['placed_at'] <= payment['approved_at'] <= end, f'Order {key}: payment')
            check(payment['provider_token'].startswith('tok_'), f'Order {key}: token format')
        if row['shipped_at'] is not None:
            check(row['placed_at'] <= row['shipped_at'] <= end and key in payments and payments[key]['approved_at'] <= row['shipped_at'], f'Order {key}: shipment timeline')
        if row['delivered_at'] is not None:
            check(row['shipped_at'] is not None and row['shipped_at'] <= row['delivered_at'] <= end, f'Order {key}: delivery timeline')
        check(row['status'] != 'DELIVERED' or row['delivered_at'] is not None, f'Order {key}: missing delivery')
    for key, row in tables['returns'].items():
        item = items[row['order_item_id']]
        order = orders[item['order_id']]
        refund, exchange = tables['return_refunds'].get(key), tables['return_exchanges'].get(key)
        check((refund is not None) + (exchange is not None) == 1, f'Return {key}: subtype count')
        check(1 <= row['quantity'] <= item['quantity'], f'Return {key}: quantity')
        check(order['status'] == 'DELIVERED' and order['delivered_at'] <= row['requested_at'] <= order['delivered_at'] + timedelta(days=item['return_window_days']), f'Return {key}: eligibility')
        check(row['requested_at'] <= row['updated_at'] <= end, f'Return {key}: timeline')
        if refund is not None:
            gross = row['quantity'] * item['unit_price_cents']
            fee = min(item['restocking_fee_cents'], gross) if row['status'] == 'COMPLETED' else 0
            amount = gross - fee if row['status'] == 'COMPLETED' else None
            check(row['resolution'] == 'REFUND' and refund['restocking_fee_cents'] == fee and refund['refund_amount_cents'] == amount, f'Return {key}: refund amount')
        else:
            old, new = variants[item['variant_id']], variants[exchange['exchange_variant_id']]
            check(row['resolution'] == 'EXCHANGE' and old['product_id'] == new['product_id'] and old['variant_id'] != new['variant_id'], f'Return {key}: exchange SKU')
            check(row['status'] != 'COMPLETED' or exchange['shipped_at'] is not None, f'Return {key}: missing exchange shipment')
            if exchange['shipped_at'] is not None:
                check(row['requested_at'] <= exchange['shipped_at'] <= row['updated_at'], f'Return {key}: exchange timeline')


    def schema_matches(value, rule):
        kind = rule.get('bsonType')
        types = kind if isinstance(kind, list) else [kind] if kind else []
        matches = {'object': isinstance(value, dict), 'array': isinstance(value, list), 'string': isinstance(value, str), 'null': value is None, 'date': isinstance(value, datetime), 'int': type(value) is int and -(2**31) <= value < 2**31, 'long': type(value) is int and -(2**63) <= value < 2**63}
        if types and not any(matches[item] for item in types):
            return False
        if 'enum' in rule and value not in rule['enum']:
            return False
        if 'not' in rule and schema_matches(value, rule['not']):
            return False
        if isinstance(value, dict):
            if not set(rule.get('required', [])) <= value.keys() or len(value) > rule.get('maxProperties', len(value)):
                return False
            if not all(schema_matches(value[key], child) for key, child in rule.get('properties', {}).items() if key in value):
                return False
        if isinstance(value, list) and (len(value) < rule.get('minItems', 0) or not all(schema_matches(item, rule.get('items', {})) for item in value)):
            return False
        if type(value) in (int, float) and value < rule.get('minimum', value):
            return False
        return ('oneOf' not in rule or sum(schema_matches(value, child) for child in rule['oneOf']) == 1) and ('anyOf' not in rule or any(schema_matches(value, child) for child in rule['anyOf']))


    tree = ast.parse((REPO / 'mongo/schema.py').read_text())
    schemas = {node.targets[0].id: ast.literal_eval(node.value)['$jsonSchema'] for node in ast.walk(tree) if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and node.targets[0].id in ('catalog_validator', 'events_validator')}
    catalog_ids = set()
    for row in json_rows('mongo/catalog.jsonl'):
        key = row['product_id']
        check(schema_matches(row, schemas['catalog_validator']), f'Catalog {key}: schema')
        check(key in products and key not in catalog_ids and row['name'] == products[key]['name'] and row['category_name'] == categories[products[key]['category_id']], f'Catalog {key}: SQL mismatch')
        ids = [variant['variant_id'] for variant in row['variants']]
        specs = [json.dumps(variant['attributes'], sort_keys=True) for variant in row['variants']]
        check(len(ids) == len(set(ids)) and set(ids) == variants_by_product[key] and len(specs) == len(set(specs)), f'Catalog {key}: variant set/specifications')
        catalog_ids.add(key)
    check(catalog_ids == set(products), 'Catalog does not cover all SQL products')
    sarah = int(manifest['sarah_user_id'])
    check(str(sarah) == manifest['sarah_user_id'] and users[sarah]['name'] == 'Sarah', 'Invalid Sarah ID')
    event_ids, sarah_views, sarah_periods, event_types = set(), set(), set(), Counter()
    sarah_cart_devices = defaultdict(set)
    for row in json_rows('mongo/events.jsonl'):
        event_id = row['_id']
        check(isinstance(event_id, str) and re.fullmatch('[0-9a-fA-F]{24}', event_id) and event_id not in event_ids, f'Duplicate/invalid event ID {event_id}')
        event_ids.add(event_id)
        row['occurred_at'] = at = moment(row['occurred_at'])
        check(schema_matches(row, schemas['events_validator']) and row['user_id'] in users and at >= users[row['user_id']]['created_at'], f'Event {event_id}: schema/user timeline')
        kind = row['event_type']
        event_types[kind] += 1
        if 'product_id' in row:
            check(row['product_id'] in products, f'Event {event_id}: product')
        if row.get('duration_ms') is not None:
            check(at + timedelta(milliseconds=row['duration_ms']) <= end, f'Event {event_id}: duration')
        if kind == 'CART_ACTION':
            cart = carts[row['cart_id']]
            check(cart['user_id'] == row['user_id'] and (row['cart_id'], row['variant_id']) in tables['cart_items'] and cart['created_at'] <= at <= cart['updated_at'], f'Event {event_id}: cart reference/timeline')
            check(row.get('product_id', variants[row['variant_id']]['product_id']) == variants[row['variant_id']]['product_id'], f'Event {event_id}: variant product')
            if row['user_id'] == sarah and cart['status'] == 'ACTIVE':
                sarah_cart_devices[row['cart_id']].add(row['device'])
        if row['user_id'] == sarah and kind == 'VIEW' and at >= months_before(end, 6):
            sarah_views.add(row['product_id'])
        if row['user_id'] == sarah and kind == 'SEARCH' and at >= end - timedelta(days=30):
            check(row['search_term'].strip(), f'Event {event_id}: empty search')
            sarah_periods.add(at.hour // 6)
    check(len(event_ids) >= 500000 and set(event_types) == {'VIEW', 'CLICK', 'SEARCH', 'CART_ACTION'}, 'Event scale/types')
    session_devices, session_pairs = set(), set()
    for row in json_rows('redis/sessions.jsonl'):
        pair = (row['user_id'], row['device'])
        check(set(row) == {'user_id', 'device'} and row['user_id'] in users and row['device'] in DEVICES and pair not in session_pairs, 'Invalid/duplicate session input')
        session_pairs.add(pair)
        if row['user_id'] == sarah:
            session_devices.add(row['device'])
    sarah_orders = {key for key, row in orders.items() if carts[row['cart_id']]['user_id'] == sarah}
    check(len(sarah_orders) >= 5 and any(categories[products[variants[item['variant_id']]['product_id']]['category_id']] == 'headphones' for key in sarah_orders for item in items_by_order[key]), 'Sarah orders/headphones')
    check(any(items[row['order_item_id']]['order_id'] in sarah_orders for row in tables['returns'].values()), 'Sarah return missing')
    check(len(sarah_views) >= 5 and sarah_periods == {0, 1, 2, 3} and len(session_devices) >= 2 and any(len(devices) >= 2 for devices in sarah_cart_devices.values()), 'Sarah recent views/searches/two-device cart/session history')
    check(counts == manifest['counts'], 'Manifest counts differ from actual files')
    print("Dataset validation passed.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_DIR, help="Directory for one complete batch.")
    parser.add_argument("--seed", type=int, default=42, help="Random seed (default: 42).")
    args = parser.parse_args()
    try:
        manifest = generate_dataset(seed=args.seed, output_dir=args.output_dir)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Data generation failed: {error}\n")
    for path, count in manifest["counts"].items():
        print(f"{path}: {count:,}")
    print(f"Saved dataset to {args.output_dir.resolve()}")
