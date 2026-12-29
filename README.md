# digiFilmLab

Physical optical enlarger and high-grade photographic paper subsurface scattering simulator with a GTK3 GUI.

## Optical Physics Model
- **Enlarger Lens Prescriptions (3D Snell's Law Ray-Tracing + Official Manufacturer MTF/GOST Calibration)**:
  - **Modern APO 50mm f/2.8**: Rodenstock Apo-Rodagon-N 10x MTF class, diffraction-limited (`J1` Bessel Airy disk at Fraunhofer `C/d/F` wavelengths).
  - **Schneider APO-Componon HM 45mm f/4 (6-element 4-group)**: High-Modulation APO with FK51 low-dispersion glass and ultra-flat field (**58 / 54 / 49 lp/mm** class).
  - **Leitz Focotar-2 50mm f/4.5 (5-element 4-group)**: Classic Leica darkroom enlarger legend with high micro-contrast & tonal separation (**52 / 47 / 40 lp/mm** class).
  - **Fujinon-EX 50mm f/2.8 EBC (6-element 4-group)**: 11-layer EBC coating for ultra-low veiling glare and clean RA-4 color separation (**50 / 45 / 39 lp/mm** class).
  - **Minolta C.E. Rokkor-X 50mm f/2.8 (6-element 4-group)**: Achromatic coating with smooth color rendition and flat-field uniformity (**49 / 44 / 37 lp/mm** class).
  - **Meopta Meogon-S 50mm f/2.8 (Czechoslovakia, 6-element 4-group)**: Eastern Bloc pro darkroom flagship (**52 / 46 / 39 lp/mm** class).
  - **Vega-11U 50mm f/2.8 (USSR, 5-element 4-group)**: Soviet 35mm enlarger flagship, GOST calibrated (**50 / 41 / 32 lp/mm**).
  - **Vega-5U 105mm f/4 (USSR, 5-element 4-group)**: Medium-format enlarger with uniform 35mm/6x6 field (**45 / 40 / 35 lp/mm**).
  - **Carl Zeiss Jena Tessar 50mm f/3.5 T (GDR, 4-element 3-group)**: East German T-coated enlarger Tessar (**47 / 34 / 26 lp/mm** class).
  - **Zenitar-M 50mm f/1.7 (Ultron 6-element 5-group)**: KMZ GOST passport calibrated (**43 / 33 / 24 lp/mm** center/mid/edge), asymmetric modified Ultron with STK3/TF3 dispersion.
  - **Volna-9 50mm f/2.8 Macro (6-element 5-group)**: LZOS GOST passport calibrated (**42 / 36 / 30 lp/mm**, 71.4% edge retention), flat-field lanthanum macro prescription.
  - **Tessar / Industar-50U 50mm f/3.5 (4-element 3-group)**: GOST optical bench calibrated (**43 / 27 / 22 lp/mm**), punchy central contrast with classic off-axis astigmatism.
  - **Classic 1970s Double-Gauss 50mm (6-element 4-group)**: Rodagon/El-Nikkor enlarger class (**48 / 42 / 35 lp/mm**).
- **Multi-layer emulsion & paper subsurface scattering**: Kubelka-Munk lateral light transport in Linear Light space (`R > G > B` penetration depth in BaSO4 baryta / TiO2 paper bases) modeling optical dot gain while preserving fine edge detail.
- **Chroma-only scanner neutralization**: Neutralizes minilab scanner RGB chroma grain without blurring luminance detail.
- **Reflective print density (`D-max`)**: Smooth neutral paper highlight shoulder and reflective optical density floor.

## JSON Profiles (Independent Paper & Lens Storage)

Paper stocks and enlarger lenses are stored as standalone JSON files rather than hardcoded presets:
- Built-in profiles: `profiles/papers/*.json` and `profiles/lenses/*.json`
- User custom profiles (auto-loaded at startup):
  - **Linux**: `~/.config/digifilmlab/profiles/{papers,lenses}/`
  - **macOS**: `~/Library/Application Support/digifilmlab/profiles/{papers,lenses}/`
  - **Windows**: `%APPDATA%\digifilmlab\profiles\{papers,lenses}\`

Use **Load / Save Lens JSON** and **Load / Save Paper JSON** directly from the GUI to create and share custom optical profiles.

## Build & Run

Cross-platform (Linux / macOS / Windows MSYS2):
```bash
# Debian/Ubuntu example:
sudo apt install g++ libjpeg-dev python3-gi gir1.2-gtk-3.0

make
python3 digifilmlab.py
```
