# Despliegue en AWS EC2 con Docker

Este proyecto incluye todo lo necesario para desplegar la aplicación completa en una instancia EC2:

- **Contenedor `app`:** FastAPI + frontend + análisis IA, publicado en el puerto `80` (configurable con `APP_PORT`).
- **Contenedor `db`:** PostgreSQL 17, sin puerto público, con la base `prospecta` y el usuario `prospecta`.
- **Base de datos automática:** `db/schema.sql` se aplica al crear el volumen y `scripts/init_db.py` lo vuelve a aplicar de forma idempotente en cada arranque.
- **Volúmenes persistentes:** `prospecta_pgdata` (datos), `prospecta_prompts` (criterios IA editados desde la app), `prospecta_logs` (logs).
- **Reinicio automático:** ambos contenedores usan `restart: unless-stopped`.
- **Healthchecks:** PostgreSQL (`pg_isready`) y app (`/healthz`).

## 1. Crear la instancia EC2

Recomendado:

- **AMI:** Ubuntu Server 24.04 LTS (x86_64).
- **Tipo:** `t3.small` (2 GB RAM) o superior; con `t3.micro` (1 GB) puede quedarse corta con PostgreSQL + app.
- **Disco:** 20 GB gp3.
- **Security Group (entrada):**
  - TCP `22` desde tu IP (SSH).
  - TCP `80` desde `0.0.0.0/0` (HTTP).
  - No abras el 5432: la base de datos solo es accesible dentro de Docker.
- **Key pair:** `.pem` existente (la usarás para conectarte).

### Opcional: crear la EC2 por AWS CLI

```bash
# Variables
KEY_NAME="mi-keypair"
MY_IP="TU_IP_PUBLICA/32"

# Security group
SG_ID=$(aws ec2 create-security-group \
  --group-name prospecta-sg \
  --description "Prospecta HTTP y SSH" \
  --query GroupId --output text)
aws ec2 authorize-security-group-ingress --group-id "$SG_ID" --protocol tcp --port 80 --cidr 0.0.0.0/0
aws ec2 authorize-security-group-ingress --group-id "$SG_ID" --protocol tcp --port 22 --cidr "$MY_IP"

# AMI más reciente de Ubuntu 24.04 LTS
AMI_ID=$(aws ec2 describe-images --owners 099720109477 \
  --filters "Name=name,Values=ubuntu/images/hvm-ssd-gp3/ubuntu-noble-24.04-amd64-server-*" "Name=state,Values=available" \
  --query 'sort_by(Images,&CreationDate)[-1].ImageId' --output text)

# Instancia
aws ec2 run-instances \
  --image-id "$AMI_ID" \
  --instance-type t3.small \
  --key-name "$KEY_NAME" \
  --security-group-ids "$SG_ID" \
  --block-device-mappings '[{"DeviceName":"/dev/sda1","Ebs":{"VolumeSize":20,"VolumeType":"gp3","DeleteOnTermination":true}}]' \
  --tag-specifications 'ResourceType=instance,Tags=[{Key=Name,Value=prospecta}]'

# Esperar y obtener IP pública
aws ec2 wait instance-running --filters "Name=tag:Name,Values=prospecta"
aws ec2 describe-instances \
  --filters "Name=tag:Name,Values=prospecta" "Name=instance-state-name,Values=running" \
  --query 'Reservations[0].Instances[0].PublicIpAddress' --output text
```

## 2. Desplegar desde Windows en un solo comando

En tu `.env` local deben estar `APIFY_API_TOKEN` y `OPENROUTER_API_KEY`; el script los lee automáticamente (nunca se suben al repositorio). También genera una contraseña segura para PostgreSQL y la reutiliza en despliegues posteriores.

```powershell
cd "C:\Users\estra\Desktop\Proyectos Desarrollo\ScrapperLinkenid"
.\deploy\deploy-to-ec2.ps1 -Ec2Host "IP_O_DNS_DE_LA_EC2" -KeyPath "C:\ruta\a\tu-llave.pem" -User ubuntu
```

Qué hace el script:

