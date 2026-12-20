
from datetime import datetime, date
from sqlalchemy import Text

from sqlalchemy import (
    Column,
    Integer,
    String,
    Boolean,
    DateTime,
    Date,
    ForeignKey,
    Numeric,
    UniqueConstraint,
)

from sqlalchemy.orm import declarative_base, relationship


Base = declarative_base()


class Business(Base):
    __tablename__ = "Businesses"

    id = Column(Integer, primary_key=True)
    name = Column(String(150), nullable=False)

    products = relationship("Product", back_populates="business")
    sales = relationship("Sale", back_populates="business")
    expenses = relationship("Expense", back_populates="business")


class Product(Base):
    __tablename__ = "Products"

    __table_args__ = (
        UniqueConstraint(
            "business_id",
            "sku",
            name="UQ_Product_Business_SKU"
        ),
    )

    id = Column(Integer, primary_key=True)
    business_id = Column(
        Integer,
        ForeignKey("Businesses.id"),
        nullable=False
    )

    sku = Column(String(50), nullable=False)
    name = Column(String(150), nullable=False)
    category = Column(String(100))
    cost_price = Column(Numeric(12, 2), nullable=False)
    selling_price = Column(Numeric(12, 2), nullable=False)
    stock_quantity = Column(Integer, default=0, nullable=False)
    low_stock_threshold = Column(Integer, default=5, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)

    business = relationship("Business", back_populates="products")


class Sale(Base):
    __tablename__ = "Sales"

    id = Column(Integer, primary_key=True)
    business_id = Column(
        Integer,
        ForeignKey("Businesses.id"),
        nullable=False
    )

    sale_date = Column(DateTime, default=datetime.now, nullable=False)
    subtotal = Column(Numeric(12, 2), nullable=False)
    vat_amount = Column(Numeric(12, 2), nullable=False)
    total = Column(Numeric(12, 2), nullable=False)

    business = relationship("Business", back_populates="sales")
    items = relationship(
        "SaleItem",
        back_populates="sale",
        cascade="all, delete-orphan"
    )


class SaleItem(Base):
    __tablename__ = "SaleItems"

    id = Column(Integer, primary_key=True)
    sale_id = Column(
        Integer,
        ForeignKey("Sales.id"),
        nullable=False
    )
    product_id = Column(
        Integer,
        ForeignKey("Products.id"),
        nullable=False
    )

    quantity = Column(Integer, nullable=False)
    unit_price = Column(Numeric(12, 2), nullable=False)

    # Rounded unit cost retained for display and older clients.
    cost_price = Column(Numeric(12, 2), nullable=False)

    # NULL for historical/imported rows without an inventory consumption total.
    line_cost = Column(Numeric(22, 2), nullable=True)

    @property
    def cogs(self):
        if self.line_cost is not None:
            return self.line_cost
        return self.cost_price * self.quantity

    vat_rate = Column(Numeric(5, 2), nullable=False)
    subtotal = Column(Numeric(12, 2), nullable=False)
    vat_amount = Column(Numeric(12, 2), nullable=False)
    total = Column(Numeric(12, 2), nullable=False)

    sale = relationship("Sale", back_populates="items")
    product = relationship("Product")


class StockMovement(Base):
    __tablename__ = "StockMovements"

    id = Column(Integer, primary_key=True)
    business_id = Column(
        Integer,
        ForeignKey("Businesses.id"),
        nullable=False
    )
    product_id = Column(
        Integer,
        ForeignKey("Products.id"),
        nullable=False
    )

    movement_type = Column(String(30), nullable=False)
    quantity_change = Column(Integer, nullable=False)
    quantity_after = Column(Integer, nullable=False)
    notes = Column(String(250))
    created_at = Column(DateTime, default=datetime.now, nullable=False)

    product = relationship("Product")


class Expense(Base):
    __tablename__ = "Expenses"

    id = Column(Integer, primary_key=True)
    business_id = Column(
        Integer,
        ForeignKey("Businesses.id"),
        nullable=False
    )

    description = Column(String(200), nullable=False)
    category = Column(String(100), nullable=False)
    amount = Column(Numeric(12, 2), nullable=False)
    expense_date = Column(Date, default=date.today, nullable=False)

    business = relationship("Business", back_populates="expenses")


# ---------------------------------------------------------
# NEW: PURCHASES AND SUPPLIERS
# ---------------------------------------------------------

class Purchase(Base):
    __tablename__ = "Purchases"

    id = Column(Integer, primary_key=True)
    business_id = Column(
        Integer,
        ForeignKey("Businesses.id"),
        nullable=False
    )

    supplier_name = Column(String(150), nullable=False)
    purchase_date = Column(DateTime, default=datetime.now, nullable=False)
    total_cost = Column(Numeric(12, 2), nullable=False)
    notes = Column(String(250))

    items = relationship(
        "PurchaseItem",
        back_populates="purchase",
        cascade="all, delete-orphan"
    )


class PurchaseItem(Base):
    __tablename__ = "PurchaseItems"

    id = Column(Integer, primary_key=True)
    purchase_id = Column(
        Integer,
        ForeignKey("Purchases.id"),
        nullable=False
    )
    product_id = Column(
        Integer,
        ForeignKey("Products.id"),
        nullable=False
    )

    quantity = Column(Integer, nullable=False)
    unit_cost = Column(Numeric(12, 4), nullable=False)
    total_cost = Column(Numeric(12, 2), nullable=False)

    purchase = relationship("Purchase", back_populates="items")
    product = relationship("Product")


# ---------------------------------------------------------
# NEW: INVENTORY COST LAYERS
# ---------------------------------------------------------

class InventoryCostLayer(Base):
    __tablename__ = "InventoryCostLayers"

    id = Column(Integer, primary_key=True)
    business_id = Column(
        Integer,
        ForeignKey("Businesses.id"),
        nullable=False
    )
    product_id = Column(
        Integer,
        ForeignKey("Products.id"),
        nullable=False
    )

    received_at = Column(DateTime, default=datetime.now, nullable=False)
    quantity_received = Column(Numeric(14, 4), nullable=False)
    quantity_remaining = Column(Numeric(14, 4), nullable=False)
    # Weighted allocations carry cents independently of four-place quantities.
    remaining_value = Column(Numeric(22, 2), nullable=True)
    unit_cost = Column(Numeric(12, 4), nullable=False)

    source_type = Column(String(30), nullable=False, default="Opening")
    source_id = Column(Integer, nullable=True)


# ---------------------------------------------------------
# NEW: INVENTORY SETTINGS
# ---------------------------------------------------------

class InventorySettings(Base):
    __tablename__ = "InventorySettings"

    id = Column(Integer, primary_key=True)
    business_id = Column(
        Integer,
        ForeignKey("Businesses.id"),
        nullable=False,
        unique=True
    )

    costing_method = Column(
        String(20),
        nullable=False,
        default="FIFO"
    )
class BusinessSettings(Base):
    __tablename__ = "BusinessSettings"

    id = Column(Integer, primary_key=True)

    business_id = Column(
        Integer,
        ForeignKey("Businesses.id"),
        nullable=False,
        unique=True
    )

    settings_json = Column(
        Text,
        nullable=False,
        default="{}"
    )

    demo_data_loaded = Column(
        Boolean,
        nullable=False,
        default=False
    )