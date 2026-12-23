"""Maintainer-only local editor for catalog/tiktok-shop.json."""

import hashlib
import json
import sys
from pathlib import Path

from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFileDialog,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from haizflow.services import tiktok_shop as shop

CATALOG = ROOT / "catalog" / "tiktok-shop.json"
FIELDS = ("name", "description", "url", "image")


class CatalogEditor(QWidget):
    def __init__(self, catalog: dict) -> None:
        super().__init__()
        self.setWindowTitle("HaizFlow · Danh sách TikTok Shop")
        self.resize(1040, 510)
        self.pending_images: dict[str, bytes] = {}
        self.last_saved = catalog
        layout = QVBoxLayout(self)
        intro = QLabel(
            "Sửa trực tiếp trong bảng. Khi lưu xong, đưa tệp danh sách và ảnh lên nhánh main để cập nhật trong app."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.enabled = QCheckBox("Hiện cửa sổ sản phẩm khi mở HaizFlow")
        self.enabled.setChecked(catalog["enabled"])
        layout.addWidget(self.enabled)

        self.table = QTableWidget(0, len(FIELDS))
        self.table.setHorizontalHeaderLabels(("Tên sản phẩm", "Mô tả ngắn", "Link TikTok Shop", "Ảnh"))
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        for index in range(3):
            self.table.horizontalHeader().setSectionResizeMode(index, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().setDefaultSectionSize(34)
        for product in catalog["products"]:
            self._insert(self.table.rowCount(), [product[key] for key in FIELDS])
        layout.addWidget(self.table)

        row = QHBoxLayout()
        for label, action in (
            ("Thêm sản phẩm", self.add),
            ("Chọn ảnh…", self.choose_image),
            ("Bỏ ảnh", self.clear_image),
            ("Lên", lambda: self.move(-1)),
            ("Xuống", lambda: self.move(1)),
            ("Xóa dòng", self.remove),
        ):
            button = QPushButton(label)
            button.clicked.connect(action)
            row.addWidget(button)
        row.addStretch()
        save = QPushButton("Lưu danh sách")
        save.clicked.connect(self.save)
        row.addWidget(save)
        layout.addLayout(row)
        self.status = QLabel("Tối đa 6 sản phẩm. Không đưa thông tin đăng nhập vào danh sách.")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

    def _insert(self, row: int, values: list[str]) -> None:
        self.table.insertRow(row)
        for col, value in enumerate(values):
            self.table.setItem(row, col, QTableWidgetItem(value))

    def add(self) -> None:
        row = self.table.rowCount()
        if row >= shop.MAX_PRODUCTS:
            self.status.setText("Danh sách chỉ hiển thị tối đa 6 sản phẩm.")
            return
        self._insert(row, [""] * len(FIELDS))
        self.table.setCurrentCell(row, 0)
        self.table.editItem(self.table.item(row, 0))

    def remove(self) -> None:
        row = self.table.currentRow()
        if row >= 0:
            self.table.removeRow(row)

    def move(self, offset: int) -> None:
        source = self.table.currentRow()
        target = source + offset
        if source < 0 or not 0 <= target < self.table.rowCount():
            return
        values = [self.table.item(source, col).text() for col in range(len(FIELDS))]
        self.table.removeRow(source)
        self._insert(target, values)
        self.table.setCurrentCell(target, 0)

    def choose_image(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            self.status.setText("Chọn một dòng sản phẩm trước khi chọn ảnh.")
            return
        filename, _ = QFileDialog.getOpenFileName(self, "Chọn ảnh sản phẩm", "", "Ảnh (*.jpg *.jpeg *.png *.webp)")
        if not filename:
            return
        try:
            with Path(filename).open("rb") as image:
                data = image.read(12_000_001)
            if len(data) > 12_000_000:
                raise ValueError("Chọn tệp ảnh dưới 12 MB.")
            jpeg = shop.thumbnail(data, max_pixels=24_000_000)
            name = hashlib.sha256(jpeg).hexdigest()[:24] + ".jpg"
            self.pending_images[name] = jpeg
            self.table.item(row, 3).setText(name)
        except (OSError, ValueError, SyntaxError) as exc:
            QMessageBox.warning(self, "Không đọc được ảnh", str(exc))

    def clear_image(self) -> None:
        row = self.table.currentRow()
        if row >= 0:
            self.table.item(row, 3).setText("")

    def draft(self) -> dict:
        products = [
            {key: self.table.item(row, col).text().strip() for col, key in enumerate(FIELDS)}
            for row in range(self.table.rowCount())
        ]
        return {"version": 1, "enabled": self.enabled.isChecked(), "products": products}

    def save(self) -> bool:
        try:
            catalog = shop.validate_catalog(self.draft())
            if catalog["enabled"] and not catalog["products"]:
                raise ValueError("Thêm ít nhất một sản phẩm trước khi bật cửa sổ.")
            for product in catalog["products"]:
                name = product["image"]
                if name:
                    destination = CATALOG.parent / "media" / name
                    if name in self.pending_images:
                        shop.atomic_write(destination, self.pending_images[name])
                    elif not destination.is_file():
                        raise ValueError(f"Không tìm thấy ảnh {name}. Hãy chọn lại ảnh hoặc bỏ ảnh.")
            encoded = (json.dumps(catalog, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
            shop.parse_catalog(encoded)
            shop.atomic_write(CATALOG, encoded)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Chưa lưu được danh sách", str(exc))
            return False
        self.last_saved = catalog
        self.status.setText("Đã lưu trên máy. Đưa danh sách và ảnh lên nhánh main để người dùng nhận nội dung mới.")
        return True

    def closeEvent(self, event) -> None:
        if self.draft() != self.last_saved:
            choice = QMessageBox.question(
                self, "Danh sách chưa lưu", "Bạn muốn lưu thay đổi trước khi đóng?",
                QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            )
            if choice == QMessageBox.StandardButton.Cancel or (
                choice == QMessageBox.StandardButton.Save and not self.save()
            ):
                event.ignore()
                return
        event.accept()


def main() -> int:
    app = QApplication(sys.argv)
    try:
        catalog = shop.parse_catalog(CATALOG.read_bytes())
    except (OSError, ValueError) as exc:
        QMessageBox.critical(None, "Không mở được danh sách TikTok Shop", str(exc))
        return 1
    window = CatalogEditor(catalog)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
