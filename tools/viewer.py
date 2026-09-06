# tools/viewer.py
import os
import streamlit as st
import geopandas as gpd
import pydeck as pdk

# Configuration de la page Streamlit
st.set_page_config(page_title="GEO ETL Viewer", layout="wide", page_icon="🗺️")

st.title("🗺️ GEO ETL - GeoParquet Viewer")
st.markdown("Visualisation dynamique des extractions Overture Maps (WGS84) et des traitements locaux (Lambert 2008).")

# 1. Explorer les dossiers de Runs
RUNS_DIR = "data/runs"
if not os.path.exists(RUNS_DIR):
    st.error(f"Le dossier {RUNS_DIR} est introuvable.")
    st.stop()

runs = sorted([d for d in os.listdir(RUNS_DIR) if d.startswith("ISO_")], reverse=True)
if not runs:
    st.warning("Aucun run trouvé dans data/runs.")
    st.stop()

# 2. Barre latérale de sélection
with st.sidebar:
    st.header("⚙️ Configuration")
    selected_run = st.selectbox("1. Sélectionner un Run", runs)
    run_path = os.path.join(RUNS_DIR, selected_run)
    
    # Trouver les étapes disponibles
    steps = sorted([d for d in os.listdir(run_path) if d.startswith("step_")])
    selected_step = st.selectbox("2. Sélectionner une Étape", steps)
    step_path = os.path.join(run_path, selected_step)
    
    # Trouver les fichiers parquet
    parquets = [f for f in os.listdir(step_path) if f.endswith(".parquet")]
    selected_file = st.selectbox("3. Sélectionner un Fichier", parquets)

# 3. Chargement et Reprojection des données
if selected_file:
    file_path = os.path.join(step_path, selected_file)
    
    with st.spinner(f"Chargement de {selected_file}..."):
        try:
            # Chargement via GeoPandas (optimisé pour le GeoParquet)
            gdf = gpd.read_parquet(file_path)
            total_rows = len(gdf)
            
            # Gestion intelligente du CRS (Coordinate Reference System)
            if "step_0" in selected_step:
                # Les données brutes d'Overture sont en WGS84
                st.info(f"📍 Géométrie détectée : **WGS84 (EPSG:4326)** | Lignes : {total_rows}")
                gdf.set_crs(epsg=4326, inplace=True, allow_override=True)
            elif "step_1" in selected_step:
                # Nos données traitées sont en Lambert 2008 belge
                st.info(f"📍 Géométrie détectée : **Lambert 2008 (EPSG:3812)** - Reprojection à la volée pour l'affichage Web... | Lignes : {total_rows}")
                gdf.set_crs(epsg=3812, inplace=True, allow_override=True)
                gdf = gdf.to_crs(epsg=4326) # PyDeck nécessite du WGS84
            
            # 4. Affichage de la carte (PyDeck / Deck.gl)
            # Centrer la carte sur la première géométrie valide
            center_lat, center_lon = 50.8, 4.35 # Valeur par défaut (Uccle/Bruxelles)
            if not gdf.empty:
                bounds = gdf.total_bounds # [minx, miny, maxx, maxy]
                center_lon = (bounds[0] + bounds[2]) / 2
                center_lat = (bounds[1] + bounds[3]) / 2

            # Construction de la couche GeoJSON pour PyDeck
            layer = pdk.Layer(
                "GeoJsonLayer",
                gdf,
                opacity=0.8,
                stroked=True,
                filled=True,
                extruded=False,
                wireframe=True,
                get_fill_color="[139, 92, 246, 180]" if "places" not in selected_file else "[16, 185, 129, 200]",
                get_line_color="[255, 255, 255]",
                get_line_width=2,
                pickable=True,
            )

            view_state = pdk.ViewState(
                longitude=center_lon,
                latitude=center_lat,
                zoom=12,
                pitch=0,
            )

            # Rendu de la carte interactive
            r = pdk.Deck(
                layers=[layer],
                initial_view_state=view_state,
                map_style="mapbox://styles/mapbox/dark-v11",
                tooltip={"html": "<b>ID:</b> {id} <br/> <b>Attributs:</b> {misc}"}
            )

            st.pydeck_chart(r)

            # Affichage d'un aperçu des données tabulaires
            st.subheader("📊 Aperçu des données")
            st.dataframe(gdf.head(100))

        except Exception as e:
            st.error(f"Erreur lors de la lecture du Parquet : {str(e)}")