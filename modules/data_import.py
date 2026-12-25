
from __future__ import annotations

from database import access
from modules import ui
from collections import defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO
from pathlib import Path
import re

import pandas as pd
import streamlit as st

from database.connection import SessionLocal
from modules.history import records as history_records, _csv_value
from modules.downloads import download
from modules.inventory_costing import line_vat_amount, money, post_stock
from database.models import (
    Business,
    Expense,
    Product,
    Sale,
    SaleItem,
    StockMovement,
)


IMPORT_FIELDS = {
    "Products": {
        "required": ["sku", "name", "cost_price", "selling_price"],
        "optional": ["category", "stock_quantity", "low_stock_threshold"],
        "labels": {
            "sku": "SKU / Product Code",
            "name": "Product Name",
            "cost_price": "Cost Price",
            "selling_price": "Selling Price",
            "category": "Category",
            "stock_quantity": "Opening Stock Quantity",
            "low_stock_threshold": "Low-Stock Threshold",
        },
        "aliases": {
            "sku": ["sku", "product code", "item code", "barcode", "code"],
            "name": ["name", "product", "product name", "item", "item name"],
            "cost_price": ["cost", "cost price", "purchase price", "unit cost"],
            "selling_price": ["price", "selling price", "sale price", "unit price"],
            "category": ["category", "product category", "type"],
            "stock_quantity": ["stock", "quantity", "stock quantity", "opening stock", "initial stock"],
            "low_stock_threshold": ["low stock threshold", "minimum stock", "reorder level"],
        },
    },
    "Sales": {
        "required": ["sale_date", "sku", "quantity"],
        "optional": ["unit_price", "cost_price", "vat_rate", "invoice_reference"],
        "labels": {
            "sale_date": "Sale Date",
            "sku": "SKU / Product Code",
            "quantity": "Quantity Sold",
            "unit_price": "Unit Selling Price (optional; defaults to current product price)",
            "cost_price": "Unit Cost Price (optional; defaults to current product cost)",
            "vat_rate": "VAT Rate % (optional; defaults to 0)",
            "invoice_reference": "Invoice / Receipt Reference (optional)",
        },
        "aliases": {
            "sale_date": ["date", "sale date", "transaction date", "invoice date"],
            "sku": ["sku", "product code", "item code", "barcode", "code"],
            "quantity": ["quantity", "qty", "units", "quantity sold"],
            "unit_price": ["unit price", "selling price", "sale price", "price"],
            "cost_price": ["cost price", "unit cost", "cost"],
            "vat_rate": ["vat", "vat rate", "tax", "tax rate"],
            "invoice_reference": ["invoice", "invoice number", "receipt", "receipt number", "reference", "transaction id"],
        },
    },
    "Expenses": {
        "required": ["description", "category", "amount", "expense_date"],
        "optional": [],
        "labels": {
            "description": "Expense Description",
            "category": "Category",
            "amount": "Amount",
            "expense_date": "Expense Date",
        },
        "aliases": {
            "description": ["description", "expense", "expense description", "name", "details"],
            "category": ["category", "expense category", "type"],
            "amount": ["amount", "cost", "expense amount", "total"],
            "expense_date": ["date", "expense date", "transaction date"],
        },
    },
}


def _normalise_column(value: object) -> str:
    text = str(value).strip().casefold()
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def _is_missing(value: object) -> bool:
    if value is None:
        return True

    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _as_text(value: object) -> str:
    return "" if _is_missing(value) else str(value).strip()


def _as_decimal(value: object, field_name: str) -> Decimal:
    if _is_missing(value) or str(value).strip() == "":
        raise ValueError(f"{field_name} is required.")

    text = str(value).strip().replace("€", "").replace(" ", "")

    if "," in text and "." not in text:
        text = text.replace(",", ".")

    try:
        number = Decimal(text)
    except (InvalidOperation, ValueError):
        raise ValueError(f"{field_name} must be a valid number.")

    if not number.is_finite():
        raise ValueError(f"{field_name} must be a finite number.")

    return money(number)


def _as_integer(value: object, field_name: str, minimum: int = 0) -> int:
    number = _as_decimal(value, field_name)

    if number != number.to_integral_value():
        raise ValueError(f"{field_name} must be a whole number.")

    result = int(number)

    if result < minimum:
        raise ValueError(f"{field_name} must be at least {minimum}.")

    return result


