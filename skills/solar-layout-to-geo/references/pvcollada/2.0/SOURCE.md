# PVCollada 2.0 schema (vendored)

From https://github.com/pvlib/pvcollada, commit b5529b1 (2026-11-20), folder `schema/PVCollada_2.0/`. BSD 2-Clause license (see LICENSE). COLLADA 1.5 schema copyright The Khronos Group Inc. and Sony Computer Entertainment Inc.

Changes for offline validation, all in `collada_schema_1_5.xsd`:
- the MathML import is removed and `<xs:element ref="math:math"/>` (inside `formula_technique_type`) is replaced by `<xs:any namespace="http://www.w3.org/1998/Math/MathML" processContents="skip"/>`;
- `xml.xsd` is loaded from this folder (`xml.xsd` here is a stub declaring `xml:lang`, `xml:space`, `xml:base`, `xml:id`).

The PVCollada schema and the three Schematron files are unchanged. PV files do not use COLLADA formulas, so these changes do not affect PVCollada validation.
