#!/usr/bin/env python3
"""
digiFilmLab — Physical Optical Enlarger & Paper Subsurface Scattering Simulator (GTK3)
"""
import os
import shutil
import subprocess
import tempfile
import threading
import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk, GdkPixbuf, GLib

APP_DIR = os.path.dirname(os.path.abspath(__file__))
ENGINE_BIN = os.path.join(APP_DIR, "bin", "digifilmlab-engine")
WALLPAPER_SCRIPT = os.path.expanduser("~/.local/bin/set-dual-wallpaper")
DEFAULT_WALLPAPER_OUT = os.path.expanduser("~/.local/share/wallpapers/digifilmlab-print.jpg")

FILM_FORMATS = [
    ("35mm Full Frame (36mm)", 36.0),
    ("6x4.5 Medium Format (56mm)", 56.0),
    ("6x7 Medium Format (70mm)", 70.0),
]

PRINT_SIZES = [
    ("5R (127 x 178 mm)", 178.0),
    ("8R (203 x 305 mm)", 304.8),
    ("10R (254 x 381 mm)", 381.0),
    ("12R (305 x 457 mm)", 457.2),
    ("16R (406 x 508 mm)", 508.0),
    ("20R (508 x 610 mm)", 610.0),
]

LENS_MODELS = [
    ("Modern APO 50mm f/2.8 (Apo-Rodagon-N)", "apo"),
    ("Schneider APO-Componon HM 45mm f/4 (6e/4g)", "componon"),
    ("Leitz Focotar-2 50mm f/4.5 (5e/4g)", "focotar2"),
    ("Meopta Meogon-S 50mm f/2.8 (CZ 6e/4g)", "meogon"),
    ("Fujinon-EX 50mm f/2.8 EBC (6e/4g)", "fujinon"),
    ("Minolta C.E. Rokkor-X 50mm f/2.8 (6e/4g)", "rokkor"),
    ("Vega-11U 50mm f/2.8 (USSR 5e/4g)", "vega11u"),
    ("Vega-5U 105mm f/4 (USSR MF 5e/4g)", "vega5u"),
    ("Volna-9 50mm f/2.8 Macro (USSR 6e/5g)", "volna9"),
    ("Zenitar-M 50mm f/1.7 (Ultron 6e/5g)", "ultron"),
    ("Carl Zeiss Jena Tessar 50mm f/3.5 T (GDR 4e/3g)", "czjtessar"),
    ("Tessar / Industar-50U 50mm f/3.5 (4e/3g)", "tessar"),
    ("Classic 1970s Double-Gauss 50mm (6e/4g)", "classic"),
]

APERTURES = [2.8, 4.0, 5.6, 8.0, 11.0]

PAPER_PRESETS = {
    "Crystal Archive Glossy (Pro)": {
        "scatter": 0.10, "scatter_radius": 0.55, "wavelength_sep": 1.00,
        "chroma_smooth": 0.22, "print_density": 0.18, "dmax": 2.28,
    },
    "Endura Silk / Lustre (Pro)": {
        "scatter": 0.14, "scatter_radius": 0.70, "wavelength_sep": 1.10,
        "chroma_smooth": 0.28, "print_density": 0.24, "dmax": 2.18,
    },
    "Baryta Fiber Matte (Fine-Art)": {
        "scatter": 0.20, "scatter_radius": 0.90, "wavelength_sep": 1.25,
        "chroma_smooth": 0.32, "print_density": 0.30, "dmax": 2.08,
    },
}