def _as_date(value: object, field_name: str) -> datetime:
    if _is_missing(value) or str(value).strip() == "":
        raise ValueError(f"{field_name} is required.")

    parsed = pd.to_datetime(value, errors="coerce")

    if pd.isna(parsed):
        raise ValueError(f"{field_name} is not a valid date.")

    return parsed.to_pydatetime().replace(tzinfo=None)


def read_uploaded_file(uploaded_file) -> pd.DataFrame:
    """Read CSV or XLSX uploads without saving them to disk."""

    suffix = Path(uploaded_file.name).suffix.casefold()

    uploaded_file.seek(0)

    if suffix == ".csv":
        try:
            frame = pd.read_csv(uploaded_file, encoding="utf-8-sig")
        except UnicodeDecodeError:
            uploaded_file.seek(0)
            frame = pd.read_csv(uploaded_file, encoding="latin-1")

    elif suffix == ".xlsx":
        frame = pd.read_excel(uploaded_file, engine="openpyxl")

    else:
        raise ValueError("Only CSV and XLSX files are supported.")

    if frame.empty:
        raise ValueError("The uploaded file has no data rows.")

    if len(frame.columns) == 0:
        raise ValueError("The uploaded file does not contain column headers.")

    frame.columns = [str(column).strip() for column in frame.columns]

    if len(set(frame.columns)) != len(frame.columns):
        raise ValueError("The uploaded file contains duplicate column names.")

    return frame


def suggest_column_mapping(
    dataset_type: str,
    columns: list[str],
) -> dict[str, str | None]:

    config = IMPORT_FIELDS[dataset_type]

    normalised = {
        _normalise_column(column): column
        for column in columns
    }

    mapping = {}

    for field in config["required"] + config["optional"]:
        selected = None

        for alias in config["aliases"].get(field, []):
            selected = normalised.get(_normalise_column(alias))

            if selected:
                break

        mapping[field] = selected

    return mapping


def _existing_product_maps(db):
    products = db.query(Product).filter_by(
        business_id=access.require(),
        is_active=True,
    ).all()

    by_sku = {
        product.sku.strip().casefold(): product
        for product in products
    }

    return by_sku


