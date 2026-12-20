import json

from modules.inventory_costing import money
from database.models import BusinessSettings


BUSINESS_ID = 1

DEFAULT_SETTINGS = {
    "language": "English",
    "industry": "Retail",
    "currency": "EUR",
    "currency_symbol": "€",
    "default_vat_rate": 18,
    "date_format": "DD/MM/YYYY",
    "low_stock_default": 5,
    "costing_method": "FIFO"
}

CURRENCIES = {
    "EUR": {"name": "Euro", "symbol": "€"},
    "USD": {"name": "US Dollar", "symbol": "$"},
    "GBP": {"name": "British Pound", "symbol": "£"},
    "CHF": {"name": "Swiss Franc", "symbol": "CHF"},
    "ALL": {"name": "Albanian Lek", "symbol": "L"},
    "RSD": {"name": "Serbian Dinar", "symbol": "дин"}
}


TRANSLATIONS = {
    "English": {
        "dashboard": "Business Overview",
        "dashboard_caption": "A live overview of sales, inventory and financial performance.",
        "advanced": "Advanced Analytics",
        "settings": "Business Settings",
        "save": "Save Settings",
        "period": "Reporting Period",
        "revenue": "Net Revenue",
        "transactions": "Transactions",
        "units_sold": "Units Sold",
        "average_sale": "Average Sale",
        "cogs": "Cost of Goods Sold",
        "gross_profit": "Gross Profit",
        "expenses": "Expenses",
        "operating_result": "Operating Result",
        "vat": "VAT Collected",
        "inventory_value": "Inventory Value",
        "no_data": "No business data is available yet.",
        "demo": "Demo Dataset",
        "load_demo": "Load Demo Dataset",
        "demo_description": "Generate 12 months of sample products, purchases, sales and expenses."
    },
    "Albanian": {
        "dashboard": "Pasqyra e Biznesit",
        "dashboard_caption": "Pasqyrë e shitjeve, inventarit dhe performancës financiare.",
        "advanced": "Analitika e Avancuar",
        "settings": "Cilësimet e Biznesit",
        "save": "Ruaj Cilësimet",
        "period": "Periudha e Raportimit",
        "revenue": "Të Ardhurat Neto",
        "transactions": "Transaksionet",
        "units_sold": "Njësi të Shitura",
        "average_sale": "Shitja Mesatare",
        "cogs": "Kostoja e Mallrave të Shitura",
        "gross_profit": "Fitimi Bruto",
        "expenses": "Shpenzimet",
        "operating_result": "Rezultati Operativ",
        "vat": "TVSH e Arkëtuar",
        "inventory_value": "Vlera e Inventarit",
        "no_data": "Ende nuk ka të dhëna të biznesit.",
        "demo": "Të Dhënat Demo",
        "load_demo": "Ngarko të Dhënat Demo",
        "demo_description": "Gjenero 12 muaj produkte, blerje, shitje dhe shpenzime shembull."
    }
}


def get_preferences(db, business_id=BUSINESS_ID):

    row = db.query(BusinessSettings).filter_by(
        business_id=business_id
    ).first()

    if row is None:
        row = BusinessSettings(
            business_id=business_id,
            settings_json=json.dumps(DEFAULT_SETTINGS),
            demo_data_loaded=False
        )

        db.add(row)
        db.flush()

    try:
        saved = json.loads(row.settings_json or "{}")
    except (TypeError, json.JSONDecodeError):
        saved = {}

    preferences = DEFAULT_SETTINGS.copy()
    preferences.update(saved)

    return preferences


def save_preferences(db, preferences, business_id=BUSINESS_ID):

    row = db.query(BusinessSettings).filter_by(
        business_id=business_id
    ).first()

    if row is None:
        row = BusinessSettings(
            business_id=business_id,
            settings_json="{}",
            demo_data_loaded=False
        )
        db.add(row)

    row.settings_json = json.dumps(preferences)


def tr(key, language="English"):

    language_data = TRANSLATIONS.get(
        language,
        TRANSLATIONS["English"]
    )

    return language_data.get(
        key,
        TRANSLATIONS["English"].get(key, key)
    )


def format_money(value, preferences):

    symbol = preferences.get("currency_symbol", "€")

    return f"{symbol}{money(value):,.2f}"