class DigiFilmLabWindow(Gtk.Window):
    def __init__(self, initial_file=None):
        super().__init__(title="digiFilmLab — Optical Enlarger & Paper Print Simulator")
        self.set_default_size(1240, 800)
        self.set_border_width(8)

        self.tmp_dir = tempfile.mkdtemp(prefix="digifilmlab_")
        self.source_path = None
        self.prepared_jpg = None
        self.preview_path = os.path.join(self.tmp_dir, "preview.jpg")
        self.showing_original = False
        self.zoom_1to1 = False
        self.busy = False
        self.pixbuf_orig = None
        self.pixbuf_proc = None

        self._build_ui()
        self.connect("destroy", self._on_destroy)

        if initial_file and os.path.isfile(initial_file):
            self.load_image(initial_file)
        else:
            default_img = os.path.expanduser("~/사진/1796626506.jpg")
            if os.path.isfile(default_img):
                self.load_image(default_img)

    def _build_ui(self):
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.add(root)

        # Top toolbar
        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        root.pack_start(toolbar, False, False, 0)

        btn_open = Gtk.Button(label="Open Film Scan...")
        btn_open.connect("clicked", self._on_open_clicked)
        toolbar.pack_start(btn_open, False, False, 0)

        self.btn_compare = Gtk.ToggleButton(label="Show Original")
        self.btn_compare.connect("toggled", self._on_toggle_original)
        toolbar.pack_start(self.btn_compare, False, False, 0)

        self.btn_zoom = Gtk.ToggleButton(label="1:1 Detail Crop")
        self.btn_zoom.connect("toggled", self._on_toggle_zoom)
        toolbar.pack_start(self.btn_zoom, False, False, 0)

        self.lbl_file = Gtk.Label(label="No file loaded")
        self.lbl_file.set_xalign(0.0)
        self.lbl_file.set_ellipsize(3)
        toolbar.pack_start(self.lbl_file, True, True, 8)

        self.btn_preview = Gtk.Button(label="Update Preview")
        self.btn_preview.connect("clicked", lambda *_: self.render_preview())
        toolbar.pack_end(self.btn_preview, False, False, 0)

        # Main split area
        main_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        root.pack_start(main_box, True, True, 0)

        # Left: Preview canvas
        preview_frame = Gtk.Frame(label="Optical Print Preview")
        main_box.pack_start(preview_frame, True, True, 0)

        self.scroll = Gtk.ScrolledWindow()
        self.scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        preview_frame.add(self.scroll)

        self.image_widget = Gtk.Image()
        self.scroll.add(self.image_widget)

        # Right: Controls panel
        ctrl_scroll = Gtk.ScrolledWindow()
        ctrl_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        ctrl_scroll.set_size_request(360, -1)
        main_box.pack_end(ctrl_scroll, False, False, 0)

        ctrl = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        ctrl.set_border_width(8)
        ctrl_scroll.add(ctrl)

        # Preset selector
        ctrl.pack_start(self._section_label("Paper Stock Preset"), False, False, 0)
        self.cmb_preset = Gtk.ComboBoxText()
        for name in PAPER_PRESETS:
            self.cmb_preset.append_text(name)
        self.cmb_preset.set_active(0)
        self.cmb_preset.connect("changed", self._on_preset_changed)
        ctrl.pack_start(self.cmb_preset, False, False, 0)

        # Enlarger optics
        ctrl.pack_start(self._section_label("Enlarger Optics"), False, False, 4)

        self.cmb_film = self._add_combo(ctrl, "Film Format", [x[0] for x in FILM_FORMATS], 0)
        self.cmb_print = self._add_combo(ctrl, "Print Size", [x[0] for x in PRINT_SIZES], 3)
        self.cmb_lens = self._add_combo(ctrl, "Enlarger Lens", [x[0] for x in LENS_MODELS], 0)
        self.cmb_fstop = self._add_combo(ctrl, "Aperture", [f"f/{f:.1f}" for f in APERTURES], 2)

        # Paper subsurface & wavelength physics
        ctrl.pack_start(self._section_label("Paper Scattering &amp; Wavelength Physics"), False, False, 4)

        self.sld_scatter = self._add_slider(ctrl, "Paper Subsurface Scatter", 0.0, 0.60, 0.01, 0.10)
        self.sld_radius = self._add_slider(ctrl, "Scatter Length Scale", 0.20, 2.50, 0.05, 0.55)
        self.sld_wlen = self._add_slider(ctrl, "Wavelength Separation (R/G/B)", 0.0, 2.00, 0.05, 1.00)
        self.sld_chroma = self._add_slider(ctrl, "Scanner Chroma Neutralize", 0.0, 1.00, 0.02, 0.22)
        self.sld_density = self._add_slider(ctrl, "Reflective Print Density", 0.0, 1.00, 0.02, 0.18)
        self.sld_dmax = self._add_slider(ctrl, "Paper D-max", 1.90, 2.40, 0.01, 2.28)

        self.chk_glass_tint = Gtk.CheckButton(label="Glass & Coating Spectral Tint (Beer-Lambert)")
        self.chk_glass_tint.set_active(True)
        ctrl.pack_start(self.chk_glass_tint, False, False, 2)

        # Export actions
        ctrl.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 6)

        self.btn_save = Gtk.Button(label="Render & Save Full-Res Print...")
        self.btn_save.connect("clicked", self._on_save_clicked)
        ctrl.pack_start(self.btn_save, False, False, 0)

        self.btn_wall = Gtk.Button(label="Render & Apply as Dual Wallpaper")
        self.btn_wall.connect("clicked", self._on_apply_wallpaper_clicked)
        ctrl.pack_start(self.btn_wall, False, False, 0)

        # Status bar
        self.status_bar = Gtk.Label(label="Ready")
        self.status_bar.set_xalign(0.0)
        root.pack_end(self.status_bar, False, False, 0)

    def _section_label(self, text):
        lbl = Gtk.Label()
        lbl.set_markup(f"<b>{text}</b>")
        lbl.set_xalign(0.0)
        return lbl

    def _add_combo(self, parent, label, items, active_idx):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        lbl = Gtk.Label(label=label)
        lbl.set_xalign(0.0)
        box.pack_start(lbl, False, False, 0)
        cmb = Gtk.ComboBoxText()
        for it in items:
            cmb.append_text(it)
        cmb.set_active(active_idx)
        box.pack_start(cmb, False, False, 0)
        parent.pack_start(box, False, False, 0)
        return cmb

    def _add_slider(self, parent, label, lo, hi, step, val):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        lbl = Gtk.Label(label=label)
        lbl.set_xalign(0.0)
        val_lbl = Gtk.Label(label=f"{val:.2f}")
        hdr.pack_start(lbl, True, True, 0)
        hdr.pack_end(val_lbl, False, False, 0)
        box.pack_start(hdr, False, False, 0)

        adj = Gtk.Adjustment(value=val, lower=lo, upper=hi, step_increment=step, page_increment=step * 5)
        scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=adj)
        scale.set_draw_value(False)
        scale.connect("value-changed", lambda s: val_lbl.set_text(f"{s.get_value():.2f}"))
        box.pack_start(scale, False, False, 0)
        parent.pack_start(box, False, False, 0)
        return scale

    def _on_preset_changed(self, combo):
        name = combo.get_active_text()
        if name in PAPER_PRESETS:
            p = PAPER_PRESETS[name]
            self.sld_scatter.set_value(p["scatter"])
            self.sld_radius.set_value(p["scatter_radius"])
            self.sld_wlen.set_value(p["wavelength_sep"])
            self.sld_chroma.set_value(p["chroma_smooth"])
            self.sld_density.set_value(p["print_density"])
            self.sld_dmax.set_value(p["dmax"])

    def _collect_args(self, out_path, preview_w=0):
        film_mm = FILM_FORMATS[self.cmb_film.get_active()][1]
        print_mm = PRINT_SIZES[self.cmb_print.get_active()][1]
        lens = LENS_MODELS[self.cmb_lens.get_active()][1]
        fstop = APERTURES[self.cmb_fstop.get_active()]
        return [
            ENGINE_BIN,
            "--in", self.prepared_jpg,
            "--out", out_path,
            "--film-mm", str(film_mm),
            "--print-mm", str(print_mm),
            "--lens", lens,
            "--fstop", str(fstop),
            "--scatter", f"{self.sld_scatter.get_value():.3f}",
            "--scatter-radius", f"{self.sld_radius.get_value():.3f}",
            "--wavelength-sep", f"{self.sld_wlen.get_value():.3f}",
            "--chroma-smooth", f"{self.sld_chroma.get_value():.3f}",
            "--print-density", f"{self.sld_density.get_value():.3f}",
            "--dmax", f"{self.sld_dmax.get_value():.3f}",
            "--glass-tint", "1" if self.chk_glass_tint.get_active() else "0",
            "--preview-w", str(preview_w),
            "--quality", "96",
        ]

    def _set_busy(self, busy, msg):
        self.busy = busy
        for w in (self.btn_preview, self.btn_save, self.btn_wall):
            w.set_sensitive(not busy)
        self.status_bar.set_text(msg)

    def load_image(self, path):
        self.source_path = path
        self.lbl_file.set_text(os.path.basename(path))
        ext = os.path.splitext(path)[1].lower()
        if ext in (".jpg", ".jpeg"):
            self.prepared_jpg = path
        else:
            self.prepared_jpg = os.path.join(self.tmp_dir, "input_conv.jpg")
            subprocess.run(["magick", path, "-auto-orient", "-quality", "98", self.prepared_jpg], check=True)
        self.render_preview()

    def render_preview(self):
        if not self.prepared_jpg or self.busy:
            return
        self._set_busy(True, "Simulating optical enlargement & paper subsurface scattering...")

        def worker():
            try:
                # Generate matching-size original preview once and simulated preview
                orig_prev = os.path.join(self.tmp_dir, "orig_preview.jpg")
                cmd = self._collect_args(self.preview_path, preview_w=1600)
                subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                pix_proc = GdkPixbuf.Pixbuf.new_from_file(self.preview_path)

                pw, ph = pix_proc.get_width(), pix_proc.get_height()
                pix_orig = GdkPixbuf.Pixbuf.new_from_file_at_scale(self.prepared_jpg, pw, ph, True)
                GLib.idle_add(self._on_preview_ready, pix_orig, pix_proc, None)
            except Exception as exc:
                GLib.idle_add(self._on_preview_ready, None, None, str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _on_preview_ready(self, pix_orig, pix_proc, err):
        if err:
            self._set_busy(False, f"Error: {err}")
            return
        self.pixbuf_orig = pix_orig
        self.pixbuf_proc = pix_proc
        self._refresh_display()
        self._set_busy(False, f"Preview ready ({pix_proc.get_width()}x{pix_proc.get_height()})")

    def _refresh_display(self):
        pix = self.pixbuf_orig if self.showing_original else self.pixbuf_proc
        if pix is None:
            return
        if self.zoom_1to1:
            self.image_widget.set_from_pixbuf(pix)
        else:
            alloc = self.scroll.get_allocation()
            tw = max(400, alloc.width - 24)
            th = max(300, alloc.height - 24)
            scale = min(tw / pix.get_width(), th / pix.get_height(), 1.0)
            nw = max(1, int(pix.get_width() * scale))
            nh = max(1, int(pix.get_height() * scale))
            scaled = pix.scale_simple(nw, nh, GdkPixbuf.InterpType.BILINEAR)
            self.image_widget.set_from_pixbuf(scaled)

    def _on_toggle_original(self, btn):
        self.showing_original = btn.get_active()
        self._refresh_display()

    def _on_toggle_zoom(self, btn):
        self.zoom_1to1 = btn.get_active()
        self._refresh_display()

    def _on_open_clicked(self, _btn):
        dlg = Gtk.FileChooserDialog(
            title="Select Film Scan Image",
            parent=self,
            action=Gtk.FileChooserAction.OPEN,
        )
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.OK)
        flt = Gtk.FileFilter()
        flt.set_name("Images (JPEG, PNG, TIFF)")
        for pat in ("*.jpg", "*.jpeg", "*.JPG", "*.JPEG", "*.png", "*.tif", "*.tiff"):
            flt.add_pattern(pat)
        dlg.add_filter(flt)
        if dlg.run() == Gtk.ResponseType.OK:
            path = dlg.get_filename()
            dlg.destroy()
            self.load_image(path)
        else:
            dlg.destroy()

    def _on_save_clicked(self, _btn):
        if not self.prepared_jpg or self.busy:
            return
        dlg = Gtk.FileChooserDialog(
            title="Save Full-Resolution Optical Print",
            parent=self,
            action=Gtk.FileChooserAction.SAVE,
        )
        dlg.set_do_overwrite_confirmation(True)
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_SAVE, Gtk.ResponseType.OK)
        base = os.path.splitext(os.path.basename(self.source_path))[0]
        dlg.set_current_name(f"{base}-optical-print.jpg")
        if dlg.run() == Gtk.ResponseType.OK:
            out_path = dlg.get_filename()
            dlg.destroy()
            self._run_full_render(out_path, apply_wallpaper=False)
        else:
            dlg.destroy()

    def _on_apply_wallpaper_clicked(self, _btn):
        if not self.prepared_jpg or self.busy:
            return
        os.makedirs(os.path.dirname(DEFAULT_WALLPAPER_OUT), exist_ok=True)
        self._run_full_render(DEFAULT_WALLPAPER_OUT, apply_wallpaper=True)

    def _run_full_render(self, out_path, apply_wallpaper=False):
        self._set_busy(True, "Rendering full-resolution optical print...")

        def worker():
            try:
                cmd = self._collect_args(out_path, preview_w=0)
                subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                if apply_wallpaper and os.path.isfile(WALLPAPER_SCRIPT):
                    subprocess.run([WALLPAPER_SCRIPT, out_path], check=True)
                msg = f"Applied to dual monitors: {out_path}" if apply_wallpaper else f"Saved full-res print: {out_path}"
                GLib.idle_add(self._set_busy, False, msg)
            except Exception as exc:
                GLib.idle_add(self._set_busy, False, f"Render error: {exc}")

        threading.Thread(target=worker, daemon=True).start()

    def _on_destroy(self, _w):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)
        Gtk.main_quit()


if __name__ == "__main__":
    import sys
    init_file = sys.argv[1] if len(sys.argv) > 1 else None
    win = DigiFilmLabWindow(initial_file=init_file)
    win.show_all()
    Gtk.main()
