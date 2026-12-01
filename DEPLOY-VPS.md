# Instalar o Insta Resume (VPS ou computador local) — instruções para um agente de IA

Você é um agente com acesso SSH à VPS do usuário. Sua tarefa é colocar este app no ar com HTTPS e confirmar
que ele funciona de ponta a ponta. Leia tudo antes de começar.

## O que é o app

Servidor Python (FastAPI) em Docker que recebe o link de um vídeo do Instagram, baixa com `yt-dlp`, extrai
áudio e frames com `ffmpeg`, transcreve com Whisper (API da Groq) e resume com Claude (API da Anthropic).
A interface é um app web instalável (PWA) servido pelo mesmo servidor. O usuário vai instalá-lo no Android,
e para isso o endereço **precisa ser HTTPS com certificado válido**.

- Repositório: `https://github.com/awf-cpu/Insta-resume`
- Branch com o código: `ccr-bde7b42e-xj6vii` (a `main` pode estar vazia — confira e use a que tiver o `Dockerfile`)
- O contêiner escuta na porta 8000 e guarda o histórico em `/data` (SQLite).

## Pergunte ao usuário antes de começar

1. **Chave da Groq** (`GROQ_API_KEY`) — criada em console.groq.com/keys. Obrigatória.
2. **Chave da Anthropic** (`ANTHROPIC_API_KEY`) — criada em console.anthropic.com. Sem ela o app só transcreve.
3. **Domínio ou subdomínio** apontado para a VPS (ex.: `resume.exemplo.com`). Se não tiver, use
   `<IP-COM-HIFENS>.sslip.io` (ex.: `203-0-113-10.sslip.io`), que resolve para o IP e aceita certificado
   Let's Encrypt.
4. **Um link de Reel público** para o teste final.

Não peça a senha do app: gere você mesmo (passo 3) e entregue ao usuário no final.

## Regras

- Nunca imprima as chaves de API em logs, saídas de comando ou mensagens. Não faça commit do `.env`.
- A VPS pode ter outros serviços. **Antes de mexer**, verifique o que usa as portas 80/443/8000
  (`ss -ltnp`) e se já existe proxy reverso (Caddy, Nginx, Traefik, painel tipo Coolify/EasyPanel/CapRover).
  Se existir, **adicione um site a ele** em vez de instalar outro. Não pare, remova nem reconfigure
  serviços existentes sem perguntar ao usuário.
- Não abra a porta 8000 para a internet; ela fica só em `127.0.0.1`.

## Passo a passo

### 1. Pré-requisitos

```bash
docker --version && docker compose version   # se faltar: curl -fsSL https://get.docker.com | sh
ss -ltnp | grep -E ':(80|443|8000)\s'        # portas em uso
```

Se a 8000 estiver ocupada, escolha outra porta livre, acrescente `HOST_PORT=<porta>` ao `.env` (passo 3)
e use essa porta no lugar de 8000 nos passos seguintes.

### 2. Código

```bash
sudo mkdir -p /opt/insta-resume && sudo chown "$USER" /opt/insta-resume
git clone --branch ccr-bde7b42e-xj6vii https://github.com/awf-cpu/Insta-resume /opt/insta-resume
cd /opt/insta-resume
```

Se o repositório for privado e o clone falhar na VPS, clone no computador do usuário (que já tem acesso ao
GitHub) e envie a pasta com `rsync`/`scp`, ou configure uma deploy key somente leitura.

### 3. Configuração

```bash
cd /opt/insta-resume
( umask 077; printf 'APP_TOKEN=%s\nGROQ_API_KEY=\nANTHROPIC_API_KEY=\n' "$(openssl rand -hex 24)" > .env )
```

Depois edite o `.env` e preencha as duas chaves do usuário (edite o arquivo; não passe as chaves em linha
de comando, para não ficarem no histórico do shell). Variáveis opcionais estão descritas em `.env.example`.

### 4. Subir

```bash
docker compose up -d --build
docker compose ps
curl -s http://127.0.0.1:8000/api/config      # esperado: {"auth_required":true}
```

### 5. HTTPS

**Se já houver proxy reverso**, crie nele um site para o domínio apontando para `127.0.0.1:8000`
(ou para o contêiner, se o proxy estiver em Docker — nesse caso conecte os dois à mesma rede).
Garanta tempo limite de resposta de pelo menos 300 s.

**Se não houver nada nas portas 80/443**, instale o Caddy (certificado automático). Em Debian/Ubuntu:

```bash
sudo apt-get update && sudo apt-get install -y caddy
printf 'SEU_DOMINIO {\n    reverse_proxy 127.0.0.1:8000\n}\n' | sudo tee /etc/caddy/Caddyfile
sudo systemctl reload caddy
```

Troque `SEU_DOMINIO` pelo domínio real. Libere 80 e 443 no firewall (`sudo ufw allow 80,443/tcp` se usar
ufw) e, se houver, no firewall do provedor da VPS. O DNS do domínio precisa apontar para o IP da VPS antes.

