import os
from pathlib import Path

from azure.identity import DefaultAzureCredential
from azure.storage.blob import BlobServiceClient
from dotenv import load_dotenv

# Name des Containers im Storage Account
CONTAINER_NAME = "documents"
# Lokaler Ordner mit den Händler-Dokumenten 
DOCUMENTS_FOLDER = Path("data/documents")


def main():
    # 1. Konfiguration aus der .env-Datei laden
    load_dotenv()
    account_url = os.environ["AZURE_STORAGE_ACCOUNT_URL"]

    # 2. Verbindung zu Blob Storage aufbauen
    #    DefaultAzureCredential nutzt dein "az login" – kein Key im Code
    blob_service_client = BlobServiceClient(account_url, credential=DefaultAzureCredential())
    container_client = blob_service_client.get_container_client(container=CONTAINER_NAME)

    # 3. Alle .md-Dateien suchen
    files = sorted(DOCUMENTS_FOLDER.glob("*.md"))
    if not files:
        print(f"Keine .md-Dateien in {DOCUMENTS_FOLDER} gefunden. Startest du im Projektordner?")
        return

    
    for file_path in files:
        with open(file_path, mode="rb") as data: 
            container_client.upload_blob(name=file_path.name, data=data, overwrite=True)
        print(f"Hochgeladen: {file_path.name}")

    print(f"Fertig: {len(files)} Dateien in Container '{CONTAINER_NAME}' hochgeladen.")

# Wird nur ausgeführt, wenn du das Skript direkt startest
if __name__ == "__main__":
    main()