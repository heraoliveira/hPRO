# hPRO

Caçador automático de Pokémon, em Python. Lê a tela do jogo, anda sem parar na zona que você pintou, entra nas
batalhas e decide sozinho:
escolhe o golpe pelo dano esperado, foge de quem você mandar, adormece ou paralisa os alvos de captura sem
derrubá-los, joga a bola, põe na frente da equipe quem está em condições de lutar e usa o item de cura ou de PP mais
barato que resolve. Se você ligar, também cura paralisia, veneno, sono e outros status depois da batalha.

Uma IA local (Ollama, opcional) entra só quando a leitura comum fica em dúvida ou a caminhada trava.

## Instalar e usar (Windows)

1. Python 3.10, 3.11 ou 3.12 instalado (marque *Add to PATH*). O leitor de texto ainda não aceita o 3.13.
2. Rode `instalar.bat` (cria `.venv`, instala dependências e copia `config.example.yaml` → `config.yaml`).
3. Abra o jogo e entre na sua conta. Abra o **hPRO** pelo menu Iniciar: com o botão direito dá para fixar ali e na barra
   de tarefas. (O `iniciar.bat` continua funcionando.)
4. **Caça → 📷 Fotografar lugar novo**: dê um nome, ande pela região com o jogo na frente e clique em
   **⏹ Concluir gravação**.
5. No editor que abre, **pinte de verde** onde ela vai caçar (vermelho = não caçar aqui) e **Salvar e usar**. Em
   vez de pintar, dá para usar **🚶 Marcar andando**: fica verde por onde você passar. Para **pescar**, escolha o tipo
   Pescando, deixe a vara no atalho 1 do jogo e marque os pontos de pesca com o lado da água.
6. **▶ Iniciar**, com a personagem em qualquer ponto da foto. `F8` para parar.

O **Painel** mostra ao vivo o que ela está fazendo, os números da sessão e onde ela está na zona. As opções se
salvam sozinhas e valem na hora, mesmo com a caça andando. O jogo precisa ficar no tamanho em que foi fotografado.

## Como funciona

```
captura → leitura (OpenCV/OCR) → regras → tecla ou clique → olha de novo
                    ↘ dúvida ou travou → IA local → rótulo validado ↗
```

| Camada | Onde | O quê |
|---|---|---|
| Janela do jogo | `control/win.py`, `control/background.py` | captura, teclado e mouse: cliques reais ou injetados |
| Ícone e atalho | `shortcut.py`, `tools/icone.py` | o hPRO no menu Iniciar e na barra de tarefas |
| Windows | `control/winapi.py` | só as chamadas ao Windows (ctypes), num lugar só |
| Posição | `control/photomap.py` | encaixa a tela na foto da zona; rastreio rápido (~4 ms) entre uma olhada e outra |
| Plano | `control/zone.py` | trechos retos mais compridos da zona e o caminho entre eles |
| Caminhada | `control/walker.py` | segura a tecla e solta pelo que vê |
| Gravação | `control/recorder.py`, `control/trip_recorder.py` | fotografar, marcar andando e gravar trajetos |
| Pesca | `play/fishing.py`, `vision/balloon.py` | usar a vara, esperar o balão e trocar de ponto |
| Trajetos | `control/trip.py`, `play/trips.py` | ir ao Pokécenter e ao Pokémart e voltar |
| Batalha | `vision/battle.py`, `brain/rules.py` | leitura da janela e decisão (golpe, captura, fuga, troca, itens) |
| Chat | `chat.py`, `vision/chat_tabs.py`, `play/greet.py` | anúncio de encontro raro, a aba All aberta e o “gz” de shiny |
| Respostas | `answers.py`, `play/answers.py`, `ai/answer.py` | responder a quem fala com você: regras primeiro, depois a IA |
| Contatos | `contact.py`, `play/contacts.py`, `vision/private.py` | identificar quem fala com você: equipe do jogo ou jogador |
| IA local | `ai/` | dúvida de batalha, batalha parada, janelas desconhecidas e resgate |
| Partes da caçada | `play/` | equipe, batalha, mochila, janelas do jogo, encontro raro e destravar |
| Laço | `bot.py` | caça ↔ batalha, dividir o PC com você, pausa, retomada e reabertura |
| HUD | `gui.py`, `ui/` | painel, páginas de opções e editor da zona |
| Aviso no celular | `messenger.py`, `telegram.py`, `discord.py`, `gateway.py`, `ui/robot_card.py` | mensagem pelo robô dela |
| Painéis do celular | `remote/` | menus, ordens e conversa no Telegram e no Discord |
| Limpeza | `cleanup.py` | prazo e limite do que fica em `frames/` |
| Atualização | `update.py`, `ui/update_button.py` | baixar, conferir e reabrir |

