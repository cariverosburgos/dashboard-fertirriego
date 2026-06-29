import io
from pathlib import Path

import pandas as pd
import streamlit as st
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
FASES_PATH = DATA_DIR / "fases_fenologicas.csv"
EXTRACCION_PATH = DATA_DIR / "extraccion_nutricional.csv"

st.set_page_config(page_title="Dashboard de asesoría en fertirriego", layout="wide")

NUTRIENTES = ["N", "P2O5", "K2O", "CaO", "MgO"]
EFICIENCIAS_DEFAULT = {"N": 0.80, "P2O5": 0.40, "K2O": 0.40, "CaO": 0.60, "MgO": 0.60}

FERTILIZANTES_DEFAULT = pd.DataFrame([
    {"fertilizante": "Ultrasol Magnit", "N": 11.0, "P2O5": 0.0, "K2O": 0.0, "CaO": 0.0, "MgO": 15.0, "tanque": "Tanque 2"},
    {"fertilizante": "Ultrasol K-Plus", "N": 13.7, "P2O5": 0.0, "K2O": 46.0, "CaO": 0.0, "MgO": 0.0, "tanque": "Tanque 1"},
    {"fertilizante": "Ultrasol Nit One", "N": 25.0, "P2O5": 0.0, "K2O": 5.0, "CaO": 0.0, "MgO": 0.0, "tanque": "Tanque 1"},
])

@st.cache_data
def cargar_bases():
    fases = pd.read_csv(FASES_PATH)
    extraccion = pd.read_csv(EXTRACCION_PATH)
    return fases, extraccion

def masa_suelo_ton_ha(profundidad_m: float, da_ton_m3: float) -> float:
    return 10000 * profundidad_m * da_ton_m3

def calcular_aporte_suelo(inputs: dict, masa_suelo: float) -> dict:
    ca_soluble = inputs["Ca soluble mg/L"] * (inputs["Saturación %"] / 100)
    mg_soluble = inputs["Mg soluble mg/L"] * (inputs["Saturación %"] / 100)
    ca_interc = inputs["Ca interc meq/100g"] * (40.08 / 2) * 10
    mg_interc = inputs["Mg interc meq/100g"] * (24.32 / 2) * 10
    fraccion_efectiva = inputs["Fracción efectiva intercambiable"] / 100
    ca_efectivo = ca_soluble + (ca_interc * fraccion_efectiva)
    mg_efectivo = mg_soluble + (mg_interc * fraccion_efectiva)
    return {
        "N": (inputs["N disponible mg/kg"] * masa_suelo) / 1000,
        "P2O5": (inputs["P disponible mg/kg"] * 2.29 * masa_suelo) / 1000,
        "K2O": (inputs["K disponible mg/kg"] * 1.20 * masa_suelo) / 1000,
        "CaO": (ca_efectivo * 1.40 * masa_suelo) / 1000,
        "MgO": (mg_efectivo * 1.66 * masa_suelo) / 1000,
    }