def validate_import_rows(
    db,
    dataset_type: str,
    source_frame: pd.DataFrame,
    mapping: dict[str, str | None],
):
    """Validate imported rows and return valid records and errors."""
    access.require("operate")

    config = IMPORT_FIELDS[dataset_type]

    missing_fields = [
        field
        for field in config["required"]
        if not mapping.get(field)
    ]

    if missing_fields:
        labels = ", ".join(
            config["labels"][field]
            for field in missing_fields
        )

        return [], [{
            "Row": "—",
            "Problem": f"Map the required columns: {labels}.",
        }]

    product_by_sku = {}
    existing_expense_keys = set()

    if dataset_type == "Sales":
        product_by_sku = _existing_product_maps(db)

    elif dataset_type == "Products":
        existing_skus = db.query(Product.sku).filter_by(
            business_id=access.require()
        ).all()

        product_by_sku = {
            row[0].strip().casefold()
            for row in existing_skus
        }

    elif dataset_type == "Expenses":
        existing_expenses = db.query(Expense).filter_by(
            business_id=access.require()
        ).all()

        existing_expense_keys = {
            (
                item.description.strip().casefold(),
                item.category.strip().casefold(),
                Decimal(item.amount).quantize(Decimal("0.01")),
                item.expense_date,
            )
            for item in existing_expenses
        }

    valid_records = []
    errors = []
    seen_keys = set()

    for index, row in source_frame.iterrows():

        row_number = int(index) + 2

        values = {
            field: row.get(column) if column else None
            for field, column in mapping.items()
        }

        try:

            # PRODUCTS

            if dataset_type == "Products":

                sku = _as_text(values.get("sku"))
                name = _as_text(values.get("name"))

                if not sku:
                    raise ValueError("SKU / Product Code is required.")

                if not name:
                    raise ValueError("Product Name is required.")

                cost_price = _as_decimal(
                    values.get("cost_price"),
                    "Cost Price",
                )

                selling_price = _as_decimal(
                    values.get("selling_price"),
                    "Selling Price",
                )

                stock_value = values.get("stock_quantity")

                if _is_missing(stock_value) or _as_text(stock_value) == "":
                    stock_quantity = 0
                else:
                    stock_quantity = _as_integer(
                        stock_value,
                        "Opening Stock Quantity",
                    )

                threshold_value = values.get("low_stock_threshold")

                if _is_missing(threshold_value) or _as_text(threshold_value) == "":
                    threshold = 5
                else:
                    threshold = _as_integer(
                        threshold_value,
                        "Low-Stock Threshold",
                    )

                if cost_price < 0 or selling_price < 0:
                    raise ValueError("Prices cannot be negative.")

                key = sku.casefold()

                if key in seen_keys:
                    raise ValueError(
                        f"Duplicate SKU '{sku}' in this file."
                    )

                if key in product_by_sku:
                    raise ValueError(
                        f"SKU '{sku}' already exists for this business."
                    )

                seen_keys.add(key)

                valid_records.append({
                    "row_number": row_number,
                    "sku": sku,
                    "name": name,
                    "category": _as_text(
                        values.get("category")
                    ) or "Uncategorised",
                    "cost_price": cost_price,
                    "selling_price": selling_price,
                    "stock_quantity": stock_quantity,
                    "low_stock_threshold": threshold,
                })

            # EXPENSES

            elif dataset_type == "Expenses":

                description = _as_text(
                    values.get("description")
                )

                category = _as_text(
                    values.get("category")
                )

                if not description or not category:
                    raise ValueError(
                        "Description and Category are required."
                    )

                amount = _as_decimal(
                    values.get("amount"),
                    "Amount",
                )

                expense_datetime = _as_date(
                    values.get("expense_date"),
                    "Expense Date",
                )

                if amount <= 0:
                    raise ValueError(
                        "Amount must be greater than zero."
                    )

                expense_date = expense_datetime.date()

                key = (
                    description.casefold(),
                    category.casefold(),
                    amount,
                    expense_date,
                )

                if key in seen_keys:
                    raise ValueError(
                        "Duplicate expense row in this file."
                    )

                if key in existing_expense_keys:
                    raise ValueError(
                        "An identical expense already exists for this business."
                    )

                seen_keys.add(key)

                valid_records.append({
                    "row_number": row_number,
                    "description": description,
                    "category": category,
                    "amount": amount,
                    "expense_date": expense_date,
                })

            # SALES

            else:

                sku = _as_text(values.get("sku"))

                if not sku:
                    raise ValueError("SKU / Product Code is required.")

                product = product_by_sku.get(sku.casefold())

                if product is None:
                    raise ValueError(
                        f"SKU '{sku}' was not found among this business's active products."
                    )

                sale_date = _as_date(
                    values.get("sale_date"),
                    "Sale Date",
                )

                quantity = _as_integer(
                    values.get("quantity"),
                    "Quantity",
                    minimum=1,
                )

                unit_price_value = values.get("unit_price")
                cost_price_value = values.get("cost_price")
                vat_rate_value = values.get("vat_rate")

                if _is_missing(unit_price_value) or _as_text(unit_price_value) == "":
                    unit_price = Decimal(
                        product.selling_price
                    ).quantize(Decimal("0.01"))
                else:
                    unit_price = _as_decimal(
                        unit_price_value,
                        "Unit Selling Price",
                    )

                if _is_missing(cost_price_value) or _as_text(cost_price_value) == "":
                    cost_price = Decimal(
                        product.cost_price
                    ).quantize(Decimal("0.01"))
                else:
                    cost_price = _as_decimal(
                        cost_price_value,
                        "Unit Cost Price",
                    )

                if _is_missing(vat_rate_value) or _as_text(vat_rate_value) == "":
                    vat_rate = Decimal("0.00")
                else:
                    vat_rate = _as_decimal(
                        vat_rate_value,
                        "VAT Rate",
                    )

                if unit_price < 0 or cost_price < 0:
                    raise ValueError(
                        "Unit prices and costs cannot be negative."
                    )

                if vat_rate < 0 or vat_rate > 100:
                    raise ValueError(
                        "VAT Rate must be between 0 and 100."
                    )

                invoice_reference = (
                    _as_text(values.get("invoice_reference")) or None
                )

                duplicate_key = (
                    sale_date,
                    invoice_reference.casefold() if invoice_reference else "",
                    sku.casefold(),
                    quantity,
                    unit_price,
                    vat_rate,
                )

                if duplicate_key in seen_keys:
                    raise ValueError(
                        "Duplicate sales line in this file."
                    )

                seen_keys.add(duplicate_key)

                valid_records.append({
                    "row_number": row_number,
                    "sale_date": sale_date,
                    "sku": sku,
                    "product_id": product.id,
                    "quantity": quantity,
                    "unit_price": unit_price,
                    "cost_price": cost_price,
                    "vat_rate": vat_rate,
                    "invoice_reference": invoice_reference,
                })

        except (ValueError, TypeError, InvalidOperation) as exc:

            errors.append({
                "Row": row_number,
                "Problem": str(exc),
            })

    return valid_records, errors