### Movimento

Existe um só. Com a tecla pressionada, a posição é medida ~20 vezes por
segundo e a tecla é solta (ou trocada, na esquina) quando a personagem entra no último tile: o jogo sempre
termina esse passo. Vale para qualquer velocidade.

O verde é uma **cerca**: nenhum caminho sai dele, e a borda é tratada com folga (pode haver um degrau sem volta depois
dela). O percurso varia a cada volta, sem perder ritmo. Com o PC lento, a tecla é solta na hora prevista, sem esperar a
próxima imagem, e o bot confere onde ela parou antes de seguir.

A posição compara o **desenho** do cenário, não o brilho, então uma foto feita à noite serve de dia.

### Usar o PC enquanto ele caça

O Windows tem um teclado e um mouse só: cliques reais não ficam presos a uma janela ou a um monitor. Em **Ajustes →
Como o bot joga** você escolhe:

- **Cliques injetados** (padrão): os comandos vão só para a janela do jogo, que pode ficar atrás de outras. O mouse,
  o teclado e a janela ativa são todos seus. As batalhas são jogadas pelas teclas do próprio jogo; nos poucos cliques
  que sobram, a janela do jogo fica transparente e desliza por um instante até o botão ficar debaixo do ponteiro, sem
  aparecer. Só não minimize o jogo.
- **Cliques reais**: usa o seu teclado e mouse, com o jogo na frente. Se você abre outra janela, ele espera e volta
  quando você volta ao jogo ou depois de 30 s sem ninguém mexer.

### Aviso no celular

**Avisos → Aviso no celular**. O passo a passo para criar o seu robô no Telegram está ali: leva 2 minutos, uma vez
só. Ele avisa quando aparece um raro e quando a caça para ou precisa de você.

Na mesma conversa você manda no hPRO, de qualquer lugar. O **Menu** abre um painel por assunto: caça, controle, achados,
captura, limites, avisos e sistema. Com a IA local ligada, você também pode conversar: “como foi a tarde?”. Ela responde com
os números do hPRO e pergunta antes de fazer qualquer coisa. O hPRO precisa estar aberto no PC.

No **Discord** é igual, no privado com o seu robô: escreva **menu**. “Criar os canais no servidor” faz uma categoria que só
você e o robô veem, com os raros, as capturas, os avisos e o resumo de cada sessão.

### Atualizar

No pé da barra lateral, **↻ Procurar atualização**. Quando há versão nova, o botão vira **⬆ Atualizar para X**: ele baixa,
confere se a versão nova abre neste PC, fecha e abre o hPRO sozinho e, se estava caçando, espera a batalha acabar e volta a
caçar. Usa o Git instalado no Windows, com o acesso ao GitHub que ele já tem.

### Reabrir o jogo

Aberto por horas, o jogo fica lento. Em **Ajustes → Reabrir o jogo**, o bot fecha e abre o jogo sozinho num momento
sorteado entre 30 min e 1h30: deixa fechado de 1 a 5 minutos, abre, entra no servidor escolhido e volta a caçar. Deixe “Remember Password” marcado na entrada do
jogo.

Se o jogo fechar sozinho ou congelar durante a caça, o bot fecha o que sobrou, abre de novo, entra e continua, com ou sem essa opção. Se não conseguir,
tenta de novo cada vez mais espaçado (de 1 a 30 min) e avisa você na terceira vez.

### Quando algo sai do esperado

Não se reconhecer no mapa ou ficar presa **não pausa** o bot. Ele olha de novo, fecha
diálogos conhecidos e pergunta à IA local o que há na tela. A IA só escolhe um rótulo de uma lista fechada
(menu aberto, caixa de texto, outra janela, batalha…) e cada rótulo tem uma saída fixa e segura. Depois de 3 minutos
ele avisa e continua tentando.

Convites de outros jogadores são recusados (dá para desligar em **Avisos**). Pergunta que ele não conhece, a IA
responde e a caça segue.