def calcular_resultados(cultivo, rendimiento_obj, superficie, ancho, largo, fases, extraccion, aporte_suelo, eficiencias, fert_df, riegos_por_fase):
    ext = extraccion[extraccion["cultivo"] == cultivo].set_index("unidad_fertilizante")
    requerimiento = {n: float(ext.loc[n, "extraccion_kg_ton_uf"]) * rendimiento_obj for n in NUTRIENTES}
    dosis = {n: max((requerimiento[n] - aporte_suelo[n]) / eficiencias[n], 0) for n in NUTRIENTES}

    fases_cultivo = fases[fases["cultivo"] == cultivo].copy()
    filas = []
    for _, row in fases_cultivo.iterrows():
        fase = row["fase"]
        filas.append({
            "Fase fenológica": fase,
            "Periodo (días)": row["periodo_dias"],
            "Frecuencia de riego": riegos_por_fase.get(fase, ""),
            "N": dosis["N"] * row["frac_N"],
            "P2O5": dosis["P2O5"] * row["frac_P2O5"],
            "K2O": dosis["K2O"] * row["frac_K2O"],
            "CaO": dosis["CaO"] * row["frac_CaO"],
            "MgO": dosis["MgO"] * row["frac_MgO"],
        })
    dosis_fases = pd.DataFrame(filas)

    fert_rows = []
    superficie_calculo = superficie if superficie > 0 else ancho * largo
    for _, fase_row in dosis_fases.iterrows():
        fase = fase_row["Fase fenológica"]
        riegos = max(int(riegos_por_fase.get(fase, 1) or 1), 1) if str(riegos_por_fase.get(fase, "")).isdigit() else 1
        for _, fert in fert_df.iterrows():
            nutrientes_presentes = [n for n in NUTRIENTES if float(fert[n]) > 0 and float(fase_row[n]) > 0]
            if not nutrientes_presentes:
                continue
            nutriente_obj = nutrientes_presentes[0]
            kg_ha = (float(fase_row[nutriente_obj]) * 100) / float(fert[nutriente_obj])
            kg_superficie = kg_ha * superficie_calculo / 10000
            fert_rows.append({
                "Fase": fase,
                "Fertilizante": fert["fertilizante"],
                "Nutriente base": nutriente_obj,
                "kg/ha etapa": kg_ha,
                "kg/superficie etapa": kg_superficie,
                "kg/práctica de riego": kg_superficie / riegos,
                "Tanque": fert["tanque"],
            })
    fert_calc = pd.DataFrame(fert_rows)
    return requerimiento, dosis, dosis_fases, fert_calc

def crear_pdf(params, requerimiento, aporte_suelo, dosis, dosis_fases, fert_calc):
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=letter, rightMargin=36, leftMargin=36, topMargin=36, bottomMargin=36)
    styles = getSampleStyleSheet()
    elements = [Paragraph("Reporte de asesoría en fertirriego", styles["Title"]), Spacer(1, 10)]
    elements.append(Paragraph(f"Cultivo: {params['cultivo']}", styles["Heading2"]))
    elements.append(Paragraph(f"Rendimiento objetivo: {params['rendimiento']} Ton/ha | Superficie: {params['superficie']} m2", styles["Normal"]))
    elements.append(Spacer(1, 8))

    resumen = [["Nutriente", "Requerimiento kg U.F/ha", "Aporte suelo kg U.F/ha", "Dosis fertirriego kg U.F/ha"]]
    for n in NUTRIENTES:
        resumen.append([n, f"{requerimiento[n]:.1f}", f"{aporte_suelo[n]:.1f}", f"{dosis[n]:.1f}"])
    t = Table(resumen, repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0,0), (-1,0), colors.HexColor("#1f6f54")), ("TEXTCOLOR", (0,0), (-1,0), colors.white), ("GRID", (0,0), (-1,-1), 0.25, colors.grey), ("FONTNAME", (0,0), (-1,0), "Helvetica-Bold")]))
    elements += [t, Spacer(1, 12), Paragraph("Distribución por fase fenológica", styles["Heading2"])]
    tabla_fases = [[str(c) for c in dosis_fases.columns]] + [[f"{x:.1f}" if isinstance(x, float) else str(x) for x in row] for row in dosis_fases.values.tolist()]
    tf = Table(tabla_fases, repeatRows=1)
    tf.setStyle(TableStyle([("BACKGROUND", (0,0), (-1,0), colors.HexColor("#356d9a")), ("TEXTCOLOR", (0,0), (-1,0), colors.white), ("GRID", (0,0), (-1,-1), 0.25, colors.grey), ("FONTSIZE", (0,0), (-1,-1), 7)]))
    elements += [tf, Spacer(1, 12), Paragraph("Dosificación referencial de fertilizantes", styles["Heading2"])]
    if not fert_calc.empty:
        tabla_fert = [[str(c) for c in fert_calc.columns]] + [[f"{x:.2f}" if isinstance(x, float) else str(x) for x in row] for row in fert_calc.values.tolist()]
        ff = Table(tabla_fert, repeatRows=1)
        ff.setStyle(TableStyle([("BACKGROUND", (0,0), (-1,0), colors.HexColor("#9a6d35")), ("TEXTCOLOR", (0,0), (-1,0), colors.white), ("GRID", (0,0), (-1,-1), 0.25, colors.grey), ("FONTSIZE", (0,0), (-1,-1), 7)]))
        elements.append(ff)
    doc.build(elements)
    buffer.seek(0)
    return buffer

