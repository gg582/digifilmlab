#!/usr/bin/env python3
"""
digiFilmLab — Cross-Platform Physical Optical Enlarger & Paper Print Simulator (GTK3)
"""
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GdkPixbuf, GLib

APP_DIR = Path(__file__).resolve().parent
ENGINE_NAME = "digifilmlab-engine.exe" if platform.system() == "Windows" else "digifilmlab-engine"
ENGINE_BIN = APP_DIR / "bin" / ENGINE_NAME

BUILTIN_PAPER_DIR = APP_DIR / "profiles" / "papers"
BUILTIN_LENS_DIR = APP_DIR / "profiles" / "lenses"


def get_user_config_dir() -> Path:
    if platform.system() == "Windows":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif platform.system() == "Darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "digifilmlab" / "profiles"


USER_PAPER_DIR = get_user_config_dir() / "papers"
USER_LENS_DIR = get_user_config_dir() / "lenses"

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

APERTURES = [2.8, 4.0, 5.6, 8.0, 11.0]


def load_json_profiles(builtin_dir: Path, user_dir: Path):
    profiles = []
    seen = set()
    for folder in (builtin_dir, user_dir):
        if not folder.is_dir():
            continue
        for fp in sorted(folder.glob("*.json")):
            try:
                with fp.open("r", encoding="utf-8") as f:
                    data = json.load(f)
                name = str(data.get("name") or fp.stem)
                if name in seen:
                    name = f"{name} ({fp.stem})"
                seen.add(name)
                data["_path"] = str(fp)
                profiles.append((name, data))
            except Exception:
                continue
    return profiles