Pausa e chama você em:
- desconexão;
- equipe sem PP ou sem HP, sem item, sem ninguém para entrar e sem trajeto gravado até o Pokécenter;
- janela (ou “Game Zoom”) em tamanho diferente do da foto, ou nenhum caminho até o verde. O “GUI Scale” pode ser
  qualquer um.

### Pokécenter e Pokémart

Em **Pokécenter e Pokémart**, com a zona certa escolhida em Caça: clique em **Gravar o caminho** do Pokécenter, ande da
zona de caça até o balcão, converse até a equipe ficar curada, volte à zona de caça e clique em **Concluir gravação**.
Se a volta é pelo mesmo caminho, conclua já no balcão: ela volta sozinha na hora, para conferir. No Pokémart é igual: basta abrir a loja e fechar. O que comprar você define na **Lista de compras**: para cada item, o mínimo e até
quanto ter (mínimo 50 e ter 100: com 47 na mochila, ela vai e compra 53). Se aparecer uma batalha
no caminho, lute ou fuja e continue: ela não entra na gravação. O registro avisa quando a cura e a volta à zona foram reconhecidas. O trajeto vale só para aquela zona, e pode passar por outros
mapas. Em **Ver o caminho** dá para pintar outro caminho, criar um trecho e regravar só um pedaço.

### Shiny

Cinco sinais são conferidos antes do primeiro golpe: a **janela** de Pokémon raro do jogo, o **desenho** diferente do normal
da espécie (aprendido na caça), o **“S” dourado** à esquerda do nome, a palavra no **título** da
batalha e o **anúncio no chat** (“Fulana encountered a Shiny Zubat”, só com o seu nome). Basta um. Formas de evento
(“Christmas …”) podem valer como shiny. A pokébola de “já
capturado” não impede. A tela de todo encontro raro fica guardada em `frames/`.

### Já capturado e pokébolas

“Já capturado” é o que **o jogo mostra**: a pokébola pequena sob o nível do selvagem. A lista “Já tenho” se corrige
sozinha por ela. Em cada lista de bolas você marca quais podem ser usadas (nenhuma = qualquer uma, menos Master,
Cherish e Beast) e a ordem.

### Registro

O registro do HUD mostra só o que interessa a quem joga. Coordenadas, leituras e tempos ficam no `hpro.log`, e
telas de diagnóstico em `frames/`. Imagens de encontros e telas de diagnóstico ficam 3 dias, e `frames/` nunca passa de
1 GB; das telas de shiny ficam as 100 mais recentes.

### Responder no chat

Em **Avisos → Responder a quem fala comigo** (desligado por padrão), o hPRO responde no chat All a mensagens
direcionadas a você por jogadores e a perguntas diretas de membros da equipe identificados como GM/ADM. Primeiro usa
as regras e os dados da sessão; o que não souber vai para a IA local, se ela estiver ligada, e a caça continua enquanto
ela pensa. Verificações de presença, perguntas sobre automação, códigos, trocas, convites e perguntas pessoais nunca
são respondidos automaticamente: ficam para você. Mensagens gerais da equipe também são ignoradas. Mensagens privadas
ainda não recebem resposta, porque o bot só sabe escrever na aba All.

## IA local (Ollama)

1. Instale o Ollama (ollama.com) e baixe o modelo, no terminal:
   `ollama pull qwen3-vl:8b-instruct`.
2. **Ajustes → Usar a IA local → 🧠 Testar a IA**: só dá ✅ se o modelo ler certo uma imagem de teste.

O hPRO abre o Ollama se ele estiver fechado, não espera por ele para começar a caçar, e descarrega o modelo ao parar.
Numa placa de 8 GB, se ficar apertado junto com o jogo, use `qwen2.5vl:3b`.
Ollama fora do ar, resposta inválida ou lenta: o bot segue sem ela.

## Referência técnica

O que cada função faz está em [`docs/REGRAS.md`](docs/REGRAS.md), cada item com um código **RN-xxx** e um teste que cita o
código no nome, e `python tools/conferir_regras.py` (também na CI)
confere isso.

## Desenvolvimento

```
pip install -r requirements-dev.txt
python -m pytest -q
ruff check .
python tools/conferir_regras.py
```

Os testes do HUD precisam de tela; no Linux rode com `xvfb-run -a python -m pytest -q`. Os testes usam capturas
reais em `tests/fixtures` e um jogo simulado (`tests/sim_world.py`); o Ollama é simulado.
