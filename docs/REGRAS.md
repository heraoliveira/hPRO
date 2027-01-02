# Referência técnica do hPRO

O que cada função faz e com que valores.

- Cada item tem um código **RN-xxx**, único; os que faltam na sequência já foram usados. O próximo código livre é o
  **RN-187**.
- Todo item tem pelo menos um teste cujo nome cita o código (`test_rn021_...`). `python tools/conferir_regras.py` confere
  isso e roda na CI: item sem teste, teste citando código inexistente e código repetido quebram o build.

Faixas: 01x batalha · 02x captura · 03x catálogo · 05x HUD · 06x pausas e limites · 07x IA local · 08x configuração ·
10x a 14x zona, movimento, uso do PC, janelas do jogo, robustez e atualização.

---

## Batalha

### RN-010 — Golpe de maior dano esperado
Fora da captura, o bot usa o golpe com PP de maior dano esperado (poder × efetividade × STAB × precisão × o quanto o
golpe combina com o Atk. ou Sp. Atk. dele e com a defesa do adversário, RN-012). Golpe sem efeito no alvo conta como dano 0.

### RN-011 — PP acabou
Sem golpe de dano com PP: usa Ether/Elixir/Leppa (o menor que resolve) se `battle.use_pp_items`.
Sem item: troca de Pokémon (RN-015). Ninguém da equipe com PP: foge e para até a cura (RN-152).
Só conta como “sem PP” quem está com todos os golpes de dano zerados. “Nenhum golpe com PP serve contra este” é outra coisa:
troca só por quem tenha um golpe que sirva, ou foge e segue caçando, sem marcar ninguém como esgotado. Nome de golpe que o
OCR não entendeu: lê de novo até 4 vezes e, se não der, usa esse golpe.
Golpe apagado na tela está sem PP, seja qual for o número lido. Golpe que o jogo recusou 2 vezes, ou que falhou com “But it
failed!”, não é usado de novo naquela batalha. Os que só funcionam numa condição que a caça não cumpre (Last Resort, Belch…)
não são aprendidos e só entram se não houver outro.

### RN-012 — Golpe novo
`learn_moves`: `smart` busca **três ataques e um golpe de status**: no máximo um de status, e só o que ajuda a capturar
(sono; depois, paralisia). Sem nenhum desses, quatro ataques. Status que não ajuda a capturar (Leer, Growl, Tail Whip…) dá lugar a
qualquer ataque, mesmo fraco. Com quatro ataques, quando aparece um status que ajuda, ele entra e sai o ataque mais fraco pelos
critérios abaixo. A força de um ataque é o dano que ele tira, em média, de todas as espécies: poder,
precisão, tipo (e o bônus de ser do mesmo tipo), o atributo que ele usa **naquele Pokémon** (Atk. ou Sp. Atk.) e a defesa
que enfrenta. Os atributos são os da ficha dele (RN-134), já com nível, natureza, IV e EV; sem a ficha, a média da
espécie. Vale o melhor golpe do conjunto contra cada espécie, e só troca com pelo menos 3% de ganho.
`skip` recusa; `pause` pausa para a jogadora decidir.

### RN-170 — Entre dois golpes quase iguais, o de mais PP
Dois ataques do mesmo tipo, em que o mais fraco tira pelo menos 85% do que o outro tira **naquele Pokémon**, valem o mesmo:
fica o de mais PP, que dura mais até o Pokécenter e gasta menos Ether e Leppa. Só desempata: não passa na frente do atributo
dele, de um golpe bem mais forte, nem da variedade do conjunto.

### RN-184 — Golpes de locomoção ficam
Cut, Surf, Headbutt, Rock Smash, Strength, Flash, Dig, Dive, Waterfall, Whirlpool e Rock Climb servem para andar pelo mapa. Ao
aprender um golpe novo, eles ficam, e o que sai é escolhido entre os outros (RN-012). Se mais de um da equipe tem o mesmo golpe,
fica com ele o de nível maior; no mesmo nível, o que está mais acima na ordem. Os outros podem trocar o deles. Quando não dá para
saber o nível ou o lugar dele na equipe, o golpe fica. Se os quatro golpes são de locomoção, o novo é recusado, mesmo o False
Swipe.

### RN-157 — False Swipe fixo no conjunto
Quebra a RN-012: é golpe, mas conta como status. Quando aparece, é sempre aprendido, e nenhum golpe o tira depois. O status
que ajuda na captura fica: o conjunto é False Swipe, sono (ou paralisia) e dois ataques; sem status útil, três ataques.
Entra mesmo que a leitura dos golpes atuais venha incompleta, saindo o pior dos que foram lidos. `skip` e `pause` valem
também para ele. Fora da captura conta como golpe sem dano, porque deixa 1 de HP: quem só tem False Swipe com PP está sem PP (RN-011).
Em toda captura, rara ou não, a ordem é: False Swipe até sobrar 1 de HP, sono ou
paralisia, bola. Se quem tem False Swipe é outro da equipe, ele entra (RN-134), e quem saiu pode voltar uma vez para dar o
status. Para quando a barra mostra 1 de HP, quando dois seguidos não mexem nela, ou depois de 8.

### RN-013 — Batalha contra treinador ou jogador
Convite de batalha de outro jogador é recusado (RN-130). Batalha que não é selvagem, como a de um treinador no caminho,
é lutada até o fim, sem jogar bola e sem tentar fugir.

### RN-014 — Cura com item
Com o HP do ativo abaixo de `battle.potion_hp`, usa a menor poção/berry que cobre o que falta, no
máximo `battle.hp_items_per_battle` por batalha. Se o selvagem está quase caindo
(15%) e há golpe que termina, ataca em vez de curar. Mochila sem cura → não tenta
de novo nesta batalha. Fora da batalha, 1º da equipe quase sem HP e sem cura → pausa.
(Para ir ao Pokécenter: RN-135.)

### RN-015 — Quem não aguenta mais sai
Com `battle.switch_weak`, o ativo sem PP de dano, ou com HP abaixo de `battle.switch_hp`, e sem item na mochila que
resolva, dá lugar a quem combina melhor com o adversário, entre os que têm HP e PP e não saíram nesta batalha: HP × o que
o melhor golpe dele tira ÷ o que ele sofre dos tipos do adversário e dos ataques que o adversário já mostrou. Também sai
antes de cair, se o próximo golpe pode derrubar e quem entra combina tão bem ou melhor. Quem ficou sem PP só volta a
ser escolhido depois de recuperar. Se quem entrou não tem golpe que sirva, entra o próximo. O adversário quase caindo é
terminado antes. Mochila sem cura só é aberta de novo depois de 10 minutos. Pausa só quando não sobra ninguém.
Quando o ativo desmaia, quem entra é escolhido do mesmo jeito.
**Entre as batalhas**, se o 1º da equipe está assim, o bot arrasta no painel o mais saudável para o lugar dele: trocar já
dentro da batalha custa um turno e um golpe. Também troca o 1º que não consegue ferir a maior parte dos selvagens da sessão,
se houver alguém bem melhor nisso. A barra do mapa sai uns pontos acima da da batalha, então o limite ali tem 6
pontos de folga. Se o arrasto não funcionar, espera 10 minutos para tentar de novo e troca na
batalha. Quem tem golpe de sono só vai para a frente se não houver outro (RN-134).

### RN-142 — Status da equipe curado depois da batalha
Opcional (`battle.cure_status`, desligado por padrão). Depois de cada batalha, uma olhada no painel da equipe: o selo em
cima do nome diz quem está paralisado, envenenado, dormindo, queimado ou congelado. Se houver alguém, o bot abre a
mochila na aba dos remédios, usa o item e fecha. Primeiro o que cura só aquele status (Cheri, Pecha, Chesto, Rawst e
Aspear Berry, Antidote, Paralyze Heal, Awakening, Burn Heal, Ice Heal), depois os que curam tudo (Heal Powder, Lava
Cookie, Lum Berry, Full Heal, Full Restore). Confere pelo selo se curou. Sem item, ou se ele não fez efeito, só tenta de
novo aquele status em 30 minutos ou depois do Pokémart. Desmaiado fica de fora.

