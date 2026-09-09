import jsonref
import yaml
import os
import requests

# Désactive la création d'alias YAML pour forcer l'écriture complète des blocs
yaml.Dumper.ignore_aliases = lambda *args: True

def yaml_loader(uri, **kwargs):
    if uri.startswith('http'):
        response = requests.get(uri)
        return yaml.safe_load(response.text)
    else:
        chemin_local = uri.replace('file://', '')
        with open(chemin_local, 'r', encoding='utf-8') as f:
            return yaml.safe_load(f)

# Fonction récursive pour convertir les objets proxy jsonref en vrais types Python natifs
def unproxy(obj):
    if isinstance(obj, dict):
        return {str(k): unproxy(v) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [unproxy(v) for v in obj]
    else:
        return obj

fichier_entree = 'data/in/schema/transportation/segment.yaml'
fichier_sortie = 'data/in/schema/segment_swagger.yaml'

chemin_absolu = os.path.abspath('data/in/schema/transportation')
base_uri = f"file://{chemin_absolu}/"

# 1. Lecture et aplatissement du JSON Schema natif
with open(fichier_entree, 'r', encoding='utf-8') as f:
    schema_base = yaml.safe_load(f)

schema_aplati = jsonref.replace_refs(schema_base, base_uri=base_uri, loader=yaml_loader)

# 2. NETTOYAGE : Reconstruction intégrale avec des dictionnaires standards
schema_nettoye = unproxy(schema_aplati)

# Forcer Redocly à utiliser 'transportation' pour ses exemples générés
# (La propriété 'theme' se trouve dans les propriétés imbriquées de l'entité)
for bloc in schema_nettoye.get('properties', {}).get('properties', {}).get('allOf', []):
    if 'properties' in bloc and 'theme' in bloc['properties']:
        bloc['properties']['theme']['example'] = 'transportation'

# 3. Création de l'enveloppe OpenAPI (Swagger) avec un faux endpoint
swagger_complet = {
    "openapi": "3.1.0",
    "info": {
        "title": "Overture Maps - Transportation Schema",
        "version": "1.18.0",
        "description": "Schéma consolidé des segments de transport d'Overture Maps."
    },
    "paths": {
        "/segment": {
            "get": {
                "summary": "Consulter le modèle de données",
                "description": "Cette route fictive permet d'afficher la structure complète d'un segment de transport Overture.",
                "responses": {
                    "200": {
                        "description": "Structure détaillée",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "$ref": "#/components/schemas/Segment"
                                }
                            }
                        }
                    }
                }
            }
        }
    },
    "components": {
        "schemas": {
            "Segment": schema_nettoye
        }
    }
}

# 4. Écriture du fichier Swagger
with open(fichier_sortie, 'w', encoding='utf-8') as f:
    yaml.dump(swagger_complet, f, allow_unicode=True, sort_keys=False)

print("Fichier Swagger (OpenAPI) aplati et nettoyé avec succès !")