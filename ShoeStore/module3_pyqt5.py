# GUI для "ООО 'Обувь'".
#
# Полностью рабочая версия с реалтайм поиском/фильтрацией/сортировкой,
# добавлением/редактированием/удалением товаров (только для администратора),
# обработкой изображений и отображением заглушки picture.png при отсутствии.
#
# Требования:
# pip install PyQt5 sqlalchemy pymysql pillow
#
from __future__ import annotations
import os
import shutil
from decimal import Decimal, InvalidOperation
from typing import Optional, Tuple
from pathlib import Path
from datetime import datetime

from PyQt5 import QtWidgets, QtGui, QtCore
from PyQt5.QtCore import Qt, QSize
from PyQt5.QtGui import QFont, QPixmap, QColor, QPainter, QPen
from PyQt5.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QTableWidget, QTableWidgetItem, QHeaderView, QDialog,
    QMessageBox, QComboBox, QSpinBox, QFileDialog, QTextEdit, QSizePolicy,
    QFormLayout, QCalendarWidget, QStatusBar, QFrame
)

from sqlalchemy import or_, text
from db import SessionLocal
from models import Product, Supplier, Manufacturer, Category, User, Order, PickupPoint, OrderItem

# Optional Pillow for resizing images
try:
    from PIL import Image
except Exception:
    Image = None

# Paths
RESOURCES_DIR = os.path.join(os.path.dirname(__file__), "resources")
os.makedirs(RESOURCES_DIR, exist_ok=True)
DEFAULT_PICTURE = os.path.join(RESOURCES_DIR, "picture.png")
APP_ICON_ICO = os.path.join(RESOURCES_DIR, "app_icon.ico")
APP_ICON_PNG = os.path.join(RESOURCES_DIR, "app_icon.png")
LOGO_PNG = os.path.join(RESOURCES_DIR, "logo.png")

# UI constants - ЦВЕТОВАЯ СХЕМА ПО ЗАДАНИЮ
APP_FONT = QFont("Times New Roman", 10)
COLOR_MAIN_BG = "#FFFFFF"  # Основной фон - белый
COLOR_SECONDARY_BG = "#7FFF00"  # Дополнительный фон - ярко-зеленый
COLOR_ACCENT = "#00FA9A"  # Акцентный цвет - мятный
COLOR_DISCOUNT_HIGH = "#2E8B57"  # Скидка >15% - темно-зеленый
COLOR_OUT_OF_STOCK = "#ADD8E6"  # Нет в наличии - светло-голубой
COLOR_BORDER = "#CCCCCC"  # Цвет границ
COLOR_TEXT = "#000000"  # Цвет текста
COLOR_BUTTON_TEXT = "#000000"  # Цвет текста кнопок
COLOR_TABLE_HEADER = "#F0F0F0"  # Цвет заголовков таблиц
COLOR_TABLE_ROW_EVEN = "#F9F9F9"  # Цвет четных строк таблиц
COLOR_TABLE_ROW_ODD = "#FFFFFF"  # Цвет нечетных строк таблиц

# Debugging option for image path checks
DEBUG_IMAGES = False


# -------------------------
# Helper: relations fetch
# -------------------------
def _get_product_relations(product_id: int) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """Возвращает (category_name, manufacturer_name, supplier_name) для товара."""
    db = SessionLocal()
    try:
        q = db.query(
            Product,
            Category.name.label("category_name"),
            Manufacturer.name.label("manufacturer_name"),
            Supplier.name.label("supplier_name")
        ).outerjoin(
            Category, Product.category_id == Category.category_id
        ).outerjoin(
            Manufacturer, Product.manufacturer_id == Manufacturer.manufacturer_id
        ).outerjoin(
            Supplier, Product.supplier_id == Supplier.supplier_id
        ).filter(
            Product.product_id == product_id
        ).first()
        if not q:
            return (None, None, None)
        _, cat, man, sup = q[0], q.category_name, q.manufacturer_name, q.supplier_name
        return (cat, man, sup)
    finally:
        db.close()


# -------------------------
# Image helpers
# -------------------------
def _find_image_path(photo_value: Optional[str]) -> Optional[str]:
    try:
        pv = str(photo_value).strip() if photo_value else ""
    except Exception:
        pv = ""
    if pv:
        if os.path.isabs(pv) and os.path.exists(pv):
            if DEBUG_IMAGES: print("[img] using absolute:", pv)
            return pv
        cand = os.path.join(RESOURCES_DIR, pv)
        if os.path.exists(cand):
            if DEBUG_IMAGES: print("[img] using resources:", cand)
            return cand
    if os.path.exists(DEFAULT_PICTURE):
        if DEBUG_IMAGES: print("[img] fallback default:", DEFAULT_PICTURE)
        return DEFAULT_PICTURE
    if DEBUG_IMAGES: print("[img] no image file found")
    return None


