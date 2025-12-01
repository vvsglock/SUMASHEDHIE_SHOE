# project/models.py
# ORM-модели (SQLAlchemy) соответствуют вашей схеме.
# Импортируйте Base и создавайте/используйте сессии через project.db.SessionLocal

from sqlalchemy import (
    Column, Integer, String, Text, DECIMAL, Date, Enum, ForeignKey
)
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()

class User(Base):
    __tablename__ = "Users"
    user_id = Column(Integer, primary_key=True, autoincrement=True)
    role = Column(Enum('admin','manager','client', name="user_roles"), nullable=False)
    full_name = Column(String(255), nullable=False)
    email = Column(String(255), nullable=False, unique=True)
    password = Column(String(255), nullable=False)

    orders = relationship("Order", back_populates="user")

class Supplier(Base):
    __tablename__ = "Suppliers"
    supplier_id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=False)

    products = relationship("Product", back_populates="supplier")

class Manufacturer(Base):
    __tablename__ = "Manufacturers"
    manufacturer_id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=False)

    products = relationship("Product", back_populates="manufacturer")

class Category(Base):
    __tablename__ = "Categories"
    category_id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=False)

    products = relationship("Product", back_populates="category")

class PickupPoint(Base):
    __tablename__ = "Pickup_Points"
    pickup_id = Column(Integer, primary_key=True, autoincrement=True)
    postal_code = Column(String(20))
    city = Column(String(100))
    street_address = Column(String(255))

    orders = relationship("Order", back_populates="pickup_point")

class Product(Base):
    __tablename__ = "Products"
    product_id = Column(Integer, primary_key=True, autoincrement=True)
    sku = Column(String(50), unique=True, nullable=False)
    name = Column(String(255), nullable=False)
    unit = Column(String(20))
    price = Column(DECIMAL(10,2), nullable=False)
    supplier_id = Column(Integer, ForeignKey("Suppliers.supplier_id"))
    manufacturer_id = Column(Integer, ForeignKey("Manufacturers.manufacturer_id"))
    category_id = Column(Integer, ForeignKey("Categories.category_id"))
    discount = Column(DECIMAL(5,2))
    stock_quantity = Column(Integer)
    description = Column(Text)
    photo = Column(String(255))

    supplier = relationship("Supplier", back_populates="products")
    manufacturer = relationship("Manufacturer", back_populates="products")
    category = relationship("Category", back_populates="products")
    order_items = relationship("OrderItem", back_populates="product")

class Order(Base):
    __tablename__ = "Orders"
    order_id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("Users.user_id"), nullable=False)
    order_date = Column(Date)
    delivery_date = Column(Date)
    pickup_id = Column(Integer, ForeignKey("Pickup_Points.pickup_id"))
    pickup_code = Column(String(50))
    status = Column(Enum('Новый','Завершен', name="order_status"), default='Новый')

    user = relationship("User", back_populates="orders")
    pickup_point = relationship("PickupPoint", back_populates="orders")
    items = relationship("OrderItem", back_populates="order", cascade="all, delete-orphan")

class OrderItem(Base):
    __tablename__ = "Order_Items"
    order_item_id = Column(Integer, primary_key=True, autoincrement=True)
    order_id = Column(Integer, ForeignKey("Orders.order_id"), nullable=False)
    product_id = Column(Integer, ForeignKey("Products.product_id"), nullable=False)
    quantity = Column(Integer, nullable=False)
    price = Column(DECIMAL(10,2), nullable=False)

    order = relationship("Order", back_populates="items")
    product = relationship("Product", back_populates="order_items")