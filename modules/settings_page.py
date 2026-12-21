from database import access
from modules import ui
import streamlit as st

from database.connection import SessionLocal
from database.models import (
    Business,
    BusinessSettings,
    InventorySettings
)

from modules.app_settings import (
    CURRENCIES,
    get_preferences,
    save_preferences
)

from modules.demo_data import load_demo_dataset


def show_settings(preferences=None):
    access.require("admin")

    with SessionLocal() as db:

        business = db.query(Business).filter_by(
            id=access.require()
        ).first()

        if business is None:

            st.error(
                "Business unavailable. "
                "Initialize the database first."
            )

            return

        if preferences is None:
            preferences = get_preferences(db, access.require())

        language = preferences["language"]

        albanian = language == "Albanian"

        ui.heading("Cilësimet e biznesit" if albanian else "Business settings",
                   "Menaxhoni preferencat dhe qasjen e ekipit." if albanian else
                   "Manage business preferences and team access.")

        st.header(
            "Informacionet e Biznesit"
            if albanian
            else "Business Information"
        )

        with st.form("business_settings_form"):

            company, sector = st.columns(2)
            business_name = company.text_input(
                "Emri i Biznesit" if albanian else "Business Name",
                value=business.name
            )

            industries = [
                "Retail",
                "Wholesale",
                "Telecommunications",
                "Digital Services / Subscriptions",
                "Manufacturing",
                "Other"
            ]

            current_industry = preferences.get(
                "industry",
                "Retail"
            )

            industry_index = (
                industries.index(current_industry)
                if current_industry in industries
                else 0
            )

            industry = sector.selectbox(
                "Industria" if albanian else "Industry",
                industries,
                index=industry_index
            )

            st.divider()

            st.header(
                "Preferencat e Aplikacionit"
                if albanian
                else "Application Preferences"
            )

            language_options = ["English", "Albanian"]

            locale, currency_field, dates = st.columns(3)
            language = locale.selectbox(
                "Gjuha / Language",
                language_options,
                index=language_options.index(
                    preferences.get("language", "English")
                )
            )

            currency_codes = list(CURRENCIES.keys())

            currency = currency_field.selectbox(
                "Monedha" if albanian else "Currency",
                currency_codes,
                index=currency_codes.index(
                    preferences.get("currency", "EUR")
                ),
                format_func=lambda code: (
                    f"{code} - {CURRENCIES[code]['name']} "
                    f"({CURRENCIES[code]['symbol']})"
                )
            )

            date_formats = [
                "DD/MM/YYYY",
                "MM/DD/YYYY",
                "YYYY-MM-DD"
            ]

            date_format = dates.selectbox(
                "Formati i datës" if albanian else "Date Format",
                date_formats,
                index=date_formats.index(
                    preferences.get("date_format", "DD/MM/YYYY")
                )
            )

            st.divider()

            st.header(
                "Cilësimet Financiare"
                if albanian
                else "Financial Settings"
            )

            vat_rates = [0, 8, 18]

            default_vat = int(
                preferences.get("default_vat_rate", 18)
            )

            vat_rate = st.selectbox(
                "Norma e paracaktuar e TVSH-së" if albanian else "Default VAT Rate",
                vat_rates,
                index=vat_rates.index(
                    default_vat if default_vat in vat_rates else 18
                ),
                format_func=lambda value: f"{value}%"
            )

            st.divider()

            st.header(
                "Cilësimet e Inventarit"
                if albanian
                else "Inventory Settings"
            )

            costing_methods = [
                "FIFO",
                "LIFO",
                "Weighted Average"
            ]

            current_method = preferences.get(
                "costing_method",
                "FIFO"
            )

            method, threshold = st.columns(2)
            costing_method = method.selectbox(
                "Metoda e kostos së inventarit" if albanian else "Inventory Costing Method",
                costing_methods,
                index=costing_methods.index(
                    current_method
                    if current_method in costing_methods
                    else "FIFO"
                )
            )

            low_stock_default = threshold.number_input(
                "Pragu i paracaktuar i stokut të ulët" if albanian else "Default Low-Stock Threshold",
                min_value=0,
                max_value=100000,
                value=int(
                    preferences.get("low_stock_default", 5)
                ),
                step=1
            )

            submitted = st.form_submit_button(
                "Ruaj Cilësimet" if albanian else "Save Settings",
                type="primary",
                width="stretch"
            )

            if submitted:

                if not business_name.strip():

                    st.error(
                        "Emri i biznesit nuk mund të jetë bosh." if albanian else "Business name cannot be empty."
                    )

                else:

                    try:

                        business.name = business_name.strip()

                        new_preferences = {
                            **preferences,
                            "language": language,
                            "industry": industry,
                            "currency": currency,
                            "currency_symbol": CURRENCIES[currency]["symbol"],
                            "default_vat_rate": int(vat_rate),
                            "date_format": date_format,
                            "low_stock_default": int(low_stock_default),
                            "costing_method": costing_method
                        }

                        save_preferences(
                            db,
                            new_preferences,
                            access.require()
                        )

                        inventory_settings = db.query(
                            InventorySettings
                        ).filter_by(
                            business_id=access.require()
                        ).first()

                        if inventory_settings is None:

                            inventory_settings = InventorySettings(
                                business_id=access.require(),
                                costing_method=costing_method
                            )

                            db.add(inventory_settings)

                        else:

                            inventory_settings.costing_method = (
                                costing_method
                            )

                        db.commit()

                        ui.confirmed(
                            "Cilësimet u ruajtën." if albanian else "Settings saved successfully."
                        )

                    except Exception as error:

                        db.rollback()

                        st.error(
                            f"Could not save settings: {error}"
                        )

        st.divider()

        # -------------------------------------------------
        # DEMO DATASET
        # -------------------------------------------------

        with st.expander(
            "Të dhënat demo"
            if albanian
            else "Demo Dataset"
        ):

            st.write(
                "Gjenero të dhëna shembull për demonstrim."
                if albanian
                else
                "Generate realistic sample business activity for testing "
                "and demonstrations."
            )

            st.info(
                "Shembulli përfshin 12 muaj të dhëna fiktive për shitjet, blerjet, inventarin dhe shpenzimet." if albanian else
                "The dataset contains 12 months of sample activity, "
                "including products, purchases, sales, VAT, stock movements "
                "and expenses. It uses fictional business records."
            )

            demo_row = db.query(BusinessSettings).filter_by(
                business_id=access.require()
            ).first()

            if demo_row and demo_row.demo_data_loaded:

                st.success(
                    "Të dhënat demo janë ngarkuar tashmë." if albanian else "The demo dataset has already been loaded."
                )

            else:

                st.warning(
                    "Të dhënat demo mund të ngarkohen vetëm në një biznes bosh." if albanian else
                    "The demo loader only works when this business has no "
                    "existing products, sales, purchases or expenses. "
                    "It will not delete or overwrite existing records."
                )

                if st.button(
                    "Ngarko të dhënat demo" if albanian else "Load Demo Dataset",
                    type="primary",
                    width="stretch"
                ):

                    try:

                        result = load_demo_dataset(
                            db,
                            access.require()
                        )

                        st.success(
                            "Demo dataset loaded successfully!"
                        )

                        col1, col2, col3, col4 = st.columns(4)

                        col1.metric(
                            "Products",
                            result["products"]
                        )

                        col2.metric(
                            "Purchases",
                            result["purchases"]
                        )

                        col3.metric(
                            "Sales",
                            result["sales"]
                        )

                        col4.metric(
                            "Expenses",
                            result["expenses"]
                        )

                        st.info(
                            "Open the Dashboard and Advanced Analytics "
                            "pages to explore the generated data."
                        )

                        st.rerun()

                    except Exception as error:

                        db.rollback()

                        st.error(
                            f"Demo dataset could not be loaded: {error}"
                        )

        st.divider()

        st.subheader(
            "About This Platform"
        )

        st.write(
            "Business Analytics Platform — Sales, Inventory, "
            "Purchases and Financial Analytics."
        )

        st.caption(
            "Current version: Development"
        )