def _make_placeholder_pixmap(size=(160, 160), text="Фото") -> QPixmap:
    w, h = size
    pix = QPixmap(w, h)
    pix.fill(Qt.white)
    painter = QPainter(pix)
    try:
        pen = QPen(QColor("#000000"))
        pen.setWidth(2)
        painter.setPen(pen)
        margin = 6
        painter.drawRect(margin, margin, w - margin * 2 - 1, h - margin * 2 - 1)
        font = QFont("Times New Roman", max(10, w // 12))
        painter.setFont(font)
        fm = painter.fontMetrics()
        lines = text.splitlines()
        total_h = sum(fm.height() for _ in lines)
        y = (h - total_h) // 2 + fm.ascent()
        for line in lines:
            tw = fm.horizontalAdvance(line)
            x = (w - tw) // 2
            painter.drawText(x, y, line)
            y += fm.height()
    finally:
        painter.end()
    return pix


def _load_pixmap_for_display(photo_value: Optional[str], size=(64, 64)) -> QPixmap:
    path = _find_image_path(photo_value)
    if path:
        pix = QPixmap(path)
        if not pix.isNull():
            return pix.scaled(size[0], size[1], Qt.KeepAspectRatio, Qt.SmoothTransformation)
    # fallback default
    if os.path.exists(DEFAULT_PICTURE):
        pix2 = QPixmap(DEFAULT_PICTURE)
        if not pix2.isNull():
            return pix2.scaled(size[0], size[1], Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return _make_placeholder_pixmap(size=size)


def _save_and_resize_image(src_path: str, dest_name: str, max_size=(300, 200)) -> str:
    """
    Save and resize image into RESOURCES_DIR with dest_name.
    Returns relative filename (dest_name). Overwrites existing dest_name.
    Uses Pillow if available; otherwise QPixmap fallback.
    """
    dest_path = os.path.join(RESOURCES_DIR, dest_name)
    # Use Pillow if present
    if Image is not None:
        try:
            im = Image.open(src_path)
            im.thumbnail((max_size[0], max_size[1]), Image.LANCZOS)
            if im.mode in ("RGBA", "P"):
                im = im.convert("RGB")
            im.save(dest_path)
            return dest_name
        except Exception:
            shutil.copy2(src_path, dest_path)
            return dest_name
    else:
        pix = QPixmap(src_path)
        if not pix.isNull():
            scaled = pix.scaled(max_size[0], max_size[1], Qt.KeepAspectRatio, Qt.SmoothTransformation)
            scaled.save(dest_path)
            return dest_name
        shutil.copy2(src_path, dest_path)
        return dest_name


# -------------------------
# Product editor dialog (Add / Edit) - С ЦВЕТОВОЙ СХЕМОЙ
# -------------------------
class ProductEditorDialog(QDialog):
    def __init__(self, parent: QWidget, product: Optional[Product] = None):
        super().__init__(parent)
        self.parent = parent
        self.product = product
        self.setModal(True)
        self.setWindowTitle("Редактирование товара" if product else "Добавление товара")
        self.setFont(APP_FONT)
        self.photo_filename: Optional[str] = None
        self.photo_temp_path: Optional[str] = None

        # Применяем цветовую схему
        self.setStyleSheet(f"""
            QDialog {{
                background-color: {COLOR_MAIN_BG};
                color: {COLOR_TEXT};
            }}
            QLabel {{
                color: {COLOR_TEXT};
            }}
            QLineEdit, QTextEdit, QComboBox, QSpinBox {{
                background-color: {COLOR_MAIN_BG};
                color: {COLOR_TEXT};
                border: 1px solid {COLOR_BORDER};
                border-radius: 3px;
                padding: 3px;
            }}
            QPushButton {{
                background-color: {COLOR_ACCENT};
                color: {COLOR_BUTTON_TEXT};
                border: 1px solid {COLOR_BORDER};
                border-radius: 4px;
                padding: 5px 10px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: {COLOR_SECONDARY_BG};
            }}
            QPushButton:pressed {{
                background-color: {COLOR_DISCOUNT_HIGH};
                color: white;
            }}
        """)

        self._setup_ui()
        self.setFixedSize(520, 660)
        if self.product:
            self._load_from_product()
        else:
            self.lbl_id.hide()
            self.lbl_id_label.hide()

    def _setup_ui(self):
        layout = QVBoxLayout()
        form = QFormLayout()

        self.lbl_id_label = QLabel("ID:")
        self.lbl_id = QLabel("")  # read-only label
        form.addRow(self.lbl_id_label, self.lbl_id)

        self.edit_sku = QLineEdit()
        form.addRow("Артикул (SKU):", self.edit_sku)

        self.edit_name = QLineEdit()
        form.addRow("Наименование:", self.edit_name)

        self.cb_category = QComboBox()
        form.addRow("Категория:", self.cb_category)

        self.edit_description = QTextEdit()
        self.edit_description.setMaximumHeight(80)
        form.addRow("Описание:", self.edit_description)

        self.cb_manufacturer = QComboBox()
        form.addRow("Производитель:", self.cb_manufacturer)

        self.cb_supplier = QComboBox()
        form.addRow("Поставщик:", self.cb_supplier)

        self.edit_price = QLineEdit()
        self.edit_price.setPlaceholderText("0.00")
        form.addRow("Цена:", self.edit_price)

        self.edit_unit = QLineEdit()
        form.addRow("Единица измерения:", self.edit_unit)

        self.spin_stock = QSpinBox()
        self.spin_stock.setRange(0, 10_000_000)
        form.addRow("Количество на складе:", self.spin_stock)

        self.edit_discount = QLineEdit()
        self.edit_discount.setPlaceholderText("0")
        form.addRow("Действующая скидка (%):", self.edit_discount)

        # photo controls
        h_photo = QHBoxLayout()
        self.photo_preview = QLabel()
        self.photo_preview.setFixedSize(240, 160)
        self.photo_preview.setStyleSheet(f"border:1px solid {COLOR_BORDER}; background:white;")
        h_photo.addWidget(self.photo_preview)
        right_v = QVBoxLayout()
        self.lbl_photo_name = QLabel("Фото: не выбрано")
        btn_choose = QPushButton("Выбрать / Заменить фото")
        btn_choose.clicked.connect(self.select_photo)
        right_v.addWidget(self.lbl_photo_name)
        right_v.addWidget(btn_choose)
        right_v.addStretch()
        h_photo.addLayout(right_v)
        form.addRow("Фото товара:", h_photo)

        layout.addLayout(form)

        # action buttons
        btn_h = QHBoxLayout()
        self.btn_save = QPushButton("Сохранить")
        self.btn_save.clicked.connect(self.save)
        btn_h.addWidget(self.btn_save)

        if self.product:
            self.btn_delete = QPushButton("Удалить товар")
            self.btn_delete.clicked.connect(self.delete)
            btn_h.addWidget(self.btn_delete)

        btn_cancel = QPushButton("Отмена")
        btn_cancel.clicked.connect(self.reject)
        btn_h.addWidget(btn_cancel)
        layout.addLayout(btn_h)

        self.setLayout(layout)

        # fill lookups
        self._load_lookups()

        if not self.product:
            self.lbl_id.setText(str(self._get_next_product_id()))
        else:
            self.lbl_id.setText(str(self.product.product_id))

    def _load_lookups(self):
        db = SessionLocal()
        try:
            self.cb_category.clear();
            self.cb_category.addItem("", -1)
            for c in db.query(Category).order_by(Category.name).all():
                self.cb_category.addItem(c.name, c.category_id)
            self.cb_manufacturer.clear();
            self.cb_manufacturer.addItem("", -1)
            for m in db.query(Manufacturer).order_by(Manufacturer.name).all():
                self.cb_manufacturer.addItem(m.name, m.manufacturer_id)
            self.cb_supplier.clear();
            self.cb_supplier.addItem("", -1)
            for s in db.query(Supplier).order_by(Supplier.name).all():
                self.cb_supplier.addItem(s.name, s.supplier_id)
        finally:
            db.close()

    def _load_from_product(self):
        p = self.product
        self.lbl_id.setText(str(p.product_id))
        self.edit_sku.setText(p.sku or "")
        self.edit_sku.setReadOnly(True)
        self.edit_name.setText(p.name or "")
        if p.category_id:
            idx = self.cb_category.findData(p.category_id)
            if idx >= 0: self.cb_category.setCurrentIndex(idx)
        self.edit_description.setPlainText(p.description or "")
        if p.manufacturer_id:
            idx = self.cb_manufacturer.findData(p.manufacturer_id)
            if idx >= 0: self.cb_manufacturer.setCurrentIndex(idx)
        if p.supplier_id:
            idx = self.cb_supplier.findData(p.supplier_id)
            if idx >= 0: self.cb_supplier.setCurrentIndex(idx)
        self.edit_price.setText(f"{float(p.price):.2f}" if p.price is not None else "")
        self.edit_unit.setText(p.unit or "")
        self.spin_stock.setValue(p.stock_quantity or 0)
        self.edit_discount.setText(f"{float(p.discount) if p.discount is not None else 0}")
        if p.photo:
            self.photo_filename = p.photo
            self.lbl_photo_name.setText(p.photo)
            pix = _load_pixmap_for_display(p.photo, size=(240, 160))
            if pix: self.photo_preview.setPixmap(pix)
        else:
            self.photo_filename = None
            self.lbl_photo_name.setText("Фото: не выбрано")
            self.photo_preview.setPixmap(_make_placeholder_pixmap(size=(240, 160)))

    def _get_next_product_id(self) -> int:
        db = SessionLocal()
        try:
            r = db.execute(text("SELECT COALESCE(MAX(product_id),0) FROM Products")).scalar()
            return int(r) + 1
        finally:
            db.close()

    def select_photo(self):
        path, _ = QFileDialog.getOpenFileName(self, "Выбрать фото", "", "Images (*.png *.jpg *.jpeg *.bmp)")
        if not path:
            return
        src = Path(path)
        base = src.stem
        ext = src.suffix or ".jpg"
        i = 0
        while True:
            candidate = f"{base}{f'_{i}' if i > 0 else ''}{ext}"
            if not os.path.exists(os.path.join(RESOURCES_DIR, candidate)):
                break
            i += 1
        try:
            saved_name = _save_and_resize_image(str(src), candidate, max_size=(300, 200))
        except Exception as e:
            QMessageBox.critical(self, "Ошибка", f"Не удалось сохранить изображение: {e}")
            return
        self.photo_filename = saved_name
        self.photo_temp_path = os.path.join(RESOURCES_DIR, saved_name)
        self.lbl_photo_name.setText(saved_name)
        pix = _load_pixmap_for_display(saved_name, size=(240, 160))
        if pix:
            self.photo_preview.setPixmap(pix)

    def save(self):
        sku = self.edit_sku.text().strip()
        if not sku:
            QMessageBox.warning(self, "Валидация", "SKU обязателен");
            return
        name = self.edit_name.text().strip()
        if not name:
            QMessageBox.warning(self, "Валидация", "Наименование обязательно");
            return
        try:
            price = Decimal(self.edit_price.text() or "0")
        except (InvalidOperation, ValueError):
            QMessageBox.warning(self, "Валидация", "Неверный формат цены");
            return
        if price < 0:
            QMessageBox.warning(self, "Валидация", "Цена не может быть отрицательной");
            return
        try:
            discount = Decimal(self.edit_discount.text() or "0")
        except (InvalidOperation, ValueError):
            QMessageBox.warning(self, "Валидация", "Неверный формат скидки");
            return
        if discount < 0:
            QMessageBox.warning(self, "Валидация", "Скидка не может быть отрицательной");
            return
        stock = int(self.spin_stock.value())
        if stock < 0:
            QMessageBox.warning(self, "Валидация", "Количество не может быть отрицательным");
            return

        category_id = self.cb_category.currentData() if self.cb_category.currentData() != -1 else None
        manu_id = self.cb_manufacturer.currentData() if self.cb_manufacturer.currentData() != -1 else None
        sup_id = self.cb_supplier.currentData() if self.cb_supplier.currentData() != -1 else None
        unit = self.edit_unit.text().strip() or None
        description = self.edit_description.toPlainText().strip() or None
        photo_to_save = self.photo_filename

        db = SessionLocal()
        try:
            if not self.product:
                exists = db.query(Product).filter(Product.sku == sku).first()
                if exists:
                    QMessageBox.warning(self, "Валидация", "SKU уже существует");
                    return

            if self.product:
                p = db.query(Product).get(self.product.product_id)
                if not p:
                    QMessageBox.critical(self, "Ошибка", "Объект не найден");
                    return
                old_photo = p.photo
                if photo_to_save and old_photo and old_photo != photo_to_save:
                    old_path = os.path.join(RESOURCES_DIR, old_photo)
                    if os.path.exists(old_path) and os.path.abspath(old_path) != os.path.abspath(DEFAULT_PICTURE):
                        try:
                            os.remove(old_path)
                        except Exception:
                            pass
                p.sku = sku
                p.name = name
                p.category_id = category_id
                p.description = description
                p.manufacturer_id = manu_id
                p.supplier_id = sup_id
                p.price = float(price)
                p.unit = unit
                p.stock_quantity = stock
                p.discount = float(discount)
                p.photo = photo_to_save
                db.add(p)
            else:
                p = Product(
                    sku=sku,
                    name=name,
                    unit=unit,
                    price=float(price),
                    supplier_id=sup_id,
                    manufacturer_id=manu_id,
                    category_id=category_id,
                    discount=float(discount),
                    stock_quantity=stock,
                    description=description,
                    photo=photo_to_save
                )
                db.add(p)
            db.commit()
            QMessageBox.information(self, "Готово", "Сохранено")
            self.accept()
        except Exception as e:
            db.rollback()
            QMessageBox.critical(self, "Ошибка", f"Ошибка при сохранении: {e}")
        finally:
            db.close()

    def delete(self):
        if not self.product:
            return
        if QMessageBox.question(self, "Подтвердите", "Удалить товар?") != QMessageBox.Yes:
            return
        db = SessionLocal()
        try:
            cnt = db.execute(text("SELECT COUNT(*) FROM Order_Items WHERE product_id = :pid"),
                             {"pid": self.product.product_id}).scalar()
            if cnt and int(cnt) > 0:
                QMessageBox.warning(self, "Нельзя удалить", "Товар присутствует в заказах и не может быть удалён");
                return
            p = db.query(Product).get(self.product.product_id)
            if not p:
                QMessageBox.critical(self, "Ошибка", "Объект не найден");
                return
            if p.photo:
                path = os.path.join(RESOURCES_DIR, p.photo)
                if os.path.exists(path) and os.path.abspath(path) != os.path.abspath(DEFAULT_PICTURE):
                    try:
                        os.remove(path)
                    except Exception:
                        pass
            db.delete(p)
            db.commit()
            QMessageBox.information(self, "Готово", "Товар удалён")
            self.accept()
        except Exception as e:
            db.rollback()
            QMessageBox.critical(self, "Ошибка", f"Ошибка при удалении: {e}")
        finally:
            db.close()


# -------------------------
# Read-only product detail (three-panel)
# -------------------------
def _make_placeholder_small(size=(160, 160), text="Фото") -> QPixmap:
    return _make_placeholder_pixmap(size=size, text=text)


def show_product_detail(parent: QWidget, product: Product):
    dlg = QDialog(parent)
    dlg.setWindowTitle(f"Товар: {getattr(product, 'name', '')}")
    dlg.setModal(True)
    dlg.setMinimumWidth(820)
    dlg.setMinimumHeight(240)

    # Применяем цветовую схему
    dlg.setStyleSheet(f"""
        QDialog {{
            background-color: {COLOR_MAIN_BG};
            color: {COLOR_TEXT};
        }}
        QLabel {{
            color: {COLOR_TEXT};
        }}
        QTextEdit {{
            background-color: {COLOR_MAIN_BG};
            color: {COLOR_TEXT};
            border: 1px solid {COLOR_BORDER};
        }}
    """)

    FONT_FAMILY = "Times New Roman"
    title_font = QFont(FONT_FAMILY, 11, QFont.Bold)
    normal_font = QFont(FONT_FAMILY, 10)
    small_font = QFont(FONT_FAMILY, 9)

    outer = QHBoxLayout()
    outer.setContentsMargins(6, 6, 6, 6)
    outer.setSpacing(8)

    photo_widget = QLabel()
    photo_widget.setAlignment(Qt.AlignCenter)
    photo_widget.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
    photo_widget.setFixedWidth(180)
    photo_widget.setStyleSheet(f"border:2px solid black; background:white;")
    pix = _load_pixmap_for_display(getattr(product, "photo", None), size=(160, 160))
    if pix and not pix.isNull():
        photo_widget.setPixmap(pix)
    else:
        photo_widget.setPixmap(_make_placeholder_small(size=(160, 160)))
    outer.addWidget(photo_widget)

    center = QWidget()
    center.setStyleSheet(f"border:2px solid black; background:white;")
    c_layout = QVBoxLayout()
    c_layout.setContentsMargins(8, 8, 8, 8)
    c_layout.setSpacing(6)

    try:
        category = product.category.name if getattr(product, "category", None) else ""
    except Exception:
        category = getattr(product, "category", "") or ""
    c_layout.addWidget(QLabel(f"<b>{category} | {getattr(product, 'name', '')}</b>"))
    c_layout.addWidget(QLabel("<b>Описание товара:</b>"))
    desc = QTextEdit();
    desc.setReadOnly(True);
    desc.setPlainText(product.description or "");
    desc.setMaximumHeight(80)
    c_layout.addWidget(desc)

    def mk(label, value):
        lbl = QLabel(f"<b>{label}</b> {value}");
        lbl.setWordWrap(True);
        return lbl

    c_layout.addWidget(mk("Производитель:",
                          getattr(product.manufacturer, "name", "") if getattr(product, "manufacturer", None) else ""))
    c_layout.addWidget(
        mk("Поставщик:", getattr(product.supplier, "name", "") if getattr(product, "supplier", None) else ""))
    c_layout.addWidget(mk("Цена:", f"{float(product.price):.2f}" if product.price is not None else ""))
    c_layout.addWidget(mk("Единица измерения:", product.unit or ""))
    c_layout.addWidget(mk("Количество на складе:", str(product.stock_quantity or 0)))
    center.setLayout(c_layout)
    outer.addWidget(center, stretch=1)

    disc_widget = QWidget()
    disc_widget.setFixedWidth(120)
    disc_widget.setStyleSheet(f"border:2px solid black; background:white;")
    disc_layout = QVBoxLayout()
    disc_layout.setContentsMargins(6, 6, 6, 6)
    disc_layout.setAlignment(Qt.AlignCenter)
    disc_layout.addWidget(QLabel("Действующая\nскидка"))
    discount_val = getattr(product, "discount", 0) or 0
    try:
        disc_text = f"{float(discount_val):.0f}%"
    except Exception:
        disc_text = str(discount_val)
    lbl_disc_value = QLabel(disc_text);
    lbl_disc_value.setFont(QFont("Times New Roman", 18, QFont.Bold));
    lbl_disc_value.setAlignment(Qt.AlignCenter)
    disc_layout.addWidget(lbl_disc_value)
    disc_widget.setLayout(disc_layout)
    outer.addWidget(disc_widget)

    dlg.setLayout(outer)
    dlg.exec_()


# -------------------------
# Order Editor Dialog - С ЦВЕТОВОЙ СХЕМОЙ
# -------------------------
class OrderEditorDialog(QDialog):
    def __init__(self, parent=None, order_id: Optional[int] = None):
        super().__init__(parent)
        self.order_id = order_id
        self.is_edit_mode = order_id is not None

        self.setWindowTitle("Редактирование заказа" if self.is_edit_mode else "Добавление заказа")
        self.setModal(True)
        self.setMinimumSize(500, 400)
        self.setFont(APP_FONT)

        # Применяем цветовую схему
        self.setStyleSheet(f"""
            QDialog {{
                background-color: {COLOR_MAIN_BG};
                color: {COLOR_TEXT};
            }}
            QLabel {{
                color: {COLOR_TEXT};
            }}
            QLineEdit, QComboBox {{
                background-color: {COLOR_MAIN_BG};
                color: {COLOR_TEXT};
                border: 1px solid {COLOR_BORDER};
                border-radius: 3px;
                padding: 3px;
            }}
            QPushButton {{
                background-color: {COLOR_ACCENT};
                color: {COLOR_BUTTON_TEXT};
                border: 1px solid {COLOR_BORDER};
                border-radius: 4px;
                padding: 5px 10px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: {COLOR_SECONDARY_BG};
            }}
            QPushButton:pressed {{
                background-color: {COLOR_DISCOUNT_HIGH};
                color: white;
            }}
            QCalendarWidget {{
                background-color: {COLOR_MAIN_BG};
                color: {COLOR_TEXT};
            }}
        """)

        self._setup_ui()
        if self.is_edit_mode:
            self.load_data()

    def _setup_ui(self):
        layout = QVBoxLayout()

        form = QFormLayout()

        # Артикул заказа
        self.code_edit = QLineEdit()
        self.code_edit.setPlaceholderText("Автоматически сгенерируется")
        form.addRow("Артикул заказа:", self.code_edit)

        # Статус
        self.status_combo = QComboBox()
        self.status_combo.addItem("Новый", "Новый")
        self.status_combo.addItem("Завершен", "Завершен")
        form.addRow("Статус:", self.status_combo)

        # Клиент (выпадающий список)
        self.client_combo = QComboBox()
        form.addRow("Клиент:", self.client_combo)

        # Пункт выдачи (выпадающий список)
        self.pickup_combo = QComboBox()
        form.addRow("Пункт выдачи:", self.pickup_combo)

        # Дата заказа
        self.order_date_edit = QLineEdit()
        self.order_date_edit.setPlaceholderText("ДД.ММ.ГГГГ")
        self.order_date_btn = QPushButton("📅")
        self.order_date_btn.clicked.connect(lambda: self.show_calendar(self.order_date_edit))

        date_hbox = QHBoxLayout()
        date_hbox.addWidget(self.order_date_edit)
        date_hbox.addWidget(self.order_date_btn)
        date_widget = QWidget()
        date_widget.setLayout(date_hbox)
        form.addRow("Дата заказа:", date_widget)

        # Дата доставки
        self.delivery_date_edit = QLineEdit()
        self.delivery_date_edit.setPlaceholderText("ДД.ММ.ГГГГ")
        self.delivery_date_btn = QPushButton("📅")
        self.delivery_date_btn.clicked.connect(lambda: self.show_calendar(self.delivery_date_edit))

        delivery_hbox = QHBoxLayout()
        delivery_hbox.addWidget(self.delivery_date_edit)
        delivery_hbox.addWidget(self.delivery_date_btn)
        delivery_widget = QWidget()
        delivery_widget.setLayout(delivery_hbox)
        form.addRow("Дата доставки:", delivery_widget)

        layout.addLayout(form)

        # Кнопки
        buttons_layout = QHBoxLayout()

        self.save_btn = QPushButton("Сохранить")
        self.save_btn.clicked.connect(self.save_order)
        buttons_layout.addWidget(self.save_btn)

        if self.is_edit_mode:
            self.delete_btn = QPushButton("Удалить")
            self.delete_btn.clicked.connect(self.delete_order)
            buttons_layout.addWidget(self.delete_btn)

        cancel_btn = QPushButton("Отмена")
        cancel_btn.clicked.connect(self.reject)
        buttons_layout.addWidget(cancel_btn)

        layout.addLayout(buttons_layout)

        self.setLayout(layout)

        # Загружаем данные для выпадающих списков
        self.load_combo_data()

    def load_combo_data(self):
        """Загружает данные для выпадающих списков"""
        db = SessionLocal()
        try:
            # Клиенты
            self.client_combo.clear()
            self.client_combo.addItem("-- Выберите клиента --", -1)
            clients = db.query(User).filter(User.role == 'client').order_by(User.full_name).all()
            for client in clients:
                self.client_combo.addItem(f"{client.full_name} ({client.email})", client.user_id)

            # Пункты выдачи
            self.pickup_combo.clear()
            self.pickup_combo.addItem("-- Выберите пункт выдачи --", -1)
            pickups = db.query(PickupPoint).order_by(PickupPoint.city, PickupPoint.street_address).all()
            for pickup in pickups:
                address = f"{pickup.city}, {pickup.street_address}"
                if pickup.postal_code:
                    address = f"{pickup.postal_code}, {address}"
                self.pickup_combo.addItem(address, pickup.pickup_id)
        finally:
            db.close()

    def load_data(self):
        """Загружает данные заказа для редактирования"""
        try:
            from module2 import get_order_details
            order_details = get_order_details(self.order_id)
            if not order_details:
                QMessageBox.warning(self, "Ошибка", "Заказ не найден")
                self.reject()
                return

            # Заполняем поля
            self.code_edit.setText(order_details['pickup_code'])

            # Статус
            idx = self.status_combo.findData(order_details['status'])
            if idx >= 0:
                self.status_combo.setCurrentIndex(idx)

            # Клиент
            idx = self.client_combo.findData(order_details['user_id'])
            if idx >= 0:
                self.client_combo.setCurrentIndex(idx)

            # Пункт выдачи
            if order_details['pickup_id']:
                idx = self.pickup_combo.findData(order_details['pickup_id'])
                if idx >= 0:
                    self.pickup_combo.setCurrentIndex(idx)

            # Даты
            if order_details['order_date']:
                self.order_date_edit.setText(order_details['order_date'].strftime("%d.%m.%Y"))

            if order_details['delivery_date']:
                self.delivery_date_edit.setText(order_details['delivery_date'].strftime("%d.%m.%Y"))

        except Exception as e:
            QMessageBox.critical(self, "Ошибка", f"Не удалось загрузить данные заказа: {e}")

    def show_calendar(self, target_edit):
        """Показывает календарь для выбора даты"""
        from datetime import date
        calendar = QCalendarWidget(self)
        calendar.setGridVisible(True)
        calendar.setWindowFlags(Qt.Popup)

        def on_date_selected(selected_date):
            target_edit.setText(selected_date.toString("dd.MM.yyyy"))
            calendar.close()

        calendar.clicked.connect(on_date_selected)

        # Позиционируем под кнопкой
        btn = self.sender()
        if btn:
            pos = btn.mapToGlobal(btn.rect().bottomLeft())
            calendar.move(pos.x(), pos.y())

        calendar.show()

    def validate_form(self):
        """Проверяет корректность данных формы"""
        # Проверка клиента
        client_id = self.client_combo.currentData()
        if client_id == -1:
            QMessageBox.warning(self, "Ошибка", "Выберите клиента")
            return False

        # Проверка даты заказа
        order_date_str = self.order_date_edit.text().strip()
        if not order_date_str:
            QMessageBox.warning(self, "Ошибка", "Введите дату заказа")
            return False

        try:
            from datetime import datetime
            order_date = datetime.strptime(order_date_str, "%d.%m.%Y").date()
        except ValueError:
            QMessageBox.warning(self, "Ошибка", "Неверный формат даты заказа (должно быть ДД.ММ.ГГГГ)")
            return False

        # Проверка даты доставки (необязательна)
        delivery_date_str = self.delivery_date_edit.text().strip()
        if delivery_date_str:
            try:
                datetime.strptime(delivery_date_str, "%d.%m.%Y").date()
            except ValueError:
                QMessageBox.warning(self, "Ошибка", "Неверный формат даты доставки (должно быть ДД.ММ.ГГГГ)")
                return False

        return True

    def save_order(self):
        """Сохраняет заказ"""
        if not self.validate_form():
            return

        try:
            from datetime import datetime
            from module2 import create_simple_order, update_order

            # Подготавливаем данные
            data = {
                'user_id': self.client_combo.currentData(),
                'status': self.status_combo.currentData(),
                'pickup_id': self.pickup_combo.currentData() if self.pickup_combo.currentData() != -1 else None,
                'pickup_code': self.code_edit.text().strip() or None,
                'order_date': datetime.strptime(self.order_date_edit.text().strip(), "%d.%m.%Y").date()
            }

            # Дата доставки
            delivery_date_str = self.delivery_date_edit.text().strip()
            if delivery_date_str:
                data['delivery_date'] = datetime.strptime(delivery_date_str, "%d.%m.%Y").date()

            if self.is_edit_mode:
                # Обновление существующего заказа
                if update_order(self.order_id, data):
                    QMessageBox.information(self, "Успех", "Заказ обновлен")
                    self.accept()
                else:
                    QMessageBox.warning(self, "Ошибка", "Не удалось обновить заказ")
            else:
                # Создание нового заказа
                order = create_simple_order(
                    user_id=data['user_id'],
                    status=data['status'],
                    pickup_id=data['pickup_id'],
                    pickup_code=data['pickup_code'],
                    order_date=data['order_date'],
                    delivery_date=data.get('delivery_date')
                )
                if order:
                    QMessageBox.information(self, "Успех", f"Заказ создан (ID: {order.order_id})")
                    self.accept()
                else:
                    QMessageBox.warning(self, "Ошибка", "Не удалось создать заказ")

        except Exception as e:
            QMessageBox.critical(self, "Ошибка", f"Ошибка при сохранении: {e}")

    def delete_order(self):
        """Удаляет заказ"""
        reply = QMessageBox.question(
            self,
            "Подтверждение удаления",
            "Вы уверены, что хотите удалить этот заказ?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No
        )

        if reply == QMessageBox.Yes:
            try:
                from module2 import delete_order
                if delete_order(self.order_id):
                    QMessageBox.information(self, "Успех", "Заказ удален")
                    self.accept()
                else:
                    QMessageBox.warning(self, "Ошибка", "Не удалось удалить заказ")
            except Exception as e:
                QMessageBox.critical(self, "Ошибка", f"Ошибка при удалении: {e}")


# -------------------------
# Order Details Dialog (ТОЧНО ПО МАКЕТУ) - С ЦВЕТОВОЙ СХЕМОЙ
# -------------------------
class OrderDetailsDialog(QDialog):
    def __init__(self, parent=None, order_id: int = None, is_admin: bool = False):
        super().__init__(parent)
        self.order_id = order_id
        self.is_admin = is_admin

        # Подбираем фиксированный размер, близкий к макету (широкая панель, небольшая высота)
        self.setWindowTitle(f"Заказ")
        self.setFixedSize(820, 280)
        self.setFont(APP_FONT)
        self.setModal(True)

        # Применяем цветовую схему
        self.setStyleSheet(f"""
            QDialog {{
                background-color: {COLOR_MAIN_BG};
                color: {COLOR_TEXT};
            }}
            QLabel {{
                color: {COLOR_TEXT};
            }}
            QFrame {{
                background-color: {COLOR_MAIN_BG};
            }}
            QPushButton {{
                background-color: {COLOR_ACCENT};
                color: {COLOR_BUTTON_TEXT};
                border: 1px solid {COLOR_BORDER};
                border-radius: 4px;
                padding: 5px 10px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: {COLOR_SECONDARY_BG};
            }}
            QPushButton:pressed {{
                background-color: {COLOR_DISCOUNT_HIGH};
                color: white;
            }}
        """)

        self._setup_ui()
        self.load_order_data()

    def _setup_ui(self):
        # Внешний контейнер с рамкой как на макете
        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(12)

        # Внутренняя рамка (общая) — будет содержать левую и правую колонки
        frame = QFrame(self)
        frame.setStyleSheet(f"QFrame {{ border: 2px solid black; background: {COLOR_MAIN_BG}; }}")
        frame_layout = QHBoxLayout(frame)
        frame_layout.setContentsMargins(18, 12, 18, 12)
        frame_layout.setSpacing(24)

        # ЛЕВАЯ КОЛОНКА (большая) - с собственным тонким бордером
        left_frame = QFrame(frame)
        left_frame.setStyleSheet(f"QFrame {{ border: 1px solid black; background: {COLOR_MAIN_BG}; }}")
        left_layout = QVBoxLayout(left_frame)
        left_layout.setContentsMargins(12, 12, 12, 12)
        left_layout.setSpacing(6)
        left_layout.setAlignment(Qt.AlignTop | Qt.AlignLeft)

        # Заголовки и значения — Title (маленький) и Value (более крупный)
        self.lbl_code_title = QLabel("Артикул заказа")
        self.lbl_code_title.setFont(QFont("Times New Roman", 9))
        self.lbl_code_value = QLabel("")
        self.lbl_code_value.setFont(QFont("Times New Roman", 11, QFont.Bold))

        self.lbl_status_title = QLabel("Статус заказа")
        self.lbl_status_title.setFont(QFont("Times New Roman", 9))
        self.lbl_status_value = QLabel("")
        self.lbl_status_value.setFont(QFont("Times New Roman", 10))

        self.lbl_address_title = QLabel("Адрес пункта выдачи (текст)")
        self.lbl_address_title.setFont(QFont("Times New Roman", 9))
        self.lbl_address_value = QLabel("")
        self.lbl_address_value.setFont(QFont("Times New Roman", 10))
        self.lbl_address_value.setWordWrap(True)
        # Ограничиваем ширину адреса — чтобы в левой колонке был перенос
        self.lbl_address_value.setFixedWidth(520)
        self.lbl_address_value.setAlignment(Qt.AlignTop | Qt.AlignLeft)

        self.lbl_order_date_title = QLabel("Дата заказа")
        self.lbl_order_date_title.setFont(QFont("Times New Roman", 9))
        self.lbl_order_date_value = QLabel("")
        self.lbl_order_date_value.setFont(QFont("Times New Roman", 10))

        # Добавляем элементы в левую колонку
        left_layout.addWidget(self.lbl_code_title)
        left_layout.addWidget(self.lbl_code_value)
        left_layout.addSpacing(6)

        left_layout.addWidget(self.lbl_status_title)
        left_layout.addWidget(self.lbl_status_value)
        left_layout.addSpacing(6)

        left_layout.addWidget(self.lbl_address_title)
        left_layout.addWidget(self.lbl_address_value)
        left_layout.addSpacing(6)

        left_layout.addWidget(self.lbl_order_date_title)
        left_layout.addWidget(self.lbl_order_date_value)
        left_layout.addStretch()

        # ПРАВАЯ КОЛОНКА — квадратный блок с датой доставки
        right_frame = QFrame(frame)
        right_frame.setStyleSheet(f"QFrame {{ border: 1px solid black; background: {COLOR_MAIN_BG}; }}")
        right_frame.setFixedWidth(160)
        right_layout = QVBoxLayout(right_frame)
        right_layout.setContentsMargins(8, 8, 8, 8)
        right_layout.setAlignment(Qt.AlignCenter)

        self.lbl_delivery_title = QLabel("Дата доставки")
        self.lbl_delivery_title.setFont(QFont("Times New Roman", 10))
        self.lbl_delivery_title.setAlignment(Qt.AlignCenter)

        self.lbl_delivery_value = QLabel("")
        self.lbl_delivery_value.setFont(QFont("Times New Roman", 14, QFont.Bold))
        self.lbl_delivery_value.setAlignment(Qt.AlignCenter)

        right_layout.addStretch()
        right_layout.addWidget(self.lbl_delivery_title)
        right_layout.addWidget(self.lbl_delivery_value)
        right_layout.addStretch()

        # Добавляем колонки в общий фрейм
        frame_layout.addWidget(left_frame, stretch=1)
        frame_layout.addWidget(right_frame, stretch=0)

        outer_layout.addWidget(frame)

        # Кнопка закрыть по центру
        btn_close = QPushButton("Закрыть", self)
        btn_close.setFixedWidth(100)
        btn_close.clicked.connect(self.accept)
        outer_layout.addWidget(btn_close, alignment=Qt.AlignCenter)

        self.setLayout(outer_layout)

    def load_order_data(self):
        """Загружает данные заказа"""
        try:
            from module2 import get_order_details
            order_details = get_order_details(self.order_id)
            if not order_details:
                QMessageBox.warning(self, "Ошибка", "Заказ не найден")
                self.reject()
                return

            # Заголовок окна с артикулом
            self.setWindowTitle(f"Заказ {order_details['pickup_code']}")

            # 1. Артикул заказа
            self.lbl_code_value.setText(order_details['pickup_code'] or "—")

            # 2. Статус заказа
            self.lbl_status_value.setText(order_details['status'] or "—")
            # Стилизуем статус (как было)
            if order_details['status'] == 'Новый':
                self.lbl_status_value.setStyleSheet("color: #856404;")
            elif order_details['status'] == 'Завершен':
                self.lbl_status_value.setStyleSheet("color: #155724;")
            else:
                self.lbl_status_value.setStyleSheet("color: black;")

            # 3. Адрес пункта выдачи (форматируем для переносов)
            address = order_details.get('pickup_address') or "—"
            # Если адрес слишком длинный, разбиваем на строки ~ по запятой
            if len(address) > 48:
                words = address.split(', ')
                lines = []
                current_line = ""
                for word in words:
                    if len(current_line + word + ', ') > 48:
                        lines.append(current_line.rstrip(', '))
                        current_line = word + ', '
                    else:
                        current_line += word + ', '
                if current_line:
                    lines.append(current_line.rstrip(', '))
                address = '\n'.join(lines)
            self.lbl_address_value.setText(address)

            # 4. Дата заказа
            order_date = order_details['order_date'].strftime("%d.%m.%Y") if order_details.get(
                'order_date') else "Не указана"
            self.lbl_order_date_value.setText(order_date)

            # 5. Дата доставки (правая колонка)
            delivery_date = order_details['delivery_date'].strftime("%d.%m.%Y") if order_details.get(
                'delivery_date') else "Не указана"
            self.lbl_delivery_value.setText(delivery_date)

            # Цвет даты доставки: красный, если прошла
            if order_details.get('delivery_date') and order_details['delivery_date'] < datetime.now().date():
                self.lbl_delivery_value.setStyleSheet("color: #dc3545;")
            else:
                self.lbl_delivery_value.setStyleSheet("color: black;")

        except Exception as e:
            QMessageBox.critical(self, "Ошибка", f"Не удалось загрузить данные заказа: {e}")
            self.reject()


# -------------------------
# Orders Window - С ЦВЕТОВОЙ СХЕМОЙ
# -------------------------
class OrdersWindow(QWidget):
    def __init__(self, user, parent=None):
        super().__init__(parent)
        self.user = user
        self.parent_window = parent
        self.setWindowTitle("Управление заказами")
        self.setMinimumSize(1000, 600)
        self.setFont(APP_FONT)

        # Применяем цветовую схему
        self.setStyleSheet(f"""
            QWidget {{
                background-color: {COLOR_MAIN_BG};
                color: {COLOR_TEXT};
            }}
            QTableWidget {{
                background-color: {COLOR_MAIN_BG};
                alternate-background-color: {COLOR_TABLE_ROW_EVEN};
                gridline-color: {COLOR_BORDER};
                border: 1px solid {COLOR_BORDER};
            }}
            QHeaderView::section {{
                background-color: {COLOR_TABLE_HEADER};
                color: {COLOR_TEXT};
                border: 1px solid {COLOR_BORDER};
                padding: 5px;
            }}
            QLineEdit, QComboBox {{
                background-color: {COLOR_MAIN_BG};
                color: {COLOR_TEXT};
                border: 1px solid {COLOR_BORDER};
                border-radius: 3px;
                padding: 3px;
            }}
            QPushButton {{
                background-color: {COLOR_ACCENT};
                color: {COLOR_BUTTON_TEXT};
                border: 1px solid {COLOR_BORDER};
                border-radius: 4px;
                padding: 5px 10px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: {COLOR_SECONDARY_BG};
            }}
            QPushButton:pressed {{
                background-color: {COLOR_DISCOUNT_HIGH};
                color: white;
            }}
            QLabel {{
                color: {COLOR_TEXT};
            }}
        """)

        self._setup_ui()
        self.load_orders()

    def _setup_ui(self):
        layout = QVBoxLayout()

        # Панель управления
        control_panel = QHBoxLayout()

        # Поиск
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Поиск по коду заказа...")
        self.search_edit.textChanged.connect(self.on_search_changed)
        control_panel.addWidget(self.search_edit)

        # Фильтр по статусу
        self.status_filter = QComboBox()
        self.status_filter.addItem("Все статусы", "")
        self.status_filter.addItem("Новый", "Новый")
        self.status_filter.addItem("Завершен", "Завершен")
        self.status_filter.currentIndexChanged.connect(self.on_filter_changed)
        control_panel.addWidget(self.status_filter)

        control_panel.addStretch()

        # Кнопки действий (только для администратора)
        if getattr(self.user, 'role', None) == 'admin':
            self.btn_add_order = QPushButton("➕ Добавить заказ")
            self.btn_add_order.clicked.connect(self.on_add_order)
            control_panel.addWidget(self.btn_add_order)

            self.btn_edit_order = QPushButton("✏️ Редактировать")
            self.btn_edit_order.clicked.connect(self.on_edit_order)
            self.btn_edit_order.setEnabled(False)
            control_panel.addWidget(self.btn_edit_order)

            self.btn_delete_order = QPushButton("🗑 Удалить")
            self.btn_delete_order.clicked.connect(self.on_delete_order)
            self.btn_delete_order.setEnabled(False)
            control_panel.addWidget(self.btn_delete_order)

        layout.addLayout(control_panel)

        # Таблица заказов
        self.table = QTableWidget()
        self.table.setColumnCount(4)
        self.table.setHorizontalHeaderLabels([
            "Артикул заказа",
            "Статус",
            "Дата заказа",
            "Дата доставки"
        ])

        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.itemSelectionChanged.connect(self.on_selection_changed)
        self.table.cellDoubleClicked.connect(self.on_cell_double_clicked)

        # Настройка столбцов
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)  # Артикул
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)  # Статус
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)  # Дата заказа
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)  # Дата доставки

        layout.addWidget(self.table)

        # Статус бар
        self.status_bar = QLabel()
        layout.addWidget(self.status_bar)

        # Кнопка закрытия окна
        btn_close = QPushButton("Закрыть")
        btn_close.clicked.connect(self.close)
        layout.addWidget(btn_close, alignment=Qt.AlignRight)

        self.setLayout(layout)

    def load_orders(self, search_text="", status_filter=""):
        try:
            from module2 import get_orders_with_details
            orders = get_orders_with_details(search=search_text if search_text else None,
                                             status=status_filter if status_filter else None)
        except Exception as e:
            QMessageBox.critical(self, "Ошибка", f"Не удалось загрузить заказы: {e}")
            orders = []

        self.table.setRowCount(0)

        for i, order in enumerate(orders):
            self.table.insertRow(i)

            # Артикул заказа
            code_item = QTableWidgetItem(order['pickup_code'])
            code_item.setData(Qt.UserRole, order['order_id'])
            self.table.setItem(i, 0, code_item)

            # Статус
            status_item = QTableWidgetItem(order['status'])
            status_item.setData(Qt.UserRole, order['order_id'])
            if order['status'] == 'Новый':
                status_item.setBackground(QColor('#FFF3CD'))
                status_item.setForeground(QColor('#856404'))
            elif order['status'] == 'Завершен':
                status_item.setBackground(QColor('#D4EDDA'))
                status_item.setForeground(QColor('#155724'))
            self.table.setItem(i, 1, status_item)

            # Дата заказа
            order_date = order['order_date'].strftime("%d.%m.%Y") if order['order_date'] else ""
            date_item = QTableWidgetItem(order_date)
            date_item.setData(Qt.UserRole, order['order_id'])
            self.table.setItem(i, 2, date_item)

            # Дата доставки
            delivery_date = order['delivery_date'].strftime("%d.%m.%Y") if order['delivery_date'] else ""
            delivery_item = QTableWidgetItem(delivery_date)
            delivery_item.setData(Qt.UserRole, order['order_id'])
            self.table.setItem(i, 3, delivery_item)

        self.status_bar.setText(f"Найдено заказов: {len(orders)}")

    def on_search_changed(self):
        search_text = self.search_edit.text().strip()
        status_filter = self.status_filter.currentData()
        self.load_orders(search_text, status_filter)

    def on_filter_changed(self):
        self.on_search_changed()

    def on_selection_changed(self):
        if getattr(self.user, 'role', None) == 'admin':
            selected = len(self.table.selectedItems()) > 0
            self.btn_edit_order.setEnabled(selected)
            self.btn_delete_order.setEnabled(selected)

    def on_cell_double_clicked(self, row, column):
        """Двойной клик - открывает окно заказа"""
        item = self.table.item(row, 0)
        if not item:
            return

        order_id = item.data(Qt.UserRole)
        if not order_id:
            return

        # Для администратора - окно редактирования
        if getattr(self.user, 'role', None) == 'admin':
            self.edit_order(order_id)
        else:
            # Для менеджера - только просмотр деталей
            self.show_order_details(order_id)

    def show_order_details(self, order_id: int):
        """Показывает детали заказа ТОЧНО ПО МАКЕТУ"""
        dialog = OrderDetailsDialog(self, order_id=order_id, is_admin=False)
        dialog.exec_()

    def on_add_order(self):
        """Добавление нового заказа"""
        dialog = OrderEditorDialog(self)
        if dialog.exec_() == QDialog.Accepted:
            self.load_orders()

    def on_edit_order(self):
        """Редактирование выбранного заказа"""
        selected_rows = self.table.selectionModel().selectedRows()
        if not selected_rows:
            return

        row = selected_rows[0].row()
        item = self.table.item(row, 0)
        if not item:
            return

        order_id = item.data(Qt.UserRole)
        self.edit_order(order_id)

    def edit_order(self, order_id: int):
        """Открытие формы редактирования заказа"""
        dialog = OrderEditorDialog(self, order_id=order_id)
        if dialog.exec_() == QDialog.Accepted:
            self.load_orders()

    def on_delete_order(self):
        """Удаление выбранного заказа"""
        selected_rows = self.table.selectionModel().selectedRows()
        if not selected_rows:
            return

        row = selected_rows[0].row()
        item = self.table.item(row, 0)
        if not item:
            return

        order_id = item.data(Qt.UserRole)
        order_code = item.text()

        reply = QMessageBox.question(
            self,
            "Подтверждение удаления",
            f"Вы уверены, что хотите удалить заказ {order_code}?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No
        )

        if reply == QMessageBox.Yes:
            try:
                from module2 import delete_order
                if delete_order(order_id):
                    QMessageBox.information(self, "Успех", "Заказ удален")
                    self.load_orders()
                else:
                    QMessageBox.warning(self, "Ошибка", "Не удалось удалить заказ")
            except Exception as e:
                QMessageBox.critical(self, "Ошибка", f"Ошибка при удалении: {e}")


