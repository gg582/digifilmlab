#!/usr/bin/env python3
"""
digiFilmLab — Cross-Platform Physical Optical Enlarger, Paper Emulsion & Climate Simulator (GTK3)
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
IS_LINUX = platform.system() == "Linux"
ENGINE_NAME = "digifilmlab-engine.exe" if platform.system() == "Windows" else "digifilmlab-engine"
ENGINE_BIN = APP_DIR / "bin" / ENGINE_NAME

WALLPAPER_SCRIPT = Path.home() / ".local" / "bin" / "set-dual-wallpaper"
DEFAULT_WALLPAPER_OUT = Path.home() / ".local" / "share" / "wallpapers" / "digifilmlab-print.jpg"

BUILTIN_PROFILES = APP_DIR / "profiles"


def get_user_profiles_dir() -> Path:
    if platform.system() == "Windows":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif platform.system() == "Darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "digifilmlab" / "profiles"


USER_PROFILES = get_user_profiles_dir()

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

APERTURES = [2.8, 4.0, 5.6, 8.0, 11.0, 16.0]


def load_profiles(category: str):
    profiles = []
    seen = set()
    for root in (BUILTIN_PROFILES / category, USER_PROFILES / category):
        if not root.is_dir():
            continue
        for fp in sorted(root.glob("*.json")):
            try:
                with fp.open("r", encoding="utf-8") as f:
                    data = json.load(f)
                name = str(data.get("name") or fp.stem)
                if name in seen:
                    name = f"{name} ({fp.stem})"
                seen.add(name)
                data["_filename"] = fp.name
                data["_path"] = str(fp)
                profiles.append((name, data))
            except Exception:
                continue
    return profiles


class DigiFilmLabWindow(Gtk.Window):
    def __init__(self, initial_file=None):
        super().__init__(title="digiFilmLab — Optical Enlarger, Paper Emulsion & Climate Simulator")
        self.set_default_size(1280, 860)
        self.set_border_width(8)

        for cat in ("lenses", "papers", "climates", "metaprofiles"):
            (USER_PROFILES / cat).mkdir(parents=True, exist_ok=True)

        self.tmp_dir = tempfile.mkdtemp(prefix="digifilmlab_")
        self.source_path = None
        self.prepared_jpg = None
        self.preview_path = os.path.join(self.tmp_dir, "preview.jpg")
        self.showing_original = False
        self.zoom_1to1 = False
        self.busy = False
        self.pixbuf_orig = None
        self.pixbuf_proc = None

        self.lens_profiles = load_profiles("lenses")
        self.paper_profiles = load_profiles("papers")
        self.climate_profiles = load_profiles("climates")
        self.metaprofiles = load_profiles("metaprofiles")

        self.active_lens = dict(self.lens_profiles[0][1]) if self.lens_profiles else {"lens_code": "apo"}
        self.active_paper = dict(self.paper_profiles[0][1]) if self.paper_profiles else {}
        self.active_climate = dict(self.climate_profiles[0][1]) if self.climate_profiles else {}

        self._build_ui()
        self.connect("destroy", self._on_destroy)

        if initial_file and os.path.isfile(initial_file):
            self.load_image(initial_file)

    def _build_ui(self):
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.add(root)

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

        main_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        root.pack_start(main_box, True, True, 0)

        preview_frame = Gtk.Frame(label="Optical Print Preview")
        main_box.pack_start(preview_frame, True, True, 0)

        self.scroll = Gtk.ScrolledWindow()
        self.scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        preview_frame.add(self.scroll)

        self.image_widget = Gtk.Image()
        self.scroll.add(self.image_widget)

        ctrl_scroll = Gtk.ScrolledWindow()
        ctrl_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        ctrl_scroll.set_size_request(410, -1)
        main_box.pack_end(ctrl_scroll, False, False, 0)

        ctrl = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        ctrl.set_border_width(8)
        ctrl_scroll.add(ctrl)

        # --- Metaprofile ---
        ctrl.pack_start(self._section_label("Metaprofile (Scenario Preset Bundle)"), False, False, 0)
        self.cmb_meta = Gtk.ComboBoxText()
        self.cmb_meta.append_text("-- Select Optimal Scenario Metaprofile --")
        for name, _ in self.metaprofiles:
            self.cmb_meta.append_text(name)
        self.cmb_meta.set_active(0)
        self.cmb_meta.connect("changed", self._on_meta_changed)
        ctrl.pack_start(self.cmb_meta, False, False, 0)

        meta_io = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        b_lm = Gtk.Button(label="Load Metaprofile...")
        b_lm.connect("clicked", self._on_load_meta)
        b_sm = Gtk.Button(label="Save Metaprofile...")
        b_sm.connect("clicked", self._on_save_meta)
        meta_io.pack_start(b_lm, True, True, 0)
        meta_io.pack_start(b_sm, True, True, 0)
        ctrl.pack_start(meta_io, False, False, 0)

        ctrl.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 3)

        # --- Enlarger Lens Profile ---
        ctrl.pack_start(self._section_label("Enlarger Lens &amp; Coating Profile (JSON)"), False, False, 0)
        self.cmb_lens = Gtk.ComboBoxText()
        for name, _ in self.lens_profiles:
            self.cmb_lens.append_text(name)
        if self.lens_profiles:
            self.cmb_lens.set_active(0)
        self.cmb_lens.connect("changed", self._on_lens_changed)
        ctrl.pack_start(self.cmb_lens, False, False, 0)

        self.lbl_coating = Gtk.Label(label="")
        self.lbl_coating.set_xalign(0.0)
        self.lbl_coating.set_ellipsize(3)
        ctrl.pack_start(self.lbl_coating, False, False, 0)

        lens_io = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        b_ll = Gtk.Button(label="Load Lens JSON...")
        b_ll.connect("clicked", self._on_load_lens)
        b_sl = Gtk.Button(label="Save Lens JSON...")
        b_sl.connect("clicked", self._on_save_lens)
        lens_io.pack_start(b_ll, True, True, 0)
        lens_io.pack_start(b_sl, True, True, 0)
        ctrl.pack_start(lens_io, False, False, 0)

        self.cmb_film = self._add_combo(ctrl, "Source Film Format", [x[0] for x in FILM_FORMATS], 0)
        self.cmb_print = self._add_combo(ctrl, "Print Size", [x[0] for x in PRINT_SIZES], 3)
        self.cmb_fstop = self._add_combo(ctrl, "Aperture", [f"f/{f:.1f}" for f in APERTURES], 2)
        self.cmb_fstop.connect("changed", self._on_exposure_ctrl_changed)

        self.chk_glass_tint = Gtk.CheckButton(label="Glass & Coating Spectral Tint (Beer-Lambert)")
        self.chk_glass_tint.set_active(True)
        ctrl.pack_start(self.chk_glass_tint, False, False, 1)

        # --- Advanced Manual Darkroom Exposure (Aperture & Timer) ---
        exp_expander = Gtk.Expander(label="Advanced: Manual Exposure & Timer")
        exp_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        exp_box.set_border_width(6)
        exp_expander.add(exp_box)

        self.chk_manual_exp = Gtk.CheckButton(label="Manual Exposure Mode (Override Auto-Time)")
        self.chk_manual_exp.set_active(False)
        self.chk_manual_exp.connect("toggled", self._on_exposure_ctrl_changed)
        exp_box.pack_start(self.chk_manual_exp, False, False, 0)

        self.sld_exp_sec = self._add_slider(exp_box, "Exposure Time (sec, Ref f/5.6 = 10.0s)", 1.0, 120.0, 0.5, 10.0)
        self.sld_exp_sec.connect("value-changed", self._on_exposure_ctrl_changed)

        self.lbl_exp_info = Gtk.Label(label="Std time at f/5.6: 10.0s  |  Delta: +0.00 EV")
        self.lbl_exp_info.set_xalign(0.0)
        exp_box.pack_start(self.lbl_exp_info, False, False, 0)

        btn_sync_std = Gtk.Button(label="Match Standard Time for Current Aperture")
        btn_sync_std.connect("clicked", self._on_sync_std_time)
        exp_box.pack_start(btn_sync_std, False, False, 0)

        self.chk_reciprocity = Gtk.CheckButton(label="Schwarzschild Reciprocity Failure (>15s)")
        self.chk_reciprocity.set_active(True)
        exp_box.pack_start(self.chk_reciprocity, False, False, 0)

        ctrl.pack_start(exp_expander, False, False, 2)

        # --- Enlarger Color Head RGB Filter (CC Density Units) ---
        flt_expander = Gtk.Expander(label="Color Head RGB Filter (CC)")
        flt_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        flt_box.set_border_width(6)
        flt_expander.add(flt_box)

        self.sld_cc_r = self._add_slider(flt_box, "Red Filter (CC)", -30.0, 30.0, 0.5, 0.0)
        self.sld_cc_g = self._add_slider(flt_box, "Green Filter (CC)", -30.0, 30.0, 0.5, 0.0)
        self.sld_cc_b = self._add_slider(flt_box, "Blue Filter (CC)", -30.0, 30.0, 0.5, 0.0)

        btn_reset_cc = Gtk.Button(label="Reset RGB Filter (0 / 0 / 0)")
        btn_reset_cc.connect("clicked", self._on_reset_rgb_filter)
        flt_box.pack_start(btn_reset_cc, False, False, 2)

        ctrl.pack_start(flt_expander, False, False, 2)

        ctrl.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 3)

        # --- Regional Climate & Darkroom Ambient Physics (T, RH, P, Head) ---
        ctrl.pack_start(self._section_label("Darkroom Ambient Physics (T / RH / Pressure)"), False, False, 0)
        self.cmb_climate = Gtk.ComboBoxText()
        for name, _ in self.climate_profiles:
            self.cmb_climate.append_text(name)
        if self.climate_profiles:
            self.cmb_climate.set_active(0)
        self.cmb_climate.connect("changed", self._on_climate_changed)
        ctrl.pack_start(self.cmb_climate, False, False, 0)

        self.cmb_head = self._add_combo(ctrl, "Enlarger Light Head", [
            "Diffuser Head (Color Darkroom Std)",
            "Condenser Head (Callier High Micro-Contrast)",
        ], 0)
        self.sld_temp = self._add_slider(ctrl, "Darkroom Temperature (C)", 10.0, 35.0, 0.5, 20.0)
        self.sld_rh = self._add_slider(ctrl, "Relative Humidity (% RH)", 15.0, 90.0, 1.0, 50.0)
        self.sld_press = self._add_slider(ctrl, "Barometric Pressure (hPa)", 750.0, 1050.0, 1.0, 1013.25)

        ctrl.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 3)

        # --- Paper Emulsion Profile ---
        ctrl.pack_start(self._section_label("Paper Emulsion &amp; Stock Profile (JSON)"), False, False, 0)
        self.cmb_paper = Gtk.ComboBoxText()
        for name, _ in self.paper_profiles:
            self.cmb_paper.append_text(name)
        if self.paper_profiles:
            self.cmb_paper.set_active(0)
        self.cmb_paper.connect("changed", self._on_paper_changed)
        ctrl.pack_start(self.cmb_paper, False, False, 0)

        paper_io = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        b_lp = Gtk.Button(label="Load Paper JSON...")
        b_lp.connect("clicked", self._on_load_paper)
        b_sp = Gtk.Button(label="Save Paper JSON...")
        b_sp.connect("clicked", self._on_save_paper)
        paper_io.pack_start(b_lp, True, True, 0)
        paper_io.pack_start(b_sp, True, True, 0)
        ctrl.pack_start(paper_io, False, False, 0)

        self.sld_scatter = self._add_slider(ctrl, "Paper Subsurface Scatter", 0.0, 0.60, 0.01, 0.10)
        self.sld_radius = self._add_slider(ctrl, "Scatter Length Scale", 0.20, 2.50, 0.05, 0.55)
        self.sld_wlen = self._add_slider(ctrl, "Wavelength Separation (R/G/B)", 0.0, 2.00, 0.05, 1.00)
        self.sld_chroma = self._add_slider(ctrl, "Scanner Chroma Neutralize", 0.0, 1.00, 0.02, 0.22)
        self.sld_density = self._add_slider(ctrl, "Reflective Print Density", 0.0, 1.00, 0.02, 0.18)
        self.sld_dmax = self._add_slider(ctrl, "Paper D-max", 1.90, 2.40, 0.01, 2.28)
        self.sld_pgamma = self._add_slider(ctrl, "Paper Emulsion Gamma", 0.80, 1.25, 0.01, 1.02)
        self.sld_pshoulder = self._add_slider(ctrl, "Paper Highlight Shoulder", 0.00, 0.30, 0.01, 0.06)
        self.sld_plpmm = self._add_slider(ctrl, "Paper Resolution Limit (lp/mm)", 20.0, 100.0, 1.0, 72.0)

        if self.lens_profiles:
            self._apply_lens_dict(self.lens_profiles[0][1])
        if self.paper_profiles:
            self._apply_paper_dict(self.paper_profiles[0][1])

        ctrl.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 6)

        self.btn_render_nosave = Gtk.Button(label="Render Full-Res (No Save)")
        self.btn_render_nosave.connect("clicked", lambda *_: self.render_fullres_nosave())
        ctrl.pack_start(self.btn_render_nosave, False, False, 0)

        self.btn_save = Gtk.Button(label="Render & Save Full-Res Print...")
        self.btn_save.connect("clicked", self._on_save_clicked)
        ctrl.pack_start(self.btn_save, False, False, 0)

        # Linux-only optional feature
        self.btn_wall = None
        if IS_LINUX and WALLPAPER_SCRIPT.is_file():
            self.btn_wall = Gtk.Button(label="Render & Apply as Dual Wallpaper (Linux)")
            self.btn_wall.connect("clicked", self._on_apply_wallpaper_clicked)
            ctrl.pack_start(self.btn_wall, False, False, 0)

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

    def _apply_lens_dict(self, d):
        self.active_lens = dict(d)
        fstop = float(d.get("default_fstop", 5.6))
        if fstop in APERTURES:
            self.cmb_fstop.set_active(APERTURES.index(fstop))
        self.chk_glass_tint.set_active(bool(d.get("glass_tint", True)))
        ctype = d.get("coating_type", "Standard")
        layers = d.get("coating_layers", "-")
        self.lbl_coating.set_text(f"Coating: {ctype} ({layers}L)")

    def _apply_paper_dict(self, p):
        self.active_paper = dict(p)
        self.sld_scatter.set_value(float(p.get("scatter", 0.10)))
        self.sld_radius.set_value(float(p.get("scatter_radius", 0.55)))
        self.sld_wlen.set_value(float(p.get("wavelength_sep", 1.00)))
        self.sld_chroma.set_value(float(p.get("chroma_smooth", 0.22)))
        self.sld_density.set_value(float(p.get("print_density", 0.18)))
        self.sld_dmax.set_value(float(p.get("dmax", 2.28)))
        self.sld_pgamma.set_value(float(p.get("paper_gamma", 1.00)))
        self.sld_pshoulder.set_value(float(p.get("paper_shoulder", 0.06)))
        self.sld_plpmm.set_value(float(p.get("paper_lpmm", 72.0)))

    def _apply_climate_dict(self, c):
        self.active_climate = dict(c)
        self.sld_temp.set_value(float(c.get("temp_c", 20.0)))
        self.sld_rh.set_value(float(c.get("humidity_pct", 50.0)))
        self.sld_press.set_value(float(c.get("pressure_hpa", 1013.25)))

    def _select_by_filename(self, profiles, combo, filename):
        for i, (_, d) in enumerate(profiles):
            if d.get("_filename") == filename:
                combo.set_active(i)
                return True
        return False

    def _apply_metaprofile(self, m):
        if "lens_profile" in m:
            self._select_by_filename(self.lens_profiles, self.cmb_lens, m["lens_profile"])
        if "paper_profile" in m:
            self._select_by_filename(self.paper_profiles, self.cmb_paper, m["paper_profile"])
        if "climate_profile" in m:
            self._select_by_filename(self.climate_profiles, self.cmb_climate, m["climate_profile"])
        if "film_format_idx" in m:
            self.cmb_film.set_active(int(m["film_format_idx"]))
        if "print_size_idx" in m:
            self.cmb_print.set_active(int(m["print_size_idx"]))
        if "fstop" in m and float(m["fstop"]) in APERTURES:
            self.cmb_fstop.set_active(APERTURES.index(float(m["fstop"])))
        if "glass_tint" in m:
            self.chk_glass_tint.set_active(bool(m["glass_tint"]))
        if "paper_overrides" in m and isinstance(m["paper_overrides"], dict):
            self._apply_paper_dict(m["paper_overrides"])
        if "head" in m:
            self.cmb_head.set_active(1 if m["head"] == "condenser" else 0)
        if "manual_exposure" in m:
            self.chk_manual_exp.set_active(bool(m["manual_exposure"]))
        if "exposure_sec" in m:
            self.sld_exp_sec.set_value(float(m["exposure_sec"]))
        if "reciprocity" in m:
            self.chk_reciprocity.set_active(bool(m["reciprocity"]))
        if "filter_cc" in m and isinstance(m["filter_cc"], list) and len(m["filter_cc"]) == 3:
            self.sld_cc_r.set_value(float(m["filter_cc"][0]))
            self.sld_cc_g.set_value(float(m["filter_cc"][1]))
            self.sld_cc_b.set_value(float(m["filter_cc"][2]))
        self._on_exposure_ctrl_changed()
        self.status_bar.set_text(f"Applied metaprofile: {m.get('name', 'Custom')}")

    def _on_exposure_ctrl_changed(self, *_args):
        import math
        fstop = APERTURES[self.cmb_fstop.get_active()]
        std_sec = 10.0 * ((fstop / 5.6) ** 2)
        cur_sec = self.sld_exp_sec.get_value()
        delta_ev = math.log2(max(0.01, cur_sec / std_sec))
        mode = "Manual" if self.chk_manual_exp.get_active() else "Auto (0 EV)"
        self.lbl_exp_info.set_text(f"Std @ f/{fstop:.1f}: {std_sec:.1f}s | {mode} ({delta_ev:+.2f} EV)")

    def _on_reset_rgb_filter(self, _btn):
        self.sld_cc_r.set_value(0.0)
        self.sld_cc_g.set_value(0.0)
        self.sld_cc_b.set_value(0.0)

    def _on_sync_std_time(self, _btn):
        fstop = APERTURES[self.cmb_fstop.get_active()]
        std_sec = min(120.0, max(1.0, 10.0 * ((fstop / 5.6) ** 2)))
        self.sld_exp_sec.set_value(std_sec)
        self._on_exposure_ctrl_changed()

    def _on_meta_changed(self, combo):
        idx = combo.get_active() - 1
        if 0 <= idx < len(self.metaprofiles):
            self._apply_metaprofile(self.metaprofiles[idx][1])

    def _on_lens_changed(self, combo):
        idx = combo.get_active()
        if 0 <= idx < len(self.lens_profiles):
            self._apply_lens_dict(self.lens_profiles[idx][1])

    def _on_paper_changed(self, combo):
        idx = combo.get_active()
        if 0 <= idx < len(self.paper_profiles):
            self._apply_paper_dict(self.paper_profiles[idx][1])

    def _on_climate_changed(self, combo):
        idx = combo.get_active()
        if 0 <= idx < len(self.climate_profiles):
            self._apply_climate_dict(self.climate_profiles[idx][1])

    def _json_dialog(self, title, action, default_dir: Path, default_name=None):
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

    def _on_load_meta(self, _btn):
        path = self._json_dialog("Load Metaprofile JSON", Gtk.FileChooserAction.OPEN, USER_PROFILES / "metaprofiles")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            name = str(data.get("name") or Path(path).stem)
            data["_filename"] = Path(path).name
            self.metaprofiles.append((name, data))
            self.cmb_meta.append_text(name)
            self.cmb_meta.set_active(len(self.metaprofiles))
        except Exception as exc:
            self.status_bar.set_text(f"Failed to load metaprofile: {exc}")

    def _on_save_meta(self, _btn):
        path = self._json_dialog("Save Metaprofile JSON", Gtk.FileChooserAction.SAVE, USER_PROFILES / "metaprofiles", "custom_metaprofile.json")
        if not path:
            return
        if not path.endswith(".json"):
            path += ".json"
        name = Path(path).stem
        data = {
            "name": name,
            "lens_profile": self.active_lens.get("_filename", ""),
            "paper_profile": self.active_paper.get("_filename", ""),
            "climate_profile": self.active_climate.get("_filename", ""),
            "film_format_idx": self.cmb_film.get_active(),
            "print_size_idx": self.cmb_print.get_active(),
            "fstop": APERTURES[self.cmb_fstop.get_active()],
            "glass_tint": self.chk_glass_tint.get_active(),
            "head": "condenser" if self.cmb_head.get_active() == 1 else "diffuser",
            "temp_c": round(self.sld_temp.get_value(), 1),
            "humidity_pct": round(self.sld_rh.get_value(), 1),
            "pressure_hpa": round(self.sld_press.get_value(), 2),
            "manual_exposure": self.chk_manual_exp.get_active(),
            "exposure_sec": round(self.sld_exp_sec.get_value(), 1),
            "reciprocity": self.chk_reciprocity.get_active(),
            "filter_cc": [
                round(self.sld_cc_r.get_value(), 2),
                round(self.sld_cc_g.get_value(), 2),
                round(self.sld_cc_b.get_value(), 2),
            ],
            "paper_overrides": {
                "scatter": round(self.sld_scatter.get_value(), 4),
                "scatter_radius": round(self.sld_radius.get_value(), 4),
                "wavelength_sep": round(self.sld_wlen.get_value(), 4),
                "chroma_smooth": round(self.sld_chroma.get_value(), 4),
                "print_density": round(self.sld_density.get_value(), 4),
                "dmax": round(self.sld_dmax.get_value(), 4),
                "paper_gamma": round(self.sld_pgamma.get_value(), 4),
                "paper_shoulder": round(self.sld_pshoulder.get_value(), 4),
                "paper_lpmm": round(self.sld_plpmm.get_value(), 1),
                "paper_toe": self.active_paper.get("paper_toe", 0.0),
                "paper_rgb": self.active_paper.get("paper_rgb", [1.0, 1.0, 1.0]),
            },
        }
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            data["_filename"] = Path(path).name
            self.metaprofiles.append((name, data))
            self.cmb_meta.append_text(name)
            self.status_bar.set_text(f"Saved metaprofile: {path}")
        except Exception as exc:
            self.status_bar.set_text(f"Failed to save metaprofile: {exc}")

    def _on_load_lens(self, _btn):
        path = self._json_dialog("Load Lens JSON", Gtk.FileChooserAction.OPEN, USER_PROFILES / "lenses")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            name = str(data.get("name") or Path(path).stem)
            data["_filename"] = Path(path).name
            self.lens_profiles.append((name, data))
            self.cmb_lens.append_text(name)
            self.cmb_lens.set_active(len(self.lens_profiles) - 1)
        except Exception as exc:
            self.status_bar.set_text(f"Failed to load lens JSON: {exc}")

    def _on_save_lens(self, _btn):
        path = self._json_dialog("Save Lens JSON", Gtk.FileChooserAction.SAVE, USER_PROFILES / "lenses", "custom_lens.json")
        if not path:
            return
        if not path.endswith(".json"):
            path += ".json"
        name = Path(path).stem
        cur = self.active_lens
        data = {
            "name": name,
            "lens_code": cur.get("lens_code", "apo"),
            "default_fstop": APERTURES[self.cmb_fstop.get_active()],
            "gost_lpmm": cur.get("gost_lpmm", [50.0, 44.0, 36.0]),
            "coating_type": cur.get("coating_type", "Custom"),
            "coating_layers": cur.get("coating_layers", 3),
            "glare": cur.get("glare", 0.001),
            "coating_rgb": cur.get("coating_rgb", [1.0, 1.0, 1.0]),
            "glass_tint": self.chk_glass_tint.get_active(),
        }
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            data["_filename"] = Path(path).name
            self.lens_profiles.append((name, data))
            self.cmb_lens.append_text(name)
            self.cmb_lens.set_active(len(self.lens_profiles) - 1)
            self.status_bar.set_text(f"Saved lens profile: {path}")
        except Exception as exc:
            self.status_bar.set_text(f"Failed to save lens JSON: {exc}")

    def _on_load_paper(self, _btn):
        path = self._json_dialog("Load Paper JSON", Gtk.FileChooserAction.OPEN, USER_PROFILES / "papers")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            name = str(data.get("name") or Path(path).stem)
            data["_filename"] = Path(path).name
            self.paper_profiles.append((name, data))
            self.cmb_paper.append_text(name)
            self.cmb_paper.set_active(len(self.paper_profiles) - 1)
        except Exception as exc:
            self.status_bar.set_text(f"Failed to load paper JSON: {exc}")

    def _on_save_paper(self, _btn):
        path = self._json_dialog("Save Paper JSON", Gtk.FileChooserAction.SAVE, USER_PROFILES / "papers", "custom_paper.json")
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
            "paper_gamma": round(self.sld_pgamma.get_value(), 4),
            "paper_shoulder": round(self.sld_pshoulder.get_value(), 4),
            "paper_lpmm": round(self.sld_plpmm.get_value(), 1),
            "paper_toe": self.active_paper.get("paper_toe", 0.0),
            "paper_rgb": self.active_paper.get("paper_rgb", [1.0, 1.0, 1.0]),
        }
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            data["_filename"] = Path(path).name
            self.paper_profiles.append((name, data))
            self.cmb_paper.append_text(name)
            self.cmb_paper.set_active(len(self.paper_profiles) - 1)
            self.status_bar.set_text(f"Saved paper profile: {path}")
        except Exception as exc:
            self.status_bar.set_text(f"Failed to save paper JSON: {exc}")

    def _collect_args(self, out_path, preview_w=0):
        film_mm = FILM_FORMATS[self.cmb_film.get_active()][1]
        print_mm = PRINT_SIZES[self.cmb_print.get_active()][1]
        fstop = APERTURES[self.cmb_fstop.get_active()]
        lp = self.active_lens
        pp = self.active_paper
        cl = self.active_climate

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
            "--paper-gamma", f"{self.sld_pgamma.get_value():.4f}",
            "--paper-shoulder", f"{self.sld_pshoulder.get_value():.4f}",
            "--paper-lpmm", f"{self.sld_plpmm.get_value():.1f}",
            "--paper-toe", str(pp.get("paper_toe", 0.0)),
            "--glass-tint", "1" if self.chk_glass_tint.get_active() else "0",
            "--temp-c", f"{self.sld_temp.get_value():.2f}",
            "--humidity", f"{self.sld_rh.get_value():.2f}",
            "--pressure", f"{self.sld_press.get_value():.2f}",
            "--head", "condenser" if self.cmb_head.get_active() == 1 else "diffuser",
            "--manual-exposure", "1" if self.chk_manual_exp.get_active() else "0",
            "--exposure-sec", f"{self.sld_exp_sec.get_value():.2f}",
            "--reciprocity", "1" if self.chk_reciprocity.get_active() else "0",
            "--filter-cc", f"{self.sld_cc_r.get_value():.2f},{self.sld_cc_g.get_value():.2f},{self.sld_cc_b.get_value():.2f}",
            "--preview-w", str(preview_w),
            "--quality", "96",
        ]
        prgb = pp.get("paper_rgb")
        if isinstance(prgb, list) and len(prgb) == 3:
            args += ["--paper-rgb", f"{prgb[0]},{prgb[1]},{prgb[2]}"]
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
        for w in (self.btn_preview, self.btn_render_nosave, self.btn_save, self.btn_wall):
            if w is not None:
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
        self._set_busy(True, "Simulating enlarger lens, paper emulsion & viewing light...")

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

    def render_fullres_nosave(self):
        if not self.prepared_jpg or self.busy:
            return
        self._set_busy(True, "Rendering full-resolution optical print (no save)...")

        def worker():
            try:
                full_tmp = os.path.join(self.tmp_dir, "fullres_preview.jpg")
                cmd = self._collect_args(full_tmp, preview_w=0)
                subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                pix_proc = GdkPixbuf.Pixbuf.new_from_file(full_tmp)
                pix_orig = GdkPixbuf.Pixbuf.new_from_file(self.prepared_jpg)
                GLib.idle_add(self._on_fullres_nosave_ready, pix_orig, pix_proc, None)
            except Exception as exc:
                GLib.idle_add(self._on_fullres_nosave_ready, None, None, str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _on_fullres_nosave_ready(self, pix_orig, pix_proc, err):
        if err:
            self._set_busy(False, f"Error: {err}")
            return
        self.pixbuf_orig = pix_orig
        self.pixbuf_proc = pix_proc
        self._refresh_display()
        self._set_busy(False, f"Full-res rendered in memory ({pix_proc.get_width()}x{pix_proc.get_height()}) — not saved")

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
        dlg = Gtk.FileChooserDialog(title="Select Film Scan Image", parent=self, action=Gtk.FileChooserAction.OPEN)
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
        dlg = Gtk.FileChooserDialog(title="Save Full-Resolution Optical Print", parent=self, action=Gtk.FileChooserAction.SAVE)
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
        DEFAULT_WALLPAPER_OUT.parent.mkdir(parents=True, exist_ok=True)
        self._run_full_render(str(DEFAULT_WALLPAPER_OUT), apply_wallpaper=True)

    def _run_full_render(self, out_path, apply_wallpaper=False):
        self._set_busy(True, "Rendering full-resolution optical print...")

        def worker():
            try:
                cmd = self._collect_args(out_path, preview_w=0)
                subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                if apply_wallpaper and IS_LINUX and WALLPAPER_SCRIPT.is_file():
                    subprocess.run([str(WALLPAPER_SCRIPT), out_path], check=True)
                msg = f"Applied to Linux dual monitors: {out_path}" if apply_wallpaper else f"Saved full-res print: {out_path}"
                GLib.idle_add(self._set_busy, False, msg)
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
