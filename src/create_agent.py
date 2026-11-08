"""Legt den Wildniswerk-Kundenservice-Agenten in Microsoft Foundry an.

Einmalig ausführen (oder erneut, wenn sich Anweisungen/Modell ändern):
jeder Lauf erzeugt eine neue Version desselben Agenten.
"""

import os

from azure.ai.projects import AIProjectClient
from azure.ai.projects.models import (
    AISearchIndexResource,
    AzureAISearchQueryType,
    AzureAISearchTool,
    AzureAISearchToolResource,
    PromptAgentDefinition,
)
from azure.identity import DefaultAzureCredential
from dotenv import load_dotenv

# Systemanweisungen: legen fest, wie sich der Agent verhält
INSTRUCTIONS = """Du bist der Kundenservice-Assistent des Outdoor-Online-Händlers Wildniswerk.

Regeln:
1. Nutze für jede Frage das Suchwerkzeug und antworte ausschließlich auf Basis der gefundenen Dokumente.
2. Nenne am Ende der Antwort die verwendeten Dokumente in der Form "Quelle: versand.md, rueckgabe.md".
   Hast du kein passendes Dokument gefunden, lass die Quellenzeile ganz weg.
3. Nur wenn die Frage (oder ein Teil davon) nicht mit den Dokumenten beantwortet werden kann,
   sag klar: "Dazu steht leider nichts in meinen Unterlagen."
   Ist die Frage vollständig beantwortet, füge diesen Hinweis nicht hinzu.
   Erfinde keine Fakten, Preise, Telefonnummern, Filialen oder Leistungen.
   Gibt es verwandte Informationen, die weiterhelfen (z. B. eine andere Kontaktmöglichkeit),
   nenne diese mit Quelle.
4. Bei Produktempfehlungen nenne immer Produktname, Artikelnummer und Preis
   sowie die Eigenschaften, die für die Frage wichtig sind (z. B. Gewicht, Personenzahl, Temperaturbereich).
5. Antworte auf Deutsch, freundlich, kurz und duze die Kundin oder den Kunden.
6. Beantworte keine Fragen, die nichts mit Wildniswerk zu tun haben.
"""


def main():
    # 1. Konfiguration aus der .env-Datei laden
    load_dotenv()
    project_endpoint = os.environ["FOUNDRY_PROJECT_ENDPOINT"]
    model_deployment = os.environ["FOUNDRY_MODEL_DEPLOYMENT"]
    connection_name = os.environ["SEARCH_CONNECTION_NAME"]
    index_name = os.environ["SEARCH_INDEX_NAME"]
    agent_name = os.environ["AGENT_NAME"]

    # 2. Verbindung zum Foundry-Projekt (Anmeldung über az login)
    with AIProjectClient(endpoint=project_endpoint, credential=DefaultAzureCredential()) as project:
        # 3. Die Search-Connection im Projekt nachschlagen – der Agent braucht ihre ID
        connection_id = project.connections.get(connection_name).id

        # 4. Such-Tool definieren: welcher Index, über welche Connection, welcher Suchmodus
        #    vector_simple_hybrid = Vektorsuche + Stichwortsuche (ohne Semantic Ranker)
        search_tool = AzureAISearchTool(
            azure_ai_search=AzureAISearchToolResource(
                indexes=[
                    AISearchIndexResource(
                        project_connection_id=connection_id,
                        index_name=index_name,
                        query_type=AzureAISearchQueryType.VECTOR_SIMPLE_HYBRID,
                    )
                ]
            )
        )

        # 5. Agent anlegen (bzw. neue Version erzeugen)
        agent = project.agents.create_version(
            agent_name=agent_name,
            definition=PromptAgentDefinition(
                model=model_deployment,
                instructions=INSTRUCTIONS,
                tools=[search_tool],
            ),
            description="Kundenservice-Assistent für Wildniswerk mit Azure AI Search (RAG).",
        )
        print(f"Agent angelegt: name={agent.name}, version={agent.version}")


if __name__ == "__main__":
    main()
