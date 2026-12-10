# limesurvey-mcp

*[Read in English](https://github.com/pmanciniq/limesurvey-mcp-server/blob/main/README.md)*

Servidor **MCP** (Model Context Protocol) para el API **RemoteControl 2** (JSON-RPC) de
**LimeSurvey 6**. Expone una herramienta MCP por cada método del API (`import_survey`,
`activate_survey`, `list_surveys`, `export_responses`, `add_participants`, etc.), más una
tool de diagnóstico `limesurvey_connection_test`.

Este repositorio es el servidor **standalone**: no depende de ningún otro proyecto. Si
buscas ayuda para que un agente de código genere encuestas `.lss`/`.lsq`/`.lsg` y las
suba con este servidor, mira la skill
[`limesurvey-ai-boost`](https://github.com/pmanciniq/limesurvey-ai-boost), que es
complementaria y consume estas mismas herramientas.

## Características

- **Sesión automática**: las credenciales salen de tu configuración; la clave de sesión
  se obtiene, cachea y renueva sola. El cliente MCP nunca maneja `sSessionKey`.
- **Archivos por ruta**: los métodos de importación (`import_survey`, `import_group`,
  `import_question`, `upload_file`) aceptan `file_path`; los de exportación
  (`export_responses`, `export_statistics`, ...) aceptan `output_path`. El servidor
  codifica/decodifica base64 por ti — nunca vuelca archivos grandes al contexto del LLM.
  Los mismos métodos aceptan enviar directamente contenido base64 vía HTTP.
- **Errores accionables**: los fallos del API llegan como texto `ERROR: ...` con el
  código de error (`ERR_NO_PERMISSION`, `ERR_INVALID_SURVEY`, ...) en vez de un stack
  trace.
- **Cobertura completa** del API RemoteControl 2: encuestas, grupos, preguntas, idiomas,
  participantes/tokens, respuestas, cuotas, usuarios.

## Instalación

Requiere Python ≥3.10. Se recomienda [pipx](https://pipx.pypa.io/) para instalarlo en un
entorno aislado sin gestionar venvs a mano:

```bash
pipx install limesurvey-mcp
```

También funciona con pip normal, dentro de un entorno virtual propio:

```bash
python3 -m venv .venv
source .venv/bin/activate      # en Windows: .venv\Scripts\activate
pip install limesurvey-mcp
```

Ambos dejan un comando `limesurvey-mcp-server` disponible (en el PATH con pipx, o dentro
del venv con pip).

## Configuración

El servidor necesita 3 variables obligatorias y algunas opcionales. Puedes pasarlas de
dos formas:

**Opción A — variables de entorno directas** (recomendado si las inyecta tu cliente MCP,
ver más abajo):

```
LIMESURVEY_URL=https://tu-servidor/index.php/admin/remotecontrol
LIMESURVEY_USERNAME=admin
LIMESURVEY_PASSWORD=cambia-esto
```

**Opción B — archivo `.env`.** Copia la plantilla y complétala:

```bash
cp .env.example .env    # o descárgala del repo si instalaste solo el paquete
```

El servidor busca el `.env` en este orden: `LIMESURVEY_MCP_ENV_FILE` (ruta explícita) →
`$LIMESURVEY_MCP_HOME/.env` → `~/.config/limesurvey-mcp/.env` → `./.env` del directorio
desde el que se lanza. Si no encuentra ninguno, no falla: asume que las variables ya
están en el entorno (Opción A).

> En LimeSurvey: **Configuración global → Interfaces → RemoteControl** debe estar en
> **JSON-RPC** (este servidor usa siempre JSON, nunca XML-RPC).

Variables disponibles — ver [`.env.example`](https://github.com/pmanciniq/limesurvey-mcp-server/blob/main/.env.example) para el detalle de cada una
(`LIMESURVEY_URL`, `LIMESURVEY_USERNAME`, `LIMESURVEY_PASSWORD`, `LIMESURVEY_AUTH_PLUGIN`,
`LIMESURVEY_TIMEOUT`, `LIMESURVEY_VERIFY_SSL`).

## Registrar el servidor en tu cliente MCP

Transporte stdio. Ejemplo genérico (Claude Desktop, Claude Code, u otro cliente
compatible con MCP):

```json
{
  "mcpServers": {
    "limesurvey": {
      "command": "limesurvey-mcp-server",
      "env": {
        "LIMESURVEY_URL": "https://tu-servidor/index.php/admin/remotecontrol",
        "LIMESURVEY_USERNAME": "admin",
        "LIMESURVEY_PASSWORD": "cambia-esto"
      }
    }
  }
}
```

Si prefieres no poner credenciales directamente en la config del cliente, omite el
bloque `env` y usa un `.env` (Opción B) — en ese caso añade `LIMESURVEY_MCP_HOME`
apuntando a la carpeta donde dejaste el `.env`.

Verifica la instalación con la tool `limesurvey_connection_test` antes de operar:
autentica y devuelve el nombre del sitio y cuántas encuestas ves.

## Seguridad

- El servidor opera sobre una instancia **real** de LimeSurvey. `delete_survey`,
  `delete_group`, `delete_question`, `delete_response`, `delete_participants` y
  `activate_survey` son destructivos o difíciles de revertir.
- `invite_participants`, `remind_participants` y `mail_registered_participants` envían
  **correos reales**.
- El `.env` (si lo usas) contiene credenciales: no lo subas a control de versiones
  (`.gitignore` ya lo excluye) ni lo compartas en texto plano.
- Prefiere probar contra una instancia/encuesta de pruebas antes de apuntar a producción.

## Desarrollo local

```bash
git clone https://github.com/pmanciniq/limesurvey-mcp-server.git
cd limesurvey-mcp-server
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
cp .env.example .env   # y complétalo
limesurvey-mcp-server
```

## Licencia

MIT. Ver [LICENSE](https://github.com/pmanciniq/limesurvey-mcp-server/blob/main/LICENSE).
