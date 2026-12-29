# digiFilmLab — Darkroom Scenario #1 Enlarger & Paper Rankings (Excluding Modern APO)

`digiFilmLab` assumes **real film scans** as input and simulates strictly the **physical darkroom enlargement process** (zero film simulation, zero artificial outdoor sunlight tint):
- **Lens MTF & flat-field retention** (official LZOS/KMZ GOST & manufacturer curves)
- **Actual coating architecture & veiling glare** (single-coat MgF₂, Zeiss T, Soviet MC, Minolta AC, Leitz MC, Schneider HM MC, Fujinon 11-layer EBC)
- **Beer-Lambert glass spectral transmittance** (SCHOTT N-SK16 / N-LaK9 / N-FK51A / F2 & LZOS STK3 / STK9 / TF3)
- **Photo paper emulsion sensitometry & subsurface scattering** (RA-4 / Baryta paper H-D curve, 3-layer spectral response, TiO₂/BaSO₄ lateral scatter, D-max)
- **Darkroom ambient physics (`T °C`, `RH %`, `P hPa`, Condenser/Diffuser head)**:
  - Ciddor/Edlén darkroom air refractive index `n_air(T, P, RH)` injected into 3D Snell ray tracing
  - Humidity-driven gelatin emulsion & paper fiber swelling (increases lateral subsurface scatter length at high RH, tightens at dry RH)
  - Temperature-dependent paper emulsion contrast/kinetics around 20 °C
  - Condenser (Callier micro-contrast) vs Diffuser enlarger head physics

Every #1 combination below is shipped as a built-in JSON Metaprofile under `profiles/metaprofiles/`.

---

## 1. Regional & Seasonal Darkroom Ambient Scenarios (#1 Non-Modern-APO)

| Darkroom Environment | Ambient Physics (`T / RH / P`) | #1 Lens (Coating) | #1 Paper Emulsion | Enlarger Head | Physical Reason |
| :--- | :--- | :--- | :--- | :---: | :--- |
| **Korea / Japan Autumn** | `19 °C / 42% RH / 1018 hPa` (dry, stable) | **Leitz Focotar-2 50mm f/4.5** (Leitz MC) | **Kodak Endura Premier Lustre** | Diffuser | Low humidity keeps gelatin compact and edges crisp; Focotar-2's 5e/4g micro-contrast + Endura Lustre deliver balanced gallery tonality. |
| **Korea / Japan Monsoon Summer** | `27 °C / 82% RH / 1005 hPa` (high swelling) | **Fujinon-EX 50mm f/2.8 EBC** (11-layer EBC) | **Fuji Crystal Archive Glossy** | Condenser | 82% RH swells paper gelatin (+14% lateral scatter); EBC's lowest glare (`0.0003`) + Condenser Callier + Crystal Archive tight scatter (`0.10`) prevent soft muddiness. |
| **Nordic / Russia Winter** | `14 °C / 25% RH / 1024 hPa` (cold, dry, dense air) | **Meopta Meogon-S 50mm f/2.8** (Full MC) | **Fine-Art Baryta Fiber** | Diffuser | Cold dry air tightens emulsion scatter and slightly lowers thermal gamma; Baryta's gentle subsurface scatter and Meogon-S flatness preserve smooth gradation. |
| **Mediterranean Summer** | `28 °C / 48% RH / 1012 hPa` (warm, moderate RH) | **Schneider APO-Componon HM 45mm** (`FK51` ED) | **Fuji Crystal Archive Glossy** | Diffuser | Elevated 28 °C thermal gamma rewards APO-Componon HM's clean `FK51` modulation + Diffuser head to avoid harsh contrast buildup. |
| **UK / Pacific NW Maritime** | `16 °C / 76% RH / 1004 hPa` (cool, humid) | **Leitz Focotar-2 50mm f/4.5** (Leitz MC) | **Fine-Art Baryta Fiber** | Condenser | Cool 16 °C softens emulsion gamma while 76% RH expands scatter; Condenser Callier + Focotar-2 restore midtone bite. |
| **SE Asia Tropical** | `30 °C / 85% RH / 1008 hPa` (hot & very humid) | **Fujinon-EX 50mm f/2.8 EBC** (11-layer EBC) | **Fuji Crystal Archive DPII Pearl** | Condenser | Maximum humidity gelatin swelling (+16% scatter) demands EBC's lowest internal reflection (`0.0003`) to keep micro-edges clean. |
| **Arid High Plateau** | `24 °C / 18% RH / 840 hPa` (ultra-dry, thin air) | **Schneider APO-Componon HM 45mm** (`f/8`) | **Kodak Endura Premier Lustre** | Diffuser | 18% RH contracts paper scatter (-14%) and 840 hPa lowers `n_air`; Endura Lustre + Diffuser prevent overly brittle grain edges. |
| **Temperate Spring** | `18 °C / 58% RH / 1015 hPa` (mild) | **Minolta C.E. Rokkor-X 50mm f/2.8** (AC MC) | **Kodak Endura Premier Lustre** | Diffuser | Near-ideal darkroom conditions let Rokkor-X's smooth AC coating and Endura Lustre's gentle shoulder shine naturally. |
| **ISO Standard Gallery Darkroom** | `20 °C / 50% RH / 1013.25 hPa` | **Fujinon-EX 50mm f/2.8 EBC** (11-layer EBC) | **Fuji Crystal Archive Glossy** | Diffuser | Pure neutral baseline: highest blue coating transmission + lowest glare + cool-clean Crystal Archive emulsion naturally suppress C-41 orange-mask residue. |