# -------------------------
# Main window with realtime search/filter/sort and editor integration - С ЦВЕТОВОЙ СХЕМОЙ
# -------------------------
class MainWindow(QWidget):
    def __init__(self, user):
        super().__init__()
        self.user = user
        self.setFont(APP_FONT)
        self.setWindowTitle("ООО «Обувь» — каталог")
        if os.path.exists(APP_ICON_ICO):
            self.setWindowIcon(QtGui.QIcon(APP_ICON_ICO))
        elif os.path.exists(APP_ICON_PNG):
            self.setWindowIcon(QtGui.QIcon(APP_ICON_PNG))

        self.current_sort = "none"
        self.current_supplier_filter = -1
        self.editor_dialog: Optional[ProductEditorDialog] = None

        # Применяем цветовую схему
        self.setStyleSheet(f"""
            QWidget {{
                background-color: {COLOR_MAIN_BG};
                color: {COLOR_TEXT};
            }}
            QTableWidget {{
                background-color: {COLOR_MAIN_BG};
                alternate-background-color: {COLOR_TABLE_ROW_EVEN};
                gridline-color: {COLOR_BORDER};
                border: 1px solid {COLOR_BORDER};
            }}
            QHeaderView::section {{
                background-color: {COLOR_TABLE_HEADER};
                color: {COLOR_TEXT};
                border: 1px solid {COLOR_BORDER};
                padding: 5px;
            }}
            QLineEdit, QComboBox {{
                background-color: {COLOR_MAIN_BG};
                color: {COLOR_TEXT};
                border: 1px solid {COLOR_BORDER};
                border-radius: 3px;
                padding: 3px;
            }}
            QPushButton {{
                background-color: {COLOR_ACCENT};
                color: {COLOR_BUTTON_TEXT};
                border: 1px solid {COLOR_BORDER};
                border-radius: 4px;
                padding: 5px 10px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: {COLOR_SECONDARY_BG};
            }}
            QPushButton:pressed {{
                background-color: {COLOR_DISCOUNT_HIGH};
                color: white;
            }}
            QLabel {{
                color: {COLOR_TEXT};
            }}
        """)

        self._setup_ui()
        self.resize(1100, 700)

    def _setup_ui(self):
        main_v = QVBoxLayout()
        top_h = QHBoxLayout()
        lbl_title = QLabel("Каталог товаров")
        lbl_title.setFont(QFont("Times New Roman", 14, QFont.Bold))
        top_h.addWidget(lbl_title, alignment=Qt.AlignLeft)
        top_h.addStretch()
        user_text = "Гость"
        if self.user: user_text = getattr(self.user, "full_name", self.user.email)
        self.lbl_user = QLabel(user_text);
        top_h.addWidget(self.lbl_user, alignment=Qt.AlignRight)
        btn_logout = QPushButton("Выйти");
        btn_logout.clicked.connect(self.on_logout);
        top_h.addWidget(btn_logout, alignment=Qt.AlignRight)
        main_v.addLayout(top_h)

        ctrl_h = QHBoxLayout()
        self.edit_search = QLineEdit();
        self.edit_search.setPlaceholderText("Поиск (по всем текстовым полям)")
        ctrl_h.addWidget(self.edit_search)

        role = getattr(self.user, "role", None)
        if role in ("manager", "admin"):
            self.cb_supplier_filter = QComboBox();
            self.cb_supplier_filter.addItem("Все поставщики", -1);
            self._load_supplier_filter();
            ctrl_h.addWidget(self.cb_supplier_filter)
            self.cb_sort = QComboBox();
            self.cb_sort.addItem("Сортировка: нет", "none");
            self.cb_sort.addItem("По наличию ⬆", "stock_asc");
            self.cb_sort.addItem("По наличию ⬇", "stock_desc");
            ctrl_h.addWidget(self.cb_sort)
            if role == "admin":
                btn_add = QPushButton("Добавить товар");
                btn_add.clicked.connect(self.on_add_product);
                ctrl_h.addWidget(btn_add)

            # КНОПКА "ЗАКАЗЫ" (ДОБАВЛЕНО ПО ЗАДАНИЮ)
            btn_orders = QPushButton("Заказы")
            btn_orders.clicked.connect(self.on_show_orders)
            ctrl_h.addWidget(btn_orders)
        else:
            self.cb_supplier_filter = None;
            self.cb_sort = None
        main_v.addLayout(ctrl_h)

        self.table = QTableWidget();
        self.table.setColumnCount(10)
        self.table.setHorizontalHeaderLabels(
            ["ID", "Фото", "Артикул", "Наименование", "Категория", "Производитель", "Поставщик", "Ед.", "Наличие",
             "Цена (ориг) -> Итог"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setIconSize(QSize(64, 64))
        self.table.cellDoubleClicked.connect(self.on_cell_double_clicked)
        main_v.addWidget(self.table)
        self.setLayout(main_v)

        # live handlers
        self.edit_search.textChanged.connect(self.refresh_products)
        if self.cb_supplier_filter: self.cb_supplier_filter.currentIndexChanged.connect(self._on_supplier_change)
        if self.cb_sort: self.cb_sort.currentIndexChanged.connect(self._on_sort_change)

        self.refresh_products()

    def _load_supplier_filter(self):
        db = SessionLocal()
        try:
            suppliers = db.query(Supplier).order_by(Supplier.name).all()
            for s in suppliers:
                self.cb_supplier_filter.addItem(s.name, s.supplier_id)
        finally:
            db.close()

    def _on_supplier_change(self, idx):
        self.current_supplier_filter = self.cb_supplier_filter.currentData();
        self.refresh_products()

    def _on_sort_change(self, idx):
        if self.cb_sort: self.current_sort = self.cb_sort.currentData(); self.refresh_products()

    def refresh_products(self):
        role = getattr(self.user, "role", None)
        search = self.edit_search.text().strip()
        supplier_filter = self.current_supplier_filter if hasattr(self, "current_supplier_filter") else -1
        sort_mode = self.current_sort if hasattr(self, "current_sort") else "none"
        if role in ("manager", "admin"):
            prods = self._fetch_products_manager(search=search, supplier_id=supplier_filter, sort=sort_mode, limit=500)
        else:
            db = SessionLocal()
            try:
                prods = db.query(Product).order_by(Product.product_id.asc()).limit(500).all()
            finally:
                db.close()
        self.table.setRowCount(0)
        for p in prods:
            self._insert_product_row(p)

    def _fetch_products_manager(self, search="", supplier_id=-1, sort="none", limit=500):
        db = SessionLocal()
        try:
            q = db.query(Product).outerjoin(Supplier).outerjoin(Manufacturer).outerjoin(Category)
            if search:
                pattern = f"%{search}%"
                q = q.filter(
                    or_(Product.sku.like(pattern), Product.name.like(pattern), Product.description.like(pattern),
                        Supplier.name.like(pattern), Manufacturer.name.like(pattern), Category.name.like(pattern)))
            if supplier_id and supplier_id != -1:
                q = q.filter(Product.supplier_id == supplier_id)
            if sort == "stock_asc":
                q = q.order_by(Product.stock_quantity.asc())
            elif sort == "stock_desc":
                q = q.order_by(Product.stock_quantity.desc())
            else:
                q = q.order_by(Product.product_id.asc())
            return q.limit(limit).all()
        finally:
            db.close()

    def _load_pixmap(self, product: Product):
        return _load_pixmap_for_display(getattr(product, "photo", None), size=(64, 64))

    def _insert_product_row(self, p: Product):
        row = self.table.rowCount();
        self.table.insertRow(row)
        id_item = QTableWidgetItem(str(p.product_id))
        pix = self._load_pixmap(p)
        if pix and not pix.isNull():
            img_item = QTableWidgetItem();
            img_item.setData(Qt.DecorationRole, pix)
        else:
            img_item = QTableWidgetItem("")
        sku_item = QTableWidgetItem(p.sku or "");
        name_item = QTableWidgetItem(p.name or "")
        cat, man, sup = _get_product_relations(p.product_id)
        cat_item = QTableWidgetItem(cat or "");
        man_item = QTableWidgetItem(man or "");
        sup_item = QTableWidgetItem(sup or "")
        unit_item = QTableWidgetItem(p.unit or "");
        stock_q = p.stock_quantity or 0;
        stock_item = QTableWidgetItem(str(stock_q))
        discount = float(p.discount) if p.discount is not None else 0.0
        orig_price = float(p.price);
        final_price = round(orig_price * (1 - discount / 100), 2) if discount > 0 else orig_price
        if discount and discount > 0:
            text = f"<span style='color:red;text-decoration:line-through'>{orig_price:.2f}</span>  <span style='color:black'>{final_price:.2f}</span>"
        else:
            text = f"{orig_price:.2f}"
        self.table.setItem(row, 0, id_item);
        self.table.setItem(row, 1, img_item);
        self.table.setItem(row, 2, sku_item)
        self.table.setItem(row, 3, name_item);
        self.table.setItem(row, 4, cat_item);
        self.table.setItem(row, 5, man_item)
        self.table.setItem(row, 6, sup_item);
        self.table.setItem(row, 7, unit_item);
        self.table.setItem(row, 8, stock_item)
        price_placeholder = QTableWidgetItem("");
        price_placeholder.setFlags(price_placeholder.flags() ^ Qt.ItemIsEditable)
        self.table.setItem(row, 9, price_placeholder)
        lbl = QLabel();
        lbl.setTextFormat(Qt.RichText);
        lbl.setText(text);
        lbl.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.setCellWidget(row, 9, lbl)
        if pix and not pix.isNull(): self.table.setRowHeight(row, 72)

        # ПРИМЕНЕНИЕ ЦВЕТОВОЙ СХЕМЫ ДЛЯ СКИДОК
        if discount > 15:
            for col in range(self.table.columnCount()):
                item = self.table.item(row, col) or QTableWidgetItem("");
                self.table.setItem(row, col, item);
                item.setBackground(QColor(COLOR_DISCOUNT_HIGH))
                item.setForeground(QColor("#FFFFFF"))  # Белый текст на темно-зеленом
        elif stock_q == 0:
            for col in range(self.table.columnCount()):
                item = self.table.item(row, col) or QTableWidgetItem("");
                self.table.setItem(row, col, item);
                item.setBackground(QColor(COLOR_OUT_OF_STOCK))

        # Чередование цветов строк
        elif row % 2 == 0:
            for col in range(self.table.columnCount()):
                item = self.table.item(row, col) or QTableWidgetItem("");
                self.table.setItem(row, col, item);
                item.setBackground(QColor(COLOR_TABLE_ROW_EVEN))
        else:
            for col in range(self.table.columnCount()):
                item = self.table.item(row, col) or QTableWidgetItem("");
                self.table.setItem(row, col, item);
                item.setBackground(QColor(COLOR_TABLE_ROW_ODD))

        for col in range(self.table.columnCount()):
            item = self.table.item(row, col)
            if item: item.setData(Qt.UserRole + 1, p.product_id)

    def on_cell_double_clicked(self, row, col):
        item = self.table.item(row, 0)
        if not item: return
        try:
            product_id = int(item.text())
        except Exception:
            return
        db = SessionLocal()
        try:
            p = db.query(Product).get(product_id)
            if not p:
                QMessageBox.critical(self, "Ошибка", "Товар не найден");
                return
            if getattr(self.user, "role", None) == "admin":
                self.open_editor(p)
            else:
                show_product_detail(self, p)
        finally:
            db.close()

    def open_editor(self, product: Optional[Product] = None):
        if self.editor_dialog and self.editor_dialog.isVisible():
            self.editor_dialog.raise_();
            self.editor_dialog.activateWindow();
            return
        self.editor_dialog = ProductEditorDialog(self, product=product)
        res = self.editor_dialog.exec_()
        if res == QDialog.Accepted:
            self.refresh_products()
        self.editor_dialog = None

    def on_add_product(self):
        self.open_editor(product=None)

    def on_show_orders(self):
        """Открывает окно управления заказами (ДОБАВЛЕНО ПО ЗАДАНИЮ)"""
        orders_window = OrdersWindow(self.user, self)
        orders_window.show()

    def _confirm_delete_and_refresh(self, product_id: int, parent_dialog=None):
        db = SessionLocal()
        try:
            p = db.query(Product).get(product_id)
            if not p:
                QMessageBox.critical(self, "Ошибка", "Товар не найден");
                return
            if getattr(self.user, "role", None) != "admin":
                QMessageBox.warning(self, "Нет доступа", "Только администратор может удалять товары");
                return
            self.open_editor(product=p)
        finally:
            db.close()

    def on_logout(self):
        self.close()


# -------------------------
# Login dialog (uses module2.authenticate_user) - С ЦВЕТОВОЙ СХЕМОЙ
# -------------------------
class LoginDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("ООО «Обувь» — вход")
        self.setModal(True)
        self.setFont(APP_FONT)
        self.user = None

        # Применяем цветовую схему
        self.setStyleSheet(f"""
            QDialog {{
                background-color: {COLOR_MAIN_BG};
                color: {COLOR_TEXT};
            }}
            QLabel {{
                color: {COLOR_TEXT};
            }}
            QLineEdit {{
                background-color: {COLOR_MAIN_BG};
                color: {COLOR_TEXT};
                border: 1px solid {COLOR_BORDER};
                border-radius: 3px;
                padding: 3px;
            }}
            QPushButton {{
                background-color: {COLOR_ACCENT};
                color: {COLOR_BUTTON_TEXT};
                border: 1px solid {COLOR_BORDER};
                border-radius: 4px;
                padding: 5px 10px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: {COLOR_SECONDARY_BG};
            }}
            QPushButton:pressed {{
                background-color: {COLOR_DISCOUNT_HIGH};
                color: white;
            }}
        """)

        self._setup_ui()
        self.setFixedSize(480, 260)

    def _setup_ui(self):
        v = QVBoxLayout()
        if os.path.exists(LOGO_PNG):
            pix = QPixmap(LOGO_PNG).scaledToWidth(220, Qt.SmoothTransformation)
            lbl_logo = QLabel();
            lbl_logo.setPixmap(pix);
            lbl_logo.setAlignment(Qt.AlignCenter);
            v.addWidget(lbl_logo)
        form = QHBoxLayout();
        left = QVBoxLayout();
        right = QVBoxLayout()
        lbl_email = QLabel("Email:");
        self.edit_email = QLineEdit()
        lbl_pass = QLabel("Пароль:");
        self.edit_pass = QLineEdit();
        self.edit_pass.setEchoMode(QLineEdit.Password)
        left.addWidget(lbl_email);
        left.addWidget(self.edit_email);
        left.addWidget(lbl_pass);
        left.addWidget(self.edit_pass)
        btn_login = QPushButton("Войти");
        btn_guest = QPushButton("Просмотр как гость")
        btn_login.clicked.connect(self.on_login);
        btn_guest.clicked.connect(self.on_guest)
        right.addStretch();
        right.addWidget(btn_login);
        right.addWidget(btn_guest);
        right.addStretch()
        form.addLayout(left, stretch=3);
        form.addLayout(right, stretch=1)
        v.addLayout(form);
        self.setLayout(v)

    def on_login(self):
        email = self.edit_email.text().strip();
        pw = self.edit_pass.text().strip()
        if not email or not pw:
            QMessageBox.warning(self, "Ввод", "Введите email и пароль");
            return
        try:
            from module2 import authenticate_user
            user = authenticate_user(email, pw)
        except Exception:
            user = None
        if not user:
            QMessageBox.critical(self, "Ошибка", "Неверный логин или пароль");
            return
        self.user = user;
        self.accept()

    def on_guest(self):
        self.user = None;
        self.accept()


# -------------------------
# start_app (entry point)
# -------------------------
def start_app():
    import sys
    app = QApplication(sys.argv)
    app.setFont(APP_FONT)
    if os.path.exists(APP_ICON_ICO):
        app.setWindowIcon(QtGui.QIcon(APP_ICON_ICO))
    elif os.path.exists(APP_ICON_PNG):
        app.setWindowIcon(QtGui.QIcon(APP_ICON_PNG))

    # Устанавливаем цветовую схему для QMessageBox
    app.setStyleSheet(f"""
        QMessageBox {{
            background-color: {COLOR_MAIN_BG};
            color: {COLOR_TEXT};
        }}
        QMessageBox QLabel {{
            color: {COLOR_TEXT};
        }}
        QMessageBox QPushButton {{
            background-color: {COLOR_ACCENT};
            color: {COLOR_BUTTON_TEXT};
            border: 1px solid {COLOR_BORDER};
            border-radius: 4px;
            padding: 5px 15px;
            font-weight: bold;
        }}
        QMessageBox QPushButton:hover {{
            background-color: {COLOR_SECONDARY_BG};
        }}
        QMessageBox QPushButton:pressed {{
            background-color: {COLOR_DISCOUNT_HIGH};
            color: white;
        }}
    """)

    while True:
        login = LoginDialog()
        if login.exec_() != QDialog.Accepted:
            break
        user = login.user
        main_win = MainWindow(user)
        main_win.show()
        app.exec_()
    sys.exit(0)


if __name__ == "__main__":
    start_app()