def save_import_records(
    db,
    dataset_type: str,
    records: list[dict],
    source_name: str,
) -> int:
    """Save a validated import batch in one transaction."""
    access.require("operate")

    business = db.query(Business).filter_by(
        id=access.require()
    ).first()

    if business is None:
        raise ValueError(
            "Business unavailable. "
            "Run database initialization first."
        )

    imported_count = 0

    try:

        # PRODUCTS

        if dataset_type == "Products":

            for record in records:

                product = Product(
                    business_id=access.require(),
                    sku=record["sku"],
                    name=record["name"],
                    category=record["category"],
                    cost_price=record["cost_price"],
                    selling_price=record["selling_price"],
                    stock_quantity=0,
                    low_stock_threshold=record["low_stock_threshold"],
                    is_active=True,
                )

                db.add(product)
                db.flush()

                if record["stock_quantity"]:
                    post_stock(
                        db, access.require(), product, "Import", record["stock_quantity"],
                        unit_cost=product.cost_price,
                        notes=f"Opening stock imported from {source_name}",
                    )

                imported_count += 1

        # EXPENSES

        elif dataset_type == "Expenses":

            for record in records:

                db.add(Expense(
                    business_id=access.require(),
                    description=record["description"],
                    category=record["category"],
                    amount=record["amount"],
                    expense_date=record["expense_date"],
                ))

                imported_count += 1

        # SALES

        else:

            # Recheck ownership at save time, even for previously validated rows.
            owned = {pid for (pid,) in db.query(Product.id).filter_by(
                business_id=access.require(), is_active=True
            )}
            if any(row["product_id"] not in owned for row in records):
                raise ValueError("Invalid product for this business.")
            grouped = defaultdict(list)

            for record in records:

                if record["invoice_reference"]:

                    group_key = (
                        record["sale_date"],
                        record["invoice_reference"].casefold(),
                    )

                else:

                    # Without invoice number, each row becomes its own sale.
                    group_key = (
                        record["sale_date"],
                        f"row-{record['row_number']}",
                    )

                grouped[group_key].append(record)

            for sale_lines in grouped.values():

                subtotal = sum(
                    (
                        line["unit_price"] * line["quantity"]
                        for line in sale_lines
                    ),
                    Decimal("0.00"),
                )

                vat_amount = sum(
                    line_vat_amount(line["unit_price"] * line["quantity"], line["vat_rate"])
                    for line in sale_lines
                )

                sale = Sale(
                    business_id=access.require(),
                    sale_date=sale_lines[0]["sale_date"],
                    subtotal=subtotal,
                    vat_amount=vat_amount,
                    total=subtotal + vat_amount,
                )

                db.add(sale)
                db.flush()

                for line in sale_lines:

                    line_subtotal = (
                        line["unit_price"] * line["quantity"]
                    )

                    line_vat = line_vat_amount(line_subtotal, line["vat_rate"])

                    db.add(SaleItem(
                        sale_id=sale.id,
                        product_id=line["product_id"],
                        quantity=line["quantity"],
                        unit_price=line["unit_price"],
                        cost_price=line["cost_price"],
                        vat_rate=line["vat_rate"],
                        subtotal=line_subtotal,
                        vat_amount=line_vat,
                        total=line_subtotal + line_vat,
                    ))

                    imported_count += 1

        db.commit()

        return imported_count

    except Exception:

        db.rollback()
        raise


