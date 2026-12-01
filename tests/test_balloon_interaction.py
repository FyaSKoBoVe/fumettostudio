"""Test dell'interazione con i fumetti: ridimensionamento con maniglie e coda trascinabile."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QTransform

from models.document import Balloon


class _FakeMouse:
    """Evento mouse minimo per i metodi degli item (evita QGraphicsSceneMouseEvent)."""

    def __init__(self, local: QPointF, scene: QPointF) -> None:
        self._local = local
        self._scene = scene

    def pos(self) -> QPointF:
        return self._local

    def scenePos(self) -> QPointF:
        return self._scene

    def button(self):
        return Qt.LeftButton

    def modifiers(self):
        return Qt.NoModifier

    def accept(self) -> None:
        return None


def _cursor_is_blue_hand(cursor) -> bool:
    image = cursor.pixmap().toImage()
    return any(
        (color := image.pixelColor(x, y)).blue() > color.red() * 2
        and color.blue() > color.green()
        for x in range(image.width())
        for y in range(image.height())
    )


class TestBalloonInteraction(unittest.TestCase):
    """Maniglie di ridimensionamento e maniglia della coda."""

    @classmethod
    def setUpClass(cls) -> None:
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        from ui.main_window import MainWindow

        self.w = MainWindow()
        self.c = self.w.controller
        self.balloon = Balloon(x=40, y=40, w=50, h=30, tail_x=65, tail_y=110, text="Ciao")
        self.c.add_element(self.balloon)
        self.c.select(self.balloon)
        self.item = self.c.scene.item_for(self.balloon)

    def test_titolo_e_testo_libero_aggiornano_il_modello_durante_il_drag(self) -> None:
        from models.document import TextBox, TitleStyle
        from ui.items import TextBoxItem, TitleItem

        title = TitleStyle(x=20, y=30, w=70, h=24, text="Titolo")
        title_item = TitleItem(title)
        title_item.setPos(35, 48)
        self.assertEqual((title.x, title.y), (35, 48))

        box = TextBox(x=40, y=50, w=70, h=30, text="Testo")
        text_item = TextBoxItem(box)
        text_item.setPos(58, 72)
        self.assertEqual((box.x, box.y), (58, 72))

    def test_proprieta_fumetto_mostrano_testo_prima_di_stile(self) -> None:
        from PySide6.QtWidgets import QGroupBox

        self.w.properties.show_element(self.balloon)
        groups = [
            widget.title()
            for index in range(self.w.properties.body.count())
            if isinstance((widget := self.w.properties.body.itemAt(index).widget()), QGroupBox)
        ]

        self.assertEqual(groups[:3], ["Fumetto", "Testo", "Stile"])

    def test_cursore_a_mano_compare_solo_sulle_maniglie(self) -> None:
        self.balloon.w = 400
        self.balloon.h = 300
        self.item.sync_from_model()
        handle = self.item._handle_rects()["se"].center()
        self.item._update_handle_cursor(handle)
        self.assertTrue(_cursor_is_blue_hand(self.item.cursor()))

        body = QPointF(self.balloon.w / 2, self.balloon.h / 2)
        self.item._update_handle_cursor(body)
        self.assertEqual(self.item.cursor().shape(), Qt.ArrowCursor)

    def test_griglia_visibile_all_avvio_e_sui_nuovi_fumetti(self) -> None:
        from PySide6.QtWidgets import QToolButton

        self.assertTrue(self.c.scene.show_grid)
        grid_button = next(
            button
            for button in self.w.tools_panel.findChildren(QToolButton)
            if button.text() == "Griglia"
        )
        self.assertTrue(grid_button.isChecked())

        self.w.toggle_guide("show_grid", False)
        self.assertFalse(self.c.scene.show_grid)
        self.w.new_document()

        self.assertTrue(self.c.scene.show_grid)
        self.assertTrue(grid_button.isChecked())

    def test_otto_maniglie(self) -> None:
        self.assertEqual(set(self.item._handle_rects()), {"nw", "n", "ne", "e", "se", "s", "sw", "w"})
        self.assertFalse(self.item.tail_handle_rect().isEmpty())
        self.assertEqual(self.item.HANDLE_MM, 2.4)
        self.assertEqual(self.item.TAIL_MM, 3.12)
        self.assertEqual(self.item.CURVE_MM, 2.64)

    def test_ridimensionamento_con_undo(self) -> None:
        center = self.item._handle_rects()["se"].center()
        scene = QPointF(40 + center.x(), 40 + center.y())
        self.item.mousePressEvent(_FakeMouse(center, scene))
        self.assertEqual(self.item._resize_handle, "se")
        self.assertTrue(_cursor_is_blue_hand(self.item.cursor()))
        self.item.mouseMoveEvent(_FakeMouse(center, QPointF(scene.x() + 12, scene.y() + 8)))
        self.item.mouseReleaseEvent(_FakeMouse(center, QPointF(scene.x() + 12, scene.y() + 8)))
        self.assertTrue(_cursor_is_blue_hand(self.item.cursor()))
        self.assertAlmostEqual(self.balloon.w, 62.0, places=1)
        self.assertAlmostEqual(self.balloon.h, 38.0, places=1)
        self.c.undo.undo()
        self.assertAlmostEqual(self.balloon.w, 50.0, places=1)
        self.assertAlmostEqual(self.balloon.h, 30.0, places=1)

    def test_ridimensionamento_lato_ovest_sposta_origine(self) -> None:
        center = self.item._handle_rects()["w"].center()
        scene = QPointF(40 + center.x(), 40 + center.y())
        self.item.mousePressEvent(_FakeMouse(center, scene))
        self.item.mouseMoveEvent(_FakeMouse(center, QPointF(scene.x() - 10, scene.y())))
        self.item.mouseReleaseEvent(_FakeMouse(center, QPointF(scene.x() - 10, scene.y())))
        self.assertAlmostEqual(self.balloon.x, 30.0, places=1)
        self.assertAlmostEqual(self.balloon.w, 60.0, places=1)

    def test_ridimensionamento_ruotato_segue_il_mouse_e_fissa_lato_opposto(self) -> None:
        self.balloon.rotation_deg = 35.0
        self.item.sync_from_model()
        handle_center = self.item._handle_rects()["e"].center()
        center = QPointF(self.balloon.w / 2, self.balloon.h / 2)
        rotation = QTransform()
        rotation.rotate(self.balloon.rotation_deg)
        press = QPointF(self.balloon.x, self.balloon.y) + center + rotation.map(handle_center - center)
        fixed_local_anchor = QPointF(0, self.balloon.h / 2)
        fixed_anchor = QPointF(self.balloon.x, self.balloon.y) + center + rotation.map(fixed_local_anchor - center)
        delta = QPointF(12, 8)
        local_press = press - QPointF(self.balloon.x, self.balloon.y)
        self.item.mousePressEvent(_FakeMouse(local_press, press))
        self.assertEqual(self.item._resize_handle, "e")
        self.item.mouseMoveEvent(_FakeMouse(local_press + delta, press + delta))
        self.item.mouseReleaseEvent(_FakeMouse(local_press + delta, press + delta))

        self.assertAlmostEqual(self.balloon.w, 50 + rotation.inverted()[0].map(delta).x(), places=5)
        new_anchor = QPointF(self.balloon.w / 2, self.balloon.h / 2)
        new_world_anchor = QPointF(self.balloon.x, self.balloon.y) + new_anchor + rotation.map(
            fixed_local_anchor - new_anchor
        )
        self.assertAlmostEqual(new_world_anchor.x(), fixed_anchor.x(), places=5)
        self.assertAlmostEqual(new_world_anchor.y(), fixed_anchor.y(), places=5)

    def test_inserimento_fumetto_mostra_maniglie_senza_dialogo(self) -> None:
        self.w.controller.edit_text = lambda _element: self.fail("L'inserimento non deve aprire un dialogo modale")
        self.w.add_balloon()

        selected = self.c.selection
        self.assertIsInstance(selected, Balloon)
        item = self.c.scene.item_for(selected)
        self.assertTrue(item.isSelected())
        self.assertEqual(len(item._handle_rects()), 8)

    def test_nuvoletta_nuova_usa_due_bolle_di_coda(self) -> None:
        self.w.add_balloon("cloud")

        selected = self.c.selection
        self.assertIsInstance(selected, Balloon)
        self.assertEqual(selected.tail_dots, 2)

    def test_coda_trascinabile_con_undo(self) -> None:
        center = self.item.tail_handle_center()
        scene = QPointF(self.balloon.tail_x, self.balloon.tail_y)
        self.item.mousePressEvent(_FakeMouse(center, scene))
        self.assertTrue(self.item._tail_drag)
        self.item.mouseMoveEvent(_FakeMouse(center, QPointF(130, 160)))
        self.item.mouseReleaseEvent(_FakeMouse(center, QPointF(130, 160)))
        self.assertAlmostEqual(self.balloon.tail_x, 130.0, places=1)
        self.assertAlmostEqual(self.balloon.tail_y, 160.0, places=1)
        self.c.undo.undo()
        self.assertAlmostEqual(self.balloon.tail_x, 65.0, places=1)

    def test_coda_esplosione_visibile_e_maniglia_trascinabile(self) -> None:
        import core.render as R

        self.balloon.kind = "burst"
        self.balloon.tail_base_t = None
        self.item.sync_from_model()
        outline = R.balloon_outline_path(self.balloon)
        path = R.balloon_path(self.balloon)
        attach = R.tail_attachment_point(self.balloon)

        self.assertGreater(path.boundingRect().bottom(), outline.boundingRect().bottom())
        self.assertAlmostEqual(
            R.balloon_outline_path(self.balloon).pointAtPercent(
                R.tail_attachment_parameter(self.balloon, attach)
            ).x(),
            attach[0],
            delta=0.1,
        )
        self.assertEqual(self.item._handle_at(self.item.tail_handle_center()), "tail")

        handle = self.item.tail_handle_center()
        target = QPointF(130.0, 160.0)
        self.item.mousePressEvent(_FakeMouse(handle, QPointF(self.balloon.tail_x, self.balloon.tail_y)))
        self.assertTrue(self.item._tail_drag)
        self.item.mouseMoveEvent(_FakeMouse(handle, target))
        self.item.mouseReleaseEvent(_FakeMouse(handle, target))
        self.assertAlmostEqual(self.balloon.tail_x, target.x(), places=1)
        self.assertAlmostEqual(self.balloon.tail_y, target.y(), places=1)

    def test_contorno_unico_senza_bordo_sul_punto_di_attacco(self) -> None:
        import core.render as R
        from PySide6.QtGui import QImage, QPainter

        self.balloon.text = ""
        self.balloon.fill = "#ff0000"
        self.balloon.border_color = "#000000"
        self.balloon.tail_curve = 0.0
        for kind in ("oval", "rect", "burst"):
            with self.subTest(kind=kind):
                self.balloon.kind = kind
                self.balloon.tail_base_t = None
                attach = R.tail_attachment_point(self.balloon)
                path = R.balloon_path(self.balloon)
                self.assertEqual(len(path.toSubpathPolygons()), 1)

                image = QImage(240, 200, QImage.Format_ARGB32)
                image.fill(Qt.transparent)
                painter = QPainter(image)
                painter.scale(2.0, 2.0)
                R.draw_balloon(painter, self.balloon)
                painter.end()

                self.assertEqual(
                    image.pixelColor(round(attach[0] * 2), round(attach[1] * 2)).name(),
                    "#ff0000",
                )

    def test_cambio_tipo_esplosione_inizializza_coda_assente(self) -> None:
        self.balloon.tail_x = 0.0
        self.balloon.tail_y = 0.0

        self.c.set_balloon_kind(self.balloon, "burst")

        self.assertAlmostEqual(self.balloon.tail_x, self.balloon.x + self.balloon.w * 0.6)
        self.assertAlmostEqual(self.balloon.tail_y, self.balloon.y + self.balloon.h + 8.0)

    def test_coda_curva_riflette_il_drag_e_non_limita_il_valore(self) -> None:
        import core.render as R
        from PySide6.QtWidgets import QDoubleSpinBox

        self.balloon.tail_curve = 0.0
        self.balloon.tail_curve_t = 0.5
        self.w.properties.show_element(self.balloon)
        attach = R.tail_attachment_point(self.balloon)
        dx = self.balloon.tail_x - attach[0]
        dy = self.balloon.tail_y - attach[1]
        length = (dx * dx + dy * dy) ** 0.5
        normal_x, normal_y = -dy / length, dx / length
        target = QPointF(
            attach[0] + dx * 0.72 + normal_x * length * 0.4,
            attach[1] + dy * 0.72 + normal_y * length * 0.4,
        )
        handle = self.item.curve_handle_center()
        local_target = QPointF(target.x() - self.balloon.x, target.y() - self.balloon.y)

        self.item.mousePressEvent(_FakeMouse(handle, self.item.mapToScene(handle)))
        self.item.mouseMoveEvent(_FakeMouse(local_target, target))
        self.item.mouseReleaseEvent(_FakeMouse(local_target, target))

        spins = self.w.properties.findChildren(QDoubleSpinBox, "balloonTailCurve")
        self.assertTrue(spins)
        spin = spins[-1]
        self.assertGreater(self.balloon.tail_curve, 1.0)
        self.assertEqual(spin.decimals(), 2)
        self.assertAlmostEqual(spin.value(), round(self.balloon.tail_curve, 2), places=2)
        self.assertLess(spin.minimum(), -1e300)
        self.assertGreater(spin.maximum(), 1e300)

        spin.setValue(-2.5)
        self.assertAlmostEqual(self.balloon.tail_curve, -2.5)

    def test_maniglia_curva_controlla_posizione_e_curvatura_per_tutti_i_tail(self) -> None:
        import core.render as R

        for kind in ("oval", "rect", "cloud", "dashed", "radio", "burst"):
            with self.subTest(kind=kind):
                self.balloon.kind = kind
                self.balloon.tail_base_t = None
                self.balloon.tail_curve = 0.0
                self.balloon.tail_curve_t = 0.5
                self.item.sync_from_model()
                attach = R.tail_attachment_point(self.balloon)
                end = QPointF(self.balloon.tail_x, self.balloon.tail_y)
                dx, dy = end.x() - attach[0], end.y() - attach[1]
                length = (dx * dx + dy * dy) ** 0.5
                normal_x, normal_y = -dy / length, dx / length
                target = QPointF(
                    attach[0] + dx * 0.72 + normal_x * length * 0.2,
                    attach[1] + dy * 0.72 + normal_y * length * 0.2,
                )
                handle = self.item.curve_handle_center()
                local_target = QPointF(target.x() - self.balloon.x, target.y() - self.balloon.y)

                self.item.mousePressEvent(_FakeMouse(handle, self.item.mapToScene(handle)))
                self.assertTrue(self.item._curve_drag)
                self.item.mouseMoveEvent(_FakeMouse(local_target, target))
                self.item.mouseReleaseEvent(_FakeMouse(local_target, target))

                control = R.tail_control_point(self.balloon)
                self.assertAlmostEqual(self.balloon.tail_curve_t, 0.72, delta=0.01)
                self.assertAlmostEqual(control[0], target.x(), delta=0.01)
                self.assertAlmostEqual(control[1], target.y(), delta=0.01)
                self.c.undo.undo()
                self.assertAlmostEqual(self.balloon.tail_curve_t, 0.5)
                self.assertAlmostEqual(self.balloon.tail_curve, 0.0)

    def test_pallino_iniziale_vicino_ma_staccato_dal_balloon(self) -> None:
        import core.render as R

        for kind in ("cloud", "dashed"):
            with self.subTest(kind=kind):
                self.balloon.kind = kind
                self.balloon.tail_base_t = None
                self.balloon.tail_curve = 0.0
                attach = R.tail_attachment_point(self.balloon)
                radius = max(0.8, min(self.balloon.w, self.balloon.h) * (0.09 if kind == "cloud" else 0.11))
                first = R.tail_centerline_point(
                    self.balloon,
                    min(0.9, (radius + 0.8) / ((self.balloon.tail_x - attach[0]) ** 2 + (self.balloon.tail_y - attach[1]) ** 2) ** 0.5),
                )
                path = R.balloon_path(self.balloon)
                self.assertFalse(R.balloon_outline_path(self.balloon).contains(QPointF(*first)))
                self.assertTrue(path.contains(QPointF(*first)))

    def test_contorno_nuvoletta_indipendente_dai_parametri_della_coda(self) -> None:
        import core.render as R

        self.balloon.kind = "cloud"
        initial = R.balloon_outline_path(self.balloon)
        self.balloon.tail_dots = 12
        self.balloon.tail_curve = 1.4
        self.balloon.tail_curve_t = 0.8
        self.balloon.tail_base_t = 0.35
        self.assertEqual(R.balloon_outline_path(self.balloon), initial)

    def test_nuvoletta_ha_lobi_morbidi_e_contorno(self) -> None:
        import core.render as R

        self.balloon.kind = "cloud"
        outline = R.balloon_outline_path(self.balloon)
        x, y, width, height = self.balloon.x, self.balloon.y, self.balloon.w, self.balloon.h

        self.assertTrue(outline.contains(QPointF(x + width * 0.50, y + height * 0.08)))
        self.assertTrue(outline.contains(QPointF(x + width * 0.08, y + height * 0.55)))
        self.assertTrue(outline.contains(QPointF(x + width * 0.52, y + height * 0.90)))
        self.assertFalse(outline.contains(QPointF(x + width * 0.48, y + height * 0.01)))
        self.assertFalse(outline.contains(QPointF(x + width * 0.35, y + height * 0.16)))

    def test_attacco_coda_trascinabile_sul_contorno_con_undo(self) -> None:
        import core.render as R

        outline = R.balloon_outline_path(self.balloon)
        target = outline.pointAtPercent(0.25)
        handle = self.item.tail_base_handle_center()
        local_target = QPointF(target.x() - self.balloon.x, target.y() - self.balloon.y)

        self.item.mousePressEvent(_FakeMouse(handle, self.item.mapToScene(handle)))
        self.assertTrue(self.item._tail_base_drag)
        self.item.mouseMoveEvent(_FakeMouse(local_target, target))
        self.item.mouseReleaseEvent(_FakeMouse(local_target, target))

        self.assertIsNotNone(self.balloon.tail_base_t)
        attached = R.tail_attachment_point(self.balloon)
        self.assertAlmostEqual(attached[0], target.x(), delta=0.1)
        self.assertAlmostEqual(attached[1], target.y(), delta=0.1)
        self.c.undo.undo()
        self.assertIsNone(self.balloon.tail_base_t)

    def test_base_coda_rientra_nel_contorno_a_ogni_angolazione(self) -> None:
        import core.render as R

        for kind in ("oval", "rect", "radio"):
            for base_width in (6.0, 30.0):
                with self.subTest(kind=kind, base_width=base_width):
                    self.balloon.kind = kind
                    self.balloon.tail_base_mm = base_width
                    outline = R.balloon_outline_path(self.balloon)
                    for parameter in (0.0, 0.03, 0.12, 0.25, 0.4, 0.5, 0.63, 0.8, 0.93, 0.99):
                        with self.subTest(parameter=parameter):
                            self.balloon.tail_base_t = parameter
                            start, end, _contour_arc = R._tail_base_points(
                                outline,
                                parameter,
                                max(1.0, base_width / 2.0),
                            )
                            self.assertTrue(outline.contains(QPointF(*start)))
                            self.assertTrue(outline.contains(QPointF(*end)))

    def test_numero_pallini_modificabile_dalle_proprieta(self) -> None:
        from PySide6.QtWidgets import QSpinBox

        self.balloon.kind = "cloud"
        self.w.properties.show_element(self.balloon)
        spin = self.w.properties.findChild(QSpinBox, "balloonTailDots")

        self.assertIsNotNone(spin)
        self.assertFalse(spin.isHidden())
        spin.setValue(8)
        self.assertEqual(self.balloon.tail_dots, 8)

    def test_fumetto_bloccato_non_si_ridimensiona(self) -> None:
        self.balloon.locked = True
        self.item.sync_from_model()
        self.assertIsNone(self.item._handle_at(self.item._handle_rects()["se"].center()))

    def test_menu_contestuale_blocca_posizione_senza_modifica_testo(self) -> None:
        from PySide6.QtWidgets import QGraphicsItem, QMenu

        menu = QMenu()
        self.c.populate_context_menu(menu, self.item)
        actions = {action.text(): action for action in menu.actions()}

        self.assertNotIn("Modifica testo…", actions)
        self.assertIn("Blocca in posizione", actions)
        actions["Blocca in posizione"].trigger()
        self.assertTrue(self.balloon.locked)
        self.assertFalse(self.item.flags() & QGraphicsItem.ItemIsMovable)

        menu = QMenu()
        self.c.populate_context_menu(menu, self.item)
        unlock = next(action for action in menu.actions() if action.text() == "Sblocca posizione")
        unlock.trigger()
        self.assertFalse(self.balloon.locked)

    def test_menu_contestuale_mostra_solo_azioni_gruppo_disponibili(self) -> None:
        from PySide6.QtWidgets import QMenu
        from models.document import Panel

        def action_names() -> set[str]:
            menu = QMenu()
            self.c.populate_context_menu(menu, self.item)
            return {action.text() for action in menu.actions()}

        self.assertNotIn("Raggruppa selezione", action_names())
        self.assertNotIn("Separa gruppo", action_names())

        panel = Panel(x=120, y=80, w=45, h=30)
        self.c.add_element(panel)
        self.c.select(self.balloon)
        panel_item = self.c.scene.item_for(panel)
        panel_item.setSelected(True)
        self.assertIn("Raggruppa selezione", action_names())
        self.assertNotIn("Separa gruppo", action_names())

        self.c.group_selection()
        self.assertIn("Separa gruppo", action_names())

    def test_menu_contestuale_blocca_tutti_gli_elementi_selezionati(self) -> None:
        from PySide6.QtWidgets import QGraphicsItem, QMenu
        from models.document import Panel

        panel = Panel(x=120, y=80, w=45, h=30)
        self.c.add_element(panel)
        panel_item = self.c.scene.item_for(panel)
        self.item.setSelected(True)
        panel_item.setSelected(True)

        menu = QMenu()
        self.c.populate_context_menu(menu, self.item)
        actions = {action.text(): action for action in menu.actions()}
        actions["Blocca in posizione"].trigger()

        self.assertTrue(self.balloon.locked)
        self.assertTrue(panel.locked)
        self.assertFalse(self.item.flags() & QGraphicsItem.ItemIsMovable)
        self.assertFalse(panel_item.flags() & QGraphicsItem.ItemIsMovable)
        self.c.undo.undo()
        self.assertFalse(self.balloon.locked)
        self.assertFalse(panel.locked)
        self.c.undo.redo()
        self.assertTrue(self.balloon.locked)
        self.assertTrue(panel.locked)

        menu = QMenu()
        self.c.populate_context_menu(menu, self.item)
        actions = {action.text(): action for action in menu.actions()}
        self.assertIn("Sblocca posizione", actions)
        actions["Sblocca posizione"].trigger()
        self.assertFalse(self.balloon.locked)
        self.assertFalse(panel.locked)

    def test_menu_contestuale_sblocca_tutti_gli_elementi_selezionati(self) -> None:
        from PySide6.QtWidgets import QMenu
        from models.document import Panel

        panel = Panel(x=120, y=80, w=45, h=30, locked=True)
        self.balloon.locked = True
        self.c.add_element(panel)
        panel_item = self.c.scene.item_for(panel)
        self.item.setSelected(True)
        panel_item.setSelected(True)

        menu = QMenu()
        self.c.populate_context_menu(menu, self.item)
        action = next(action for action in menu.actions() if action.text() == "Sblocca posizione")

        action.trigger()

        self.assertFalse(self.balloon.locked)
        self.assertFalse(panel.locked)

    def test_clic_destro_mantiene_la_selezione_multipla_per_lo_sblocco(self) -> None:
        from unittest.mock import patch
        from PySide6.QtWidgets import QGraphicsView, QMenu
        from models.document import Panel

        panel = Panel(x=120, y=80, w=45, h=30, locked=True)
        self.balloon.locked = True
        self.c.add_element(panel)
        panel_item = self.c.scene.item_for(panel)
        self.item.setSelected(True)
        panel_item.setSelected(True)

        class RightClick:
            @staticmethod
            def button():
                return Qt.RightButton

        with patch.object(QGraphicsView, "mousePressEvent"):
            self.w.view.mousePressEvent(RightClick())

        self.c.scene.clearSelection()
        self.w.view._restore_context_selection_for_item(self.c.scene, panel_item)
        self.assertEqual(
            {id(element) for element in self.c.selected_elements()},
            {id(self.balloon), id(panel)},
        )

        menu = QMenu()
        self.c.populate_context_menu(menu, panel_item)
        action = next(action for action in menu.actions() if action.text() == "Sblocca posizione")
        action.trigger()

        self.assertFalse(self.balloon.locked)
        self.assertFalse(panel.locked)

    def test_menu_contestuale_ignora_overlay_guide_e_include_riordino(self) -> None:
        from PySide6.QtWidgets import QMenu

        position = QPointF(self.balloon.x + self.balloon.w / 2, self.balloon.y + self.balloon.h / 2)
        self.assertEqual(type(self.c.scene.itemAt(position, QTransform())).__name__, "GuidesItem")
        self.assertIs(self.w.view._context_item_at(position), self.item)

        menu = QMenu()
        self.c.populate_context_menu(menu, self.w.view._context_item_at(position))
        actions = {action.text(): action for action in menu.actions()}
        self.assertIn("Porta in primo piano", actions)
        self.assertIn("Sposta dietro", actions)
        self.assertIn("Sposta sul fondo", actions)

        lower = Balloon(x=110, y=40, z=0)
        self.c.page.balloons.insert(0, lower)
        self.balloon.z = 0
        self.c.refresh()
        actions["Sposta dietro"].trigger()
        self.assertLess(self.balloon.z, lower.z)
        self.c.undo.undo()
        self.assertEqual(self.balloon.z, 0)

    def test_lucchetto_visibile_solo_nel_canvas(self) -> None:
        import core.render as R
        from PySide6.QtGui import QImage, QPainter
        from models.document import Panel, TextBox, TitleStyle
        from ui.items import BalloonItem, PanelItem, TextBoxItem, TitleItem

        self.balloon.x = self.balloon.y = 0.0
        self.balloon.locked = True
        self.item.sync_from_model()
        locked_items = (
            BalloonItem(self.balloon),
            PanelItem(Panel(x=0, y=0, w=50, h=30, locked=True)),
            TextBoxItem(TextBox(x=0, y=0, w=50, h=30, locked=True)),
            TitleItem(TitleStyle(x=0, y=0, w=50, h=30, locked=True)),
        )
        for item in locked_items:
            with self.subTest(item=type(item).__name__):
                canvas = QImage(60, 40, QImage.Format_ARGB32)
                canvas.fill(Qt.transparent)
                painter = QPainter(canvas)
                item.paint(painter, None)
                painter.end()
                self.assertEqual(canvas.pixelColor(40, 8).name(), "#f2c94c")

        exported_locked = QImage(60, 40, QImage.Format_ARGB32)
        exported_locked.fill(Qt.transparent)
        painter = QPainter(exported_locked)
        R.draw_balloon(painter, self.balloon)
        painter.end()

        self.balloon.locked = False
        exported_unlocked = QImage(60, 40, QImage.Format_ARGB32)
        exported_unlocked.fill(Qt.transparent)
        painter = QPainter(exported_unlocked)
        R.draw_balloon(painter, self.balloon)
        painter.end()
        for y in range(exported_locked.height()):
            for x in range(exported_locked.width()):
                self.assertEqual(exported_locked.pixel(x, y), exported_unlocked.pixel(x, y))

    def test_titolo_selezionato_mostra_riquadro_tratteggiato(self) -> None:
        from PySide6.QtGui import QImage, QPainter
        from models.document import TitleStyle
        from ui.items import TitleItem

        title = TitleStyle(x=20, y=20, w=70, h=24, text="Titolo", shadow=False, outline_pt=0)
        item = TitleItem(title)
        image = QImage(400, 216, QImage.Format_ARGB32)
        image.fill(Qt.white)
        item.setSelected(True)
        painter = QPainter(image)
        painter.scale(4, 4)
        painter.translate(5, 5)
        item.paint(painter, None)
        painter.end()

        selection_blue_pixels = sum(
            1
            for y in range(image.height())
            for x in range(image.width())
            if (color := image.pixelColor(x, y)).blue() > 180
            and color.red() > 20
            and color.green() > 80
            and color.blue() > color.green() * 1.15
        )
        self.assertGreater(selection_blue_pixels, 20)

    def test_titolo_bounding_rect_copre_banner_e_rotazione(self) -> None:
        import core.render as R
        from core.units import pt_to_mm
        from models.document import TitleStyle
        from ui.items import TitleItem

        title = TitleStyle(
            x=35,
            y=42,
            w=90,
            h=34,
            text="Banner",
            banner=True,
            banner_border_pt=12,
            banner_border_style="zigzag",
            rotation_deg=27,
            shadow=True,
            shadow_offset_mm=8,
        )
        item = TitleItem(title)
        path_bounds = R.title_banner_path(title).boundingRect()
        border_pad = pt_to_mm(title.banner_border_pt) / 2.0
        visible_banner_bounds = path_bounds.adjusted(
            -border_pad, -border_pad, border_pad, border_pad
        )
        scene_bounds = item.mapRectToScene(item.boundingRect())

        rotation = QTransform()
        center = QPointF(title.x + title.w / 2.0, title.y + title.h / 2.0)
        rotation.translate(center.x(), center.y())
        rotation.rotate(title.rotation_deg)
        rotation.translate(-center.x(), -center.y())
        visible_banner_bounds = rotation.mapRect(visible_banner_bounds)

        self.assertTrue(scene_bounds.contains(visible_banner_bounds))

    def test_testo_libero_selezionato_mostra_riquadro_tratteggiato(self) -> None:
        from PySide6.QtGui import QImage, QPainter
        from models.document import TextBox
        from ui.items import TextBoxItem

        box = TextBox(x=20, y=20, w=70, h=24, text="Testo", shadow=False, outline_pt=0)
        item = TextBoxItem(box)
        image = QImage(400, 216, QImage.Format_ARGB32)
        image.fill(Qt.white)
        item.setSelected(True)
        painter = QPainter(image)
        painter.scale(4, 4)
        painter.translate(5, 5)
        item.paint(painter, None)
        painter.end()

        selection_blue_pixels = sum(
            1
            for y in range(image.height())
            for x in range(image.width())
            if (color := image.pixelColor(x, y)).blue() > 180
            and color.red() > 20
            and color.green() > 80
            and color.blue() > color.green() * 1.15
        )
        self.assertGreater(selection_blue_pixels, 20)

    def test_riquadro_testo_libero_segue_font_e_curvatura(self) -> None:
        from models.document import TextBox
        from ui.items import TextBoxItem
        from core.render import textbox_text_bounds

        box = TextBox(
            x=20,
            y=20,
            w=100,
            h=40,
            text="TESTO LUNGO",
            font_size_pt=12,
            shadow=False,
            outline_pt=0,
        )
        item = TextBoxItem(box)
        small_bounds = item.boundingRect()

        box.font_size_pt = 40
        item.sync_from_model()
        large_bounds = item.boundingRect()
        self.assertGreater(large_bounds.width(), small_bounds.width())
        self.assertGreater(large_bounds.height(), small_bounds.height())

        for curvature in (-2.0, 2.0):
            box.curvature = curvature
            item.sync_from_model()
            text_bounds = textbox_text_bounds(box)
            item_bounds = item.boundingRect()
            self.assertLessEqual(item_bounds.left(), text_bounds.x - box.x)
            self.assertLessEqual(item_bounds.top(), text_bounds.y - box.y)
            self.assertGreaterEqual(item_bounds.right(), text_bounds.x - box.x + text_bounds.w)
            self.assertGreaterEqual(item_bounds.bottom(), text_bounds.y - box.y + text_bounds.h)

    def test_curvatura_testo_libero_intervallo_proprieta(self) -> None:
        from models.document import TextBox
        from ui.widgets import SliderRow

        box = TextBox()
        self.w.properties.show_element(box)
        curvature = next(
            row for row in self.w.properties.findChildren(SliderRow) if row.label.text() == "Curvatura"
        )
        self.assertEqual(curvature.spin.minimum(), -10.0)
        self.assertEqual(curvature.spin.maximum(), 10.0)

    def test_spaziatura_lettere_testo_libero_accetta_valori_positivi_e_negativi(self) -> None:
        from models.document import TextBox
        from ui.widgets import SliderRow

        box = TextBox()
        self.w.properties.show_element(box)
        spacing = next(
            row
            for row in self.w.properties.findChildren(SliderRow)
            if row.label.text() == "Spaziatura lettere"
        )
        self.assertEqual(spacing.spin.minimum(), -2.0)
        self.assertEqual(spacing.spin.maximum(), 5.0)
        spacing.spin.setValue(1.25)
        self.assertEqual(box.letter_spacing_mm, 1.25)
        spacing.spin.setValue(-0.75)
        self.assertEqual(box.letter_spacing_mm, -0.75)

    def test_spaziatura_lettere_modifica_tracciato_dritto_e_curvo(self) -> None:
        from core.render import _textbox_curved_paths, _textbox_straight_paths, make_font
        from models.document import TextBox

        box = TextBox(
            text="LETTERE",
            x=20,
            y=20,
            w=100,
            h=60,
            font_family="DejaVu Sans",
            font_size_pt=24,
            uppercase=False,
            shadow=False,
            outline_pt=0,
        )
        font = make_font(box.font_family, box.font_size_pt, box.bold, box.italic, box.uppercase)

        for curvature, path_builder in (
            (0.0, _textbox_straight_paths),
            (0.8, _textbox_curved_paths),
        ):
            with self.subTest(curvature=curvature):
                box.curvature = curvature
                widths = []
                for spacing in (-0.75, 0.0, 1.25):
                    box.letter_spacing_mm = spacing
                    path, _ = path_builder(box, font)
                    widths.append(path.boundingRect().width())
                self.assertLess(widths[0], widths[1])
                self.assertLess(widths[1], widths[2])

    def test_ridimensionamento_testo_libero_mantiene_fermo_il_centro(self) -> None:
        from models.document import TextBox

        box = TextBox(x=40, y=50, w=80, h=30)
        self.c.add_element(box)
        center = (box.x + box.w / 2.0, box.y + box.h / 2.0)
        item = self.c.scene.item_for(box)

        self.c.set_property(box, "w", 120.0, "Cambia larghezza", merge=True)
        self.assertEqual((box.x + box.w / 2.0, box.y + box.h / 2.0), center)
        self.assertEqual(item.pos(), QPointF(20, 50))

        self.c.set_property(box, "h", 50.0, "Cambia altezza", merge=True)
        self.assertEqual((box.x + box.w / 2.0, box.y + box.h / 2.0), center)
        self.assertEqual(item.pos(), QPointF(20, 40))

        self.c.undo.undo()
        self.assertEqual((box.x, box.y, box.w, box.h), (20.0, 50.0, 120.0, 30.0))
        self.c.undo.undo()
        self.assertEqual((box.x, box.y, box.w, box.h), (40.0, 50.0, 80.0, 30.0))

    def test_frecce_spostano_selezione_multipla_e_undo(self) -> None:
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent
        from models.document import Balloon, TextBox

        box = TextBox(x=20, y=30, w=40, h=20)
        balloon = Balloon(x=80, y=50, w=50, h=30, tail_x=105, tail_y=100)
        self.c.add_element(box)
        self.c.add_element(balloon)
        self.c.scene.clearSelection()
        self.c.scene.item_for(box).setSelected(True)
        self.c.scene.item_for(balloon).setSelected(True)
        self.c._on_selection_changed()

        event = QKeyEvent(QEvent.KeyPress, Qt.Key_Right, Qt.NoModifier)
        self.w.view.keyPressEvent(event)

        self.assertTrue(event.isAccepted())
        self.assertEqual(box.x, 21.0)
        self.assertEqual(balloon.x, 81.0)
        self.assertEqual(balloon.tail_x, 106.0)
        self.c.undo.undo()
        self.assertEqual((box.x, balloon.x, balloon.tail_x), (20.0, 80.0, 105.0))

        shifted = QKeyEvent(QEvent.KeyPress, Qt.Key_Down, Qt.ShiftModifier)
        self.w.view.keyPressEvent(shifted)
        self.assertEqual((box.y, balloon.y, balloon.tail_y), (40.0, 60.0, 110.0))

    def test_offset_ombra_testo_libero_aggiorna_anteprima_live(self) -> None:
        from unittest.mock import patch
        from models.document import TextBox
        from ui.items import TextBoxItem

        box = TextBox(text="Ombra", shadow=True)
        self.c.add_element(box)
        item = self.c.scene.item_for(box)
        self.assertIsInstance(item, TextBoxItem)

        with patch.object(item, "sync_from_model", wraps=item.sync_from_model) as sync:
            self.c.set_property(box, "shadow_offset_mm", 6.0, merge=True)

        sync.assert_called()
        self.assertEqual(box.shadow_offset_mm, 6.0)

    def test_trasformazioni_immagine_fumetto_ridisegnano_live(self) -> None:
        from unittest.mock import patch

        balloon = Balloon(
            x=80,
            y=50,
            w=50,
            h=30,
            tail_x=105,
            tail_y=100,
            image_path="immagine-test.png",
        )
        self.c.add_element(balloon)
        item = self.c.scene.item_for(balloon)

        with (
            patch.object(item, "sync_from_model", wraps=item.sync_from_model) as sync,
            patch.object(item, "update", wraps=item.update) as item_update,
            patch.object(self.c.scene, "update", wraps=self.c.scene.update) as scene_update,
        ):
            self.c.set_property(balloon, "image_zoom", 1.75, "Zoom immagine fumetto", merge=True)
            self.c.set_property(balloon, "image_offset_x_mm", 8.0, "Sposta immagine fumetto", merge=True)

        sync.assert_called()
        self.assertGreaterEqual(item_update.call_count, 2)
        scene_update.assert_called()
        self.assertEqual(balloon.image_zoom, 1.75)
        self.assertEqual(balloon.image_offset_x_mm, 8.0)

        self.c.undo.undo()
        self.assertEqual(balloon.image_offset_x_mm, 0.0)
        self.c.undo.undo()
        self.assertEqual(balloon.image_zoom, 1.0)
        self.c.undo.redo()
        self.assertEqual(balloon.image_zoom, 1.75)

    def test_contorno_testo_libero_visibile_su_pagina_bianca(self) -> None:
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QImage, QPainter
        from models.document import TextBox
        from ui.properties import PropertiesPanel
        from ui.widgets import SliderRow

        box = TextBox(
            x=20,
            y=20,
            w=100,
            h=40,
            text="TEST",
            font_size_pt=36,
            color="#ff0000",
            shadow=False,
        )
        self.c.add_element(box)
        properties = PropertiesPanel(self.c)
        properties.show_element(box)
        outline = next(
            row for row in properties.findChildren(SliderRow) if row.label.text() == "Contorno"
        )

        def count_black_pixels() -> int:
            image = QImage(450, 270, QImage.Format_ARGB32)
            image.fill(Qt.white)
            painter = QPainter(image)
            self.c.scene.render(painter, QRectF(0, 0, 450, 270), QRectF(0, 0, 150, 90))
            painter.end()
            return sum(
                1
                for y in range(image.height())
                for x in range(image.width())
                if (color := image.pixelColor(x, y)).red() < 80
                and color.green() < 80
                and color.blue() < 80
            )

        before = count_black_pixels()
        outline.spin.setValue(4.0)
        self.assertGreater(count_black_pixels(), before + 20)

    def test_limiti_testo_libero_contengono_i_glifi_renderizzati(self) -> None:
        from PySide6.QtGui import QImage, QPainter
        from core.render import draw_textbox, textbox_text_bounds
        from models.document import TextBox

        cases = ((0.0, 0.0), (-2.0, 0.0), (2.0, 0.0), (0.0, 35.0), (-2.0, -25.0))
        for curvature, rotation in cases:
            box = TextBox(
                x=20,
                y=20,
                w=100,
                h=40,
                text="TESTO",
                font_size_pt=18,
                curvature=curvature,
                rotation_deg=rotation,
                shadow=True,
                shadow_offset_mm=2.3,
                outline_pt=1.5,
            )
            image = QImage(450, 270, QImage.Format_ARGB32)
            image.fill(Qt.white)
            painter = QPainter(image)
            painter.scale(3, 3)
            draw_textbox(painter, box)
            painter.end()

            bounds = textbox_text_bounds(box)
            painted = [
                (x, y)
                for y in range(image.height())
                for x in range(image.width())
                if image.pixelColor(x, y).value() < 240
            ]
            self.assertTrue(painted)
            self.assertGreaterEqual(min(x for x, _ in painted), (bounds.x - 1) * 3)
            self.assertGreaterEqual(min(y for _, y in painted), (bounds.y - 1) * 3)
            self.assertLessEqual(max(x for x, _ in painted), (bounds.x + bounds.w + 1) * 3)
            self.assertLessEqual(max(y for _, y in painted), (bounds.y + bounds.h + 1) * 3)

    def test_testo_libero_rispetta_a_capo_sul_canvas(self) -> None:
        from PySide6.QtGui import QImage, QPainter
        from core.render import draw_textbox, textbox_text_bounds
        from models.document import TextBox

        for curvature in (0.0, 0.8):
            with self.subTest(curvature=curvature):
                box = TextBox(
                    x=20,
                    y=20,
                    w=120,
                    h=100,
                    text="UNO\nDUE",
                    font_family="DejaVu Sans",
                    font_size_pt=12,
                    uppercase=False,
                    curvature=curvature,
                    shadow=False,
                    outline_pt=0,
                )
                single_line = TextBox(
                    **{
                        **box.to_dict(),
                        "text": "UNO",
                    }
                )
                bounds = textbox_text_bounds(box)
                single_bounds = textbox_text_bounds(single_line)
                self.assertGreater(bounds.h, single_bounds.h + 2.0)

                image = QImage(600, 600, QImage.Format_ARGB32)
                image.fill(Qt.white)
                painter = QPainter(image)
                painter.scale(3, 3)
                draw_textbox(painter, box)
                painter.end()
                painted_y = [
                    y
                    for y in range(image.height())
                    if any(
                        image.pixelColor(x, y).red() < 200
                        for x in range(image.width())
                    )
                ]
                self.assertTrue(painted_y)
                self.assertGreater(max(painted_y) - min(painted_y), 20)

    def test_curvatura_testo_libero_non_altera_corpo_font(self) -> None:
        from core.render import (
            _textbox_curved_paths,
            _textbox_straight_paths,
            make_font,
        )
        from models.document import TextBox

        box = TextBox(
            x=20,
            y=20,
            w=100,
            h=60,
            text="H",
            font_family="DejaVu Sans",
            font_size_pt=24,
            uppercase=False,
            shadow=False,
            outline_pt=0,
        )
        font = make_font(box.font_family, box.font_size_pt, box.bold, box.italic, box.uppercase)
        straight, _ = _textbox_straight_paths(box, font)
        straight_bounds = straight.boundingRect()

        for curvature in (-0.8, 0.8):
            with self.subTest(curvature=curvature):
                box.curvature = curvature
                curved, _ = _textbox_curved_paths(box, font)
                curved_bounds = curved.boundingRect()
                self.assertAlmostEqual(curved_bounds.width(), straight_bounds.width(), places=5)
                self.assertAlmostEqual(curved_bounds.height(), straight_bounds.height(), places=5)

    def test_rotazione_testo_libero_pivota_al_centro_del_riquadro_selezione(self) -> None:
        from PySide6.QtGui import QTransform
        from core.render import (
            _textbox_curved_paths,
            _textbox_visual_bounds,
            make_font,
            textbox_text_bounds,
        )
        from models.document import TextBox
        from ui.items import TextBoxItem

        box = TextBox(
            x=20,
            y=20,
            w=110,
            h=70,
            text="LARGO\nCORTO",
            font_family="DejaVu Sans",
            font_size_pt=18,
            uppercase=False,
            curvature=0.7,
            rotation_deg=32,
            shadow=True,
            shadow_offset_mm=3,
            outline_pt=2,
        )
        font = make_font(box.font_family, box.font_size_pt, box.bold, box.italic, box.uppercase)
        text_path, shadow_path = _textbox_curved_paths(box, font)
        selection_bounds = _textbox_visual_bounds(text_path, shadow_path, box)
        center = selection_bounds.center()

        expected_rotation = QTransform()
        expected_rotation.translate(center.x(), center.y())
        expected_rotation.rotate(box.rotation_deg)
        expected_rotation.translate(-center.x(), -center.y())
        expected_text = expected_rotation.map(text_path)
        expected_shadow = expected_rotation.map(shadow_path)
        expected_bounds = _textbox_visual_bounds(expected_text, expected_shadow, box)
        actual = textbox_text_bounds(box)
        self.assertAlmostEqual(actual.x, expected_bounds.x(), places=5)
        self.assertAlmostEqual(actual.y, expected_bounds.y(), places=5)
        self.assertAlmostEqual(actual.w, expected_bounds.width(), places=5)
        self.assertAlmostEqual(actual.h, expected_bounds.height(), places=5)

        item = TextBoxItem(box)
        self.assertTrue(item.transform().isIdentity())

    def test_allineamento_maniglie_coordinate_locali(self) -> None:
        # Il centro della maniglia della coda mappato in coordinate di scena deve coincidere con (tail_x, tail_y)
        scene_tail = self.item.mapToScene(self.item.tail_handle_center())
        self.assertAlmostEqual(scene_tail.x(), self.balloon.tail_x, places=2)
        self.assertAlmostEqual(scene_tail.y(), self.balloon.tail_y, places=2)

    def test_spostamento_fumetto_sposta_anche_coda(self) -> None:
        old_bx, old_by = self.balloon.x, self.balloon.y
        old_tx, old_ty = self.balloon.tail_x, self.balloon.tail_y
        # Sposta l'item di (25, 15)
        self.item.setPos(old_bx + 25.0, old_by + 15.0)
        self.item.mouseReleaseEvent(_FakeMouse(QPointF(0, 0), QPointF(0, 0)))
        self.assertAlmostEqual(self.balloon.x, old_bx + 25.0, places=1)
        self.assertAlmostEqual(self.balloon.y, old_by + 15.0, places=1)
        self.assertAlmostEqual(self.balloon.tail_x, old_tx + 25.0, places=1)
        self.assertAlmostEqual(self.balloon.tail_y, old_ty + 15.0, places=1)

    def test_font_toolbar_e_azioni(self) -> None:
        self.assertEqual(self.balloon.font_family, "Bubble Sans")
        initial_size = self.balloon.font_size_pt
        self.w.font_increase(2.0)
        self.assertAlmostEqual(self.balloon.font_size_pt, initial_size + 2.0, places=1)
        self.w.font_decrease(1.0)
        self.assertAlmostEqual(self.balloon.font_size_pt, initial_size + 1.0, places=1)
        self.w.font_toggle_bold()
        self.assertTrue(self.balloon.bold)
        self.w.font_toggle_italic()
        self.assertTrue(self.balloon.italic)
        self.w.font_toggle_uppercase()
        self.assertTrue(self.balloon.uppercase)
        self.w._set_font_family("Liberation Sans")
        self.assertEqual(self.balloon.font_family, "Liberation Sans")

    def test_auto_fit_del_testo_cresce_con_il_fumetto_e_rispetta_i_margini(self) -> None:
        from core import render

        text = "Una frase abbastanza lunga\nsu due righe"
        small_size = render.max_fitted_font_size(text, "DejaVu Sans", 35, 18, line_spacing=1.12)
        large_size = render.max_fitted_font_size(text, "DejaVu Sans", 70, 38, line_spacing=1.12)
        self.assertGreater(large_size, small_size)

        font = render.make_font("DejaVu Sans", small_size)
        layout = render.layout_text(text, font, 35, line_spacing=1.12)
        self.assertLessEqual(render.text_height_mm(text, font, 35, 1.12), 18)
        self.assertTrue(
            all(
                layout.lineAt(index).naturalTextWidth() * render.layout_to_units(font) <= 35
                for index in range(layout.lineCount())
            )
        )

    def test_padding_minimo_di_due_pixel_in_base_alla_scala_di_rendering(self) -> None:
        from PySide6.QtGui import QImage, QPainter
        from core import render

        self.balloon.padding_mm = 0.0
        self.balloon.border_pt = 0.0
        image = QImage(800, 800, QImage.Format_ARGB32)
        painter = QPainter(image)
        for scale, expected_mm in ((4.0, 0.5), (20.0, 0.1)):
            painter.save()
            painter.resetTransform()
            painter.scale(scale, scale)
            pad_x, pad_y = render._balloon_text_padding_mm(painter, self.balloon)
            painter.restore()
            self.assertAlmostEqual(pad_x, expected_mm, places=3)
            self.assertAlmostEqual(pad_y, expected_mm, places=3)

        self.balloon.border_pt = 1.8
        painter.scale(4.0, 4.0)
        pad_x, pad_y = render._balloon_text_padding_mm(painter, self.balloon)
        painter.end()
        expected = 0.5 + render.pt_to_mm(self.balloon.border_pt) / 2.0
        self.assertAlmostEqual(pad_x, expected, places=3)
        self.assertAlmostEqual(pad_y, expected, places=3)

    def test_auto_fit_disattivato_mantiene_il_corpo_manual_e_lo_riduce_se_serve(self) -> None:
        from core import render

        manual_size = render.fitted_font_size(
            "Testo breve",
            "DejaVu Sans",
            18,
            70,
            30,
            line_spacing=1.12,
            min_size_pt=1.0,
        )
        small_size = render.fitted_font_size(
            "Testo molto lungo da contenere nel fumetto",
            "DejaVu Sans",
            36,
            24,
            12,
            line_spacing=1.12,
            min_size_pt=1.0,
        )
        self.assertAlmostEqual(manual_size, 18)
        self.assertLess(small_size, 36)

    def test_modifica_corpo_fumetto_disattiva_auto_fit_e_rispetta_il_contenitore(self) -> None:
        from core import render

        self.w.properties.show_element(self.balloon)
        body_row = self.w.properties._balloon_font_size_row
        auto_fit = self.w.properties._balloon_auto_size_check
        self.assertIsNotNone(body_row)
        self.assertIsNotNone(auto_fit)
        body_row.spin.setValue(18.0)

        self.assertFalse(self.balloon.auto_size)
        self.assertFalse(auto_fit.isChecked())
        fitted_size = render.fitted_font_size(
            self.balloon.text,
            self.balloon.font_family,
            self.balloon.font_size_pt,
            self.balloon.w,
            self.balloon.h,
            self.balloon.bold,
            self.balloon.italic,
            line_spacing=1.12,
            min_size_pt=1.0,
            uppercase=self.balloon.uppercase,
        )
        self.assertLessEqual(fitted_size, self.balloon.font_size_pt)

    def test_ridimensionamento_selezione_testo_libero_segue_il_font(self) -> None:
        from core.render import textbox_text_bounds
        from models.document import TextBox

        box = TextBox(
            x=40,
            y=60,
            w=100,
            h=30,
            text="TESTO LIBERO",
            font_size_pt=12,
            shadow=False,
            outline_pt=0,
        )
        self.c.add_element(box)
        self.c.select(box)
        selection = self.c.scene._group_selection_item
        small_bounds = selection._selection_rect

        self.c.set_property(box, "font_size_pt", 36.0, merge=True)
        large_bounds = selection._selection_rect
        text_bounds = textbox_text_bounds(box)

        self.assertGreater(large_bounds.width(), small_bounds.width())
        self.assertAlmostEqual(large_bounds.left(), text_bounds.x)
        self.assertAlmostEqual(large_bounds.top(), text_bounds.y)
        self.assertAlmostEqual(large_bounds.width(), text_bounds.w)
        self.assertAlmostEqual(large_bounds.height(), text_bounds.h)

    def test_manuale_incluso_nel_percorso_bundle_e_dialogo(self) -> None:
        import sys
        from unittest.mock import patch

        from ui.documentation_dialog import DocumentationDialog, manual_path

        source_manual = manual_path()
        self.assertTrue(source_manual.is_file())
        self.assertIn("MANUALE.md", source_manual.name)

        with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", "/tmp/FumettoStudio", create=True):
            frozen_manual = manual_path()
            self.assertEqual(frozen_manual, source_manual)

        dlg = DocumentationDialog(self.w)
        self.assertIn("Manuale di Fumetto Studio", dlg.browser.toPlainText())
        dlg.close()

    def test_manuale_dialog(self) -> None:
        from ui.documentation_dialog import DocumentationDialog

        dlg = DocumentationDialog(self.w)
        self.assertIn("Manuale di Fumetto Studio", dlg.browser.toPlainText())
        self.assertIn("Fumetto Studio", dlg.browser.toPlainText())
        dlg.search_edit.setText("balloon")
        dlg.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
