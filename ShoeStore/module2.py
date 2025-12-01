from __future__ import annotations
from datetime import date
from typing import Optional, List, Dict, Any
from sqlalchemy.orm import Session
from sqlalchemy import or_
import bcrypt

from db import SessionLocal
from models import (
    User, Product, Order, OrderItem, PickupPoint, Supplier, Manufacturer, Category
)


# --- Аутентификация (учитываем, что пароли в вашей БД сейчас в открытом виде) ---
def verify_password(stored: str, provided: str) -> bool:
    """
    Проверяет пароль: сначала пробует bcrypt (если stored выглядит как bcrypt hash),
    иначе делает простое сравнение (fallback для вашей вставки, где пароли в явном виде).
    """
    if stored.startswith("$2b$") or stored.startswith("$2a$"):
        try:
            return bcrypt.checkpw(provided.encode('utf-8'), stored.encode('utf-8'))
        except Exception:
            return False
    # fallback: plain comparison (unsafe). Рекомендуется заменить на хэширование.
    return stored == provided


def authenticate_user(email: str, password: str) -> Optional[User]:
    db: Session = SessionLocal()
    try:
        user = db.query(User).filter(User.email == email).one_or_none()
        if not user:
            return None
        if verify_password(user.password, password):
            return user
        return None
    finally:
        db.close()


def hash_passwords_migration():
    """Миграция для хэширования паролей"""
    db: Session = SessionLocal()
    try:
        users = db.query(User).all()
        for user in users:
            if not user.password.startswith("$2b$"):
                hashed = bcrypt.hashpw(user.password.encode('utf-8'), bcrypt.gensalt())
                user.password = hashed.decode('utf-8')
        db.commit()
        print(f"Хэшировано паролей: {len(users)}")
    except Exception as e:
        db.rollback()
        print(f"Ошибка при хэшировании паролей: {e}")
    finally:
        db.close()


# --- Просмотр и фильтрация товаров ---
def list_products(search: Optional[str] = None,
                  category_id: Optional[int] = None,
                  manufacturer_id: Optional[int] = None,
                  supplier_id: Optional[int] = None,
                  sort_by: Optional[str] = None,
                  limit: int = 100) -> List[Product]:
    db: Session = SessionLocal()
    try:
        q = db.query(Product)
        if search:
            like = f"%{search}%"
            q = q.filter((Product.name.ilike(like)) | (Product.sku.ilike(like)))
        if category_id:
            q = q.filter(Product.category_id == category_id)
        if manufacturer_id:
            q = q.filter(Product.manufacturer_id == manufacturer_id)
        if supplier_id:
            q = q.filter(Product.supplier_id == supplier_id)
        if sort_by == "price_asc":
            q = q.order_by(Product.price.asc())
        elif sort_by == "price_desc":
            q = q.order_by(Product.price.desc())
        else:
            q = q.order_by(Product.product_id.desc())
        return q.limit(limit).all()
    finally:
        db.close()


def get_product(product_id: int) -> Optional[Product]:
    db: Session = SessionLocal()
    try:
        return db.query(Product).get(product_id)
    finally:
        db.close()