def build_export_dataframes(db, dataset_type: str) -> pd.DataFrame:
    access.require("operate")

    # PRODUCTS

    if dataset_type == "Products":

        products = db.query(Product).filter_by(
            business_id=access.require()
        ).order_by(Product.id).all()

        return pd.DataFrame([{
            "Product ID": p.id,
            "SKU": p.sku,
            "Product Name": p.name,
            "Category": p.category,
            "Cost Price": float(p.cost_price),
            "Selling Price": float(p.selling_price),
            "Stock Quantity": p.stock_quantity,
            "Low Stock Threshold": p.low_stock_threshold,
            "Active": p.is_active,
        } for p in products])

    # SALES

    if dataset_type == "Sales":

        sales = history_records(db, access.require(), "Sales").order_by(None).order_by(
            Sale.sale_date, Sale.id
        ).all()

        rows = []

        for sale in sales:

            for item in sale.items:

                rows.append({
                    "Sale ID": sale.id,
                    "Sale Date": sale.sale_date,
                    "SKU": item.product.sku,
                    "Product Name": item.product.name,
                    "Quantity": item.quantity,
                    "Unit Price": float(item.unit_price),
                    "Unit Cost": float(item.cost_price),
                    "COGS": item.cogs,
                    "VAT Rate": float(item.vat_rate),
                    "Subtotal": float(item.subtotal),
                    "VAT Amount": float(item.vat_amount),
                    "Total": float(item.total),
                })

        return pd.DataFrame(rows)

    # EXPENSES

    if dataset_type == "Expenses":

        expenses = db.query(Expense).filter_by(
            business_id=access.require()
        ).order_by(Expense.expense_date, Expense.id).all()

        return pd.DataFrame([{
            "Expense ID": e.id,
            "Description": e.description,
            "Category": e.category,
            "Amount": float(e.amount),
            "Expense Date": e.expense_date,
        } for e in expenses])

    # STOCK MOVEMENTS

    movements = history_records(db, access.require(), "Movements").order_by(None).order_by(
        StockMovement.created_at,
        StockMovement.id
    ).all()

    return pd.DataFrame([{
        "Movement ID": m.id,
        "Date": m.created_at,
        "SKU": m.product.sku,
        "Product Name": m.product.name,
        "Movement Type": m.movement_type,
        "Quantity Change": m.quantity_change,
        "Quantity After": m.quantity_after,
        "Notes": m.notes,
    } for m in movements])


def _mapping_controls(
    dataset_type: str,
    columns: list[str],
) -> dict[str, str | None]:

    config = IMPORT_FIELDS[dataset_type]

    suggestions = suggest_column_mapping(
        dataset_type,
        columns,
    )

    mapping = {}

    st.markdown(
        "**Match your spreadsheet columns to the platform fields.**"
    )

    st.caption(
        "We automatically detect common column names. "
        "Check every match before importing."
    )

    fields = config["required"] + config["optional"]

    for start in range(0, len(fields), 2):

        left, right = st.columns(2)

        for column, field in zip(
            (left, right),
            fields[start:start + 2],
        ):

            options = ["— Not mapped —"] + columns

            suggested = suggestions.get(field)

            default_index = (
                options.index(suggested)
                if suggested in options
                else 0
            )

            selected = column.selectbox(
                config["labels"][field],
                options,
                index=default_index,
                key=f"import_map_{dataset_type}_{field}",
            )

            mapping[field] = (
                None
                if selected == "— Not mapped —"
                else selected
            )

    return mapping