fases, extraccion = cargar_bases()
st.title("Dashboard de asesoría en fertirriego")
st.caption("Base técnica editable desde archivos CSV: fases fenológicas y extracción nutricional por cultivo.")

tab_entrada, tab_resultados, tab_base = st.tabs(["1. Ingreso de datos", "2. Resultados", "3. Base de datos actualizable"])

with tab_entrada:
    col1, col2, col3 = st.columns(3)
    cultivos = sorted(fases["cultivo"].dropna().unique())
    with col1:
        cultivo = st.selectbox("Cultivo", cultivos)
        variedad = st.text_input("Variedad/condición", "Kalunga (Casa comercial Enza Zaden).")
        rendimiento = st.number_input("Rendimiento objetivo (Ton/ha)", min_value=0.0, value=100.0, step=1.0)
    with col2:
        superficie = st.number_input("Superficie productiva (m2)", min_value=0.0, value=2500.0, step=100.0)
        largo = st.number_input("Largo de hilera/platabanda (m)", min_value=0.0, value=48.0, step=1.0)
        ancho = st.number_input("Ancho de hilera/platabanda (m)", min_value=0.0, value=0.65, step=0.05)
        margen_lateral = st.number_input("Margen lateral (m)", min_value=0.0, value=2.5, step=0.1)
    with col3:
        margen_paredes = st.number_input("Margen respecto a paredes y cabeceras (m)", min_value=0.0, value=1.0, step=0.1)
        marco_trasplante = st.text_input("Marco de trasplante (m)", "1.4 x 0.4")
        caudal_gotero = st.number_input("Caudal del gotero (L/h)", min_value=0.0, value=0.75, step=0.05)

    st.subheader("Frecuencia de riego por etapa fenológica")
    fases_cultivo = fases[fases["cultivo"] == cultivo]
    riegos_por_fase = {}
    cols = st.columns(4)
    for i, fase in enumerate(fases_cultivo["fase"].tolist()):
        with cols[i % 4]:
            riegos_por_fase[fase] = str(st.number_input(f"N° riegos en etapa: {fase}", min_value=1, value=15, step=1))

    st.subheader("Análisis de suelo")
    c1, c2, c3, c4 = st.columns(4)
    inputs = {}
    with c1:
        inputs["CE Ext. Sat. mS/cm"] = st.number_input("CE extracto saturado (mS/cm)", value=2.2)
        inputs["pH"] = st.number_input("pH", value=6.85)
        inputs["N disponible mg/kg"] = st.number_input("N disponible (mg/kg)", value=12.0)
    with c2:
        inputs["P disponible mg/kg"] = st.number_input("P disponible (mg/kg)", value=10.0)
        inputs["K disponible mg/kg"] = st.number_input("K disponible (mg/kg)", value=80.0)
        inputs["Ca interc meq/100g"] = st.number_input("Ca2+ intercambiable (meq/100g)", value=2.9)
    with c3:
        inputs["Mg interc meq/100g"] = st.number_input("Mg2+ intercambiable (meq/100g)", value=1.6)
        inputs["Ca soluble mg/L"] = st.number_input("Ca2+ extracto soluble (mg/L)", value=154.31)
        inputs["Mg soluble mg/L"] = st.number_input("Mg2+ extracto soluble (mg/L)", value=35.1)
    with c4:
        inputs["Saturación %"] = st.number_input("% saturación", value=33.0)
        inputs["Materia orgánica %"] = st.number_input("Materia orgánica (%)", value=0.5)
        inputs["Profundidad muestreo m"] = st.number_input("Profundidad de muestreo (m)", value=0.25)
        inputs["Densidad aparente ton/m3"] = st.number_input("Densidad aparente (Ton/m3)", value=1.5)
        inputs["Fracción efectiva intercambiable"] = st.slider("Fracción efectiva Ca/Mg intercambiable (%)", 10, 40, 10)

    st.subheader("Eficiencias de fertilización")
    ec = st.columns(5)
    eficiencias = {}
    for i, n in enumerate(NUTRIENTES):
        with ec[i]:
            eficiencias[n] = st.number_input(f"Eficiencia {n}", min_value=0.05, max_value=1.0, value=EFICIENCIAS_DEFAULT[n], step=0.05)

    st.subheader("Fertilizantes disponibles")
    fert_df = st.data_editor(FERTILIZANTES_DEFAULT, num_rows="dynamic", use_container_width=True)