### RN-148 — Primeiro golpe sem espera à toa
A mensagem “Go Ponyta!” fica na tela com os golpes já liberados. No 1º turno, frase inteira e botões acesos bastam para
jogar; nos outros, uma mensagem parada por 3 segundos (6 depois de um golpe dela, porque o jogo ainda conta o efeito e a
Exp.). A janela de raro é lida enquanto os golpes abrem. Nada disso pula a conferência dos raros (RN-024).

## Captura

### RN-020 — Como capturar
Vale para qualquer alvo: raro, ainda não capturado ou da lista. A cada turno, nesta ordem:
1. **False Swipe** até sobrar 1 de HP, se alguém da equipe tem (RN-157). É o único golpe que tira HP **numa captura**, comum ou rara, mesmo quando a conta diz que outro não derruba: ela depende do nível lido na tela, e um nível lido
   errado derruba o alvo. Quem não tem mais nada a fazer joga a bola com o HP cheio.
2. **Status** (`catch.use_status` nas capturas normais e `shiny.use_status` nos raros, uma sem mexer na outra): sono, ou paralisia. Se outro da equipe tem um melhor, ele entra
   (RN-134). Até 5 tentativas.
3. **Bola**. Com o alvo dormindo vai direto para ela. No máximo `catch.max_balls` por batalha.