1. Empaqueta el proyecto (sin `.venv`, `.env`, `.git`, tests ni logs).
2. Sube el paquete a `/tmp` de la EC2 por `scp`.
3. En la EC2:
   - Instala Docker y Docker Compose si no existen (`deploy/ec2-bootstrap.sh`).
   - Extrae el proyecto en `/opt/prospecta`.
   - Crea `/opt/prospecta/.env.docker` con tokens, puerto y contraseña de base de datos.
   - Ejecuta `deploy/up.sh`: construye la imagen, crea la base de datos, aplica el esquema y levanta ambos contenedores.
4. Muestra la URL final: `http://IP_O_DNS`.

Parámetros adicionales:

- `-AppPort 8080` si quieres publicar en otro puerto (debes abrirlo en el Security Group).
- `-RemoteDir "/opt/prospecta"` para otra ruta.
- `-User ubuntu` (en Amazon Linux suele ser `ec2-user`).

## 2.1. Despliegue usando GitHub

Si tu proyecto ya está en un repositorio de GitHub (público o privado), puedes clonarlo directamente en la EC2 en lugar de subirlo con `scp`.

**En tu PC (una sola vez):** sube el proyecto asegurándote de que `.env` y `.env.docker` NO se suban (ya están en `.gitignore`):

```powershell
cd "C:\Users\estra\Desktop\Proyectos Desarrollo\ScrapperLinkenid"
git init
git add .
git commit -m "Proyecto listo para desplegar"
git branch -M main
git remote add origin https://github.com/TU_USUARIO/TU_REPO.git
git push -u origin main
```

**En la EC2:**

```bash
# Entrar a la instancia
ssh -i tu-llave.pem ubuntu@IP_DE_LA_EC2

# Clonar el proyecto
sudo mkdir -p /opt/prospecta
sudo chown -R ubuntu:ubuntu /opt/prospecta
git clone https://github.com/TU_USUARIO/TU_REPO.git /opt/prospecta
cd /opt/prospecta

# Instalar Docker + Compose (y git si faltaba)
sudo bash deploy/ec2-bootstrap.sh

# Crear configuración con secretos (NO está en GitHub)
cp .env.docker.example .env.docker
nano .env.docker
# Define POSTGRES_PASSWORD, APP_PASSWORD, AUTH_SECRET (o deja vacíos los dos últimos para que se generen),
# APIFY_API_TOKEN y OPENROUTER_API_KEY.
chmod 600 .env.docker

# Arrancar todo (crea BD, esquema y contenedores)
sudo bash deploy/up.sh
```

Si el repositorio es privado, en la EC2 configura una deploy key SSH de GitHub o usa un token en la URL del clone. También puedes pasar tu `.env.docker` desde tu PC por `scp` en lugar de editarlo con `nano`.

**Para actualizar más adelante:**

```bash
ssh -i tu-llave.pem ubuntu@IP_DE_LA_EC2
cd /opt/prospecta
git pull
sudo bash deploy/up.sh
```

Los volúmenes (`prospecta_pgdata`, `prospecta_prompts`, `prospecta_logs`) y `.env.docker` se conservan entre actualizaciones.

## 3. Despliegue manual en la EC2 (alternativa)

```bash
# 1) Copiar el proyecto (desde tu PC)
scp -i tu-llave.pem -r app static prompts db scripts deploy Dockerfile docker-compose.yml docker-entrypoint.sh requirements.txt run.py .env.docker.example ubuntu@IP:/tmp/prospecta
ssh -i tu-llave.pem ubuntu@IP "sudo mkdir -p /opt/prospecta && sudo chown -R ubuntu:ubuntu /opt/prospecta && mv /tmp/prospecta/* /opt/prospecta/"

# 2) Entrar a la EC2
ssh -i tu-llave.pem ubuntu@IP
cd /opt/prospecta

# 3) Instalar Docker + Compose
sudo bash deploy/ec2-bootstrap.sh

# 4) Crear y editar variables de entorno
cp .env.docker.example .env.docker
nano .env.docker   # define POSTGRES_PASSWORD (letras/números/-/_) y las API keys
chmod 600 .env.docker

# 5) Construir y arrancar todo (app + PostgreSQL + esquema)
sudo bash deploy/up.sh
```

