# Comunicação com o Haylou S40

O monitor consulta os dispositivos Bluetooth Classic conectados e pareados no Windows. Se houver um endereço salvo, ele seleciona apenas esse fone. O canal de controle RFCOMM é o 10.

Na conexão, o aplicativo envia primeiro o comando de multidispositivo e depois o de baixa latência, conforme as opções do usuário. A janela abre uma vez por conexão detectada. Uma nova sessão de controle pode reaplicar os comandos.

| Função | Escrita | Evidência disponível |
| --- | --- | --- |
| Multidispositivo | Atributo 0x09, valor 1 | Resposta de sucesso ao comando 0x08 com o mesmo número de sequência |
| Gamer | Atributo 0x05, valor 1 | Leitura do campo 0x0B na resposta 0x09 |
| Controle de ruído | Atributo 0x04 | Campo 0x09 na resposta 0x09 |

O teste físico mostrou Gamer passando de 0 para 1. A resposta positiva ao comando multidispositivo confirma a aceitação pelo fone. O uso simultâneo de duas fontes de áudio não foi verificado.

Os comandos de escrita usam o prefixo AA BB CC C0 08. Consulte as [capturas do projeto original](https://github.com/victommasi/haylou-s40-windows/blob/aec2bfd7e6f790cc16aa2f4ae8daa7754a41a876/docs/PROTOCOLO-REAL-S40.md) e os testes em [test_controller.py](../tests/test_controller.py).