masa = masa_suelo_ton_ha(inputs["Profundidad muestreo m"], inputs["Densidad aparente ton/m3"])
aporte_suelo = calcular_aporte_suelo(inputs, masa)
requerimiento, dosis, dosis_fases, fert_calc = calcular_resultados(cultivo, rendimiento, superficie, ancho, largo, fases, extraccion, aporte_suelo, eficiencias, fert_df, riegos_por_fase)

with tab_resultados:
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Masa de suelo", f"{masa:,.0f} Ton/ha")
    k2.metric("Rendimiento objetivo", f"{rendimiento:,.1f} Ton/ha")
    k3.metric("Superficie", f"{superficie:,.0f} m2")
    k4.metric("Caudal gotero", f"{caudal_gotero:.2f} L/h")

    resumen = pd.DataFrame({
        "Nutriente": NUTRIENTES,
        "Requerimiento kg U.F/ha": [requerimiento[n] for n in NUTRIENTES],
        "Aporte suelo kg U.F/ha": [aporte_suelo[n] for n in NUTRIENTES],
        "Dosis fertirriego kg U.F/ha": [dosis[n] for n in NUTRIENTES],
    })
    st.subheader("Resumen nutricional")
    st.dataframe(resumen.style.format({c: "{:.1f}" for c in resumen.columns if c != "Nutriente"}), use_container_width=True)
    st.bar_chart(resumen.set_index("Nutriente")[["Requerimiento kg U.F/ha", "Aporte suelo kg U.F/ha", "Dosis fertirriego kg U.F/ha"]])

    st.subheader("Distribución de dosis por fase fenológica")
    st.dataframe(dosis_fases.style.format({n: "{:.1f}" for n in NUTRIENTES}), use_container_width=True)

    st.subheader("Dosificación referencial de fertilizantes")
    st.dataframe(fert_calc.style.format({"kg/ha etapa": "{:.2f}", "kg/superficie etapa": "{:.2f}", "kg/práctica de riego": "{:.2f}"}), use_container_width=True)

    excel_buffer = io.BytesIO()
    with pd.ExcelWriter(excel_buffer, engine="openpyxl") as writer:
        resumen.to_excel(writer, sheet_name="Resumen", index=False)
        dosis_fases.to_excel(writer, sheet_name="Dosis_por_fase", index=False)
        fert_calc.to_excel(writer, sheet_name="Fertilizantes", index=False)
    st.download_button("Descargar resultados en Excel", data=excel_buffer.getvalue(), file_name="resultados_fertirriego.xlsx")

    pdf_params = {"cultivo": cultivo, "rendimiento": rendimiento, "superficie": superficie}
    pdf = crear_pdf(pdf_params, requerimiento, aporte_suelo, dosis, dosis_fases, fert_calc)
    st.download_button("Descargar reporte PDF", data=pdf, file_name="reporte_fertirriego.pdf", mime="application/pdf")

with tab_base:
    st.subheader("Fases fenológicas")
    st.dataframe(fases, use_container_width=True)
    st.subheader("Extracción nutricional")
    st.dataframe(extraccion, use_container_width=True)
    st.info("Para actualizar la base, edite los archivos CSV en la carpeta data y mantenga los nombres de columnas. Luego reinicie la app.")
