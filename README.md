# Insta Resume

Compartilhe um vídeo do Instagram (ou TikTok, YouTube Shorts, X) com o app e receba a **transcrição**, um
**resumo** com os links e repositórios citados e, se quiser, a **leitura do que aparece na tela** — tudo com
botão de copiar.

## Como funciona

1. No Instagram: **Compartilhar → Insta Resume** (o app aparece no menu depois de instalado).
2. Escolha as opções: *Resumo* e *Ler a tela (frames)*. Ou ligue *Começar sozinho ao compartilhar*.
3. Em alguns segundos o resultado aparece. **Copiar tudo** ou copiar cada parte. O histórico fica salvo.

Por trás: o servidor baixa o vídeo (`yt-dlp`), extrai áudio e frames (`ffmpeg`), transcreve com Whisper
(Groq, por padrão) e manda transcrição + legenda do post + frames para o Claude resumir.

## O que você precisa

| | Para quê | Custo |
|---|---|---|
| Chave da [Groq](https://console.groq.com/keys) | transcrição | camada gratuita |
| Chave da [Anthropic](https://console.anthropic.com) | resumo e frames | pago por uso (centavos por vídeo) |
| Um lugar para rodar o servidor, com HTTPS | | veja abaixo |

Sem a chave da Anthropic o app ainda funciona, só com transcrição (desligue *Resumo* e *frames*).

## Rodando

```bash
cp .env.example .env    # preencha as chaves e a senha
docker build -t insta-resume .
docker run -d --env-file .env -p 8000:8000 -v insta-data:/data insta-resume
```

Sem Docker (precisa de Python 3.11+ e ffmpeg): `pip install -r requirements.txt`, exporte as variáveis do
`.env` e rode `uvicorn app.main:app --host 0.0.0.0 --port 8000`.

### Onde hospedar

O celular precisa alcançar o servidor por **HTTPS** (exigência para instalar o app).

- **No seu computador/servidor de casa + túnel** (recomendado): rode o Docker e exponha com
  [Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/) ou
  [Tailscale Funnel](https://tailscale.com/kb/1223/funnel). O Instagram raramente bloqueia IP residencial.
- **Nuvem** (Railway, Render, Fly.io, VPS): todos aceitam o `Dockerfile` direto. O Instagram costuma
  bloquear IPs de datacenter — nesse caso configure os cookies (abaixo).

### Se o Instagram bloquear o download

Exporte os cookies de uma conta logada no formato `cookies.txt` (extensão "Get cookies.txt LOCALLY" no
navegador), coloque o arquivo no volume e aponte `COOKIES_FILE=/data/cookies.txt`. Use uma conta
secundária: baixar com cookies pode levar o Instagram a restringir a conta.

## Instalando no celular

**Android (Chrome):** abra o endereço do servidor → menu ⋮ → *Adicionar à tela inicial* → *Instalar*.
A partir daí "Insta Resume" aparece no menu Compartilhar de qualquer app.

**iPhone:** o iOS não deixa apps web entrarem no menu Compartilhar, então use o app **Atalhos**:

1. Novo atalho → ative *Mostrar na Folha de Compartilhamento* (aceitar: URLs e Texto).
2. Ação **Codificar URL** na *Entrada do Atalho*.
3. Ação **Abrir URLs**: `https://SEU-SERVIDOR/?text=` + *URL codificada*.

Ou, para receber o texto sem abrir o app: ação **Obter Conteúdo do URL** em `https://SEU-SERVIDOR/api/quick`,
método POST, cabeçalho `Authorization: Bearer SUA-SENHA`, corpo JSON `{"url": Entrada, "summary": true,
"frames": false}` → **Copiar para a Área de Transferência**.

## Testes

```bash
pip install pytest && python -m pytest tests
```

## Uso responsável

Feito para anotações pessoais de vídeos públicos. O vídeo é apagado do servidor logo após o processamento;
só o texto fica no histórico.