### RN-186 — Status que não funciona neste adversário
Quando o golpe de status não pega, o que o jogo escreve diz por quê. **“The attack missed”** é azar: tenta de novo. Uma
**habilidade** que o barra (“Primeape's Vital Spirit activated!”) tira da batalha todos os golpes que ela barra: Vital Spirit,
Insomnia e Sweet Veil, os de sono; Limber, os de paralisia; Overcoat, os de pó; a lista está em `gamedata.py`. **“It doesn't
affect…”** sem dizer por quê tira só aquele golpe. A captura segue com o que sobra: paralisia no lugar do sono, de quem está em
campo ou de outro da equipe, ou a bola. Vale só naquela batalha: a mesma espécie pode vir com outra habilidade.

### RN-162 — Leituras confirmadas durante a captura
**Níveis:** lidos algarismo por algarismo, comparando com o desenho das letras do jogo (`vision/digits.py`), e não pelo leitor
de texto comum, que já trocou “42” por “4”. Cada lugar tem de ser claramente um algarismo ou estar claramente vazio; sem
essa certeza, não há nível, e tudo o que depende dele fica de fora. O nível dela só vale se o painel da equipe mostra o mesmo
número em quem está em campo; o do selvagem é o que mais se repetiu nas leituras da batalha.
**Quem é:** a espécie e o “Wild” não mudam no meio da batalha: vale o que mais se leu, e um título ilegível num turno não
apaga nada. Com o nome ilegível desde o começo, a marca do jogo (RN-021) decide se é para capturar.
**Captura começada vai até o fim:** depois da primeira jogada de captura, nenhuma leitura a transforma em ataque.

### RN-021 — Já capturado é o que o jogo diz
A **pokébola pequena sob o nível** do selvagem é a regra absoluta: com ela, a espécie já foi capturada;
sem ela, não. Vale a leitura feita com a batalha pronta (botões à mostra) e igual em 2 leituras
seguidas — com a janela ainda abrindo a marca não aparece. Até lá vale a lista “Pokémon que já tenho”.
A decisão do turno usa sempre a marca confirmada, mesmo quando a tela é relida no meio dele.
A cada encontro selvagem a lista é corrigida pela marca do jogo (tirar uma espécie pede 3 leituras
seguidas de “não capturado”).

### RN-022 — Lista de capturados se mantém sozinha
Toda captura feita pelo bot entra em `catch.owned` e é gravada na hora (sem esperar o fim da sessão).
Durante a caça o HUD não deixa editar essa lista, para não apagar um registro automático.
O fim da batalha é lido da mensagem inteira do jogo (“Success!” também é captura): frase ainda sendo
escrita não conta. Fim que não deu para ler: se jogou bola, conta como provável captura (a marca do próximo encontro
corrige); se não, como derrotado. Exp. ganha logo depois de uma bola, sem ninguém ter atacado, é captura certa: a frase
“Success!” às vezes passa rápido demais para ser lida.

### RN-023 — Alvos e fugas
`catch.targets` são sempre capturados. `catch.catch_uncaught` captura qualquer espécie ainda não
capturada (RN-021). `battle.run_from` sempre foge; `battle.run_from_all_others` foge de tudo que não
for capturar. Captura vence fuga.

### RN-024 — Shiny e formas raras
Shiny é sempre capturado (`shiny.always_catch`, ignora fugas) com as bolas do shiny; contra ele só entram False Swipe, status e bola.
**Os sinais são conferidos antes do primeiro golpe**: a janela de “Pokémon raro” que o jogo abre (o bot fecha no Ok), o
desenho dele com manchas de outra cor ou forma em relação ao normal da espécie, a partir de 5% dele (o bot aprende o normal na primeira vez que a vê e exige duas olhadas
iguais; só compara desenhos do mesmo sexo e com a janela da batalha no mesmo tamanho: sem um assim, aprende e não conclui
nada; um desenho que aparece mais de 1 vez a cada 8 é outro normal; se ele encosta no barranco do fundo, os dois são separados), as cores
dele mais próximas das do shiny que das normais (espécies até a 5ª geração; vale já no primeiro encontro), o “S” dourado à esquerda do nome (pelo menos duas
leituras com a batalha pronta), a palavra “Shiny” no título (depois do “VS.” ou do “Wild”, e igual em outros
tamanhos de leitura: o nome da jogadora mal lido não é forma especial) e o anúncio no chat (“Fulana encountered a
Shiny Zubat”, com o nome dela; ou “A player encountered…” com a mesma espécie, no segundo em que a batalha abriu; na
primeira leitura da sessão, só se a espécie bater). Qualquer sinal confirmado vale; o que não deu para conferir também. A pokébola de “já capturado” é da espécie, não da forma: não muda nada aqui.
Forma de evento (“Christmas Dunsparce”, ou desenho diferente) vale como shiny se `shiny.forms`. A tela de todo encontro raro fica guardada em `frames/`.

### RN-140 — Registro dos encontros
De cada encontro fica uma imagem pequena em `frames/encontros/` e uma linha em `encontros.csv`: espécie, nível, quanto o
desenho se parece com o normal, sinais de raro, título lido e resultado. Ficam por 3 dias (RN-119). Em
**Captura → Shiny e raros → Ver os encontros guardados**, uma página mostra primeiro os raros, os diferentes e os vistos pela 1ª vez.

### RN-025 — Selvagem só com certeza
Título da batalha ambíguo não é tratado como selvagem (nada de capturar ou fugir do Pokémon de outro
treinador).

### RN-026 — Qual pokébola jogar
Só existem as 19 bolas do jogo: Pokéball, Premier, Great, Ultra, Friend, Luxury, Level,
Lure, Moon, Love, Fast, Nest, Net, Dive, Repeat, Quick, Cherish, Beast e Master. Captura e shiny têm cada
um a sua lista de bolas permitidas (várias) e uma ordem:
- **pior primeiro**: a de menor valor que houver na mochila (guarda as boas);
- **melhor primeiro**: a de maior multiplicador neste encontro (Quick 5× no 1º turno, Net 3,5× em
  Inseto/Água, Repeat 3,5× se já capturado, Nest/Level pelo nível, Lure, Moon, Beast…); condição que o bot
  não consegue ler (Dive, Fast, Love) conta 1×; empate fica com a de menor valor.

Lista vazia = qualquer bola da mochila, menos Master, Cherish e Beast (essas só se marcadas; a Beast
também vale sozinha contra Ultra Beast). Sem bola permitida na mochila: foge (shiny: pausa).

### RN-027 — A mochila é lida inteira
A primeira linha da lista de itens (onde fica a Pokéball) entra no recorte do OCR; bolas são
reconhecidas com ou sem acento e espaço (“Pokéball”, “Poke Ball”).

## Catálogo de Pokémon

### RN-030 — Só espécies do jogo
Os seletores listam as espécies que existem no jogo: Pokédex nacional 1–809 (gerações 1 a 7). O
reconhecimento por OCR continua usando a base inteira.

### RN-031 — Valores antigos ficam na lista
Valores antigos fora do catálogo continuam na configuração, marcados com ⚠ no seletor, até a pessoa
remover.

### RN-032 — Sem limite de quantidade
Não há limite de espécies nas listas (alvos, capturados, fugas); o resumo do botão não trunca a lista.

## Zona e movimento (um só)

### RN-111 — Posição pela foto do mapa
A posição sai do encaixe da tela do jogo na foto da zona: não soma passos e não usa IA. O que se compara é o
desenho, não o brilho: foto tirada à noite, com lampiões acesos, vale de dia e vice-versa. Tela que não
encaixa, ou que encaixa quase igual em dois lugares, não dá posição. Em caverna, onde o chão se repete a
cada tile, quem desempata são os pontos marcantes (pedras, escadas): o lugar certo reúne pelo menos o triplo dos vizinhos.

Atrás de uma copa a personagem some da tela: um detalhe parecido do cenário só passa por ela se estiver onde ela pode ter
ido parar; mais longe, só com semelhança alta.

### RN-112 — Cada zona é guardada e melhora sozinha
Foto e pintura ficam em `calib/areas/<nome>/` e aparecem na lista pelo nome que a jogadora deu. O tile 0,0 é
onde ela estava na primeira foto. Caçando perto da borda da foto, a parte nova entra nela.

### RN-113 — Caça onde foi pintado
A personagem caça nos tiles verdes e pode começar em qualquer lugar da foto. É preciso haver pelo menos 2
tiles verdes seguidos. Passagem em que ela bate sem sair do lugar fica evitada por 1 minuto. Aprender o visual
da personagem dá um passo para cada lado: na caça só acontece se os quatro lados forem verdes.

### RN-124 — Marcar andando
“Marcar andando” pinta de verde cada tile por onde a jogadora passa, e a foto cresce junto. Só entra na foto
a tela com o jogo na frente das outras janelas e fora de batalha.

### RN-121 — A tecla é solta pelo que se vê
Andando, a posição é medida na foto do mapa a cada olhada e a tecla é solta, ou trocada na esquina, quando a
personagem **entra** no último tile do trecho: o jogo sempre termina esse passo. Conta onde ela está agora (a
última posição vista mais o que andou desde aquela captura), não onde estava na foto. Se a próxima olhada
chegaria tarde, a tecla é solta na hora prevista e o bot confere onde ela parou antes de seguir: com o PC
lento ela anda em trechos com paradas, mas não passa do ponto.

### RN-122 — Linhas compridas
A zona é percorrida pelos trechos retos mais compridos, dando preferência ao que está há mais tempo sem
visita (RN-175). Passo de 1 tile só onde a forma da zona obriga.

### RN-175 — O percurso varia, no mesmo ritmo
A cada volta ela varre a zona por linhas ou por colunas, sorteia o próximo trecho entre os que custam praticamente o mesmo
e, num trecho comprido, às vezes vira um ou dois tiles antes do fim. O sorteio é só do caminho: não há espera a mais.

### RN-123 — Vermelho se evita, mas não prende
Vermelho é onde não caçar, não uma parede: fica fora do caminho de quem caça no verde. Fora da caça (chegar ao verde,
ir ao Pokécenter ou voltar) é atravessado quando a volta por fora dele é bem maior. Partes de verde que não se encostam são zonas separadas: ela fica na parte em que está.

### RN-126 — O verde é uma cerca
De dentro do verde, nenhum caminho planejado passa fora dele, nem com passagem fechada: assim ela não chega à
troca de mapa. Se aparecer fora, a tecla é solta na hora e o próximo caminho é a volta mais curta ao verde. Parede
só é anotada na segunda batida seguida no mesmo lugar. Posição muito longe da anterior precisa de duas olhadas
iguais para valer.

### RN-173 — Parada antes da borda do verde
Depois da borda pode haver um degrau que só se desce. Toda tecla de andar é apertada já com hora marcada para ser solta,
contada pela última posição vista e pela velocidade dela: se o PC engasga e a olhada seguinte demora, a tecla é solta do
mesmo jeito. Num trecho que termina na borda, a hora marcada é a do tile anterior até uma olhada recente e coerente liberar
o último; sem ela, para antes, confere onde está e dá um toque de um tile. Curva rente à borda só é emendada quando ela foi
vista no tile certo. Trechos de 5 tiles ou mais dão meia-volta um tile antes da borda. A velocidade dela fica guardada de uma caça para a
outra, para já começar no ritmo certo.

### RN-174 — Caiu fora do verde: procura a entrada
Fora do verde, um passo que barra não é repetido até ela voltar, e os passos ao lado dele, na mesma direção, vão ficando
menos preferidos: depois de umas tentativas num degrau comprido ela dá a volta. Essas batidas não ficam guardadas como paredes
da zona. Se em 3 minutos não achar a volta, pausa e avisa.

### RN-102 — Batalha e tecla de parar soltam a tecla na hora
Durante a caminhada o bot confere a batalha a cada quarto de segundo, também ao parar (o mapa continua visível
atrás da janela da batalha), e a tecla de parar a cada olhada; nos dois casos solta a tecla imediatamente.

### RN-114 — Travou: resolve sozinho, sem pausar
Tela não reconhecida ou personagem que não sai do lugar **não pausam** o bot. Ele solta a tecla e tenta, nesta
ordem: olhar de novo; esquecer as passagens barradas; fechar diálogo conhecido;
perguntar à IA local (RN-076), só depois de 15 segundos; esperar um pouco e repetir. Depois de 3 minutos assim apita e avisa no topo, mas
continua tentando, e volta a caçar sozinho quando se reconhece. Só pausa o que depende dela: janela em tamanho
diferente do da foto, nenhum caminho até o verde, ou visual da personagem ainda não aprendido.

### RN-147 — Aprende os lugares difíceis de cada zona
Uma passagem que barrou em 3 ocasiões diferentes não é mais tentada. Uma curva em que ela virou um tile antes ou depois 2
vezes passa a ser feita parando para conferir a posição. Fica guardado com o mapa (`aprendido.json`); pintar a zona de
novo recomeça. Se as passagens guardadas fecharem todos os caminhos, elas são esquecidas.

## Dividir o PC com ela

### RN-125 — Cliques reais: espera enquanto ela usa o PC
Neste modo o bot usa o teclado e o mouse de verdade do Windows, que só chegam à janela ativa. Se a jogadora abre outra janela, a tecla é solta e o bot espera, sem tomar a frente e sem ler a tela.
Volta quando o jogo volta para a frente ou depois de `window.share_wait_s` segundos sem ninguém mexer no PC
(0 = só quando ela voltar). Iniciar e Retomar trazem o jogo para a frente na hora; se o Windows recusar, tenta de outros
dois jeitos.

### RN-163 — Cliques reais com o PC sozinho
Funcionamento sem ninguém no PC. A imagem é pedida à própria janela do jogo, então um aviso do
Windows ou o teclado virtual por cima não entram na leitura. Antes de cada clique ele confere de quem é aquele ponto da tela:
se outra janela cobre o jogo, o jogo passa por cima de todas até o hPRO parar ou ela voltar ao PC; se nem assim, não clica.
Enquanto caça, em qualquer modo, o PC não dorme; nos cliques reais, a tela também não apaga. Na reabertura, se o jogo nasce
atrás de outra janela, vem para a frente depois de 10 s sem ninguém mexer. Uma nova tentativa continua do jogo que ela abriu. Se os toques reais não chegam ao jogo (ele não vem para a frente em 2 tentativas, o login não aceita os cliques,
ou ela não sai do lugar em 3), o bot passa a cliques injetados até o fim daquela caça, em vez de ficar parado. Com duas
cópias do jogo abertas, continua na que já usava.

### RN-127 — Cliques injetados ou reais, ela escolhe
Dois modos (`window.input`). **Injetados** (padrão): o PC é dela, e nada do que o bot faz aparece. Os comandos vão só
para a janela do jogo e a tela é lida da própria janela, mesmo com outras por cima. O ponteiro, o teclado e a janela
ativa são dela. As batalhas são jogadas pelo teclado (RN-137); sobram os cliques em itens, fichas da equipe, avisos e
balcões. Como o jogo confere onde está o ponteiro ao clicar, a janela dele desliza por um ou dois décimos de segundo até
o botão ficar debaixo do ponteiro: **transparente**, no fundo de todas as outras, com um retrato vivo no lugar dela.
Depois volta ao lugar e à ordem de antes. Um clique dela nesse instante cai na janela dela. Se o ponteiro está rápido
demais para acompanhar, o bot tenta na próxima olhada. Depois de cada jogada confere se o jogo reagiu: a que não pegou
não conta como turno nem como falta de bola. Janela minimizada não tem imagem: o bot espera. **Reais**: vale a RN-125.

### RN-136 — Entradas íntegras
Mouse e teclado saem por um lugar só (`control/win.py` e `control/background.py`). Tudo o que é apertado é solto, mesmo
com erro no meio; ao parar, ao fechar o HUD ou num erro, o que o bot segurava é solto. Depois de Parar, nada mais é
apertado, a não ser o Esc que apaga uma mensagem pela metade no chat (RN-185). Um ponto fora da janela do jogo como ela é agora não é clicado, e no modo real nada é apertado se ela trocou
de janela no meio. Numa pausa no balcão, o trajeto continua da ação em que parou.

### RN-137 — Batalha pelo teclado
No modo injetado a batalha é jogada pelas teclas do próprio jogo: 1 golpes, 2 equipe, 3 itens, 4 fugir; com os golpes ou
a equipe abertos, 1 a 6 escolhem da lista e 7 volta. Como o mesmo número muda de sentido, o bot confere antes se o painel
está aberto. Tecla que não faz efeito vira um clique; depois de três seguidas, passa a clicar.

### RN-128 — Reabrir o jogo de tempos em tempos
Opcional (`reopen.enabled`, desligado por padrão). Num momento sorteado entre 30 min e 1h30, sorteado de novo a cada vez,
o bot fecha o jogo, deixa fechado de 1 a 5 minutos (também sorteado; o registro diz a hora em que abre), abre, clica no
servidor escolhido e volta a caçar. O tempo fechado não conta no rendimento por hora. Se ela abrir o jogo antes, continua
dele; se pausar, abre assim que ela retomar. Em batalha, em pausa ou no meio de um trajeto, espera acabar. Entra com o login que o próprio jogo lembra, com até 4 tentativas.
Se não chegar ao mapa, continua tentando (RN-153). O jogo pode abrir tomando a frente: a janela que ela usava volta na hora.

### RN-153 — O jogo fechou sozinho: abre de novo
Janela do jogo que some com a caça ligada conta como queda. O bot abre, entra e volta a caçar sozinho, com
ou sem `reopen.enabled`, também no meio de uma batalha (que não conta como resultado) ou de um trajeto (refaz o trecho em
que estava). Se ela já abriu o jogo, continua dele, mesmo na tela de
entrada; depois de uma falha, enquanto ela mexe no jogo o bot só espera. Não deu: tenta de novo em 1, 2, 5, 15 e depois a cada 30 min; na 3ª
tentativa seguida sem voltar ao mapa avisa, no HUD e no celular, e continua tentando. Cair de novo menos de 5 min depois de
voltar conta como tentativa que não deu. Em pausa não abre nada: abre ao retomar. Só chama por ela se o executável não existe.

### RN-154 — O jogo congelou: fecha e abre de novo
Com a caça ligada, dois sinais: o Windows diz que a janela não responde há 30 s (90 s se o jogo está abrindo), ou a
imagem não muda em nada por 3 min (no jogo vivo o relógio muda). O bot pede para fechar, encerra à força se em 15 s não
fechou, e daí vale a RN-153. Em pausa ou com o PC voltando da suspensão, não conta; com a tela do Windows
bloqueada, a imagem parada não conta.

### RN-129 — Pouca CPU, e IA só na dúvida
O OCR roda numa thread que dorme entre as leituras, no tamanho que o texto pede. O que não mudou na tela não é lido de
novo: chat igual, mensagem ainda sendo escrita e rótulos da batalha enquanto há mensagem. Andando, a tela é olhada menos
vezes no meio de um trecho comprido. A IA local só carrega numa dúvida e sai da placa de vídeo depois de 2 min sem uso.

## Janelas do jogo

### RN-130 — Responder às janelas do jogo
Depois de cada batalha, e sempre que parece haver uma janela aberta no mapa, o bot lê o meio da tela e responde na
hora. **Aprender golpe**: decide uma vez (RN-012) e confirma a própria decisão no “Are you sure…”, seja de esquecer um
golpe ou de não aprender. **Evolução** (`evolve`): deixa evoluir, não deixa ou pausa; o aviso “has evolved” é fechado
no Ok, mesmo aberto por cima de outra janela.
**Convite de outro jogador** (batalha, troca, amizade, grupo; `safety.decline_invites`, ligado): recusa no No e segue
caçando, também no meio de uma batalha. Desligado: pausa. Aviso de encontro raro: RN-024. Outra pergunta com Yes e No:
RN-138.

### RN-171 — Identificar mensagens dirigidas à jogadora
Analisa as linhas novas do chat aberto e identifica mensagens dirigidas à jogadora. Registra o nome, o texto e o tipo de
conteúdo (cumprimento, pergunta, informação ou pedido). Conversas de terceiros, anúncios de raros, avisos de rotina do jogo
e mensagens escritas pela própria jogadora ficam de fora. A mesma mensagem lida outra vez conta uma vez.
Janelas do jogo que exigem atenção ficam abertas para a jogadora; a caça continua quando ela conclui a interação.
O resultado fica na memória, nos 50 mais recentes (`Contacts.found`). O chat é olhado a cada 12 s e só as linhas novas passam
pelo OCR.

### RN-172 — Chat aberto na All
Caçando no mapa, a cada 5 s o hPRO confere pela cor, sem OCR, se o chat está aberto e na aba All, e clica se não estiver.
Os nomes das abas são lidos quando elas mudam: uma que não é canal conta como contato (RN-171). Depois de 3 cliques sem
efeito, espera 5 minutos.

### RN-183 — “gz” para quem encontrou um shiny
Com `chat.gz` (ligado), quando o chat anuncia o shiny de outra pessoa (“Fulana encountered a Shiny Zubat”, ou “A player
encountered…”), o bot escreve “gz” na aba All, de 1 a 4 segundos depois de ler o anúncio, no mapa e fora de batalha. Forma de
evento (“Christmas …”) não conta, nem o shiny dela. Um “gz” por anúncio, até 30 segundos depois da hora que o chat mostra para ele; passou disso (uma
batalha comprida, por exemplo), não manda. Antes de
enviar confere se o texto apareceu no campo, e depois, se o campo voltou ao normal. Depois de 3 vezes sem resposta do campo,
desiste até a próxima caça.

### RN-185 — Responder a quem fala com ela
Com `chat.replies` (desligado por padrão), cada contato (RN-171) é tratado uma vez, no mapa e fora de batalha, e o resultado
fica em `Contact.outcome`. As regras (`answers.py`) decidem:
- **ANSWERED**: cumprimento, agradecimento, parabéns e despedida; informações sobre a caça, a zona atual, o tempo de sessão,
  encontros, capturas e raros. Em inglês ou português.
- **NEEDS_AI**: perguntas curtas e solicitações conversacionais dirigidas à jogadora, incluindo troca, convite, ajuda e assuntos
  pessoais. A IA pode responder em linguagem natural, sem afirmar que executou uma ação ou assumir compromissos. Com
  `chat.replies_ai` e a IA local ligada, entra por último na fila da IA (RN-075), sem segurar a caça.
  Um comentário comum na mensagem privada também vai para a IA, que pode escolher não responder.
- **IGNORE**: mensagens de rotina do jogo, conversas de terceiros e mensagens ambíguas.

**Equipe do jogo e testes de presença**: mensagem da equipe dirigida a ela, ou alguém querendo saber se ela está ali ("você é
um bot?", "está aí?", digitar um código), não é respondida nem vai para a IA. O hPRO pausa, toca o alarme, avisa no celular
e fica parado até ela voltar. Vale com `chat.replies` ligado, no mapa e fora de batalha, até 15 minutos depois da mensagem;
várias mensagens da mesma pessoa chamam uma vez. A equipe falando com todos não chama. A IA também pode pedir essa pausa.

**Onde responde**: mensagem privada, na janela “MSG - Fulano” da própria pessoa: clica no “Click here to chat.”, escreve, confere
e envia, sem o nome na frente. Se a janela não está à vista, procura a cada 3 s; depois de 20 s sem achar, passa para a
próxima conversa. Se a jogadora já escreveu nela depois da mensagem, não responde. Nunca responde na All, na Local nem em
outro canal (na All sai só o “gz”, RN-183). Janelas do jogo seguem a RN-130. Uma janela recolhida que não abre em 2 cliques
não impede as outras de serem abertas.
A resposta da IA deve caber em 70 caracteres, em uma linha, sem inventar dados nem promessas. Se não souber, informa que não sabe.
IA fora do ar, lenta (45 s) ou resposta inválida: a mensagem fica sem resposta e não é processada novamente.
Vale até 2 minutos depois da mensagem; 6 por pessoa em 10 minutos, sem repetir a mesma resposta, e 30 por hora. O campo do
chat é conferido antes do envio, como no “gz” (RN-183); se o envio falhar, o texto é apagado. Depois de 3 falhas de confirmação,
desiste até a próxima caça.

### RN-131 — Tela de batalha que não entende
Sem botões, golpes nem mensagem que reconheça, o bot espera: quase sempre é animação. Com 3 segundos fecha a mochila
esquecida aberta, com 6 procura uma janela do jogo por cima (RN-130) e com 20 a IA decide (RN-141).

### RN-141 — Batalha parada: primeiro as regras, depois a IA
Sem jogada nem mensagem nova por 20 segundos, o bot tenta até 3 vezes o que a tela pede, sem IA: responde a uma janela aberta,
põe outro no lugar de quem desmaiou, fecha a mochila esquecida ou, se é a vez dele e o Pokémon está de pé, usa outro golpe
disponível (RN-011). Só se a tela não for clara, ou se isso não resolver, a IA local olha a tela e escolhe o próximo passo de uma lista fechada: trocar
de Pokémon, atacar, fechar a lista aberta, responder à janela, fugir ou esperar. O bot só faz o que é possível naquela hora e
descarta resposta que contradiz a tela, como “desmaiou” com HP na barra; sem IA, tenta na ordem mais provável o que ainda não tentou. Um raro não é atacado nem abandonado assim. Depois de 6
tentativas pausa, avisa e volta sozinho no tempo da RN-061.
Pokémon que desmaia é trocado assim que a lista abre, mesmo com a mensagem ainda na tela (RN-015).

### RN-138 — A IA responde às janelas desconhecidas
Pergunta com Yes e No que o bot não conhece: a IA local lê a janela e escolhe, e a caça segue. O Yes só vale com
confiança e quando não há nada a gastar, perder ou abandonar; sem IA, sem resposta em 25 s ou na dúvida, é No. A tela
fica guardada em `frames/` e a resposta aparece no registro. Aviso só com “Ok” é fechado no Ok; caixa de opções sem Yes e No, no Esc.
Janela que não fecha pausa e volta sozinha depois do tempo da RN-061.

### RN-139 — Ver a janela na hora, sem gastar mais
Uma janela com No e Yes é reconhecida pela cor dos dois botões, na imagem que o bot já capturou: ~0,4 ms, sem OCR, IA ou
captura a mais. Andando, olha 4 vezes por segundo, junto com a batalha; na batalha, a cada olhada e enquanto espera uma
jogada. Só então lê o texto. Se não entendeu o texto (a janela ainda abrindo), fica parado e lê de
novo; depois de 4 leituras, não era uma pergunta: espera 25 segundos para olhar de novo.

## Robustez

### RN-118 — Tropeço não encerra a caça
Um erro inesperado solta a tecla, vai para o registro e o bot segue; 5 erros em um minuto param o bot.
Batalha sem ação nem mensagem nova: RN-141.

### RN-133 — O HUD do jogo tem qualquer tamanho
O bot descobre sozinho o tamanho do HUD (Options → GUI Scale), pelos selos “HP” do painel da equipe, e ajusta tudo o que
lê e clica: equipe, chat, batalha, mochila e avisos. Vale mudar no meio da caça. O zoom do cenário (“Game Zoom”) é outra
coisa: o mapa fotografado só serve no zoom em que foi feito.

### RN-134 — Conhecer a equipe
Em todo tipo de caça (andando, pescando, surfando), ao começar e quando a equipe muda (outro Pokémon ou ordem, golpe novo, evolução, todos curados), o bot abre a ficha de
cada um no mapa, anota golpes, PP, Atk. e Sp. Atk. e fecha. É assim que sabe quem adormece, em qualquer lugar da equipe: na captura
entra o de maior chance de adormecer aquele alvo (Sleep Powder não pega em planta). Na batalha, o PP do ativo é
atualizado pelo painel de golpes. A ficha é lida onde estiver, mesmo por cima do painel da equipe, e é fechada antes de abrir
a próxima. Ficha que não abriu: espera uns segundos e tenta de novo só as que faltam, sem começar a caçar. Depois de 3 leituras
sem conseguir, caça assim, avisa e continua tentando, cada vez mais espaçado. Se a leitura foi interrompida (pausa, outra janela
na frente), continua assim que der.

### RN-135 — Trajetos até o Pokécenter e o Pokémart
A jogadora leva a personagem uma vez, da zona de caça ao balcão e de volta, e o bot repete. O trajeto **pertence à zona
em que começou**: outra zona precisa do seu. Não é vídeo: `trajeto.json` tem cada tile, na ordem, as saídas (portas) e as
teclas e cliques do balcão; as fotos servem só para saber onde ela está. Voltas à toa são retiradas.
- **Quando**: Pokécenter, se o 1º não aguenta lutar, não há item que resolva e só sobrou quem adormece (RN-134), ou
  ninguém; Pokémart, pela lista de compras (RN-180). Fora da batalha. Se foi e não resolveu, só vai de novo
  depois de 10 minutos.
- **Como**: de onde estiver, vai ao passo mais próximo e segue os gravados. No caminho, foge do que não é para capturar.
  Alguém na frente: contorna, de preferência por onde já se sabe que passa.
- **No balcão**: repete as teclas e os cliques. Só clica se a tela em volta estiver como na gravação. No Pokécenter
  confere o HP da equipe; se não encheu, continua a conversa (à pergunta “1. Yes”, responde sim) e, se nada resolver,
  chama a jogadora.
- **90 segundos andando sem pisar em nenhum tile novo** (batalha não conta): para o trajeto e chama a jogadora. Ir e
  voltar pelos mesmos tiles não é avançar.
- **Portas**: sai pela tecla gravada; se não sair, volta à porta e tenta o lado para onde vinha andando.
- **Desmaiou** e acordou num lugar do trajeto: volta por ele.
- Conversa no meio do caminho é repetida, mas não conta como balcão: no Pokécenter, balcão é onde a equipe ficou
  cheia. Gravação sem o balcão, ou sem a volta, não é guardada.

### RN-176 — Comprar no Pokémart
No balcão, o bot repete a conversa gravada até a loja abrir; o que a jogadora comprou na gravação não importa. Daí em diante
segue a lista (RN-180): acha cada item (rolando, se preciso), escreve a quantidade que falta, **confere o número na tela** e
só então compra e confirma. Quantidade que não confere não é comprada; item que a loja não vende fica no registro e não é
motivo para voltar a ela; acabou o dinheiro, para por ali e só tenta de novo depois de 1 hora. No fim fecha a janela e volta.

### RN-180 — Lista de compras: mínimo e até ter
Em Pokécenter e Pokémart, cada item tem um **mínimo** e **até quanto ter** (`shop.balls`, `shop.potions`, `shop.cures`,
`shop.others`, `shop.training`). Quando um chega ao mínimo, ela vai ao Pokémart e completa: com mínimo 50, até ter 100 e 47 na
mochila, compra 53. Na mesma ida completa todos os outros da lista. Lista vazia: não vai às compras.
- **Catálogo**: tudo o que os Pokémarts e as lojas de departamento do PRO vendem, com preço e efeito (`data/loja.json`, da
  wiki do jogo), e uma estimativa de quanto custa cada ida.
- **Quanto há**: a mochila é aberta no mapa no começo da caça e a cada 40 minutos (itens, bolas e remédios). No meio, a conta
  segue pelo que o bot usa e compra, e pelo que a mochila da batalha mostra.

### RN-181 — Gravar só a ida
Quando a volta é pelo mesmo caminho, a gravação pode ser concluída no balcão. O hPRO pergunta se a volta é igual e, se for,
monta a volta com a ida ao contrário: os mesmos lugares e as mesmas portas. Na mesma hora leva a personagem de volta por ela e
para ao chegar à zona de caça: só então a volta fica marcada como conferida. Se não conseguir (um degrau que só se desce, por
exemplo), pausa e diz como gravar a volta. O mesmo vale para “Volta igual à ida”, em “Ver o caminho”: é conferida no primeiro
uso, e a página mostra enquanto não foi.

### RN-177 — Gente no caminho
Pessoas e Pokémon andam pelos mapas. Quem barra um tile do trajeto é contornado na primeira batida, pelo lado mais curto.
Sem espaço, ou se a volta for grande, ela recua 3 tiles para dar passagem e tenta de novo. O tile fica marcado por 6
segundos só, porque quem estava ali pode ter saído. Nada disso fica guardado como parede.

### RN-178 — Sem False Swipe, vai ao Pokécenter
Com `trips.no_false_swipe`, vai ao Pokécenter quando acaba o PP do False Swipe em todos da equipe que têm o golpe. Só
depois de lidas as fichas de toda a equipe.

### RN-155 — Ver e corrigir o trajeto
Em Pokécenter e Pokémart → “Ver o caminho”, o trajeto gravado aparece sobre a foto de cada lugar, trecho a
trecho: por onde anda, em que ordem, onde acaba, para que lado sai ou vira, e como ela sai da grama até o começo dele. Dá
para pintar outro caminho, mudar o fim e marcar o que evitar. Trecho com buraco não é salvo: o aviso diz qual e o que
falta. As teclas do balcão não mudam aqui: para isso, grava-se de novo.

### RN-165 — Trajeto por vários mapas
O Pokécenter nem sempre fica no mapa da caça: o trajeto passa por quantos lugares for preciso (Route 4 → Cerulean City →
Pokecenter Cerulean, e de volta), com um trecho para cada um e o nome que o jogo mostra sob o relógio.
- **Trocar de lugar**: o nome muda um instante antes de o cenário sumir. Só vira “o mesmo mapa, com outro nome” se o cenário
  continua o mesmo por 2 s. Nome que já é de outro lugar do trajeto é recusado neste.
- **Onde ela está**: perto da borda do mapa a câmera para e é ela que anda pela tela. Olhada em que ela não foi vista não
  anota passo nem entra na foto; supor o centro da tela gravava a cidade em ziguezague.
- **No editor**: “Tirar trecho” remove um trecho; “Volta igual à ida” refaz a volta toda, com os mesmos mapas, ao contrário; e os
  pontos brancos, da grama ao começo do caminho, podem ser pintados. Linha que pula tiles é avisada.

### RN-166 — Mapa de passagem e pedaço regravado
Às vezes o caminho sai de um mapa e volta a ele por outro (Route 24 → Route 25 → Route 24, para subir na ponte).
- **Gravação**: a tela é fotografada a cada 0,1 s, à parte da análise, que pode atrasar sem perder passos: ao concluir, o
  que falta é analisado. Nome novo sob o relógio com o cenário desconhecido já é outro lugar, mesmo que ela o cruze em um
  segundo. Os tiles entre duas olhadas na mesma linha também contam, e a porta é a última seta de antes de o lugar sumir.
- **“Gravar a partir daqui”**: ela mostra andando, do trecho escolhido até um ponto do caminho que já está certo; o que
  gravou entra no lugar do que havia entre os dois. Serve para o mapa que faltou, para o Pokécenter e para refazer um trecho.
- **“Novo trecho”**: à mão, depois do escolhido, em um mapa do trajeto ou em uma zona já fotografada.

- **Na viagem**: perdeu-se e está no lugar do trecho seguinte? Só passou pela porta: segue. Procurar entre todos os trechos
  a mandava para o fim da volta quando a equipe estava com o HP cheio e sem PP.

### RN-167 — Escondida atrás do nome de alguém
Na borda do mapa a câmera para e ela não fica no centro da tela. Se ali o nome de outra pessoa ou uma copa a cobre, a
posição não é a do centro: é a mais perto de onde ela estava há menos de 3 segundos, ou da porta por onde acabou de entrar.

### RN-164 — Descanso entre batalhas
Com `rest.enabled`, a cada 10 a 30 batalhas ela fica parada de 1 a 3 minutos, os dois sorteados de cada vez. Conta toda
batalha: vencida, fugida ou de captura. Durante o descanso nada é mandado ao jogo. Começa no mapa, depois de acabar uma ida ao Pokécenter ou ao Pokémart. O tempo parado não conta no rendimento por hora.

### RN-169 — Descanso ao capturar um raro
Depois de capturar um shiny ou raro, ela sempre fica parada de 3 a 5 minutos, sorteados, e volta a caçar
sozinha. Só vale se ele foi capturado: encontrar, derrotar ou perder não para. Não depende do descanso entre batalhas, e a
contagem dele recomeça depois.

### RN-149 — Batalha no meio de uma gravação
Ao fotografar um lugar ou gravar um trajeto, batalha não atrapalha. Uma tela só entra na foto se nenhuma batalha abrir até
0,8 s depois dela, e nada entra até 1 s depois do fim. As teclas da batalha não viram ações do trajeto, e a janela dela
abrindo não conta como lugar novo. Troca de lugar é vista pelo cenário **e** pelo nome que o jogo mostra sob o relógio
(comparado como desenho, sem OCR): duas cavernas parecidas não se confundem. Quem entra correndo não precisa parar. O
registro avisa quando o balcão e a volta foram reconhecidos; se ela clica em Concluir assim que chega, a chegada é
conferida na última tela. Gravação que não serviu deixa a última tela em `frames/`.

### RN-150 — Opções valem na hora
Toda opção mudada no HUD vale durante a caça, sem Parar e Iniciar: as de batalha e captura, já na jogada seguinte. Trocar
a zona, o modo de jogar ou a IA local vale entre uma batalha e outra. A lista “Já tenho” é a exceção: durante a caça
quem a atualiza é o bot (RN-022).

### RN-151 — PP lido em qualquer tamanho
Os golpes e o PP são lidos em qualquer GUI Scale e conferidos com a ficha do Pokémon (RN-134) e com os turnos anteriores: nome
cortado é completado pelos golpes que ele tem; número que não bate é lido de novo em outro tamanho, e vale o que se repete
ou o mais perto do que ele tinha. Golpe apagado tem 0; golpe aceso tem 1 ou mais.

### RN-152 — Equipe sem condições: espera a cura
Ninguém com PP para atacar, ou ninguém de pé, e sem trajeto até o Pokécenter: o bot para, avisa uma vez e não fica
tentando de novo. A cada 4 segundos olha o painel da equipe: quando todos estiverem cheios e ela parada na parte verde
da zona, volta a caçar sozinho e relê as fichas. Se o HP já estava cheio, a cura não aparece na tela: aí é pelo Retomar.

### RN-132 — Sem a imagem do jogo, espera
Tela bloqueada ou aviso de administrador do Windows: o Windows não entrega a imagem. Isso não é erro nem
batalha travada. O bot espera e continua assim que a imagem volta; se a janela do jogo não existe mais, é a RN-153.

### RN-119 — Telas de diagnóstico têm limite
Imagens de encontros e telas de diagnóstico ficam 3 dias em `frames/`, no máximo 60 telas de cada tipo; das de shiny,
as 100 mais recentes, sem prazo. Tudo junto não passa de 1 GB: acima disso as mais antigas saem antes. A limpeza roda de
hora em hora durante a caça. O `hpro.log` com mais de 3 MB vira `hpro.log.1` ao abrir o hPRO.

### RN-120 — Arquivo estragado não impede de abrir
Configuração, calibração e mapas são gravados inteiros ou não são gravados. `config.yaml` ilegível vira
`config.estragado-<data>.yaml` e o HUD abre com o padrão, avisando. Só um valor que não serve: ele volta ao padrão, o
resto fica, e o aviso diz qual foi. Um número pela metade num campo do HUD não é gravado.

### RN-144 — Reconhecer a janela do jogo
A janela do jogo é reconhecida pelo título **e pelo programa** escolhido em Ajustes: pasta ou página com o mesmo nome
fica de fora. As telas que a IA lê vão ao Ollama do endereço configurado, direto, sem o proxy do Windows. O Telegram e o Discord recebem o texto dos avisos, a foto da batalha com um raro (RN-145) e as respostas aos comandos (RN-158). Configuração, mapas, registro e telas estão no `.gitignore`. As teclas são lidas
ao gravar um trajeto, com o jogo na frente e só as do jogo (a de parar vale sempre).

### RN-145 — Aviso no celular, pelo Telegram
Desligado por padrão (`notify.enabled`), em Avisos. Quem manda é um robô criado por ela no BotFather; o hPRO usa a chave do robô. Para ligar, ela cola a chave e toca em Começar na conversa que
abre: um código no endereço garante que é ela, e o robô só escreve para essa conversa. Avisa de raro (e de como terminou)
e de caça parada, seja uma pausa que precisa dela, o limite atingido ou erros seguidos; parar pelo botão ou pela tecla não
avisa. A chave fica em `calib/telegram.dat`, cifrada pelo Windows, fora do `config.yaml`, do registro e do GitHub. Mandar
não segura a caça; sem internet, tenta 3 vezes e desiste. O aviso de raro leva a foto (`notify.photo`, ligado) quando ele
aparece e no fim: só o título, a cena e a mensagem da batalha, sem o chat. Se a foto não for, o texto vai sozinho.

### RN-168 — A mesma conversa no Discord
O hPRO entra no Discord como o robô dela, sem outro programa aberto, e faz tudo o que faz no Telegram: avisos,
fotos, painéis, ordens e conversa (RN-145, RN-158, RN-159). Há **um menu só, sempre embaixo**: ele se atualiza no
lugar, e desce quando a conversa anda. Os avisos
de raro e os menus que as versões antigas deixaram ali são apagados uma vez. Com os canais do servidor criados, os avisos vão só para eles. Os dois podem ficar ligados juntos. O Discord diz quem é a dona
do robô: só ela é ouvida nos botões dos avisos; o que se escreve no servidor nem chega. O robô aparece desconectado para os
outros, e os “/comandos” que ele já tinha não são mudados. A chave vem da variável ou da credencial do Windows, da pasta do
robô (só leitura) ou do que ela colar; fica no Gerenciador de Credenciais. Se ela pedir, o robô
cria no servidor dela uma categoria dedicada a raros, capturas, avisos e sessões. O que ela desligou em
Avisos vai para lá sem tocar o celular, e um raro capturado toca uma vez só, chamando com @everyone (só na captura; o que apareceu ou fugiu, não). Cada aviso que pede algo dela tem botões, e a
resposta fica nele. Só
cria em servidor de que ela é dona, e, sem permissão, abre a página do Discord em que ela autoriza.

### RN-158 — Comandos pelo celular
Com o Telegram ligado, o hPRO obedece ao que ela escreve ou toca na conversa com o robô (`notify.commands`, ligado). Cada
assunto tem um painel, que se atualiza na mesma mensagem: **Caça** (como está), **Controle** (pausar, continuar, parar,
curar, reabrir o jogo), **Achados** (raros e capturas), **Captura** (alvos e bolas), **Limites** (hora, batalhas, minutos),
**Avisos** (o que chega sem pedir), **Sistema** (versão, atualizar, registro) e **Ajuda**. Uma opção mora num painel só, e
todo painel volta ao menu. Continuar começa, se estava parado, e abre o jogo se ele fechou. Limite que faria parar na hora é
recusado com o motivo. Vale só mensagem dela, na conversa vinculada ao hPRO; qualquer outra é jogada fora sem resposta. Cada ordem vale uma vez, e a que chegou com o hPRO fechado ou sem
internet não é cumprida: ele diz isso e pede de novo. Pausa pedida por ela não volta sozinha. Nada abre janela de aviso no
PC. As ordens ficam no registro. Uma vez por versão, o robô se apresenta com os botões. O hPRO precisa estar aberto no PC.

### RN-161 — hPRO no menu Iniciar
O ícone é um **h** minúsculo branco em fundo vermelho, na janela, na barra de tarefas e no atalho. Ao abrir, o hPRO deixa um
atalho “hPRO” no menu Iniciar, que dá para fixar ali e na barra de tarefas; só o reescreve se ele sumiu ou se a pasta mudou.
Abrir o hPRO com ele já aberto traz a janela que existe para a frente, em vez de abrir outro.

### RN-160 — Resposta rápida no Telegram
O caminho até o Telegram tenta o IPv4 primeiro, com 4 s por endereço, e fica aberto entre as chamadas: um IPv6 que não
responde fazia cada uma levar 20 s ou mais. Abrir um painel não espera nada; só as ordens esperam ser dadas como recebidas
(RN-158). O tempo de cada resposta fica no registro completo.

### RN-159 — Conversar com a IA do PC
O que não é painel nem ordem vai para a IA local (`vision.enabled`), que responde com o que o hPRO já contou: sessão,
equipe, encontros por parte do dia, sessões anteriores, achados e limites. Frase que só começa com o nome de uma ordem é
conversa. Se a IA entendeu um pedido, o hPRO mostra a ordem com um botão de sim, que vale uma vez e por 10 minutos. Espera a batalha acabar, porque a placa de vídeo é da caça, e
responde uma pergunta por vez.

### RN-146 — Rendimento da sessão
O Painel mostra batalhas por hora, Exp. (total, por hora e de cada Pokémon) e dinheiro, somando o que o jogo anuncia nas
mensagens; o que não deu para ler fica de fora. Tempo em pausa não conta. Ao parar, o resumo vai para o registro e, com
pelo menos 10 minutos, uma linha para `frames/sessoes.csv` (as 500 mais recentes): é de onde sai a média de cada zona.
Cada raro, com o fim que teve, e cada captura vão para `frames/achados.csv`, também com 500 linhas.

## HUD

### RN-117 — Editor da zona
Janela própria: pintar (arrastar, ou Shift + arrastar para retângulo), vermelho, apagar, desfazer e ver onde a
personagem está. “Salvar e usar” só escolhe a zona se der para caçar nela; senão, salva e diz o que falta.

### RN-179 — Três tipos de caça
Andando, surfando e pescando (`hunt_mode`). Cada um guarda a sua zona, e a lista de zonas mostra só as do tipo escolhido.
Já se caça andando e pescando (RN-182). Surfando dá para fotografar e pintar a zona, e Iniciar avisa que ainda não está pronto.

### RN-182 — Caça pescando
Ela fica parada num **ponto de pesca**, encostada na água, e usa a vara, que fica no atalho 1 do jogo. Batalha, captura, descanso,
Pokécenter e Pokémart são os mesmos da caça andando.
- **Pontos**: em Pintar, cada ponto diz para que lado fica a água (esquerda, cima, direita ou baixo), mostrado por uma seta. Zona
  sem nenhum ponto não começa. “Só passar por aqui” liga pontos que não se encostam.
- **Virada**: ao chegar ao ponto, e depois de cada batalha ou pausa, ela vira para a água antes de usar a vara.
- **Quando usar de novo**: enquanto a vara está na água há um balão com reticências sobre ela. Depois que ele some, espera cerca de
  1 segundo, para o caso de a batalha estar abrindo, e usa de novo. O ícone de pesca do canto da tela não conta: muda de lugar.
- **Vários pontos**: a cada 10 a 25 usos da vara troca para outro ponto a que chegue pelo verde.
- **Não deu**: sem o balão 3 vezes seguidas, tenta outro ponto; com 8, pausa e diz o que conferir.

### RN-156 — Escolher a zona com pesquisa
A zona de caça é escolhida num seletor pesquisável, uma por vez, em ordem de nome (Route 2 antes de Route 10), com os
trajetos que cada uma já tem gravados.

### RN-050 — Pokébolas por lista
Em todo campo de pokébola (captura e shiny) as bolas são marcadas num seletor pesquisável de várias
opções, só com as bolas do jogo e uma dica do bônus de cada uma, mais a ordem (pior/melhor primeiro).
Configs antigos de uma bola só viram a lista nova.

### RN-051 — Campos com significado
Valores 0–1 aparecem em %, opções fechadas aparecem com rótulos legíveis e o config guarda o valor
técnico; números têm limites.

### RN-052 — Cada opção aparece uma vez e se salva sozinha
Páginas: Painel (o que está acontecendo, números, mapa ao vivo e registro), Caça (tipo, zona, descanso, quando
parar), Captura, Batalha, Pokécenter e Pokémart, Avisos, Ajustes. Toda opção do `config.yaml` está no HUD uma única vez (menos
a posição da janela, a zona guardada dos outros tipos de caça e o endereço do Ollama) e é gravada assim que muda. O que é técnico ou tem um valor certo é
constante no código, não opção. O seletor de Pokémon é pesquisável e de seleção múltipla.

### RN-054 — Registro para quem joga
O registro do HUD mostra encontros e resultado, capturas, bolas, itens, golpes aprendidos e avisos. Coordenadas,
passos, leituras, mensagens da batalha e tempos vão só para o `hpro.log`.

### RN-053 — Rolar a página não muda campos
A roda do mouse só altera um número ou lista depois que você clica no campo; sem foco, rolar por cima
dele rola a página.

### RN-055 — Aviso não tira o teclado dela
Quando o bot precisa dela, o HUD aparece por cima das outras janelas e apita, mas não vira a janela ativa: o que ela
está digitando ou jogando continua onde estava. Se ela está num jogo ou vídeo em tela cheia no mesmo monitor, o HUD não
aparece por cima: apita e pisca na barra de tarefas.

### RN-056 — O HUD cabe no monitor
A posição guardada é corrigida para o HUD abrir inteiro num monitor que existe, com os botões de comando à vista.

### RN-143 — Atualizar pelo HUD
Um botão no pé da barra lateral, acima da tecla de parar. Ao abrir, o hPRO vê se há versão nova no GitHub; a cada 5 segundos,
se a pasta já recebeu uma. Havendo, o botão muda para “Atualizar para X”. O clique baixa a versão publicada, instala as
bibliotecas se elas mudaram, confere **à parte** se a versão nova abre e só então fecha e abre o hPRO, no mesmo lugar. Se
estava caçando, espera acabar a batalha, o trajeto ou a janela do jogo em que está mexendo e volta a caçar sozinho; se estava pausado ou parado, abre parado. Um
segundo clique enquanto espera desiste. Gravação, pintura ou seletor aberto: espera fechar. Se a versão nova não abrir,
volta para a anterior e nada fecha. Arquivo do programa mudado nesta pasta não é sobrescrito: avisa e não atualiza.

## Pausas e limites

### RN-061 — Volta sozinho depois do aviso
Depois de uma pausa com aviso, o bot retoma sozinho em `safety.attention_resume_min` minutos
(padrão 30; 0 = só manual). Retomar pelo HUD também vale. Esperam o Retomar: golpe e
evolução no modo “pausa”, outro jogador na batalha, executável do jogo que não existe e a pausa pedida por ela.

### RN-063 — Limites da sessão
Com `safety.max_battles` ou `safety.max_minutes` (0 = sem limite), o bot termina a batalha em que está e para sozinho.
Com `safety.stop_at` ("22:30"), para na próxima vez que o relógio chegar aí, mesmo em pausa ou com o jogo fechado, e a hora
se apaga: vale uma vez só.

## IA local

### RN-070 — Modelo escolhido pela pessoa
Padrão `qwen2.5vl:7b`; o modelo em uso é o escolhido em Ajustes. Modelo ausente → erro que diz o
`ollama pull` certo.

### RN-071 — A IA lê, as regras conferem
A resposta da IA é validada localmente (esquema, confiança mínima); ela complementa o OCR só quando
confiante, e conflito vira “incerto” no registro. Quem decide são as regras.

### RN-072 — Na batalha, a IA só entra na dúvida
Consulta no máximo uma vez por encontro, e só se a espécie ou o tipo de encontro não foi lido. Resultado que
chega depois do fim da batalha é descartado.

### RN-073 — IA fora do ar não para o bot
Ollama fechado ou lento → o bot segue só com as regras, sem travar. Abrir o Ollama não atrasa o início da caça.

### RN-074 — Memória
Ao parar o bot ou fechar o HUD, o modelo é descarregado.

### RN-075 — Prioridade da fila
Pergunta > impasse > resgate > batalha > resposta no chat (RN-185).

### RN-076 — Resgate pela IA: rótulo fechado, saída segura
Travada (RN-114), a IA escolhe **um** rótulo de uma lista fechada e o bot aplica a saída fixa dele: menu do jogo
→ Esc; caixa de texto sem pergunta → Espaço; batalha → procura a janela em outro tamanho; mapa, carregando ou
“não sei” → espera e tenta de novo; por aperto, pergunta no máximo 3 vezes. Caixa de opções → Esc. Tela de entrada: reabre o jogo, se
`reopen.enabled`. Com menos de 50% de confiança, não faz nada.

## Configuração

### RN-080 — Config antigo continua abrindo
Chaves que não existem mais são ignoradas e saem do arquivo quando ele é gravado.

### RN-081 — Exemplo igual ao código
`config.example.yaml` é exatamente o `Config()` padrão, sem chaves velhas.