# --- Заказы ---
def create_order(user_id: int, items: List[Dict[str, Any]], pickup_id: Optional[int] = None,
                 pickup_code: Optional[str] = None, order_date: Optional[date] = None) -> Order:
    """
    items: [{product_id: int, quantity: int, price: Decimal}, ...]
    При создании заказа автоматически уменьшает stock_quantity у Products.
    Выполняется транзакционно.
    """
    db: Session = SessionLocal()
    try:
        if order_date is None:
            order_date = date.today()
        order = Order(user_id=user_id, order_date=order_date, pickup_id=pickup_id, pickup_code=pickup_code,
                      status='Новый')
        db.add(order)
        db.flush()  # получить order_id

        total = 0
        for it in items:
            pid = int(it['product_id'])
            qty = int(it['quantity'])
            price = it.get('price')
            prod = db.query(Product).get(pid)
            if not prod:
                raise ValueError(f"Product {pid} not found")
            # Проверка остатков (если stock_quantity поле присутствует)
            if prod.stock_quantity is not None:
                if prod.stock_quantity < qty:
                    raise ValueError(f"Недостаточно товара {prod.name} (id={pid}) на складе")
                prod.stock_quantity -= qty
                db.add(prod)
            # цена: берем из аргумента или из каталога
            item_price = price if price is not None else float(prod.price)
            total += float(item_price) * qty
            order_item = OrderItem(order_id=order.order_id, product_id=pid, quantity=qty, price=item_price)
            db.add(order_item)

        order_total_field = getattr(Order, 'total', None)
        # Если у вас нет поля total в Orders, можно игнорировать присвоение.
        try:
            order.total = total  # if column exists
        except Exception:
            pass

        db.commit()
        db.refresh(order)
        return order
    except:
        db.rollback()
        raise
    finally:
        db.close()


def list_orders_for_user(user_id: int) -> List[Order]:
    db: Session = SessionLocal()
    try:
        return db.query(Order).filter(Order.user_id == user_id).order_by(Order.order_date.desc()).all()
    finally:
        db.close()


def get_order(order_id: int) -> Optional[Order]:
    db: Session = SessionLocal()
    try:
        return db.query(Order).get(order_id)
    finally:
        db.close()


# --- НОВЫЕ ФУНКЦИИ ДЛЯ УПРАВЛЕНИЯ ЗАКАЗАМИ ---
def get_orders_with_details(search: Optional[str] = None,
                            user_id: Optional[int] = None,
                            status: Optional[str] = None,
                            limit: int = 100) -> List[Dict[str, Any]]:
    """
    Получает список заказов с деталями:
    - Информация о пользователе
    - Адрес пункта выдачи
    - Статус и даты
    """
    db: Session = SessionLocal()
    try:
        query = db.query(
            Order.order_id,
            Order.pickup_code,
            Order.status,
            Order.order_date,
            Order.delivery_date,
            User.full_name.label("client_name"),
            User.email,
            PickupPoint.street_address,
            PickupPoint.city,
            PickupPoint.postal_code,
            Order.user_id
        ).join(User, Order.user_id == User.user_id) \
            .outerjoin(PickupPoint, Order.pickup_id == PickupPoint.pickup_id)

        if search:
            search_term = f"%{search}%"
            query = query.filter(
                or_(
                    Order.pickup_code.ilike(search_term),
                    User.full_name.ilike(search_term),
                    User.email.ilike(search_term)
                )
            )

        if user_id:
            query = query.filter(Order.user_id == user_id)

        if status:
            query = query.filter(Order.status == status)

        query = query.order_by(Order.order_date.desc())

        orders = query.limit(limit).all()

        # Преобразуем в словари
        result = []
        for order in orders:
            address = ""
            if order.street_address:
                address_parts = []
                if order.postal_code:
                    address_parts.append(order.postal_code)
                if order.city:
                    address_parts.append(order.city)
                if order.street_address:
                    address_parts.append(order.street_address)
                address = ", ".join(address_parts)

            result.append({
                'order_id': order.order_id,
                'pickup_code': order.pickup_code or f"ORD-{order.order_id:06d}",
                'status': order.status,
                'order_date': order.order_date,
                'delivery_date': order.delivery_date,
                'client_name': order.client_name,
                'client_email': order.email,
                'address': address,
                'user_id': order.user_id
            })

        return result
    finally:
        db.close()


