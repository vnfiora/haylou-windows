<p align="center">
  <img src="app/assets/haylou.png" width="112" height="112" alt="Ícone do Haylou Windows">
</p>

<h1 align="center">Haylou Windows</h1>

**Conecte o Haylou S40 e volte ao jogo.** O aplicativo reconhece o fone no Bluetooth do Windows, abre o painel e ativa baixa latência e multidispositivo. Você escolhe quais dessas ações executar a cada conexão.

[Como instalar](#como-instalar) · [Automações](#automações) · [Protocolo do S40](docs/PROTOCOLO-REAL-S40.md) · [Licença MIT](LICENSE)

![Painel do Haylou S40 conectado, com bateria, controle de ruído e confirmação dos modos](docs/overview.png)

## Automações

Em **Automações**, configure a abertura da janela, o modo Gamer e a conexão multidispositivo. As três opções vêm ligadas. Os controles da **Visão geral** ajustam a sessão atual.

| Área | O que você pode fazer |
| --- | --- |
| Visão geral | Consultar bateria, alterar o cancelamento de ruído e controlar o microfone |
| Som e mídia | Escolher perfis de equalização, controlar a reprodução e o volume |
| Ajustes | Alternar tema e idioma, ver estatísticas e iniciar com o Windows |

Fechar a janela mantém o monitoramento na bandeja. O ponto no ícone indica o modo de ruído. Cinza indica Normal, vermelho indica ANC, verde indica Transparência e roxo indica ANC+. Clique no ícone para voltar ou use **Sair** para encerrar. O fone precisa estar pareado e conectado ao PC. Pareie o segundo dispositivo separadamente.

## Como instalar

Versão **1.4.0-beta.2** para Windows x64, testada com o Haylou S40. Para executar a partir do código, instale Python 3.12 e Git e use o PowerShell.

```powershell
git clone https://github.com/vnfiora/haylou-windows.git
Set-Location haylou-windows
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app\haylou_flet.py
```

O Flet baixa o cliente desktop no primeiro uso. Para gerar o executável, rode os scripts abaixo na mesma pasta.

```powershell
.\scripts\test.ps1
.\scripts\build.ps1
```

Copie a pasta completa `.dist\Haylou S40`, incluindo `_internal`, para um local permanente. Abra **Haylou S40.exe** e habilite a inicialização em **Ajustes**. O argumento `--tray` inicia em segundo plano.

## Desenvolvimento

- `app/` contém a interface, o protocolo Bluetooth, o monitor de conexão e a integração com o Windows.
- `tests/` verifica comandos, respostas, preferências de uso e reconexões simuladas.
- `scripts/` reúne os testes e o empacotamento para Windows.
- `docs/` registra o comportamento do fone e a interface.

Configurações, endereço Bluetooth e históricos ficam em `%APPDATA%\haylou-s40-win`. Remova dados pessoais antes de compartilhar diagnósticos.

## Ícone do aplicativo

O [desenho vetorial](app/assets/haylou.svg) combina o arco do S40 com uma onda de áudio. O [ícone do Windows](app/assets/s40.ico) inclui 15 tamanhos, de 16 a 256 pixels. Os arquivos já estão prontos para uso. Para regenerá-los com Node.js, instale `@resvg/resvg-js@2.6.2` e execute `node scripts/icons.cjs` na raiz do projeto.

## Créditos

Projeto independente, sem vínculo oficial com a Haylou. Derivado de [haylou-s40-windows](https://github.com/victommasi/haylou-s40-windows/tree/aec2bfd7e6f790cc16aa2f4ae8daa7754a41a876), baseado em [haylou-s30-pro-windows](https://github.com/revolutedigital/haylou-s30-pro-windows). Licença e atribuição originais preservadas.