Si no creas `.env.docker` manualmente, ejecuta `sudo bash deploy/up.sh`: lo crea desde `.env.docker.example`, genera la contraseña de PostgreSQL, el secreto de sesión y la contraseña de login (la muestra en pantalla), y arranca todo. Después edita `.env.docker` para poner `APIFY_API_TOKEN` y `OPENROUTER_API_KEY` y vuelve a ejecutar `sudo bash deploy/up.sh`.

## 4. Verificar

```bash
# Desde tu PC
curl http://IP_DE_LA_EC2/healthz
# Debe responder: {"status":"ok"}

# En la EC2
cd /opt/prospecta
sudo docker compose --env-file .env.docker ps
sudo docker compose --env-file .env.docker logs -f app
sudo docker compose --env-file .env.docker logs -f db
```

Estado esperado: `db` `healthy` y `app` `healthy`. Abre `http://IP_DE_LA_EC2` en el navegador.

## 5. Actualizar la aplicación

Vuelve a ejecutar el mismo comando desde Windows:

```powershell
.\deploy\deploy-to-ec2.ps1 -Ec2Host "IP_O_DNS" -KeyPath "C:\ruta\tu-llave.pem" -User ubuntu
```

Se reconstruye la imagen, se reinician los contenedores y **se conservan** la base de datos, los clientes, las búsquedas y los criterios IA (volúmenes). La contraseña de PostgreSQL se reutiliza automáticamente.

En el servidor también puedes hacer:

```bash
cd /opt/prospecta
sudo bash deploy/up.sh
```

## 6. Qué se guarda y qué no

| Recurso | Ubicación | Persiste al redeploy |
|---|---|---|
| Clientes, búsquedas, análisis IA | Volumen `prospecta_pgdata` | Sí |
| Criterios IA editados en la app | Volumen `prospecta_prompts` (`evaluation_criteria.md`) | Sí |
| Logs | Volumen `prospecta_logs` | Sí |
| Tokens y configuración | `/opt/prospecta/.env.docker` | Sí |
| Código, frontend, `internal_prompt.md` | Imagen Docker | Se actualiza con cada despliegue |

**Importante:** no cambies `POSTGRES_PASSWORD` después del primer arranque (PostgreSQL guarda la contraseña inicial en el volumen). El script de despliegue reutiliza la existente.

## 7. Respaldar y restaurar PostgreSQL

```bash
cd /opt/prospecta

# Backup
sudo docker compose --env-file .env.docker exec -T db \
  pg_dump -U prospecta -d prospecta > backup_$(date +%F_%H%M).sql

# Restaurar (sobre una base existente)
cat backup_2026-12-23_1200.sql | sudo docker compose --env-file .env.docker exec -T db \
  psql -U prospecta -d prospecta
```

## 8. HTTPS y dominio (opcional)

El despliegue base funciona por HTTP en el puerto 80. Para usar un dominio con HTTPS:

- Opción recomendada en AWS: poner un **Application Load Balancer** o **CloudFront** delante de la EC2 con certificado en ACM y reenviar al puerto 80 (la app ya corre con `--proxy-headers`), cerrando el 80 público en el Security Group.
- Alternativa en la misma EC2: añadir un contenedor Caddy/Nginx con Let's Encrypt y publicar solo 80/443.

## 9. Notas técnicas

- La app corre con **un solo worker** de Uvicorn porque los jobs de búsqueda y análisis IA mantienen su progreso en memoria. No escales `replicas` del servicio `app` sin mover ese estado a base de datos/Redis.
- La base de datos no publica puertos al host; solo la app la alcanza por la red interna de Docker (`db:5432`).
- Los secretos viven en `.env.docker` (permisos `600`), fuera de la imagen y fuera de git.
- La app necesita salida a internet para Apify (`api.apify.com`, `*.apify.actor`) y OpenRouter (`openrouter.ai`).
- Si la EC2 tiene poca memoria, añade swap de 2 GB o usa `t3.small` o superior.