### 6. Verificação

```bash
D=https://SEU_DOMINIO
T=$(grep ^APP_TOKEN= /opt/insta-resume/.env | cut -d= -f2)

curl -sI $D/ | head -1                                   # 200
curl -s  $D/manifest.webmanifest | grep share_target     # precisa aparecer
curl -s -o /dev/null -w '%{http_code}\n' $D/api/jobs     # 401 (sem senha)
curl -s -H "Authorization: Bearer $T" $D/api/check       # {"ok":true}

# Teste de ponta a ponta com o Reel do usuário (pode levar até ~1 min):
curl -s -X POST $D/api/quick -H "Authorization: Bearer $T" -H 'Content-Type: application/json' \
  -d '{"url":"LINK_DO_REEL","summary":true,"frames":true}'
```

O último comando deve devolver um texto em Markdown com `## Resumo` e `## Transcrição`.
Se falhar, a resposta traz a causa no campo `detail`; veja também `docker compose logs --tail 50`.

Este teste de ponta a ponta é importante: o app foi testado com download, transcrição e resumo simulados,
mas ainda não com um vídeo real do Instagram. Relate ao usuário exatamente o que aconteceu.

### 7. Problemas esperados

| Mensagem | Causa | O que fazer |
|---|---|---|
| "O Instagram bloqueou o download (pede login)" | Instagram bloqueia IPs de datacenter | Peça ao usuário um `cookies.txt` (formato Netscape) exportado de uma conta **secundária** logada no Instagram, salve em `/opt/insta-resume/data/cookies.txt` (`chmod 600`), adicione `COOKIES_FILE=/data/cookies.txt` ao `.env` e rode `docker compose up -d`. |
| "Não consegui baixar o vídeo" com erro de extrator | `yt-dlp` desatualizado | `docker compose build --no-cache && docker compose up -d` |
| "Chave de transcrição inválida" / "Chave da Anthropic inválida" | chave errada no `.env` | corrija e `docker compose up -d` |
| "Falta configurar ANTHROPIC_API_KEY" | chave ausente | adicione, ou teste com `"summary":false,"frames":false` |
| Certificado não emitido | DNS não aponta para a VPS ou 80/443 fechadas | corrija DNS/firewall e `sudo systemctl reload caddy` |

Mudanças no `.env` só valem depois de `docker compose up -d` (recria o contêiner).

### 8. Entregue ao usuário

1. O endereço `https://SEU_DOMINIO`.
2. A senha do app (valor de `APP_TOKEN`) — por um canal privado.
3. O resultado do teste de ponta a ponta (funcionou / o que ficou pendente, ex.: cookies).
4. Como instalar no Android: abrir o endereço no **Chrome** → digitar a senha → menu ⋮ →
   **Adicionar à tela inicial → Instalar**. Depois, no Instagram: **Compartilhar → Insta Resume**.

## Alternativa: rodar no computador do usuário em vez da VPS

Vale a pena se o usuário preferir não usar a VPS, ou se o Instagram bloquear o IP dela: conexão residencial
raramente é bloqueada, então costuma dispensar os cookies. Custo de hardware: parado, o servidor usa cerca
de 100 MB de RAM e nenhuma CPU; só trabalha durante os segundos em que processa um vídeo, e o trabalho
pesado (transcrição e resumo) roda nas APIs, não na máquina. A limitação: o computador precisa estar
ligado e acordado na hora em que o usuário compartilha um vídeo.

1. Faça os passos 2, 3 e 4 no computador (em qualquer pasta, no lugar de `/opt/insta-resume`). Sem Docker
   também funciona e é mais leve — exige Python 3.11+ e `ffmpeg` instalados:
   `pip install -r requirements.txt`, carregue as variáveis do `.env` no ambiente e rode
   `uvicorn app.main:app --host 127.0.0.1 --port 8000`. Configure para iniciar junto com o sistema
   (serviço systemd, launchd ou Agendador de Tarefas).
2. No lugar do passo 5, publique com **Tailscale Funnel**, que dá um endereço HTTPS fixo e gratuito sem
   precisar de domínio nem abrir portas no roteador: instale o Tailscale, faça login com a conta do usuário
   e rode `tailscale funnel --bg 8000`. Na primeira vez ele mostra um link para o usuário autorizar o
   Funnel. O endereço final tem a forma `https://<maquina>.<rede>.ts.net`.
   (Se o usuário tiver um domínio na Cloudflare, um Cloudflare Tunnel nomeado também serve. Não use o
   "quick tunnel" `trycloudflare.com`: o endereço muda a cada reinício e o app instalado para de funcionar.)
3. Siga os passos 6 a 8 usando esse endereço.

## Manutenção

```bash
cd /opt/insta-resume
git pull && docker compose up -d --build                    # atualizar o app
docker compose build --no-cache && docker compose up -d     # atualizar o yt-dlp (quando downloads pararem)
docker compose logs -f                                      # logs
```

Backup: basta a pasta `/opt/insta-resume/data` e o arquivo `.env`.