def _show_import_tab(sq=False):

    st.subheader("Zgjidhni të dhënat dhe skedarin" if sq else "Choose a dataset and file")

    dataset_type = st.selectbox(
        "Lloji i të dhënave" if sq else "Type of data",
        list(IMPORT_FIELDS.keys()),
    )

    uploaded_file = st.file_uploader(
        "Zgjidhni skedarin CSV ose Excel (.xlsx)" if sq else "Choose a CSV or Excel (.xlsx) file",
        type=["csv", "xlsx"],
        key="business_data_upload",
        help=(
            "The first row must contain column headers. "
            "Your file is processed in memory and is not saved "
            "to the project folder."
        ),
    )

    if uploaded_file is None:

        st.info(
            "Ngarkoni një skedar për të parë dhe lidhur kolonat." if sq else
            "Upload a CSV or XLSX file to preview it "
            "and match its columns."
        )

        return

    try:

        source_frame = read_uploaded_file(uploaded_file)

    except Exception as exc:

        st.error(f"Could not read this file: {exc}")
        return

    st.caption(
        f"File: {uploaded_file.name} · "
        f"{len(source_frame):,} data rows · "
        f"{len(source_frame.columns)} columns"
    )

    st.markdown("**File preview**")

    st.dataframe(
        source_frame.head(10),
        width="stretch",
        hide_index=True,
    )

    mapping = _mapping_controls(
        dataset_type,
        list(source_frame.columns),
    )

    with SessionLocal() as db:

        valid_records, errors = validate_import_rows(
            db,
            dataset_type,
            source_frame,
            mapping,
        )

        st.divider()
        st.subheader("Validation results")

        metric1, metric2, metric3 = st.columns(3)

        metric1.metric(
            "Rows in file",
            len(source_frame),
        )

        metric2.metric(
            "Ready to import",
            len(valid_records),
        )

        metric3.metric(
            "Rejected rows",
            len(errors),
        )

        if errors:

            st.warning(
                "Some rows need attention. "
                "Rejected rows will not be imported."
            )

            st.dataframe(
                pd.DataFrame(errors),
                width="stretch",
                hide_index=True,
            )

        elif valid_records:

            st.success("All rows passed validation.")

        if dataset_type == "Sales":

            st.info(
                "Imported sales are treated as historical records: "
                "they do not reduce current stock. "
                "The current database schema does not store an "
                "external invoice reference, so duplicate detection "
                "cannot reliably identify invoices imported earlier."
            )

        elif dataset_type == "Products":

            st.info(
                "Opening stock quantities will be added to inventory "
                "and recorded in Stock Movement History."
            )

        allow_partial = False

        if errors and valid_records:

            allow_partial = st.checkbox(
                "Import valid rows and skip rejected rows",
                value=False,
                key="allow_partial_import",
            )

        ready_to_import = (
            bool(valid_records)
            and (not errors or allow_partial)
        )

        if st.button(
            f"Import {len(valid_records):,} valid "
            f"{dataset_type.lower()} rows",
            type="primary",
            disabled=not ready_to_import,
            key="run_business_import",
        ):

            try:

                count = save_import_records(
                    db,
                    dataset_type,
                    valid_records,
                    uploaded_file.name,
                )

                ui.confirmed(f"Rreshta të importuar · {count:,}" if sq else
                             f"Imported {count:,} {dataset_type.lower()} records.")

            except Exception as exc:

                st.error(
                    f"Import failed. No partial changes were saved: {exc}"
                )


def _show_export_tab(sq=False):

    st.subheader("Shkarkoni të dhënat" if sq else "Download business records")

    dataset_type = st.selectbox(
        "Zgjidhni të dhënat për eksport" if sq else "Choose records to export",
        [
            "Products",
            "Sales",
            "Expenses",
            "Stock Movements",
        ],
        key="export_dataset_type",
    )

    with SessionLocal() as db:

        try:

            export_frame = build_export_dataframes(
                db,
                dataset_type,
            )

        except Exception as exc:

            st.error(f"Could not prepare export: {exc}")
            return

    if export_frame.empty:

        st.info(
            f"There are no {dataset_type.lower()} "
            "records to export yet."
        )

        return

    st.caption(
        f"{len(export_frame):,} rows available for export."
    )

    st.dataframe(
        export_frame.head(20),
        width="stretch",
        hide_index=True,
    )

    safe_name = dataset_type.lower().replace(" ", "_")

    export_frame = export_frame.map(_csv_value)
    csv_bytes = export_frame.to_csv(
        index=False
    ).encode("utf-8-sig")

    excel_buffer = BytesIO()

    with pd.ExcelWriter(
        excel_buffer,
        engine="openpyxl",
    ) as writer:

        export_frame.to_excel(
            writer,
            index=False,
            sheet_name=dataset_type[:31],
        )

    excel_bytes = excel_buffer.getvalue()

    col1, col2 = st.columns(2)

    with col1:
        download("Download CSV", csv_bytes, f"{safe_name}_export.csv")
    with col2:
        download("Download Excel", excel_bytes, f"{safe_name}_export.xlsx")


def show_data_import(preferences=None):
    access.require("operate")

    sq = (preferences or {}).get("language") == "Albanian"
    ui.heading("Importi dhe eksporti" if sq else "Import & export",
               "Kontrolloni tabelën para importimit ose shkarkoni të dhënat e biznesit." if sq else
               "Check a spreadsheet before importing it or download your business records.")
    import_tab, export_tab = st.tabs([
        ":material/upload: " + ("Importo" if sq else "Import data"),
        ":material/download: " + ("Eksporto" if sq else "Export data"),
    ])

    with import_tab:
        _show_import_tab(sq)

    with export_tab:
        _show_export_tab(sq)