---

## 2. Pure Optical Ranking Under C-41 Orange Base Residual Bias (Excluding Modern APO)

Relying strictly on **lens glass Beer-Lambert transmittance**, **actual coating glare**, **MTF flatness**, and **paper emulsion response**:

| Rank | Enlarger Lens | Coating (Glare) | Net Glass+Coat `T_rgb` | Physical Behavior Against C-41 Orange Base |
| :---: | :--- | :--- | :---: | :--- |
| **1** | **Fujinon-EX 50mm f/2.8 EBC** | 11-layer EBC (`0.0003`) | `1.0072 / 1.0000 / 0.9934` | Highest blue coating transmission (`coat_B 1.008`) + lowest veiling glare cleanly cut through orange-masked shadow haze. |
| **2** | **Schneider APO-Componon HM 45mm f/4** | HM 7-layer MC (`0.0005`) | `1.0062 / 1.0000 / 0.9933` | `N-FK51A` ED glass preserves short wavelengths with #1 corner flatness (`84.5%` retention). |
| **3** | **Meopta Meogon-S 50mm f/2.8** | Full 5-layer MC (`0.0008`) | `1.0073 / 1.0000 / 0.9940` | Slightly higher blue throughput than Focotar-2 with clean flat-field MC (#1 Eastern Bloc). |
| **4** | **Leitz Focotar-2 50mm f/4.5** | Leitz 5-layer MC (`0.0007`) | `1.0074 / 1.0000 / 0.9935` | Best midtone dimensionality; slight `STK9` blue absorption places it just behind Fujinon/Meogon on pure neutrality. |
| **5** | **Classic 1970s Double-Gauss** *(Rodagon/El-Nikkor)* | Early 3-layer MC (`0.0018`) | `1.0074 / 1.0000 / 0.9908` | Neutral 1970s darkroom baseline without compounding orange warmth. |
| **6** | **Carl Zeiss Jena Tessar 50mm f/3.5 T** | Jena T-Coating (`0.0024`) | **`1.0045 / 1.0000 / 0.9960`** | Thin 4-element `SK16/F2/BK7` stack gives the highest blue neutrality among vintage optics; limited by off-axis astigmatism. |
| **7** | **Minolta C.E. Rokkor-X 50mm f/2.8** | AC 7-layer MC (`0.0009`) | `1.0135 / 1.0000 / 0.9810` | Inherent warm Rokkor bias stacks with C-41 orange mask (double-warming). |
| **8** | **MC Volna-9 50mm f/2.8 Macro** | Soviet 3-layer MC (`0.0022`) | `1.0081 / 1.0000 / 0.9896` | #1 Soviet C-41 performer via full MC + flat-field macro, with mild `STK9` warmth. |
| **9** | **Vega-11U 50mm / Vega-5U 105mm** | Single-coat MgF₂ (`0.0038/0.0034`) | `1.0085 / 1.0000 / 0.9884` | High GOST resolution, but single-layer glare softens orange-masked shadows. |
| **10** | **MC Zenitar-M 50mm f/1.7 (Ultron)** | KMZ 3-layer MC (`0.0032`) | `1.0087 / 1.0000 / 0.9861` | `TF3` dense flint blue absorption compounds C-41 warmth + off-axis roll-off. |
| **11** | **Industar-50U / 50-2 50mm f/3.5** | Early Single / Bare (`0.0055`) | `1.0025 / 1.0000 / 0.9980` | Neutral thin glass, but highest veiling glare lowers shadow contrast. |