def get_order_details(order_id: int) -> Optional[Dict[str, Any]]:
    """Получает детальную информацию о заказе"""
    db: Session = SessionLocal()
    try:
        order = db.query(Order).get(order_id)
        if not order:
            return None

        # Получаем пункт выдачи
        pickup_address = ""
        if order.pickup_point:
            parts = []
            if order.pickup_point.postal_code:
                parts.append(order.pickup_point.postal_code)
            if order.pickup_point.city:
                parts.append(order.pickup_point.city)
            if order.pickup_point.street_address:
                parts.append(order.pickup_point.street_address)
            pickup_address = ", ".join(parts)

        # Получаем пользователя
        user = db.query(User).get(order.user_id)

        # Получаем товары в заказе
        items = db.query(OrderItem).filter(OrderItem.order_id == order_id).all()

        return {
            'order_id': order.order_id,
            'pickup_code': order.pickup_code or f"ORD-{order.order_id:06d}",
            'status': order.status,
            'order_date': order.order_date,
            'delivery_date': order.delivery_date,
            'pickup_id': order.pickup_id,
            'pickup_address': pickup_address,
            'user_id': order.user_id,
            'user_name': user.full_name if user else "",
            'user_email': user.email if user else "",
            'items': [
                {
                    'product_id': item.product_id,
                    'product_name': item.product.name if item.product else "",
                    'quantity': item.quantity,
                    'price': float(item.price) if item.price else 0.0
                }
                for item in items
            ]
        }
    finally:
        db.close()


def update_order(order_id: int, data: Dict[str, Any]) -> bool:
    """Обновляет существующий заказ"""
    db: Session = SessionLocal()
    try:
        order = db.query(Order).get(order_id)
        if not order:
            return False

        # Обновляем поля
        if 'status' in data:
            order.status = data['status']
        if 'pickup_id' in data:
            order.pickup_id = data['pickup_id']
        if 'pickup_code' in data:
            order.pickup_code = data['pickup_code']
        if 'order_date' in data:
            order.order_date = data['order_date']
        if 'delivery_date' in data:
            order.delivery_date = data['delivery_date']

        db.commit()
        return True
    except Exception:
        db.rollback()
        return False
    finally:
        db.close()


def delete_order(order_id: int) -> bool:
    """Удаляет заказ и его позиции"""
    db: Session = SessionLocal()
    try:
        order = db.query(Order).get(order_id)
        if not order:
            return False

        # Удаляем все позиции заказа
        db.query(OrderItem).filter(OrderItem.order_id == order_id).delete()

        # Удаляем заказ
        db.delete(order)
        db.commit()
        return True
    except Exception:
        db.rollback()
        return False
    finally:
        db.close()


def create_simple_order(user_id: int, status: str = 'Новый', pickup_id: Optional[int] = None,
                        pickup_code: Optional[str] = None, order_date: Optional[date] = None,
                        delivery_date: Optional[date] = None) -> Optional[Order]:
    """Создает простой заказ без товаров (для GUI)"""
    db: Session = SessionLocal()
    try:
        if order_date is None:
            order_date = date.today()

        order = Order(
            user_id=user_id,
            status=status,
            pickup_id=pickup_id,
            pickup_code=pickup_code,
            order_date=order_date,
            delivery_date=delivery_date
        )

        db.add(order)
        db.commit()
        db.refresh(order)
        return order
    except Exception:
        db.rollback()
        return None
    finally:
        db.close()


# --- Управление остатками / редактирование товара (для администратора) ---
def update_stock(product_id: int, delta: int) -> None:
    db: Session = SessionLocal()
    try:
        prod = db.query(Product).get(product_id)
        if not prod:
            raise ValueError("Product not found")
        prod.stock_quantity = (prod.stock_quantity or 0) + delta
        if prod.stock_quantity < 0:
            raise ValueError("Resulting stock would be negative")
        db.add(prod)
        db.commit()
    finally:
        db.close()


def add_product(data: Dict[str, Any]) -> Product:
    """
    data: словарь с полями таблицы Products (sku, name, price, supplier_id, ...)
    """
    db: Session = SessionLocal()
    try:
        prod = Product(**data)
        db.add(prod)
        db.commit()
        db.refresh(prod)
        return prod
    finally:
        db.close()


def delete_product(product_id: int) -> None:
    db: Session = SessionLocal()
    try:
        prod = db.query(Product).get(product_id)
        if prod:
            db.delete(prod)
            db.commit()
    finally:
        db.close()