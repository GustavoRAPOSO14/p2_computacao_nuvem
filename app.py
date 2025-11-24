import io
import os
import json # Necessário para ler o JSON da variável de ambiente
from flask import Flask, jsonify, render_template
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload
from azure.storage.blob import BlobServiceClient

app = Flask(__name__)

# --- CONFIGURAÇÕES VIA VARIÁVEIS DE AMBIENTE ---
# No seu computador local, ele tenta pegar do arquivo. Na Vercel, pega das variáveis.
GOOGLE_FOLDER_ID = '1qu1MkZAmFiAVsUkc-mtFB0wLpw8H7Vny'
AZURE_CONTAINER_NAME = 'alunogustavocarrara'

# Pega dos segredos do sistema (Environment Variables)
AZURE_CONNECTION_STRING = os.environ.get('AZURE_CONNECTION_STRING')

def get_drive_service():
    # Lógica Híbrida: Tenta ler da Variável de Ambiente (Vercel), se não achar, tenta arquivo local
    json_creds = os.environ.get('GOOGLE_CREDENTIALS_JSON')

    if json_creds:
        # Estamos na Vercel (ou configurou ENV)
        creds_dict = json.loads(json_creds)
        creds = service_account.Credentials.from_service_account_info(
            creds_dict, scopes=['https://www.googleapis.com/auth/drive']
        )
    elif os.path.exists('service_account.json'):
        # Estamos no PC local
        creds = service_account.Credentials.from_service_account_file(
            'service_account.json', scopes=['https://www.googleapis.com/auth/drive']
        )
    else:
        raise Exception("Credenciais do Google não encontradas (Nem arquivo, nem ENV).")

    return build('drive', 'v3', credentials=creds)

def get_azure_container_client():
    if not AZURE_CONNECTION_STRING:
         raise Exception("A Connection String do Azure não foi configurada nas variáveis de ambiente.")
         
    blob_service_client = BlobServiceClient.from_connection_string(AZURE_CONNECTION_STRING)
    container_client = blob_service_client.get_container_client(AZURE_CONTAINER_NAME)
    
    # Cria se não existir (apenas para garantir)
    try:
        if not container_client.exists():
            container_client.create_container()
    except:
        pass # Ignora erros de criação se já existir ou erro de permissão temporário
        
    return container_client

# --- ROTAS DA API ---

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/api/list-drive')
def list_drive():
    try:
        service = get_drive_service()
        results = service.files().list(
            q=f"'{GOOGLE_FOLDER_ID}' in parents and trashed=false",
            fields="files(id, name, size)"
        ).execute()
        files = results.get('files', [])
        return jsonify(files)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/list-azure')
def list_azure():
    try:
        container = get_azure_container_client()
        blobs = container.list_blobs()
        file_list = [{"name": blob.name, "size": blob.size} for blob in blobs]
        return jsonify(file_list)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/api/sync')
def sync_files():
    status_log = []
    try:
        drive_service = get_drive_service()
        azure_container = get_azure_container_client()

        results = drive_service.files().list(
            q=f"'{GOOGLE_FOLDER_ID}' in parents and trashed=false",
            fields="files(id, name)"
        ).execute()
        drive_files = results.get('files', [])

        if not drive_files:
            return jsonify({"message": "Pasta vazia.", "logs": []})

        for file in drive_files:
            file_id = file['id']
            file_name = file['name']
            
            # --- ATENÇÃO: TIMEOUT NA VERCEL ---
            # A Vercel free derruba conexões após 10s. Arquivos grandes falharão aqui.
            request = drive_service.files().get_media(fileId=file_id)
            fh = io.BytesIO()
            downloader = MediaIoBaseDownload(fh, request)
            
            done = False
            while done is False:
                status, done = downloader.next_chunk()
            
            fh.seek(0)

            try:
                azure_container.upload_blob(name=file_name, data=fh, overwrite=True)
                status_log.append(f"Sucesso: {file_name}")
            except Exception as upload_error:
                status_log.append(f"Erro no upload {file_name}: {str(upload_error)}")

        return jsonify({"message": "Sync finalizado", "logs": status_log})

    except Exception as e:
        return jsonify({"error": str(e)}), 500

if __name__ == '__main__':
    app.run(debug=True)