class DigiFilmLabWindow(Gtk.Window):
    def __init__(self, initial_file=None):
        super().__init__(title="digiFilmLab — Optical Enlarger & Paper Print Simulator")
        self.set_default_size(1240, 820)
        self.set_border_width(8)

        USER_PAPER_DIR.mkdir(parents=True, exist_ok=True)
        USER_LENS_DIR.mkdir(parents=True, exist_ok=True)

        self.tmp_dir = tempfile.mkdtemp(prefix="digifilmlab_")
        self.source_path = None
        self.prepared_jpg = None
        self.preview_path = os.path.join(self.tmp_dir, "preview.jpg")
        self.showing_original = False
        self.zoom_1to1 = False
        self.busy = False
        self.pixbuf_orig = None
        self.pixbuf_proc = None

        self.paper_profiles = load_json_profiles(BUILTIN_PAPER_DIR, USER_PAPER_DIR)
        self.lens_profiles = load_json_profiles(BUILTIN_LENS_DIR, USER_LENS_DIR)
        self.active_lens_profile = self.lens_profiles[0][1] if self.lens_profiles else {
            "name": "Modern APO 50mm f/2.8", "lens_code": "apo",
            "default_fstop": 5.6, "gost_lpmm": [80.0, 76.0, 72.0],
            "glare": 0.0, "coating_rgb": [1.0, 1.0, 1.0], "glass_tint": False,
        }

        self._build_ui()
        self.connect("destroy", self._on_destroy)

        if initial_file and os.path.isfile(initial_file):
            self.load_image(initial_file)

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
        ctrl_scroll.set_size_request(380, -1)
        main_box.pack_end(ctrl_scroll, False, False, 0)

        ctrl = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9)
        ctrl.set_border_width(8)
        ctrl_scroll.add(ctrl)

        # --- Enlarger Lens Profile (JSON) ---
        ctrl.pack_start(self._section_label("Enlarger Lens Profile (JSON)"), False, False, 0)
        self.cmb_lens = Gtk.ComboBoxText()
        for name, _ in self.lens_profiles:
            self.cmb_lens.append_text(name)
        if self.lens_profiles:
            self.cmb_lens.set_active(0)
        self.cmb_lens.connect("changed", self._on_lens_profile_changed)
        ctrl.pack_start(self.cmb_lens, False, False, 0)

        lens_io = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        btn_load_lens = Gtk.Button(label="Load Lens JSON...")
        btn_load_lens.connect("clicked", self._on_load_lens_json)
        btn_save_lens = Gtk.Button(label="Save Lens JSON...")
        btn_save_lens.connect("clicked", self._on_save_lens_json)
        lens_io.pack_start(btn_load_lens, True, True, 0)
        lens_io.pack_start(btn_save_lens, True, True, 0)
        ctrl.pack_start(lens_io, False, False, 0)

        self.cmb_film = self._add_combo(ctrl, "Film Format", [x[0] for x in FILM_FORMATS], 0)
        self.cmb_print = self._add_combo(ctrl, "Print Size", [x[0] for x in PRINT_SIZES], 3)
        self.cmb_fstop = self._add_combo(ctrl, "Aperture", [f"f/{f:.1f}" for f in APERTURES], 2)

        self.chk_glass_tint = Gtk.CheckButton(label="Glass & Coating Spectral Tint (Beer-Lambert)")
        self.chk_glass_tint.set_active(bool(self.active_lens_profile.get("glass_tint", True)))
        ctrl.pack_start(self.chk_glass_tint, False, False, 2)

        ctrl.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4)

        # --- Paper Stock Profile (JSON) ---
        ctrl.pack_start(self._section_label("Paper Stock Profile (JSON)"), False, False, 0)
        self.cmb_paper = Gtk.ComboBoxText()
        for name, _ in self.paper_profiles:
            self.cmb_paper.append_text(name)
        if self.paper_profiles:
            self.cmb_paper.set_active(0)
        self.cmb_paper.connect("changed", self._on_paper_profile_changed)
        ctrl.pack_start(self.cmb_paper, False, False, 0)

        paper_io = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        btn_load_paper = Gtk.Button(label="Load Paper JSON...")
        btn_load_paper.connect("clicked", self._on_load_paper_json)
        btn_save_paper = Gtk.Button(label="Save Paper JSON...")
        btn_save_paper.connect("clicked", self._on_save_paper_json)
        paper_io.pack_start(btn_load_paper, True, True, 0)
        paper_io.pack_start(btn_save_paper, True, True, 0)
        ctrl.pack_start(paper_io, False, False, 0)

        # Paper physics sliders
        ctrl.pack_start(self._section_label("Paper Scattering &amp; Wavelength Physics"), False, False, 4)
        self.sld_scatter = self._add_slider(ctrl, "Paper Subsurface Scatter", 0.0, 0.60, 0.01, 0.10)
        self.sld_radius = self._add_slider(ctrl, "Scatter Length Scale", 0.20, 2.50, 0.05, 0.55)
        self.sld_wlen = self._add_slider(ctrl, "Wavelength Separation (R/G/B)", 0.0, 2.00, 0.05, 1.00)
        self.sld_chroma = self._add_slider(ctrl, "Scanner Chroma Neutralize", 0.0, 1.00, 0.02, 0.22)
        self.sld_density = self._add_slider(ctrl, "Reflective Print Density", 0.0, 1.00, 0.02, 0.18)
        self.sld_dmax = self._add_slider(ctrl, "Paper D-max", 1.90, 2.40, 0.01, 2.28)

        if self.paper_profiles:
            self._apply_paper_dict(self.paper_profiles[0][1])

        ctrl.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 6)

        self.btn_save = Gtk.Button(label="Render & Save Full-Res Print...")
        self.btn_save.connect("clicked", self._on_save_clicked)
        ctrl.pack_start(self.btn_save, False, False, 0)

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

    def _apply_paper_dict(self, p):
        self.sld_scatter.set_value(float(p.get("scatter", 0.10)))
        self.sld_radius.set_value(float(p.get("scatter_radius", 0.55)))
        self.sld_wlen.set_value(float(p.get("wavelength_sep", 1.00)))
        self.sld_chroma.set_value(float(p.get("chroma_smooth", 0.22)))
        self.sld_density.set_value(float(p.get("print_density", 0.18)))
        self.sld_dmax.set_value(float(p.get("dmax", 2.28)))

    def _apply_lens_dict(self, d):
        self.active_lens_profile = dict(d)
        fstop = float(d.get("default_fstop", 5.6))
        if fstop in APERTURES:
            self.cmb_fstop.set_active(APERTURES.index(fstop))
        self.chk_glass_tint.set_active(bool(d.get("glass_tint", True)))

    def _on_paper_profile_changed(self, combo):
        idx = combo.get_active()
        if 0 <= idx < len(self.paper_profiles):
            self._apply_paper_dict(self.paper_profiles[idx][1])

    def _on_lens_profile_changed(self, combo):
        idx = combo.get_active()
        if 0 <= idx < len(self.lens_profiles):
            self._apply_lens_dict(self.lens_profiles[idx][1])

    def _json_file_dialog(self, title, action, default_dir: Path, default_name=None):
        dlg = Gtk.FileChooserDialog(title=title, parent=self, action=action)
        btn_ok = Gtk.STOCK_OPEN if action == Gtk.FileChooserAction.OPEN else Gtk.STOCK_SAVE
        dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, btn_ok, Gtk.ResponseType.OK)
        if action == Gtk.FileChooserAction.SAVE:
            dlg.set_do_overwrite_confirmation(True)
            if default_name:
                dlg.set_current_name(default_name)
        if default_dir.is_dir():
            dlg.set_current_folder(str(default_dir))
        flt = Gtk.FileFilter()
        flt.set_name("JSON Profile (*.json)")
        flt.add_pattern("*.json")
        dlg.add_filter(flt)
        path = dlg.get_filename() if dlg.run() == Gtk.ResponseType.OK else None
        dlg.destroy()
        return path

    def _on_load_paper_json(self, _btn):
        path = self._json_file_dialog("Load Paper Profile JSON", Gtk.FileChooserAction.OPEN, USER_PAPER_DIR)
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            name = str(data.get("name") or Path(path).stem)
            data["_path"] = path
            self.paper_profiles.append((name, data))
            self.cmb_paper.append_text(name)
            self.cmb_paper.set_active(len(self.paper_profiles) - 1)
            self.status_bar.set_text(f"Loaded paper profile: {name}")
        except Exception as exc:
            self.status_bar.set_text(f"Failed to load paper JSON: {exc}")

    def _on_save_paper_json(self, _btn):
        path = self._json_file_dialog("Save Paper Profile JSON", Gtk.FileChooserAction.SAVE, USER_PAPER_DIR, "custom_paper.json")
        if not path:
            return
        if not path.endswith(".json"):
            path += ".json"
        name = Path(path).stem
        data = {
            "name": name,
            "scatter": round(self.sld_scatter.get_value(), 4),
            "scatter_radius": round(self.sld_radius.get_value(), 4),
            "wavelength_sep": round(self.sld_wlen.get_value(), 4),
            "chroma_smooth": round(self.sld_chroma.get_value(), 4),
            "print_density": round(self.sld_density.get_value(), 4),
            "dmax": round(self.sld_dmax.get_value(), 4),
        }
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            self.paper_profiles.append((name, data))
            self.cmb_paper.append_text(name)
            self.cmb_paper.set_active(len(self.paper_profiles) - 1)
            self.status_bar.set_text(f"Saved paper profile: {path}")
        except Exception as exc:
            self.status_bar.set_text(f"Failed to save paper JSON: {exc}")

    def _on_load_lens_json(self, _btn):
        path = self._json_file_dialog("Load Lens Profile JSON", Gtk.FileChooserAction.OPEN, USER_LENS_DIR)
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            name = str(data.get("name") or Path(path).stem)
            data["_path"] = path
            self.lens_profiles.append((name, data))
            self.cmb_lens.append_text(name)
            self.cmb_lens.set_active(len(self.lens_profiles) - 1)
            self.status_bar.set_text(f"Loaded lens profile: {name}")
        except Exception as exc:
            self.status_bar.set_text(f"Failed to load lens JSON: {exc}")

    def _on_save_lens_json(self, _btn):
        path = self._json_file_dialog("Save Lens Profile JSON", Gtk.FileChooserAction.SAVE, USER_LENS_DIR, "custom_lens.json")
        if not path:
            return
        if not path.endswith(".json"):
            path += ".json"
        name = Path(path).stem
        cur = self.active_lens_profile
        data = {
            "name": name,
            "lens_code": cur.get("lens_code", "apo"),
            "default_fstop": APERTURES[self.cmb_fstop.get_active()],
            "gost_lpmm": cur.get("gost_lpmm", [50.0, 44.0, 36.0]),
            "glare": cur.get("glare", 0.001),
            "coating_rgb": cur.get("coating_rgb", [1.0, 1.0, 1.0]),
            "glass_tint": self.chk_glass_tint.get_active(),
        }
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            self.lens_profiles.append((name, data))
            self.cmb_lens.append_text(name)
            self.cmb_lens.set_active(len(self.lens_profiles) - 1)
            self.status_bar.set_text(f"Saved lens profile: {path}")
        except Exception as exc:
            self.status_bar.set_text(f"Failed to save lens JSON: {exc}")

    def _collect_args(self, out_path, preview_w=0):
        film_mm = FILM_FORMATS[self.cmb_film.get_active()][1]
        print_mm = PRINT_SIZES[self.cmb_print.get_active()][1]
        fstop = APERTURES[self.cmb_fstop.get_active()]
        lp = self.active_lens_profile
        args = [
            str(ENGINE_BIN),
            "--in", self.prepared_jpg,
            "--out", out_path,
            "--film-mm", str(film_mm),
            "--print-mm", str(print_mm),
            "--lens", str(lp.get("lens_code", "apo")),
            "--fstop", str(fstop),
            "--scatter", f"{self.sld_scatter.get_value():.4f}",
            "--scatter-radius", f"{self.sld_radius.get_value():.4f}",
            "--wavelength-sep", f"{self.sld_wlen.get_value():.4f}",
            "--chroma-smooth", f"{self.sld_chroma.get_value():.4f}",
            "--print-density", f"{self.sld_density.get_value():.4f}",
            "--dmax", f"{self.sld_dmax.get_value():.4f}",
            "--glass-tint", "1" if self.chk_glass_tint.get_active() else "0",
            "--preview-w", str(preview_w),
            "--quality", "96",
        ]
        lpmm = lp.get("gost_lpmm")
        if isinstance(lpmm, list) and len(lpmm) == 3:
            args += ["--lpmm-center", str(lpmm[0]), "--lpmm-mid", str(lpmm[1]), "--lpmm-edge", str(lpmm[2])]
        if "glare" in lp:
            args += ["--glare", str(lp["glare"])]
        coat = lp.get("coating_rgb")
        if isinstance(coat, list) and len(coat) == 3:
            args += ["--coat-rgb", f"{coat[0]},{coat[1]},{coat[2]}"]
        return args

    def _set_busy(self, busy, msg):
        self.busy = busy
        for w in (self.btn_preview, self.btn_save):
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
            magick_bin = shutil.which("magick") or shutil.which("convert")
            if not magick_bin:
                self.status_bar.set_text("Non-JPEG input requires ImageMagick ('magick') in PATH.")
                return
            subprocess.run([magick_bin, path, "-auto-orient", "-quality", "98", self.prepared_jpg], check=True)
        self.render_preview()

    def render_preview(self):
        if not self.prepared_jpg or self.busy:
            return
        self._set_busy(True, "Simulating optical enlargement & paper subsurface scattering...")

        def worker():
            try:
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
            self._run_full_render(out_path)
        else:
            dlg.destroy()

    def _run_full_render(self, out_path):
        self._set_busy(True, "Rendering full-resolution optical print...")

        def worker():
            try:
                cmd = self._collect_args(out_path, preview_w=0)
                subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                GLib.idle_add(self._set_busy, False, f"Saved full-res print: {out_path}")
            except Exception as exc:
                GLib.idle_add(self._set_busy, False, f"Render error: {exc}")

        threading.Thread(target=worker, daemon=True).start()

    def _on_destroy(self, _w):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)
        Gtk.main_quit()


if __name__ == "__main__":
    init_file = sys.argv[1] if len(sys.argv) > 1 else None
    win = DigiFilmLabWindow(initial_file=init_file)
    win.show_all()
    Gtk.main()
